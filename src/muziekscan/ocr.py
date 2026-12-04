"""Lokale OCR op muziekbladen voor titel, componist, bewerker, partijnaam, tempo, secties en cue-labels."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np


TEMPO_WORDS = (
    "grave",
    "largo",
    "lento",
    "adagio",
    "andante",
    "andantino",
    "moderato",
    "allegretto",
    "allegro",
    "vivace",
    "presto",
    "prestissimo",
    "maestoso",
    "marcia",
    "march",
    "waltz",
    "wals",
    "polka",
    "swing",
    "rubato",
    "cantabile",
    "con moto",
    "con brio",
    "tempo di",
)

INSTRUMENT_HINTS = (
    "viool",
    "violin",
    "fluit",
    "flute",
    "klarinet",
    "clarinet",
    "trompet",
    "trumpet",
    "cornet",
    "bugel",
    "flugelhorn",
    "flügelhorn",
    "saxofoon",
    "saxophone",
    "saxophon",
    "alt-sax",
    "altsax",
    "alt sax",
    "tenor sax",
    "bariton",
    "trombone",
    "hoorn",
    "horn",
    "tuba",
    "bas",
    "bass",
    "cello",
    "altviool",
    "viola",
    "hobo",
    "oboe",
    "fagot",
    "bassoon",
    "zang",
    "voice",
    "sopraan",
    "tenor",
    "solo",
)

CUE_LABEL_MAP: dict[str, str] = {
    "flgh": "Flgh.",
    "f!gh": "Flgh.",
    "flgh.": "Flgh.",
    "figh": "Flgh.",
    "flügelh": "Flgh.",
    "flugelh": "Flgh.",
    "pos": "Pos.",
    "pos.": "Pos.",
    "os": "Pos.",
    "trp": "Trp.",
    "trp.": "Trp.",
    "tromp": "Tromp.",
    "klar": "Klar.",
    "klar.": "Klar.",
    "clar": "Clar.",
    "hrn": "Hrn.",
    "hrn.": "Hrn.",
    "ten": "Ten.",
    "ten.": "Ten.",
    "bar": "Bar.",
    "bar.": "Bar.",
    "sax": "Sax.",
    "ob": "Ob.",
    "fl": "Fl.",
    "fag": "Fag.",
    "tuba": "Tuba",
    "euph": "Euph.",
    "cor": "Cor.",
    "solo": "Solo",
}

SECTION_LABELS = {
    "trio": "TRIO",
    "finale": "FINALE",
    "coda": "CODA",
    "intro": "INTRO",
    "fine": "Fine",
    "ds": "D.S.",
    "dc": "D.C.",
    "dsalcoda": "D.S. al Coda",
    "dsalfine": "D.S. al Fine",
    "dcalcoda": "D.C. al Coda",
    "dcalfine": "D.C. al Fine",
}


@dataclass
class PageAnnotation:
    """Een op de pagina gedetecteerde muzikale tekst (cue-instrument of sectiekop)."""

    text: str
    kind: str  # "cue_label" of "section"
    y_rel: float  # 0.0 (bovenkant) .. 1.0 (onderkant)
    x_rel: float


@dataclass
class HeaderMetadata:
    """Uitgelezen metadata uit een bladmuziekpagina."""

    title: str | None = None
    composer: str | None = None
    arranger: str | None = None
    part_name: str | None = None
    tempo_text: str | None = None
    tempo_bpm: int | None = None
    cue_labels: list[str] = field(default_factory=list)
    page_annotations: list[PageAnnotation] = field(default_factory=list)
    raw_lines: list[str] = field(default_factory=list)


_OCR_ENGINE = None


def _get_ocr_engine():
    """Lazy-initialisatie van RapidOCR (100% lokaal via ONNX Runtime)."""
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _parse_bpm(text: str) -> int | None:
    match = re.search(r"(?:=|bpm\s*[:=]?\s*)(\d{2,3})\b", text, flags=re.IGNORECASE)
    if match:
        bpm = int(match.group(1))
        if 30 <= bpm <= 260:
            return bpm
    return None


def _is_tempo_line(text: str) -> bool:
    low = text.lower()
    if _parse_bpm(text) is not None:
        return True
    words = re.findall(r"[a-z]+", low)
    if len(words) <= 3 and any(w in TEMPO_WORDS for w in words):
        return True
    return any(w in low for w in ("andante", "allegro", "moderato", "adagio", "largo", "presto", "tempo"))


def _is_instrument_line(text: str) -> bool:
    low = text.lower()
    if len(text) > 50:
        return False
    return any(hint in low for hint in INSTRUMENT_HINTS)


def _is_catalog_or_publisher_noise(text: str) -> bool:
    low = text.lower().strip()
    if len(re.sub(r"[^a-z]", "", low)) <= 2:
        # Losse cijfers (zoals maatcijfer '7') of korte 2-letter logo's (zoals 'SM', 'S&M')
        return True
    if low in {"music", "sm", "s&m", "sm music", "s&m music"}:
        return True
    return any(
        tok in low
        for tok in (
            "schallplatte",
            "cassette",
            "copyright",
            "artikel-nr",
            "musikverlag",
            "alle rechte",
            "original-noten",
        )
    )


def _clean_credit(text: str) -> str:
    """Maak componist/bewerker-tekst leesbaarder (voeg spatie na dubbele punt/camelCase)."""
    s = re.sub(r":(?=\S)", ": ", text)
    s = re.sub(r"([a-zà-ÿ])([A-ZÀ-Ý])", r"\1 \2", s)
    return s.strip()


def extract_header_metadata(header_image: np.ndarray) -> HeaderMetadata:
    """Lees titel, componist, bewerker, partijnaam en tempo-aanduiding uit de header-uitsnede."""
    meta = HeaderMetadata()
    if header_image is None or header_image.size == 0:
        return meta

    h, w = header_image.shape[:2]
    if h < 15 or w < 30:
        return meta

    engine = _get_ocr_engine()
    result, _ = engine(header_image)
    if not result:
        return meta

    items = []
    for entry in result:
        box, text, score = entry[0], str(entry[1]).strip(), float(entry[2])
        if not text or score < 0.45:
            continue
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        x_center = 0.5 * (min(xs) + max(xs)) / float(w)
        y_center = 0.5 * (min(ys) + max(ys)) / float(h)
        box_height = (max(ys) - min(ys)) / float(h)
        items.append(
            {
                "text": text,
                "score": score,
                "x_center": x_center,
                "y_center": y_center,
                "height": box_height,
            }
        )

    if not items:
        return meta

    items.sort(key=lambda it: (it["y_center"], it["x_center"]))
    meta.raw_lines = [it["text"] for it in items]

    used_indices: set[int] = set()

    # 1. Partij / instrumentnaam: links uitgelijnd of duidelijk instrumentwoord
    for idx, it in enumerate(items):
        if _is_instrument_line(it["text"]) or (
            it["x_center"] < 0.28 and not _is_catalog_or_publisher_noise(it["text"])
        ):
            meta.part_name = _clean_credit(it["text"])
            used_indices.add(idx)
            break

    # 2. Componist & bewerker/arrangeur: rechts uitgelijnd (x_center > 0.62)
    composer_parts: list[str] = []
    arranger_parts: list[str] = []
    for idx, it in enumerate(items):
        if idx in used_indices:
            continue
        if it["x_center"] > 0.62 and not _is_catalog_or_publisher_noise(it["text"]):
            low = it["text"].lower()
            cleaned = _clean_credit(it["text"])
            if any(k in low for k in ("bearb", "arr.", "arr:", "arrangement", "bewerk", "perc.", "perc:")):
                arranger_parts.append(
                    re.sub(
                        r"^(?:bearb(?:eitung)?|arr(?:angement)?|perc)\.?\s*:?\s*",
                        "",
                        cleaned,
                        flags=re.IGNORECASE,
                    ).strip()
                )
            else:
                composer_parts.append(
                    re.sub(
                        r"^(?:musik|music|comp(?:oser)?|by)\.?\s*:?\s*",
                        "",
                        cleaned,
                        flags=re.IGNORECASE,
                    ).strip()
                )
            used_indices.add(idx)

    if composer_parts:
        meta.composer = " / ".join(p for p in composer_parts if p)
    if arranger_parts:
        meta.arranger = " / ".join(p for p in arranger_parts if p)

    # 3. Tempo-aanduiding (meestal linksonder of met BPM)
    for idx, it in enumerate(items):
        if idx in used_indices:
            continue
        if _is_tempo_line(it["text"]) and not _is_catalog_or_publisher_noise(it["text"]):
            meta.tempo_text = it["text"]
            meta.tempo_bpm = _parse_bpm(it["text"])
            used_indices.add(idx)
            break

    # 4. Titel: grootste gecentreerde tekstregel (voeg woorden op dezelfde horizontale regel samen,
    #    bijv. 'Brand' + 'New' + 'Day' -> 'Brand New Day')
    title_candidates = [
        (idx, it)
        for idx, it in enumerate(items)
        if idx not in used_indices
        and 0.18 <= it["x_center"] <= 0.82
        and len(it["text"]) >= 2
        and not _is_catalog_or_publisher_noise(it["text"])
    ]
    if not title_candidates:
        title_candidates = [
            (idx, it)
            for idx, it in enumerate(items)
            if idx not in used_indices and 0.18 <= it["x_center"] <= 0.82 and len(it["text"]) >= 2
        ]
    if title_candidates:
        best_idx, best_it = max(
            title_candidates,
            key=lambda pair: (pair[1]["height"], -pair[1]["y_center"]),
        )
        # Zoek andere titelwoorden op exact dezelfde verticale regel met vergelijkbare lettergrootte
        same_line = [
            (idx, it)
            for idx, it in title_candidates
            if abs(it["y_center"] - best_it["y_center"]) <= max(0.08, best_it["height"] * 0.65)
            and it["height"] >= best_it["height"] * 0.55
        ]
        same_line.sort(key=lambda pair: pair[1]["x_center"])
        meta.title = " ".join(it["text"] for _, it in same_line)
        for idx, _ in same_line:
            used_indices.add(idx)

    return meta


def extract_page_annotations(normalized_gray: np.ndarray) -> list[PageAnnotation]:
    """Scan de genormaliseerde pagina in horizontale stroken zodat kleine cue-labels (FLGH., Pos., Flgh.)
    en sectiekoppen (TRIO) niet wegvallen door downscaling."""
    if normalized_gray is None or normalized_gray.size == 0:
        return []
    h, w = normalized_gray.shape[:2]
    if h < 100 or w < 100:
        return []

    engine = _get_ocr_engine()
    annotations: list[PageAnnotation] = []

    # Scan in overlappende horizontale banden binnen [10%..90%] hoogte zodat RapidOCR
    # kleine stichnoten-labels zoals 'FLGH.' en 'Pos.' op volle scherpte kan lezen
    y_min = int(h * 0.10)
    y_max = int(h * 0.90)
    num_bands = 5
    band_step = max(1, (y_max - y_min) // num_bands)
    overlap = max(20, int(band_step * 0.18))

    for b_idx in range(num_bands):
        by0 = max(y_min, y_min + b_idx * band_step - (overlap if b_idx > 0 else 0))
        by1 = min(y_max, y_min + (b_idx + 1) * band_step + (overlap if b_idx < num_bands - 1 else 0))
        if by1 - by0 < 40:
            continue
        band = normalized_gray[by0:by1, :]
        result, _ = engine(band)
        if not result:
            continue

        for entry in result:
            box, text, score = entry[0], str(entry[1]).strip(), float(entry[2])
            if not text or score < 0.55:
                continue
            xs = [pt[0] for pt in box]
            ys = [pt[1] + by0 for pt in box]
            y_rel = 0.5 * (min(ys) + max(ys)) / float(h)
            x_rel = 0.5 * (min(xs) + max(xs)) / float(w)

            cleaned = re.sub(r"[^A-Za-zÀ-ÿ!.]+", "", text).lower()
            stripped = cleaned.rstrip(".")

            kind: str | None = None
            label: str | None = None
            if stripped in SECTION_LABELS:
                kind = "section"
                label = SECTION_LABELS[stripped]
            else:
                canonical = CUE_LABEL_MAP.get(cleaned) or CUE_LABEL_MAP.get(stripped)
                if canonical:
                    kind = "cue_label"
                    label = canonical

            if kind and label:
                # Dedupliceer overlappende band-detecties op dezelfde plek
                is_dup = any(
                    a.kind == kind
                    and a.text.lower() == label.lower()
                    and abs(a.y_rel - y_rel) < 0.03
                    and abs(a.x_rel - x_rel) < 0.08
                    for a in annotations
                )
                if not is_dup:
                    annotations.append(
                        PageAnnotation(text=label, kind=kind, y_rel=y_rel, x_rel=x_rel)
                    )

    annotations.sort(key=lambda a: (a.y_rel, a.x_rel))
    return annotations


def extract_cue_labels_from_page(normalized_gray: np.ndarray) -> list[str]:
    """Backward-compatible helper die unieke cue-labels op de pagina teruggeeft."""
    seen: set[str] = set()
    labels: list[str] = []
    for ann in extract_page_annotations(normalized_gray):
        if ann.kind == "cue_label" and ann.text.lower() not in seen:
            seen.add(ann.text.lower())
            labels.append(ann.text)
    return labels
