"""Automatische detectie en splitsing van meerdere losse muzieknummers op één pagina.

Herkenning:
- Vindt meerdere genummerde of gecentreerde songtitels op een bundelpagina
  (bijv. '4. Er is een kindeke', '5. Kling klokje', '6. Jingle bells', '7. We wish you a merry Christmas').
- Knipt elk nummer apart uit met eigen kop en notenbalken.
- Verwijdert niet-muziek illustraties (zoals tekeningen/arceringen tussen nummers) en paginanummers
  door onderaan strak achter de laatste echte 5-lijns notenbalk af te snijden.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np

from .ocr import (
    CUE_LABEL_MAP,
    SECTION_LABELS,
    TEMPO_WORDS,
    _get_ocr_engine,
    _is_catalog_or_publisher_noise,
)
from .preprocess import _estimate_skew_angle, _normalize_illumination, _rotate_gray


@dataclass
class DetectedSong:
    """Eén gedetecteerd muzieknummer binnen een meer-nummers pagina."""

    index: int
    title: str
    y_start: int
    y_end: int
    crop_bgr: np.ndarray


def _is_song_title_candidate(text: str, x_center: float, y_center: float, box_h_rel: float) -> bool:
    """Bepaal of een OCR-tekstblok een songtitel is (en geen sectiekop, cue-label of voettekst)."""
    if y_center > 0.92:
        return False
    if not (0.18 <= x_center <= 0.82):
        return False
    if _is_catalog_or_publisher_noise(text):
        return False

    alpha_only = re.sub(r"[^A-Za-zÀ-ÿ]+", "", text)
    if len(alpha_only) < 4:
        return False

    low_clean = re.sub(r"[^A-Za-zÀ-ÿ!.]+", "", text).lower()
    stripped = low_clean.rstrip(".")
    if stripped in SECTION_LABELS or stripped in CUE_LABEL_MAP or low_clean in CUE_LABEL_MAP:
        return False
    if any(w == stripped for w in TEMPO_WORDS):
        return False

    # Genummerde bundeltitel zoals "4. Er is een kindeke" of "12. Stille Nacht"
    if re.match(r"^\d{1,3}\.\s+[A-Za-zÀ-ÿ]", text.strip()):
        return box_h_rel >= 0.012

    # Ongenummerde grote gecentreerde titel (niet zomaar een klein bijschrift)
    return box_h_rel >= 0.020


def _find_last_staff_bottom_y(crop_gray: np.ndarray, page_h: int) -> int | None:
    """Vind de onderkant (y) van de laatste echte 5-lijns notenbalk in een song-uitsnede.

    Roteert de uitsnede eerst lokaal waterpas zodat licht scheve notenbalken niet wegvallen,
    en slaat dikke illustraties (zoals tekeningen/arceringen) over.
    """
    ch, cw = crop_gray.shape[:2]
    if ch < 80 or cw < 100:
        return None

    # Lokaal rechtzetten vóór balkdetectie zodat ook scheve balken (bijv. -4°) scherp pieken
    ang = _estimate_skew_angle(crop_gray, max_angle=8.0)
    work = _rotate_gray(crop_gray, ang) if abs(ang) >= 0.2 else crop_gray

    bs = max(15, (min(ch, cw) // 25) | 1)
    binary = cv2.adaptiveThreshold(
        work, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, bs, 12
    )
    inv = (binary < 128).astype(np.uint8)
    row_fraction = inv.sum(axis=1) / float(cw)

    # Een notenbalklijn is een dunne horizontale lijn met ~25%-85% inkt;
    # een zware illustratie heeft vaak massieve donkere blokken of tientallen dichte arceerlijnen.
    candidate_rows = np.where((row_fraction > 0.22) & (row_fraction < 0.85))[0]
    if len(candidate_rows) == 0:
        return None

    line_centers: list[int] = []
    max_line_thick = max(6, int(page_h * 0.004))
    group_start = int(candidate_rows[0])
    prev = int(candidate_rows[0])

    for y in candidate_rows[1:]:
        yi = int(y)
        if yi - prev <= 2:
            prev = yi
        else:
            if (prev - group_start + 1) <= max_line_thick:
                line_centers.append((group_start + prev) // 2)
            group_start = yi
            prev = yi
    if (prev - group_start + 1) <= max_line_thick:
        line_centers.append((group_start + prev) // 2)

    centers = np.array(line_centers, dtype=np.int32)
    min_gap = max(4, int(page_h * 0.0018))
    max_gap = max(25, int(page_h * 0.015))

    last_staff_bottom: int | None = None
    i = 0
    while i <= len(centers) - 5:
        group = centers[i : i + 5]
        diffs = np.diff(group)
        if np.all((diffs >= min_gap) & (diffs <= max_gap)):
            mean_gap = float(np.mean(diffs))
            if float(np.max(np.abs(diffs - mean_gap))) <= max(3.0, mean_gap * 0.40):
                mid_ink = []
                for k in range(4):
                    mid_y = int((group[k] + group[k + 1]) // 2)
                    mid_ink.append(float(row_fraction[mid_y]))
                if float(np.mean(mid_ink)) < 0.25:
                    # Extra marge voor eventuele scheefstand + stokken/dynamiek onder de onderste balk
                    tilt_pad = abs(np.tan(np.deg2rad(ang))) * (cw * 0.5)
                    last_staff_bottom = int(group[-1] + mean_gap * 3.2 + tilt_pad)
                    i += 5
                    continue
        i += 1

    return last_staff_bottom


def detect_songs_on_page(image_bgr: np.ndarray) -> list[DetectedSong]:
    """Detecteer of een pagina meerdere losse nummers bevat en knip ze netjes uit.

    Retourneert een lege lijst als de pagina maar 0 of 1 nummer bevat (standaard enkelvoudige pagina).
    """
    orig_h, orig_w = image_bgr.shape[:2]
    if orig_h < 300 or orig_w < 300:
        return []

    # Werkkopie op ~2000px breed voor snelle, scherpe OCR
    scale = min(1.0, 2000.0 / float(orig_w))
    small_bgr = (
        cv2.resize(image_bgr, (int(orig_w * scale), int(orig_h * scale)), interpolation=cv2.INTER_AREA)
        if scale < 1.0
        else image_bgr
    )
    sh, sw = small_bgr.shape[:2]
    gray_small = _normalize_illumination(cv2.cvtColor(small_bgr, cv2.COLOR_BGR2GRAY))

    engine = _get_ocr_engine()
    result, _ = engine(gray_small)
    if not result:
        return []

    raw_candidates = []
    for entry in result:
        box, text, score = entry[0], str(entry[1]).strip(), float(entry[2])
        if not text or score < 0.60:
            continue
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        x_center = 0.5 * (min(xs) + max(xs)) / float(sw)
        y_center = 0.5 * (min(ys) + max(ys)) / float(sh)
        box_h_rel = (max(ys) - min(ys)) / float(sh)
        if _is_song_title_candidate(text, x_center, y_center, box_h_rel):
            raw_candidates.append(
                {
                    "text": text,
                    "y_top": min(ys) / scale,
                    "y_bot": max(ys) / scale,
                    "y_center": y_center,
                    "x_center": x_center,
                }
            )

    if len(raw_candidates) < 2:
        return []

    raw_candidates.sort(key=lambda c: (c["y_top"], c["x_center"]))

    # Voeg woorden op dezelfde horizontale regel samen (bijv. gesplitste songtitel)
    merged_titles: list[dict] = []
    for cand in raw_candidates:
        if (
            merged_titles
            and abs(cand["y_center"] - merged_titles[-1]["y_center"]) < 0.025
        ):
            merged_titles[-1]["text"] += " " + cand["text"]
            merged_titles[-1]["y_top"] = min(merged_titles[-1]["y_top"], cand["y_top"])
            merged_titles[-1]["y_bot"] = max(merged_titles[-1]["y_bot"], cand["y_bot"])
        else:
            merged_titles.append(dict(cand))

    # Filter titels die te dicht op elkaar zitten (< 8% paginahoogte: dat is een subtitel, geen apart nummer)
    distinct_titles: list[dict] = []
    for t in merged_titles:
        if distinct_titles and (t["y_center"] - distinct_titles[-1]["y_center"]) < 0.08:
            continue
        distinct_titles.append(t)

    if len(distinct_titles) < 2:
        return []

    songs: list[DetectedSong] = []
    top_margin = int(orig_h * 0.015)

    for idx, t in enumerate(distinct_titles):
        y_start = max(0, int(t["y_top"]) - top_margin)
        if idx + 1 < len(distinct_titles):
            y_end = max(y_start + 100, int(distinct_titles[idx + 1]["y_top"]) - top_margin)
        else:
            y_end = orig_h

        # Controleer dat deze sectie daadwerkelijk minstens één echte 5-lijns notenbalk bevat
        # (voorkomt foutief splitsen op een titel + subtitel/tempo zonder noten ertussen)
        sy0 = max(0, int(y_start * scale))
        sy1 = min(sh, int(y_end * scale))
        last_staff_small = _find_last_staff_bottom_y(gray_small[sy0:sy1, :], sh)
        if last_staff_small is None:
            continue

        trimmed_end = min(y_end, y_start + int(last_staff_small / scale))
        if trimmed_end - y_start >= int(orig_h * 0.06):
            y_end = trimmed_end

        crop = image_bgr[y_start:y_end, :].copy()
        songs.append(
            DetectedSong(
                index=len(songs) + 1,
                title=t["text"].strip(),
                y_start=y_start,
                y_end=y_end,
                crop_bgr=crop,
            )
        )

    # Alleen splitsen als er echt >= 2 volledige nummers (elk met eigen notenbalk) zijn gevonden
    if len(songs) < 2:
        return []
    return songs
