"""Muziektheoretische nacontrole, cue-noten (stichnoten), MuseScore-kwaliteit en export met music21.

Functionaliteit:
- Samenvoegen van meerdere pagina's (foto's/PDF) tot één doorlopende partij
- Invullen van OCR-metadata (titel, componist, bewerker, partijnaam, tempo) + automatische
  instrument- & transpositie-instelling voor MuseScore (bijv. Alt-Saxophon in Eb)
- Herkennen en verwerken van dubbel geschreven kleine notatie / stichnoten (cue notes)
  met keuzes: 'cue' (kleine stichnoten + maatrust), 'play' (meespelen), 'remove' (weglaten)
- Normaliseren van maatrusten, onterechte grace-notes, overtollige slotrusten en syncopen in cue-stemmen
- Verwijderen van gehallucineerde equivalente maatsoorten (zoals 1/2 in een 2/4-stuk)
- Plaatsen van herkende sectiekoppen (TRIO, FINALE, CODA) en cue-labels (Flgh., Pos.)
- Automatische waardebalken (beaming) per maatsoort voor strakke MuseScore-weergave
- Repareren van kapotte 1./2. volta-haken en injecteren van <cue/> in MusicXML/.mxl
"""

from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from music21 import (
    clef,
    converter,
    duration,
    expressions,
    instrument,
    key,
    layout,
    metadata,
    meter,
    note,
    pitch,
    spanner,
    stream,
    tempo,
)
from music21.musicxml import m21ToXml

from .config import PostprocessConfig
from .instruments import (
    MuseScoreInstrumentSpec,
    build_music21_instrument,
    get_instrument_spec,
    match_instrument_from_text,
)
from .ocr import HeaderMetadata, PageAnnotation


CLEAN_REST_DURATIONS = (0.125, 0.25, 0.375, 0.5)

TYPE_TO_QL: dict[str, float] = {
    "whole": 4.0,
    "half": 2.0,
    "quarter": 1.0,
    "eighth": 0.5,
    "16th": 0.25,
    "32nd": 0.125,
}


@dataclass
class MeasureIssue:
    """Eén geconstateerde afwijking of automatische aanpassing in een maat."""

    measure_number: int
    page_index: int | None
    severity: str  # "warning", "auto_fixed", "info", "error"
    kind: str  # "underfull", "overfull", "accidental_propagated", "cue_notes", "time_sig_fixed", "anacrusis"
    expected_beats_ql: float
    actual_beats_ql: float
    time_signature: str
    message: str


@dataclass
class AuditReport:
    """Gestructureerd overzicht van de nacontrole over het hele stuk."""

    total_measures: int = 0
    valid_measures: int = 0
    flagged_measures: int = 0
    auto_fixed_measures: int = 0
    cue_measures: int = 0
    accidentals_propagated: int = 0
    anacrusis_detected: bool = False
    detected_instrument: str | None = None
    detected_clefs: list[str] = field(default_factory=list)
    detected_key_signatures: list[str] = field(default_factory=list)
    detected_time_signatures: list[str] = field(default_factory=list)
    detected_cue_labels: list[str] = field(default_factory=list)
    issues: list[MeasureIssue] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "total_measures": self.total_measures,
            "valid_measures": self.valid_measures,
            "flagged_measures": self.flagged_measures,
            "auto_fixed_measures": self.auto_fixed_measures,
            "cue_measures": self.cue_measures,
            "accidentals_propagated": self.accidentals_propagated,
            "anacrusis_detected": self.anacrusis_detected,
            "detected_instrument": self.detected_instrument,
            "detected_clefs": self.detected_clefs,
            "detected_key_signatures": self.detected_key_signatures,
            "detected_time_signatures": self.detected_time_signatures,
            "detected_cue_labels": self.detected_cue_labels,
            "issues": [
                {
                    "measure_number": i.measure_number,
                    "page_index": i.page_index,
                    "severity": i.severity,
                    "kind": i.kind,
                    "expected_beats_ql": round(i.expected_beats_ql, 4),
                    "actual_beats_ql": round(i.actual_beats_ql, 4),
                    "time_signature": i.time_signature,
                    "message": i.message,
                }
                for i in self.issues
            ],
        }


def _extract_primary_part(parsed: stream.Stream) -> stream.Part:
    """Haal de hoofdpartij uit een geparste MusicXML-stream."""
    if isinstance(parsed, stream.Score):
        parts = list(parsed.parts)
        if parts:
            return parts[0]
    if isinstance(parsed, stream.Part):
        return parsed
    part = stream.Part()
    for el in parsed:
        part.append(el)
    return part


def _sanitize_raw_omr_xml(xml_path: Path) -> str:
    """Herstel bekende MusicXML-fouten van OMR-engines vóór inlezen met music21.

    - homr plaatst een <repeat direction="forward"/> soms op <barline location="right">,
      waardoor music21 hem omdraait naar een eind-herhalingsteken ('backward').
      We verplaatsen forward-repeats naar location="left" (begin van de maat) en
      backward-repeats naar location="right" (einde van de maat).
    """
    raw_text = xml_path.read_text(encoding="utf-8")
    lines = raw_text.splitlines(keepends=True)
    header_lines = []
    body_start = 0
    for idx, ln in enumerate(lines):
        if ln.lstrip().startswith("<score-partwise"):
            body_start = idx
            break
        header_lines.append(ln)

    try:
        root = ET.fromstring("".join(lines[body_start:]))
    except ET.ParseError:
        return raw_text

    changed = False
    for m_el in root.findall(".//measure"):
        for bl in list(m_el.findall("barline")):
            loc = bl.attrib.get("location", "right")
            rep = bl.find("repeat")
            if rep is None:
                continue
            direction = rep.attrib.get("direction", "")

            if direction == "forward" and loc != "left":
                # Verplaats forward-repeat naar het BEGIN (left) van de maat
                left_bl = None
                for cand in m_el.findall("barline"):
                    if cand.attrib.get("location") == "left":
                        left_bl = cand
                        break
                if left_bl is None:
                    left_bl = ET.Element("barline", {"location": "left"})
                    m_el.insert(0, left_bl)
                if left_bl.find("bar-style") is None:
                    bs = ET.SubElement(left_bl, "bar-style")
                    bs.text = "heavy-light"
                if left_bl.find("repeat") is None:
                    left_bl.append(copy.deepcopy(rep))
                bl.remove(rep)
                # Verwijder lege oude barline
                if len(list(bl)) == 0:
                    m_el.remove(bl)
                changed = True

            elif direction == "backward" and loc != "right":
                # Verplaats backward-repeat naar het EINDE (right) van de maat
                right_bl = None
                for cand in m_el.findall("barline"):
                    if cand.attrib.get("location") == "right":
                        right_bl = cand
                        break
                if right_bl is None:
                    right_bl = ET.SubElement(m_el, "barline", {"location": "right"})
                if right_bl.find("bar-style") is None:
                    bs = ET.SubElement(right_bl, "bar-style")
                    bs.text = "light-heavy"
                if right_bl.find("repeat") is None:
                    right_bl.append(copy.deepcopy(rep))
                bl.remove(rep)
                if len(list(bl)) == 0:
                    m_el.remove(bl)
                changed = True

    if not changed:
        return raw_text
    return "".join(header_lines) + ET.tostring(root, encoding="unicode")


def merge_page_musicxmls(xml_paths: Sequence[Path]) -> tuple[stream.Score, dict[int, int]]:
    """Voeg één of meerdere pagina-MusicXML's samen tot één Score met behoud van slurs en volta's."""
    if not xml_paths:
        raise ValueError("Geen MusicXML-bestanden om samen te voegen.")

    merged_score = stream.Score()
    merged_part = stream.Part(id="P1")
    measure_to_page: dict[int, int] = {}

    last_clef_sign: str | None = None
    last_key_sharps: int | None = None
    last_ts_ratio: str | None = None
    running_measure_num = 1

    for page_idx, xml_path in enumerate(xml_paths):
        sanitized_xml = _sanitize_raw_omr_xml(xml_path)
        parsed = converter.parseData(sanitized_xml, format="musicxml")
        src_part = copy.deepcopy(_extract_primary_part(parsed))
        measures = list(src_part.getElementsByClass(stream.Measure))

        if not measures:
            src_part.makeMeasures(inPlace=True)
            measures = list(src_part.getElementsByClass(stream.Measure))

        # Verzamel spanners (Slur, RepeatBracket/volta, Crescendo/Diminuendo) vóór we maten verplaatsen;
        # ze verwijzen naar exact dezelfde object-instanties binnen src_part.
        page_spanners = list(src_part.getElementsByClass(spanner.Spanner))

        for m_idx, m in enumerate(measures):
            src_part.remove(m)
            m.number = running_measure_num

            if page_idx > 0 and m_idx == 0:
                for c in list(m.getElementsByClass(clef.Clef)):
                    if last_clef_sign is not None and c.sign == last_clef_sign:
                        m.remove(c)
                for ks in list(m.getElementsByClass(key.KeySignature)):
                    if last_key_sharps is not None and ks.sharps == last_key_sharps:
                        m.remove(ks)
                for ts in list(m.getElementsByClass(meter.TimeSignature)):
                    if last_ts_ratio is not None and ts.ratioString == last_ts_ratio:
                        m.remove(ts)

            for c in m.getElementsByClass(clef.Clef):
                last_clef_sign = c.sign
            for ks in m.getElementsByClass(key.KeySignature):
                last_key_sharps = ks.sharps
            for ts in m.getElementsByClass(meter.TimeSignature):
                last_ts_ratio = ts.ratioString

            merged_part.append(m)
            measure_to_page[id(m)] = page_idx
            running_measure_num += 1

        for sp in page_spanners:
            src_part.remove(sp)
            merged_part.insert(0.0, sp)

    merged_score.insert(0, merged_part)
    return merged_score, measure_to_page


def apply_header_metadata(
    score: stream.Score,
    header: HeaderMetadata | None,
    instrument_id: str | None = None,
) -> tuple[str | None, str | None]:
    """Voeg uitgelezen OCR-metadata en MuseScore-instrument/transpositie toe aan de Score.

    Retourneert (instrument_naam, musescore_sound_id).
    """
    if score.metadata is None:
        score.metadata = metadata.Metadata()

    if header is not None:
        if header.title:
            score.metadata.title = header.title
        if header.composer:
            score.metadata.composer = header.composer
        if header.arranger:
            score.metadata.addContributor(
                metadata.Contributor(role="arranger", name=header.arranger)
            )

    # 1. Handmatig gekozen MuseScore-instrument heeft altijd voorrang; anders automatisch uit OCR
    spec: MuseScoreInstrumentSpec | None = get_instrument_spec(instrument_id)
    ocr_part_name = header.part_name if header else None
    if spec is None and ocr_part_name:
        spec = match_instrument_from_text(ocr_part_name)

    detected_inst_name: str | None = None
    sound_id: str | None = None

    parts = list(score.parts)
    if parts:
        part = parts[0]
        if spec is not None:
            # Gebruik de gekozen MuseScore-naam (of de OCR-partijnaam als die er was en er niet handmatig is overschreven)
            part_label = spec.musescore_name if instrument_id else (ocr_part_name or spec.musescore_name)
            inst = build_music21_instrument(spec, part_name_override=part_label)
            for old_inst in list(part.getElementsByClass(instrument.Instrument)):
                part.remove(old_inst)
            part.partName = part_label
            part.insert(0.0, inst)
            detected_inst_name = f"{spec.label_nl} ({spec.musescore_name})"
            sound_id = spec.sound_id
        elif ocr_part_name:
            part.partName = ocr_part_name

        if header is not None and (header.tempo_text or header.tempo_bpm):
            measures = list(part.getElementsByClass(stream.Measure))
            if measures:
                mm = tempo.MetronomeMark(
                    text=header.tempo_text,
                    number=header.tempo_bpm,
                )
                measures[0].insert(0.0, mm)

    if sound_id:
        setattr(score, "_musescore_sound_id", sound_id)
    return detected_inst_name, sound_id


def _container_duration_ql(container: stream.Stream) -> float:
    return float(sum(float(el.duration.quarterLength) for el in container.notesAndRests))


def _measure_duration_ql(m: stream.Measure) -> float:
    """Bereken de werkelijke duur (in quarterLength) van een maat."""
    voices = list(m.voices)
    if voices:
        return max((_container_duration_ql(v) for v in voices), default=0.0)
    return _container_duration_ql(m)


def _replace_container_elements(container: stream.Stream, new_elements: list) -> None:
    """Vervang alle noten/rusten in een container met nette opeenvolgende offsets."""
    for old in list(container.notesAndRests):
        container.remove(old)
    offset = 0.0
    for el in new_elements:
        container.insert(offset, el)
        offset += float(el.duration.quarterLength)


def _clone_note_with_duration(src: note.NotRest, ql: float) -> note.NotRest:
    """Kloon een noot/akkoord zonder grace-status met de opgegeven duur."""
    cloned = copy.deepcopy(src)
    cloned.duration = duration.Duration(ql)
    return cloned


def _normalize_single_rest_container(
    container: stream.Stream, expected_ql: float, tolerance: float
) -> bool:
    """Normaliseer een enkele maatrust waarvan OMR de duur te groot las (bijv. 3.0 of 4.0 in 2/4)."""
    non_grace_notes = [n for n in container.notes if not n.duration.isGrace]
    rests_list = list(container.getElementsByClass(note.Rest))
    if len(non_grace_notes) == 0 and len(rests_list) == 1:
        r = rests_list[0]
        if float(r.duration.quarterLength) > expected_ql + tolerance:
            new_elements = [copy.deepcopy(n) for n in container.notes if n.duration.isGrace]
            new_r = note.Rest(quarterLength=expected_ql)
            new_r.fullMeasure = True
            new_elements.append(new_r)
            _replace_container_elements(container, new_elements)
            return True
    return False


def _promote_grace_notes_in_container(
    container: stream.Stream, expected_ql: float, tolerance: float
) -> bool:
    """Herstel kleine stichnoten (cue notes) die door OMR foutief als <grace/> zijn gelabeld."""
    items = list(container.notesAndRests)
    grace_items = [el for el in items if el.duration.isGrace]
    if not grace_items:
        return False

    regular_items = [el for el in items if not el.duration.isGrace]
    regular_ql = sum(float(el.duration.quarterLength) for el in regular_items)

    # Specifiek homr-patroon in 2/4 cue-maten: 3.0 (half+dot) + 1 grace eighth -> 1.5 + 0.5
    if (
        abs(expected_ql - 2.0) <= tolerance
        and len(regular_items) == 1
        and isinstance(regular_items[0], note.NotRest)
        and abs(float(regular_items[0].duration.quarterLength) - 3.0) <= tolerance
        and len(grace_items) == 1
    ):
        g_ql = TYPE_TO_QL.get(grace_items[0].duration.type, 0.5)
        if abs(g_ql - 0.5) <= tolerance:
            new_items = []
            for el in items:
                if el is regular_items[0]:
                    new_items.append(_clone_note_with_duration(el, 1.5))
                elif el is grace_items[0]:
                    new_items.append(_clone_note_with_duration(el, 0.5))
                else:
                    new_items.append(copy.deepcopy(el))
            _replace_container_elements(container, new_items)
            return True

    # Maat bevat alléén grace-note(s) (bijv. 1 kleine cue-noot op zich in een stem)
    if regular_ql <= tolerance and len(grace_items) >= 1:
        new_items = []
        running = 0.0
        for el in items:
            if el.duration.isGrace:
                g_ql = TYPE_TO_QL.get(el.duration.type, 0.5)
                if running + g_ql <= expected_ql + tolerance:
                    new_items.append(_clone_note_with_duration(el, g_ql))
                    running += g_ql
                else:
                    new_items.append(copy.deepcopy(el))
            else:
                new_items.append(copy.deepcopy(el))
        if running > tolerance:
            _replace_container_elements(container, new_items)
            return True

    # Ondervolle maat/stem met grace-note(s) die de missende telling netjes aanvullen
    if regular_ql < expected_ql - tolerance:
        gap = expected_ql - regular_ql
        candidate_grace_qls = [TYPE_TO_QL.get(g.duration.type, 0.5) for g in grace_items]
        total_grace_ql = sum(candidate_grace_qls)
        if total_grace_ql <= gap + tolerance:
            new_items = []
            for el in items:
                if el.duration.isGrace:
                    g_ql = TYPE_TO_QL.get(el.duration.type, 0.5)
                    new_items.append(_clone_note_with_duration(el, g_ql))
                else:
                    new_items.append(copy.deepcopy(el))
            _replace_container_elements(container, new_items)
            return True

    return False


def _trim_superfluous_trailing_rest(
    container: stream.Stream, expected_ql: float, tolerance: float
) -> bool:
    """Verwijder een overtollige slotrust als de voorafgaande noten de maat al exact vullen."""
    items = list(container.notesAndRests)
    non_grace = [el for el in items if not el.duration.isGrace]
    total_ql = sum(float(el.duration.quarterLength) for el in non_grace)
    if total_ql <= expected_ql + tolerance or not non_grace:
        return False

    if isinstance(non_grace[-1], note.Rest):
        without_last_rest = total_ql - float(non_grace[-1].duration.quarterLength)
        if abs(without_last_rest - expected_ql) <= tolerance:
            new_items = [copy.deepcopy(el) for el in items if el is not non_grace[-1]]
            _replace_container_elements(container, new_items)
            return True
    return False


def _normalize_overfull_cue_container(
    container: stream.Stream, expected_ql: float, tolerance: float
) -> bool:
    """Corrigeer veelvoorkomende OMR-duurfouten in cue-stemmen (kleine nootkoppen als half i.p.v. kwart)."""
    if _trim_superfluous_trailing_rest(container, expected_ql, tolerance):
        return True

    items = list(container.notesAndRests)
    non_grace = [el for el in items if not el.duration.isGrace]
    total_ql = sum(float(el.duration.quarterLength) for el in non_grace)
    if total_ql <= expected_ql + tolerance:
        return False

    # 1. Enkele noot te lang in een cue-maat (bijv. 3.0 in 2/4) -> schaal naar maatduur
    if len(non_grace) == 1 and isinstance(non_grace[0], note.NotRest):
        new_items = [
            _clone_note_with_duration(el, expected_ql) if el is non_grace[0] else copy.deepcopy(el)
            for el in items
        ]
        _replace_container_elements(container, new_items)
        return True

    # 2. Kleine cue-nootkop als holle (halve/gepunteerde halve) noot gelezen:
    #    halveren van exact één te lange noot (3.0 -> 1.5 of 2.0 -> 1.0) brengt de maat exact op expected_ql!
    excess = total_ql - expected_ql
    halvable = [
        el
        for el in non_grace
        if isinstance(el, note.NotRest)
        and abs((float(el.duration.quarterLength) / 2.0) - excess) <= tolerance
    ]
    if len(halvable) == 1:
        target_el = halvable[0]
        new_ql = float(target_el.duration.quarterLength) / 2.0
        new_items = [
            _clone_note_with_duration(el, new_ql) if el is target_el else copy.deepcopy(el)
            for el in items
        ]
        _replace_container_elements(container, new_items)
        return True

    # 3. Gepunteerde kwart (1.5) in kleine cue-notatie als halve noot (2.0) gelezen (bijv. 0.5 + 2.0 = 2.5 in 2/4)
    if abs(excess - 0.5) <= tolerance:
        half_notes = [
            el
            for el in non_grace
            if isinstance(el, note.NotRest)
            and abs(float(el.duration.quarterLength) - 2.0) <= tolerance
        ]
        if len(half_notes) == 1:
            target_el = half_notes[0]
            new_items = [
                _clone_note_with_duration(el, 1.5) if el is target_el else copy.deepcopy(el)
                for el in items
            ]
            _replace_container_elements(container, new_items)
            return True

    return False


def _is_rest_only_voice(v: stream.Voice) -> bool:
    non_grace_notes = [n for n in v.notes if not n.duration.isGrace]
    rests = list(v.getElementsByClass(note.Rest))
    return len(non_grace_notes) == 0 and len(rests) > 0


def _has_cue_styled_notes(container: stream.Stream) -> bool:
    return any(getattr(el.style, "noteSize", None) == "cue" for el in container.notes)


def _apply_cue_style_to_voice(v: stream.Stream, stem_dir: str = "up") -> None:
    for el in v.notes:
        el.style.noteSize = "cue"
        if hasattr(el, "stemDirection"):
            el.stemDirection = stem_dir


def _set_main_rest_voice(m: stream.Measure, rest_voice: stream.Voice, expected_ql: float) -> stream.Voice:
    """Zet de rust-stem netjes als Voice 1 (maatrust onder de cue-noten)."""
    v1 = stream.Voice(id="1")
    rests = list(rest_voice.getElementsByClass(note.Rest))
    if len(rests) == 1:
        r = note.Rest(quarterLength=expected_ql)
        r.fullMeasure = True
        v1.insert(0.0, r)
    else:
        offset = 0.0
        for r in rests:
            nr = copy.deepcopy(r)
            v1.insert(offset, nr)
            offset += float(nr.duration.quarterLength)
    return v1


def _highlight_measure(m: stream.Measure, label: str, color: str) -> None:
    """Markeer een afwijkende maat zichtbaar in MuseScore met kleur en tekstlabel."""
    te = expressions.TextExpression(label)
    te.style.color = color
    te.style.fontWeight = "bold"
    te.placement = "above"
    m.insert(0.0, te)

    for el in m.recurse().notesAndRests:
        el.style.color = color


def _enforce_measure_accidentals(
    m: stream.Measure, active_ks: key.KeySignature
) -> int:
    """Dwing binnen één maat de muziektheoretische werking van voortekens en hersteltekens af."""
    propagated_count = 0
    ks_alters: dict[str, float] = {}
    for p in active_ks.alteredPitches:
        ks_alters[p.step] = float(p.accidental.alter) if p.accidental else 0.0

    explicit_in_measure: dict[tuple[str, int], float] = {}

    notes_in_order = sorted(
        list(m.recurse().notes),
        key=lambda n: float(n.getOffsetInHierarchy(m)),
    )

    for el in notes_in_order:
        pitches = list(el.pitches) if hasattr(el, "pitches") else [el.pitch]
        for p in pitches:
            key_so = (p.step, p.octave if p.octave is not None else 4)
            acc = p.accidental

            has_explicit_acc = acc is not None and (
                acc.displayStatus is True or acc.displayStatus is None
            )
            if has_explicit_acc:
                explicit_in_measure[key_so] = float(acc.alter)
            elif key_so in explicit_in_measure:
                expected_alter = explicit_in_measure[key_so]
                current_alter = float(acc.alter) if acc is not None else 0.0
                if abs(current_alter - expected_alter) > 1e-6:
                    if expected_alter == 0.0:
                        p.accidental = pitch.Accidental("natural")
                    else:
                        p.accidental = pitch.Accidental(expected_alter)
                    p.accidental.displayStatus = False
                    propagated_count += 1
            else:
                expected_ks_alter = ks_alters.get(p.step, 0.0)
                if acc is None and expected_ks_alter != 0.0:
                    p.accidental = pitch.Accidental(expected_ks_alter)
                    p.accidental.displayStatus = False

    return propagated_count


def _detect_cue_measure_flags(measures: list[stream.Measure]) -> list[bool]:
    """Bepaal per maat of het om een dubbel geschreven stichnoten-maat (cue) gaat."""
    flags = [False] * len(measures)
    for idx, m in enumerate(measures):
        voices = list(m.voices)
        if len(voices) >= 2:
            rest_voices = [v for v in voices if _is_rest_only_voice(v)]
            note_voices = [
                v for v in voices if len([n for n in v.notes if not n.duration.isGrace]) > 0
            ]
            if rest_voices and note_voices:
                flags[idx] = True
                continue
        if _has_cue_styled_notes(m):
            flags[idx] = True

    # Ingesloten maat binnen een cue-passage ook als cue aanmerken
    for idx in range(1, len(measures) - 1):
        if not flags[idx] and flags[idx - 1] and flags[idx + 1]:
            if len(list(measures[idx].notes)) > 0:
                flags[idx] = True

    return flags


def _apply_section_annotations(
    measures: list[stream.Measure], annotations: list[PageAnnotation]
) -> None:
    """Plaats herkende sectiekoppen (zoals TRIO, FINALE, CODA) op het best passende systeem."""
    section_anns = [a for a in annotations if a.kind == "section"]
    if not section_anns or not measures:
        return

    # Verzamel systeem-startmaten (maat 0 + alle maten met SystemLayout)
    system_starts = [0]
    for idx, m in enumerate(measures):
        if idx > 0 and list(m.getElementsByClass(layout.SystemLayout)):
            system_starts.append(idx)

    if len(system_starts) <= 1:
        return

    num_sys = len(system_starts)
    for ann in section_anns:
        # Pagina-inhoud loopt ruwweg van y_rel 0.12 (systeem 0) tot 0.88 (laatste systeem)
        norm = max(0.0, min(1.0, (ann.y_rel - 0.12) / 0.76))
        sys_idx = min(num_sys - 1, max(0, int(round(norm * (num_sys - 1)))))
        target_m = measures[system_starts[sys_idx]]
        rm = expressions.RehearsalMark(ann.text)
        target_m.insert(0.0, rm)


def _match_cue_label(
    measure_idx: int,
    measures: list[stream.Measure],
    cue_annotations: list[PageAnnotation],
) -> str | None:
    """Kies het best passende OCR cue-instrumentlabel (zoals Flgh., Pos.) bij een cue-startmaat."""
    if not cue_annotations or not measures:
        return None
    # Schat de verticale positie van deze maat op basis van het systeemnummer
    system_indices: list[int] = []
    cur_sys = 0
    for idx, m in enumerate(measures):
        if idx > 0 and list(m.getElementsByClass(layout.SystemLayout)):
            cur_sys += 1
        system_indices.append(cur_sys)

    total_sys = max(1, cur_sys)
    if total_sys > 1:
        m_rel = 0.12 + 0.76 * (system_indices[measure_idx] / float(total_sys))
    else:
        m_rel = 0.12 + 0.76 * (measure_idx / float(max(1, len(measures) - 1)))

    best = min(cue_annotations, key=lambda a: abs(a.y_rel - m_rel))
    if abs(best.y_rel - m_rel) <= 0.08:
        return best.text
    return None


def _safe_make_beams(m: stream.Measure, active_ts: meter.TimeSignature) -> None:
    """Voeg nette waardebalken (beaming) toe per maat/stem voor strakke MuseScore-weergave."""
    voices = list(m.voices)
    targets: list[stream.Stream] = voices if voices else [m]
    for container in targets:
        try:
            # Alleen beamen als er echt achtsten/zestienden aanwezig zijn
            has_short = any(
                0.0 < float(n.duration.quarterLength) < 1.0 for n in container.notes
            )
            if has_short:
                container.makeBeams(inPlace=True, setStemDirections=False)
        except Exception:
            pass


def postprocess_score(
    score: stream.Score,
    measure_to_page: dict[int, int] | None = None,
    header_metadata: HeaderMetadata | None = None,
    config: PostprocessConfig | None = None,
) -> tuple[stream.Score, AuditReport]:
    """Voer de volledige music21-nacontrole, stichnoten-verwerking en MuseScore-optimalisatie uit."""
    cfg = config or PostprocessConfig()
    report = AuditReport()
    measure_to_page = measure_to_page or {}

    detected_inst, _ = apply_header_metadata(
        score, header_metadata, instrument_id=cfg.instrument_id
    )
    report.detected_instrument = detected_inst
    if header_metadata and header_metadata.cue_labels:
        report.detected_cue_labels = list(header_metadata.cue_labels)

    parts = list(score.parts)
    if not parts:
        return score, report

    part = parts[0]
    measures = list(part.getElementsByClass(stream.Measure))
    report.total_measures = len(measures)
    if not measures:
        return score, report

    page_annotations = header_metadata.page_annotations if header_metadata else []
    cue_annotations = [a for a in page_annotations if a.kind == "cue_label"]
    _apply_section_annotations(measures, page_annotations)

    cue_flags = _detect_cue_measure_flags(measures)

    active_ts = meter.TimeSignature("4/4")
    active_ks = key.KeySignature(0)
    seen_clefs: set[str] = set()
    seen_ks: set[str] = set()
    seen_ts: set[str] = set()
    anacrusis_ql: float | None = None
    in_cue_section = False

    for idx, m in enumerate(measures):
        page_idx = measure_to_page.get(id(m))

        for c in m.getElementsByClass(clef.Clef):
            cname = c.name or c.sign
            if cname and cname not in seen_clefs:
                seen_clefs.add(cname)
                report.detected_clefs.append(cname)

        for ks in m.getElementsByClass(key.KeySignature):
            active_ks = ks
            ks_label = f"{ks.sharps:+d}" if ks.sharps != 0 else "0 (C/a)"
            if ks_label not in seen_ks:
                seen_ks.add(ks_label)
                report.detected_key_signatures.append(ks_label)

        # Verwijder gehallucineerde equivalente maatsoort (bijv. 1/2 midden in een 2/4 stuk)
        for ts in list(m.getElementsByClass(meter.TimeSignature)):
            if (
                idx > 0
                and ts.ratioString == "1/2"
                and active_ts.ratioString == "2/4"
            ):
                m.remove(ts)
                continue
            active_ts = ts
            if ts.ratioString not in seen_ts:
                seen_ts.add(ts.ratioString)
                report.detected_time_signatures.append(ts.ratioString)

        expected_ql = float(active_ts.barDuration.quarterLength)
        is_cue_measure = cue_flags[idx]

        # 1. Maatrusten normaliseren + eventuele grace-cue-noten & overvolle cue-maten herstellen
        voices = list(m.voices)
        if voices:
            for v in voices:
                if cfg.normalize_full_measure_rests:
                    _normalize_single_rest_container(v, expected_ql, cfg.beat_tolerance)
                if cfg.promote_underfull_grace_notes:
                    _promote_grace_notes_in_container(v, expected_ql, cfg.beat_tolerance)
                if is_cue_measure:
                    _normalize_overfull_cue_container(v, expected_ql, cfg.beat_tolerance)
                else:
                    _trim_superfluous_trailing_rest(v, expected_ql, cfg.beat_tolerance)
        else:
            if cfg.normalize_full_measure_rests:
                _normalize_single_rest_container(m, expected_ql, cfg.beat_tolerance)
            if cfg.promote_underfull_grace_notes:
                _promote_grace_notes_in_container(m, expected_ql, cfg.beat_tolerance)
            if is_cue_measure:
                _normalize_overfull_cue_container(m, expected_ql, cfg.beat_tolerance)
            else:
                _trim_superfluous_trailing_rest(m, expected_ql, cfg.beat_tolerance)

        # 2. Dubbel geschreven notatie (stichnoten / cue notes) verwerken
        if is_cue_measure:
            report.cue_measures += 1
            voices = list(m.voices)
            rest_voices = [v for v in voices if _is_rest_only_voice(v)]
            note_voices = [v for v in voices if len([n for n in v.notes if not n.duration.isGrace]) > 0]
            matched_lbl = _match_cue_label(idx, measures, cue_annotations)

            if cfg.cue_mode == "cue":
                if voices and note_voices:
                    cue_src = note_voices[0]
                    rest_src = rest_voices[0] if rest_voices else None
                    for old_v in list(m.voices):
                        m.remove(old_v)

                    if rest_src is not None:
                        v1 = _set_main_rest_voice(m, rest_src, expected_ql)
                    else:
                        v1 = stream.Voice(id="1")
                        r = note.Rest(quarterLength=expected_ql)
                        r.fullMeasure = True
                        v1.insert(0.0, r)

                    v2 = stream.Voice(id="2")
                    offset = 0.0
                    for el in cue_src.notesAndRests:
                        cloned = copy.deepcopy(el)
                        v2.insert(offset, cloned)
                        offset += float(cloned.duration.quarterLength)
                    _apply_cue_style_to_voice(v2, stem_dir="up")

                    m.insert(0.0, v1)
                    m.insert(0.0, v2)
                else:
                    cue_items = [copy.deepcopy(el) for el in m.notesAndRests]
                    for old in list(m.notesAndRests):
                        m.remove(old)
                    v1 = stream.Voice(id="1")
                    r = note.Rest(quarterLength=expected_ql)
                    r.fullMeasure = True
                    v1.insert(0.0, r)
                    v2 = stream.Voice(id="2")
                    offset = 0.0
                    for el in cue_items:
                        v2.insert(offset, el)
                        offset += float(el.duration.quarterLength)
                    _apply_cue_style_to_voice(v2, stem_dir="up")
                    m.insert(0.0, v1)
                    m.insert(0.0, v2)

                if not in_cue_section:
                    cue_title = f"{matched_lbl} (cue)" if matched_lbl else "Cue (indien ontbreekt)"
                    te = expressions.TextExpression(cue_title)
                    te.style.fontStyle = "italic"
                    te.placement = "above"
                    m.insert(0.0, te)
                    report.issues.append(
                        MeasureIssue(
                            measure_number=m.number,
                            page_index=page_idx,
                            severity="info",
                            kind="cue_notes",
                            expected_beats_ql=expected_ql,
                            actual_beats_ql=expected_ql,
                            time_signature=active_ts.ratioString,
                            message=(
                                f"Maat {m.number}: start stichnoten-passage ({cue_title}) — "
                                f"behouden als kleine cue-noten in MuseScore."
                            ),
                        )
                    )

            elif cfg.cue_mode == "play":
                if voices and note_voices:
                    cue_items = [copy.deepcopy(el) for el in note_voices[0].notesAndRests]
                    for old_v in list(m.voices):
                        m.remove(old_v)
                    offset = 0.0
                    for el in cue_items:
                        if hasattr(el, "style") and getattr(el.style, "noteSize", None) == "cue":
                            el.style.noteSize = "full"
                        m.insert(offset, el)
                        offset += float(el.duration.quarterLength)
                else:
                    for el in m.notes:
                        if getattr(el.style, "noteSize", None) == "cue":
                            el.style.noteSize = "full"

                if not in_cue_section:
                    cue_title = f"[{matched_lbl} meespelen]" if matched_lbl else "[Cue meespelen]"
                    te = expressions.TextExpression(cue_title)
                    te.style.fontStyle = "italic"
                    te.placement = "above"
                    m.insert(0.0, te)
                    report.issues.append(
                        MeasureIssue(
                            measure_number=m.number,
                            page_index=page_idx,
                            severity="info",
                            kind="cue_notes",
                            expected_beats_ql=expected_ql,
                            actual_beats_ql=expected_ql,
                            time_signature=active_ts.ratioString,
                            message=(
                                f"Maat {m.number}: start stichnoten-passage ({cue_title}) — "
                                f"omgezet naar normale noten om altijd mee te spelen."
                            ),
                        )
                    )

            elif cfg.cue_mode == "remove":
                for old_v in list(m.voices):
                    m.remove(old_v)
                for old in list(m.notesAndRests):
                    m.remove(old)
                r = note.Rest(quarterLength=expected_ql)
                r.fullMeasure = True
                m.insert(0.0, r)
                if not in_cue_section:
                    report.issues.append(
                        MeasureIssue(
                            measure_number=m.number,
                            page_index=page_idx,
                            severity="info",
                            kind="cue_notes",
                            expected_beats_ql=expected_ql,
                            actual_beats_ql=expected_ql,
                            time_signature=active_ts.ratioString,
                            message=(
                                f"Maat {m.number}: stichnoten verwijderd — alleen hoofdpartij-rust behouden."
                            ),
                        )
                    )

            in_cue_section = True
        else:
            in_cue_section = False

        # 3. Voortekens & hersteltekens binnen de maat logisch afdwingen
        if cfg.enforce_accidental_scope:
            prop_n = _enforce_measure_accidentals(m, active_ks)
            if prop_n > 0:
                report.accidentals_propagated += prop_n
                report.issues.append(
                    MeasureIssue(
                        measure_number=m.number,
                        page_index=page_idx,
                        severity="auto_fixed",
                        kind="accidental_propagated",
                        expected_beats_ql=expected_ql,
                        actual_beats_ql=_measure_duration_ql(m),
                        time_signature=active_ts.ratioString,
                        message=(
                            f"Maat {m.number}: voorteken/herstelteken doorgetrokken "
                            f"naar {prop_n} volgende noot/noten in dezelfde maat."
                        ),
                    )
                )

        # 4. Maatduur controleren tegen actieve maatsoort
        voices_now = list(m.voices)
        if is_cue_measure and len(voices_now) >= 2 and cfg.cue_mode == "cue":
            cue_v = voices_now[1]
            cue_ql = _container_duration_ql(cue_v)
            cue_diff = expected_ql - cue_ql
            if abs(cue_diff) <= cfg.beat_tolerance:
                report.valid_measures += 1
                _safe_make_beams(m, active_ts)
                continue
            if cue_diff > cfg.beat_tolerance and cfg.mode != "mark_only":
                cue_v.append(note.Rest(quarterLength=round(cue_diff, 4)))
                report.auto_fixed_measures += 1
                report.issues.append(
                    MeasureIssue(
                        measure_number=m.number,
                        page_index=page_idx,
                        severity="auto_fixed",
                        kind="underfull",
                        expected_beats_ql=expected_ql,
                        actual_beats_ql=cue_ql,
                        time_signature=active_ts.ratioString,
                        message=(
                            f"Maat {m.number} (stichnoten, {active_ts.ratioString}): "
                            f"cue-stem was {cue_ql:g}/{expected_ql:g} — aangevuld met cue-rust ({cue_diff:g})."
                        ),
                    )
                )
                _safe_make_beams(m, active_ts)
                continue

        actual_ql = _measure_duration_ql(m)
        diff = expected_ql - actual_ql

        # Opmaat (anacrusis) in maat 1
        if (
            idx == 0
            and cfg.allow_anacrusis
            and actual_ql > cfg.beat_tolerance
            and diff > cfg.beat_tolerance
            and actual_ql < expected_ql
        ):
            m.paddingLeft = diff
            m.number = 0
            anacrusis_ql = actual_ql
            report.anacrusis_detected = True
            report.valid_measures += 1
            for follow_i, follow_m in enumerate(measures[1:], start=1):
                follow_m.number = follow_i
            _safe_make_beams(m, active_ts)
            continue

        # Slotmaat die opmaat aanvult
        if (
            idx == len(measures) - 1
            and anacrusis_ql is not None
            and abs((actual_ql + anacrusis_ql) - expected_ql) <= cfg.beat_tolerance
        ):
            report.valid_measures += 1
            _safe_make_beams(m, active_ts)
            continue

        if abs(diff) <= cfg.beat_tolerance:
            report.valid_measures += 1
            _safe_make_beams(m, active_ts)
            continue

        target_container: stream.Stream = voices_now[-1] if voices_now else m

        if diff > cfg.beat_tolerance:
            can_conservatively_fill = (
                cfg.mode == "conservative"
                and diff <= cfg.conservative_fill_max_gap + cfg.beat_tolerance
                and any(abs(diff - d) <= cfg.beat_tolerance for d in CLEAN_REST_DURATIONS)
            )
            if cfg.mode == "aggressive" or can_conservatively_fill:
                target_container.append(note.Rest(quarterLength=round(diff, 4)))
                report.auto_fixed_measures += 1
                msg = (
                    f"Maat {m.number} ({active_ts.ratioString}): "
                    f"was {actual_ql:g}/{expected_ql:g} kwarttellen — "
                    f"automatisch aangevuld met rust ({diff:g} tel)."
                )
                report.issues.append(
                    MeasureIssue(
                        measure_number=m.number,
                        page_index=page_idx,
                        severity="auto_fixed",
                        kind="underfull",
                        expected_beats_ql=expected_ql,
                        actual_beats_ql=actual_ql,
                        time_signature=active_ts.ratioString,
                        message=msg,
                    )
                )
                if cfg.mark_issues_in_score:
                    te = expressions.TextExpression(f"[AUTO +{diff:g}t]")
                    te.style.color = "#E37400"
                    te.placement = "above"
                    m.insert(0.0, te)
            else:
                report.flagged_measures += 1
                msg = (
                    f"Maat {m.number} ({active_ts.ratioString}): te kort "
                    f"({actual_ql:g} i.p.v. {expected_ql:g} kwarttellen, mist {diff:g})."
                )
                report.issues.append(
                    MeasureIssue(
                        measure_number=m.number,
                        page_index=page_idx,
                        severity="warning",
                        kind="underfull",
                        expected_beats_ql=expected_ql,
                        actual_beats_ql=actual_ql,
                        time_signature=active_ts.ratioString,
                        message=msg,
                    )
                )
                if cfg.mark_issues_in_score:
                    _highlight_measure(
                        m,
                        f"[CHECK: {actual_ql:g}/{expected_ql:g}]",
                        cfg.highlight_color,
                    )
        else:
            excess = -diff
            report.flagged_measures += 1
            msg = (
                f"Maat {m.number} ({active_ts.ratioString}): te lang "
                f"({actual_ql:g} i.p.v. {expected_ql:g} kwarttellen, {excess:g} te veel)."
            )
            report.issues.append(
                MeasureIssue(
                    measure_number=m.number,
                    page_index=page_idx,
                    severity="warning",
                    kind="overfull",
                    expected_beats_ql=expected_ql,
                    actual_beats_ql=actual_ql,
                    time_signature=active_ts.ratioString,
                    message=msg,
                )
            )
            if cfg.mark_issues_in_score:
                _highlight_measure(
                    m,
                    f"[CHECK: {actual_ql:g}/{expected_ql:g}]",
                    cfg.highlight_color,
                )

        _safe_make_beams(m, active_ts)

    return score, report


def _polish_musicxml_for_musescore(
    xml_text: str,
    instrument_sound_id: str | None = None,
) -> str:
    """Verbeter de geëxporteerde MusicXML voor MuseScore:
    1. Injecteer officieel <cue/> element op alle cue-noten (<type size="cue">)
    2. Injecteer <instrument-sound> in <score-instrument> voor exacte MuseScore-instrumentkoppeling
    3. Repareer dubbele/niet-gesloten 1./2. volta-haken (<ending>)
    """
    lines = xml_text.splitlines(keepends=True)
    header_lines = []
    body_start = 0
    for idx, ln in enumerate(lines):
        if ln.lstrip().startswith("<score-partwise"):
            body_start = idx
            break
        header_lines.append(ln)

    root = ET.fromstring("".join(lines[body_start:]))

    # 1. Injecteer <instrument-sound> voor MuseScore
    if instrument_sound_id:
        for si in root.findall(".//score-part/score-instrument"):
            if si.find("instrument-sound") is None:
                snd = ET.SubElement(si, "instrument-sound")
                snd.text = instrument_sound_id

    # 2. Injecteer <cue/> op cue-noten
    for note_el in root.findall(".//note"):
        type_el = note_el.find("type")
        if type_el is not None and type_el.attrib.get("size") == "cue":
            if note_el.find("cue") is None and note_el.find("grace") is None:
                cue_el = ET.Element("cue")
                note_el.insert(0, cue_el)

    # 2. Repareer volta-haken (bijv. twee open '1.' achter elkaar -> sluit 1., maak tweede '2.')
    measures = root.findall(".//measure")
    open_ending_num: str | None = None
    open_ending_start_idx: int | None = None

    def _close_ending_on_measure(m_el: ET.Element, num: str, end_type: str = "stop") -> None:
        right_bl = None
        for bl in m_el.findall("barline"):
            if bl.attrib.get("location") == "right":
                right_bl = bl
                break
        if right_bl is None:
            right_bl = ET.SubElement(m_el, "barline", {"location": "right"})
        if right_bl.find("ending") is None:
            ET.SubElement(right_bl, "ending", {"number": num, "type": end_type})

    for m_idx, m_el in enumerate(measures):
        endings = m_el.findall("./barline/ending")
        for end_el in endings:
            etype = end_el.attrib.get("type", "")
            enum = end_el.attrib.get("number", "1")
            if etype == "start":
                if open_ending_num is not None and m_idx > 0:
                    # Sluit de vorige open volta op de voorgaande maat
                    _close_ending_on_measure(measures[m_idx - 1], open_ending_num, "stop")
                    # Als OMR twee keer '1' las, maak van de tweede een '2'
                    if enum == open_ending_num and enum == "1":
                        enum = "2"
                        end_el.attrib["number"] = "2"
                open_ending_num = enum
                open_ending_start_idx = m_idx
            elif etype in {"stop", "discontinue"}:
                open_ending_num = None
                open_ending_start_idx = None

    # Sluit een eventueel nog open 2e volta netjes af na maximaal 3 maten
    if open_ending_num is not None and open_ending_start_idx is not None:
        close_idx = min(len(measures) - 1, open_ending_start_idx + 2)
        _close_ending_on_measure(measures[close_idx], open_ending_num, "discontinue")

    ET.indent(root, space="  ")
    return "".join(header_lines) + ET.tostring(root, encoding="unicode") + "\n"


def _write_mxl_archive(xml_bytes: bytes, mxl_path: Path) -> None:
    """Schrijf een geldig gecomprimeerd MuseScore .mxl archief."""
    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<container>\n"
        "  <rootfiles>\n"
        '    <rootfile full-path="musicXML.xml" media-type="application/vnd.recordare.musicxml+xml"/>\n'
        "  </rootfiles>\n"
        "</container>\n"
    ).encode("utf-8")

    with zipfile.ZipFile(mxl_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("META-INF/container.xml", container_xml)
        zf.writestr("musicXML.xml", xml_bytes)


def export_score(
    score: stream.Score,
    output_dir: Path,
    stem: str,
    export_mxl: bool = True,
    export_musicxml: bool = True,
) -> dict[str, Path]:
    """Exporteer de gecontroleerde Score naar .mxl en/of .musicxml voor MuseScore."""
    output_dir.mkdir(parents=True, exist_ok=True)
    exported: dict[str, Path] = {}

    raw_xml_bytes = m21ToXml.GeneralObjectExporter(score).parse()
    sound_id = getattr(score, "_musescore_sound_id", None)
    enhanced_xml_text = _polish_musicxml_for_musescore(
        raw_xml_bytes.decode("utf-8"),
        instrument_sound_id=sound_id,
    )
    enhanced_xml_bytes = enhanced_xml_text.encode("utf-8")

    if export_mxl:
        mxl_path = output_dir / f"{stem}.mxl"
        _write_mxl_archive(enhanced_xml_bytes, mxl_path)
        exported["mxl"] = mxl_path

    if export_musicxml:
        xml_path = output_dir / f"{stem}.musicxml"
        xml_path.write_bytes(enhanced_xml_bytes)
        exported["musicxml"] = xml_path

    return exported
