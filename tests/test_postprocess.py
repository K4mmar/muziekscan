"""Unit-tests voor music21-nacontrole: voortekens/hersteltekens, telfouten, opmaat, samenvoegen."""

from __future__ import annotations

from pathlib import Path

from music21 import clef, key, meter, note, pitch, stream

from muziekscan.config import PostprocessConfig
from muziekscan.ocr import HeaderMetadata
from muziekscan.postprocess import export_score, merge_page_musicxmls, postprocess_score


def test_accidental_and_natural_scope_within_measure():
    sc = stream.Score()
    part = stream.Part(id="P1")
    m1 = stream.Measure(number=1)
    m1.append(clef.TrebleClef())
    m1.append(key.KeySignature(1))  # G-groot (F#)
    m1.append(meter.TimeSignature("4/4"))

    # Eerste F4 krijgt herstelteken (F-natural)
    n1 = note.Note("F4", quarterLength=1.0)
    n1.pitch.accidental = pitch.Accidental("natural")
    n1.pitch.accidental.displayStatus = True
    m1.append(n1)

    # Tweede F4 in dezelfde maat heeft (door OMR-fout) weer F# zonder gedrukt teken
    n2 = note.Note("F#4", quarterLength=1.0)
    n2.pitch.accidental.displayStatus = False
    m1.append(n2)

    m1.append(note.Note("G4", quarterLength=2.0))
    part.append(m1)
    sc.insert(0, part)

    checked, report = postprocess_score(sc, config=PostprocessConfig(mode="conservative"))
    assert report.accidentals_propagated == 1
    notes = list(checked.parts[0].measure(1).notes)
    assert notes[1].pitch.accidental.name == "natural"


def test_conservative_repair_and_flagging():
    sc = stream.Score()
    part = stream.Part(id="P1")

    # Maat 1: klopt exact (4/4)
    m1 = stream.Measure(number=1)
    m1.append(meter.TimeSignature("4/4"))
    for _ in range(4):
        m1.append(note.Note("C4", quarterLength=1.0))
    part.append(m1)

    # Maat 2: 3.5/4 (mist 0.5 tel) -> conservatief aanvullen met achtste rust
    m2 = stream.Measure(number=2)
    m2.append(note.Note("D4", quarterLength=2.0))
    m2.append(note.Note("E4", quarterLength=1.5))
    part.append(m2)

    # Maat 3: 2.0/4 (mist 2 tellen) -> te groot gat, alleen markeren
    m3 = stream.Measure(number=3)
    m3.append(note.Note("F4", quarterLength=2.0))
    part.append(m3)

    # Maat 4: 5.0/4 (te lang) -> markeren, niets weggooien
    m4 = stream.Measure(number=4)
    m4.append(note.Note("G4", quarterLength=3.0))
    m4.append(note.Note("A4", quarterLength=2.0))
    part.append(m4)

    sc.insert(0, part)

    checked, report = postprocess_score(
        sc,
        header_metadata=HeaderMetadata(title="Teststuk", composer="A. Componist", tempo_text="Allegro", tempo_bpm=120),
        config=PostprocessConfig(mode="conservative"),
    )
    assert report.total_measures == 4
    assert report.valid_measures == 1
    assert report.auto_fixed_measures == 1
    assert report.flagged_measures == 2
    assert checked.metadata.title == "Teststuk"
    assert checked.metadata.composer == "A. Componist"


def test_multipage_merge_and_mxl_export(tmp_path: Path):
    def write_page(fname: str, pitch_name: str) -> Path:
        s = stream.Score()
        p = stream.Part(id="P1")
        m = stream.Measure(number=1)
        m.append(clef.TrebleClef())
        m.append(key.KeySignature(0))
        m.append(meter.TimeSignature("4/4"))
        m.append(note.Note(pitch_name, quarterLength=4.0))
        p.append(m)
        s.insert(0, p)
        fp = tmp_path / fname
        s.write("musicxml", fp=str(fp))
        return fp

    p1 = write_page("p1.musicxml", "C4")
    p2 = write_page("p2.musicxml", "G4")

    merged, m2p = merge_page_musicxmls([p1, p2])
    measures = list(merged.parts[0].getElementsByClass(stream.Measure))
    assert len(measures) == 2
    assert [m.number for m in measures] == [1, 2]
    assert len(m2p) == 2

    exported = export_score(merged, tmp_path / "out", "samengevoegd")
    assert exported["mxl"].exists()
    assert exported["musicxml"].exists()


def test_cue_notes_handling_modes(tmp_path: Path):
    def make_cue_score() -> stream.Score:
        sc = stream.Score()
        p = stream.Part(id="P1")
        m = stream.Measure(number=1)
        m.append(clef.TrebleClef())
        m.append(meter.TimeSignature("2/4"))
        # OMR las de maatrust als 3.0 en de tweede cue-achtste als grace-note
        v1 = stream.Voice(id="1")
        v1.append(note.Note("E5", quarterLength=1.5))
        g = note.Note("D5", quarterLength=0.5).getGrace()
        v1.append(g)
        v2 = stream.Voice(id="2")
        v2.append(note.Rest(quarterLength=3.0))
        m.insert(0.0, v1)
        m.insert(0.0, v2)
        p.append(m)
        sc.insert(0, p)
        return sc

    # 1. cue-modus: behoudt rust in Voice 1 (2.0) + kleine cue-noten in Voice 2 (<cue/>)
    sc_cue, rep_cue = postprocess_score(
        make_cue_score(), config=PostprocessConfig(mode="conservative", cue_mode="cue")
    )
    assert rep_cue.cue_measures == 1
    assert rep_cue.flagged_measures == 0
    assert rep_cue.valid_measures == 1
    m_out = sc_cue.parts[0].measure(1)
    assert len(list(m_out.voices)) == 2
    assert all(n.style.noteSize == "cue" for n in m_out.voices[1].notes)

    exported = export_score(sc_cue, tmp_path / "cue_out", "cue_test")
    xml_text = exported["musicxml"].read_text(encoding="utf-8")
    assert "<cue />" in xml_text or "<cue/>" in xml_text
    assert 'size="cue"' in xml_text

    # 2. play-modus: speelt stichnoten direct op normaal formaat af
    sc_play, rep_play = postprocess_score(
        make_cue_score(), config=PostprocessConfig(mode="conservative", cue_mode="play")
    )
    assert rep_play.cue_measures == 1
    assert rep_play.flagged_measures == 0
    m_play = sc_play.parts[0].measure(1)
    assert len(list(m_play.voices)) == 0
    assert len(list(m_play.notes)) == 2

    # 3. remove-modus: verwijdert stichnoten en laat alleen de maatrust staan
    sc_rem, rep_rem = postprocess_score(
        make_cue_score(), config=PostprocessConfig(mode="conservative", cue_mode="remove")
    )
    assert rep_rem.cue_measures == 1
    assert rep_rem.flagged_measures == 0
    m_rem = sc_rem.parts[0].measure(1)
    assert len(list(m_rem.notes)) == 0
    assert len(list(m_rem.getElementsByClass(note.Rest))) == 1


def test_forward_repeat_direction_and_spanners_preserved(tmp_path: Path):
    # Simuleer homr-bug: <barline location="right"><repeat direction="forward" /></barline>
    raw_xml = """<?xml version="1.0" encoding="utf-8"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Alto Sax.</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <note><pitch><step>C</step><octave>5</octave></pitch><duration>16</duration><type>whole</type></note>
      <barline location="right"><repeat direction="forward" /></barline>
    </measure>
    <measure number="2">
      <barline location="left"><ending type="start" number="1" /></barline>
      <note><pitch><step>D</step><octave>5</octave></pitch><duration>8</duration><type>half</type><notations><slur type="start" number="1" /></notations></note>
      <note><pitch><step>E</step><octave>5</octave></pitch><duration>8</duration><type>half</type><notations><slur type="stop" number="1" /></notations></note>
      <barline location="right"><ending type="stop" number="1" /><repeat direction="backward" /></barline>
    </measure>
  </part>
</score-partwise>
"""
    xml_in = tmp_path / "homr_repeat.musicxml"
    xml_in.write_text(raw_xml, encoding="utf-8")

    merged, m2p = merge_page_musicxmls([xml_in])
    checked, _ = postprocess_score(merged, m2p)
    exp = export_score(checked, tmp_path / "out", "fixed_repeat")
    out_txt = exp["musicxml"].read_text(encoding="utf-8")

    # Maat 1 moet nu een left-barline met forward repeat hebben (NIET backward op right!)
    assert 'location="left"' in out_txt
    assert 'direction="forward"' in out_txt
    assert 'direction="backward"' in out_txt
    assert "<slur " in out_txt
    assert "<ending " in out_txt


def test_manual_musescore_instrument_override(tmp_path: Path):
    sc = stream.Score()
    p = stream.Part(id="P1")
    m = stream.Measure(number=1)
    m.append(clef.TrebleClef())
    m.append(meter.TimeSignature("4/4"))
    m.append(note.Note("C4", quarterLength=4.0))
    p.append(m)
    sc.insert(0, p)

    checked, rep = postprocess_score(
        sc,
        header_metadata=HeaderMetadata(title="Zonder Partijnaam", part_name=None),
        config=PostprocessConfig(instrument_id="flugelhorn-bb"),
    )
    assert rep.detected_instrument is not None and "Flugelhorn" in rep.detected_instrument

    exp = export_score(checked, tmp_path / "inst_out", "bugel_test")
    xml_txt = exp["musicxml"].read_text(encoding="utf-8")
    assert "<instrument-sound>brass.flugelhorn</instrument-sound>" in xml_txt
    assert "<chromatic>-2</chromatic>" in xml_txt
