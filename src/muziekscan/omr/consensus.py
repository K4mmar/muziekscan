"""Dual-engine OMR consensus-laag: combineert homr (primair) met Audiveris (second opinion & verrijking).

- Gebruikt homr als primaire ruggengraat (sterk op foto's, noothoogtes en maatindeling).
- Draait Audiveris ernaast om:
  1. Symbolen toe te voegen die homr niet kent: crescendo/diminuendo haarspelden (<wedge>),
     fermates, segno/coda.
  2. Alleen bij maten waar homr een telfout heeft, veilig de overeenkomstige Audiveris-maat
     over te nemen wanneer die exact klopt én vergelijkbare nootinhoud heeft.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path

from music21 import converter, dynamics, expressions, meter, note, spanner, stream


@dataclass
class ConsensusStats:
    """Statistieken van een dual-engine samenvoeging."""

    measures_replaced_from_secondary: int = 0
    wedges_enriched: int = 0
    fermatas_enriched: int = 0
    secondary_available: bool = False
    secondary_error: str | None = None
    notes: list[str] = field(default_factory=list)


def _measure_ql(m: stream.Measure) -> float:
    voices = list(m.voices)
    if voices:
        return max(
            (sum(float(e.duration.quarterLength) for e in v.notesAndRests) for v in voices),
            default=0.0,
        )
    return float(sum(float(e.duration.quarterLength) for e in m.notesAndRests))


def _active_expected_ql(measures: list[stream.Measure], target_idx: int) -> float:
    ts = meter.TimeSignature("4/4")
    for m in measures[: target_idx + 1]:
        found = list(m.getElementsByClass(meter.TimeSignature))
        if found:
            ts = found[-1]
    return float(ts.barDuration.quarterLength)


def _extract_part(parsed: stream.Stream) -> stream.Part:
    if isinstance(parsed, stream.Score) and list(parsed.parts):
        return parsed.parts[0]
    if isinstance(parsed, stream.Part):
        return parsed
    p = stream.Part()
    for el in parsed:
        p.append(el)
    return p


def merge_homr_with_audiveris(
    primary_score: stream.Score,
    audiveris_xml_path: Path,
    beat_tolerance: float = 0.01,
) -> tuple[stream.Score, ConsensusStats]:
    """Verrijk en corrigeer een geparste homr-Score met een Audiveris-MusicXML/.mxl."""
    stats = ConsensusStats(secondary_available=True)

    try:
        aud_parsed = converter.parse(str(audiveris_xml_path))
    except Exception as exc:
        stats.secondary_error = f"Audiveris-uitvoer kon niet geparst worden: {exc}"
        return primary_score, stats

    prim_part = _extract_part(primary_score)
    aud_part = _extract_part(aud_parsed)

    prim_measures = list(prim_part.getElementsByClass(stream.Measure))
    aud_measures = list(aud_part.getElementsByClass(stream.Measure))
    if not prim_measures or not aud_measures:
        return primary_score, stats

    # 1. Maat-voor-maat second opinion (alleen voor maten waar homr een telfout heeft)
    same_count = len(prim_measures) == len(aud_measures)
    for idx, pm in enumerate(prim_measures):
        expected_ql = _active_expected_ql(prim_measures, idx)
        prim_ql = _measure_ql(pm)
        if abs(prim_ql - expected_ql) <= beat_tolerance:
            continue

        # Zoek best passende Audiveris-maat (exacte index bij gelijk aantal maten, anders relatief)
        aud_idx = idx if same_count else min(
            len(aud_measures) - 1,
            int(round(idx * (len(aud_measures) - 1) / float(max(1, len(prim_measures) - 1)))),
        )
        am = aud_measures[aud_idx]
        aud_ql = _measure_ql(am)
        if abs(aud_ql - expected_ql) > beat_tolerance:
            continue

        # Veiligheidscheck: vervang geen noten-maat door een lege hele rust uit Audiveris
        prim_notes = list(pm.recurse().notes)
        aud_notes = list(am.recurse().notes)
        if len(prim_notes) >= 2 and len(aud_notes) == 0:
            continue
        if len(prim_notes) > 0 and len(aud_notes) > 0:
            ratio = min(len(prim_notes), len(aud_notes)) / float(max(len(prim_notes), len(aud_notes)))
            if ratio < 0.55:
                continue

        # Vervang alleen noten/rusten/voices van deze maat, behoud sleutel/voortekens/maatsoort/barlines
        for old_v in list(pm.voices):
            pm.remove(old_v)
        for old_el in list(pm.notesAndRests):
            pm.remove(old_el)

        aud_voices = list(am.voices)
        if aud_voices:
            for av in aud_voices:
                pm.insert(0.0, copy.deepcopy(av))
        else:
            offset = 0.0
            for el in am.notesAndRests:
                cloned = copy.deepcopy(el)
                pm.insert(offset, cloned)
                offset += float(cloned.duration.quarterLength)

        stats.measures_replaced_from_secondary += 1
        stats.notes.append(
            f"Maat {pm.number}: telfout ({prim_ql:g}/{expected_ql:g}) hersteld via Audiveris-consensus."
        )

    # 2. Verrijk ontbrekende symbolen uit Audiveris: haarspelden (<wedge>: Crescendo / Diminuendo)
    aud_measure_id_to_idx = {id(m): i for i, m in enumerate(aud_measures)}
    for sp in aud_part.getElementsByClass(dynamics.DynamicWedge):
        first_el = sp.getFirst()
        last_el = sp.getLast()
        if first_el is None or last_el is None:
            continue

        m_first = first_el.getContextByClass(stream.Measure)
        m_last = last_el.getContextByClass(stream.Measure)
        if m_first is None or m_last is None:
            continue

        a_start = aud_measure_id_to_idx.get(id(m_first))
        a_end = aud_measure_id_to_idx.get(id(m_last))
        if a_start is None or a_end is None:
            continue

        p_start = min(
            len(prim_measures) - 1,
            int(round(a_start * (len(prim_measures) - 1) / float(max(1, len(aud_measures) - 1)))),
        )
        p_end = min(
            len(prim_measures) - 1,
            int(round(a_end * (len(prim_measures) - 1) / float(max(1, len(aud_measures) - 1)))),
        )
        if p_end < p_start:
            p_end = p_start

        start_notes = list(prim_measures[p_start].recurse().notesAndRests)
        end_notes = list(prim_measures[p_end].recurse().notesAndRests)
        if not start_notes or not end_notes:
            continue

        wedge_cls = dynamics.Crescendo if isinstance(sp, dynamics.Crescendo) else dynamics.Diminuendo
        new_wedge = wedge_cls(start_notes[0], end_notes[-1])
        prim_part.insert(0.0, new_wedge)
        stats.wedges_enriched += 1

    # 3. Verrijk fermates uit Audiveris
    for a_idx, am in enumerate(aud_measures):
        has_fermata = any(
            isinstance(ex, expressions.Fermata)
            for n in am.recurse().notesAndRests
            for ex in getattr(n, "expressions", [])
        )
        if not has_fermata:
            continue
        p_idx = min(
            len(prim_measures) - 1,
            int(round(a_idx * (len(prim_measures) - 1) / float(max(1, len(aud_measures) - 1)))),
        )
        target_notes = list(prim_measures[p_idx].recurse().notes)
        if target_notes and not any(
            isinstance(ex, expressions.Fermata) for ex in target_notes[-1].expressions
        ):
            target_notes[-1].expressions.append(expressions.Fermata())
            stats.fermatas_enriched += 1

    return primary_score, stats
