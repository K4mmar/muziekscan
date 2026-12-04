"""Unit-tests voor Dual-Engine OMR Consensus (homr + Audiveris)."""

from __future__ import annotations

from pathlib import Path

from music21 import dynamics, meter, note, stream

from muziekscan.omr.consensus import merge_homr_with_audiveris


def test_consensus_replaces_bad_measure_and_enriches_wedge(tmp_path: Path):
    # Primaire homr-score: maat 1 is 3.5/4 (fout), maat 2 is 4/4 (ok), geen crescendo
    prim = stream.Score()
    pp = stream.Part(id="P1")
    m1 = stream.Measure(number=1)
    m1.append(meter.TimeSignature("4/4"))
    m1.append([note.Note("C4", quarterLength=1.0), note.Note("D4", quarterLength=1.0), note.Note("E4", quarterLength=1.5)])
    m2 = stream.Measure(number=2)
    m2.append([note.Note("F4", quarterLength=2.0), note.Note("G4", quarterLength=2.0)])
    pp.append([m1, m2])
    prim.insert(0, pp)

    # Secundaire Audiveris-score: maat 1 is 4.0/4 (goed!), maat 2 heeft crescendo hairpin
    aud = stream.Score()
    ap = stream.Part(id="P1")
    am1 = stream.Measure(number=1)
    am1.append(meter.TimeSignature("4/4"))
    am1.append([note.Note("C4", quarterLength=1.0), note.Note("D4", quarterLength=1.0), note.Note("E4", quarterLength=2.0)])
    am2 = stream.Measure(number=2)
    n_start = note.Note("F4", quarterLength=2.0)
    n_end = note.Note("G4", quarterLength=2.0)
    am2.append([n_start, n_end])
    ap.append([am1, am2])
    ap.insert(0, dynamics.Crescendo(n_start, n_end))
    aud.insert(0, ap)

    aud_xml = tmp_path / "aud.musicxml"
    aud.write("musicxml", fp=str(aud_xml))

    merged, stats = merge_homr_with_audiveris(prim, aud_xml)
    assert stats.measures_replaced_from_secondary == 1
    assert stats.wedges_enriched == 1

    merged_part = merged.parts[0]
    m1_ql = sum(e.duration.quarterLength for e in merged_part.measure(1).notesAndRests)
    assert m1_ql == 4.0
    assert len(list(merged_part.getElementsByClass(dynamics.DynamicWedge))) == 1
