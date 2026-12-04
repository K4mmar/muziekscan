"""MuseScore-compatibele instrumentencatalogus met exacte MusicXML <instrument-sound>,
MIDI-klank en transpositie (diatonisch + chromatisch).
"""

from __future__ import annotations

from dataclasses import dataclass

from music21 import instrument, interval


@dataclass(frozen=True)
class MuseScoreInstrumentSpec:
    """Definitie van een instrument zoals MuseScore het herkent via MusicXML."""

    id: str
    label_nl: str
    musescore_name: str
    sound_id: str  # Officieel MusicXML 4.0 / MuseScore <instrument-sound>
    category: str
    midi_program: int  # 1-gebaseerd GM-programmanummer (1..128)
    transpose_diatonic: int = 0
    transpose_chromatic: int = 0
    keywords: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label_nl": self.label_nl,
            "musescore_name": self.musescore_name,
            "sound_id": self.sound_id,
            "category": self.category,
            "midi_program": self.midi_program,
            "transpose_chromatic": self.transpose_chromatic,
            "keywords": list(self.keywords),
        }


MUSESCORE_INSTRUMENTS: tuple[MuseScoreInstrumentSpec, ...] = (
    # --- Houtblazers ---
    MuseScoreInstrumentSpec(
        id="piccolo",
        label_nl="Piccolo (C)",
        musescore_name="Piccolo",
        sound_id="wind.flutes.flute.piccolo",
        category="Houtblazers",
        midi_program=73,
        transpose_diatonic=7,
        transpose_chromatic=12,
        keywords=("piccolo", "picc"),
    ),
    MuseScoreInstrumentSpec(
        id="flute",
        label_nl="Dwarsfluit (C)",
        musescore_name="Flute",
        sound_id="wind.flutes.flute",
        category="Houtblazers",
        midi_program=74,
        keywords=("fluit", "dwarsfluit", "flute", "flöte", "fl."),
    ),
    MuseScoreInstrumentSpec(
        id="oboe",
        label_nl="Hobo (C)",
        musescore_name="Oboe",
        sound_id="wind.reed.oboe",
        category="Houtblazers",
        midi_program=69,
        keywords=("hobo", "oboe", "ob."),
    ),
    MuseScoreInstrumentSpec(
        id="bassoon",
        label_nl="Fagot (C)",
        musescore_name="Bassoon",
        sound_id="wind.reed.bassoon",
        category="Houtblazers",
        midi_program=71,
        keywords=("fagot", "bassoon", "fagott", "fag."),
    ),
    MuseScoreInstrumentSpec(
        id="clarinet-eb",
        label_nl="Es-klarinet (Eb)",
        musescore_name="Eb Clarinet",
        sound_id="wind.reed.clarinet.eflat",
        category="Houtblazers",
        midi_program=72,
        transpose_diatonic=2,
        transpose_chromatic=3,
        keywords=("es-klarinet", "eb clarinet", "es klarinet", "klarinet in es", "klarinet in eb"),
    ),
    MuseScoreInstrumentSpec(
        id="clarinet-bb",
        label_nl="Klarinet in Bb (Bes)",
        musescore_name="Bb Clarinet",
        sound_id="wind.reed.clarinet.bflat",
        category="Houtblazers",
        midi_program=72,
        transpose_diatonic=-1,
        transpose_chromatic=-2,
        keywords=("klarinet", "clarinet", "klarinette", "bb clarinet", "bes klarinet", "klar."),
    ),
    MuseScoreInstrumentSpec(
        id="bass-clarinet-bb",
        label_nl="Basklarinet in Bb",
        musescore_name="Bass Clarinet",
        sound_id="wind.reed.clarinet.bass",
        category="Houtblazers",
        midi_program=72,
        transpose_diatonic=-8,
        transpose_chromatic=-14,
        keywords=("basklarinet", "bass clarinet", "bassklarinette"),
    ),
    MuseScoreInstrumentSpec(
        id="soprano-saxophone",
        label_nl="Sopraansaxofoon in Bb",
        musescore_name="Soprano Saxophone",
        sound_id="wind.reed.saxophone.soprano",
        category="Houtblazers",
        midi_program=65,
        transpose_diatonic=-1,
        transpose_chromatic=-2,
        keywords=("sopraansax", "sopraansaxofoon", "soprano sax", "soprano saxophone", "sopran-sax"),
    ),
    MuseScoreInstrumentSpec(
        id="alto-saxophone",
        label_nl="Altsaxofoon in Eb (Es)",
        musescore_name="Alto Saxophone",
        sound_id="wind.reed.saxophone.alto",
        category="Houtblazers",
        midi_program=66,
        transpose_diatonic=-5,
        transpose_chromatic=-9,
        keywords=("altsax", "altsaxofoon", "alt-sax", "alt sax", "alto sax", "alto saxophone", "alt-saxophon"),
    ),
    MuseScoreInstrumentSpec(
        id="tenor-saxophone",
        label_nl="Tenorsaxofoon in Bb (Bes)",
        musescore_name="Tenor Saxophone",
        sound_id="wind.reed.saxophone.tenor",
        category="Houtblazers",
        midi_program=67,
        transpose_diatonic=-8,
        transpose_chromatic=-14,
        keywords=("tenorsax", "tenorsaxofoon", "tenor sax", "tenor saxophone", "tenor-saxophon"),
    ),
    MuseScoreInstrumentSpec(
        id="baritone-saxophone",
        label_nl="Baritonsaxofoon in Eb (Es)",
        musescore_name="Baritone Saxophone",
        sound_id="wind.reed.saxophone.baritone",
        category="Houtblazers",
        midi_program=68,
        transpose_diatonic=-12,
        transpose_chromatic=-21,
        keywords=("baritonsax", "baritonsaxofoon", "baritone sax", "baritone saxophone", "bari sax"),
    ),
    # --- Koperblazers ---
    MuseScoreInstrumentSpec(
        id="trumpet-bb",
        label_nl="Trompet in Bb (Bes)",
        musescore_name="Bb Trumpet",
        sound_id="brass.trumpet.bflat",
        category="Koperblazers",
        midi_program=57,
        transpose_diatonic=-1,
        transpose_chromatic=-2,
        keywords=("trompet", "trumpet", "trompete", "bb trumpet", "trp."),
    ),
    MuseScoreInstrumentSpec(
        id="trumpet-c",
        label_nl="Trompet in C",
        musescore_name="C Trumpet",
        sound_id="brass.trumpet.c",
        category="Koperblazers",
        midi_program=57,
        keywords=("trompet in c", "c trumpet"),
    ),
    MuseScoreInstrumentSpec(
        id="cornet-bb",
        label_nl="Cornet in Bb",
        musescore_name="Bb Cornet",
        sound_id="brass.cornet",
        category="Koperblazers",
        midi_program=57,
        transpose_diatonic=-1,
        transpose_chromatic=-2,
        keywords=("cornet", "kornet", "bb cornet"),
    ),
    MuseScoreInstrumentSpec(
        id="flugelhorn-bb",
        label_nl="Bugel / Flügelhorn in Bb",
        musescore_name="Flugelhorn",
        sound_id="brass.flugelhorn",
        category="Koperblazers",
        midi_program=57,
        transpose_diatonic=-1,
        transpose_chromatic=-2,
        keywords=("bugel", "bügel", "flugelhorn", "flügelhorn", "flgh", "flgh."),
    ),
    MuseScoreInstrumentSpec(
        id="horn-f",
        label_nl="Hoorn in F",
        musescore_name="Horn in F",
        sound_id="brass.french-horn",
        category="Koperblazers",
        midi_program=61,
        transpose_diatonic=-4,
        transpose_chromatic=-7,
        keywords=("hoorn", "hoorn in f", "horn", "horn in f", "french horn", "waldhorn", "hrn."),
    ),
    MuseScoreInstrumentSpec(
        id="horn-eb",
        label_nl="Althoorn / Hoorn in Eb (Es)",
        musescore_name="Eb Horn",
        sound_id="brass.alto-horn",
        category="Koperblazers",
        midi_program=61,
        transpose_diatonic=-5,
        transpose_chromatic=-9,
        keywords=("althoorn", "alto horn", "eb horn", "hoorn in es", "hoorn in eb", "tenor horn"),
    ),
    MuseScoreInstrumentSpec(
        id="trombone",
        label_nl="Trombone (C, F-sleutel)",
        musescore_name="Trombone",
        sound_id="brass.trombone",
        category="Koperblazers",
        midi_program=58,
        keywords=("trombone", "posaune", "pos.", "schuiftrombone"),
    ),
    MuseScoreInstrumentSpec(
        id="trombone-bb-treble",
        label_nl="Trombone in Bb (G-sleutel)",
        musescore_name="Bb Trombone",
        sound_id="brass.trombone",
        category="Koperblazers",
        midi_program=58,
        transpose_diatonic=-8,
        transpose_chromatic=-14,
        keywords=("trombone bb", "trombone in bes", "bb trombone"),
    ),
    MuseScoreInstrumentSpec(
        id="euphonium-c",
        label_nl="Euphonium / Bariton (C, F-sleutel)",
        musescore_name="Euphonium",
        sound_id="brass.euphonium",
        category="Koperblazers",
        midi_program=59,
        keywords=("euphonium", "euphonium c", "bariton c", "baritone"),
    ),
    MuseScoreInstrumentSpec(
        id="euphonium-bb-treble",
        label_nl="Bariton / Euphonium in Bb (G-sleutel)",
        musescore_name="Bb Euphonium",
        sound_id="brass.euphonium",
        category="Koperblazers",
        midi_program=59,
        transpose_diatonic=-8,
        transpose_chromatic=-14,
        keywords=("bariton", "bariton bb", "euphonium bb", "tenorhoorn", "tenorhorn", "ten."),
    ),
    MuseScoreInstrumentSpec(
        id="tuba-c",
        label_nl="Tuba / Bas (C)",
        musescore_name="Tuba",
        sound_id="brass.tuba",
        category="Koperblazers",
        midi_program=59,
        keywords=("tuba", "bastuba", "c-bas", "bas in c", "bass"),
    ),
    MuseScoreInstrumentSpec(
        id="tuba-eb-treble",
        label_nl="Es-bas / Tuba in Eb (G-sleutel)",
        musescore_name="Eb Tuba",
        sound_id="brass.tuba",
        category="Koperblazers",
        midi_program=59,
        transpose_diatonic=-12,
        transpose_chromatic=-21,
        keywords=("es-bas", "es bas", "eb tuba", "eb bass"),
    ),
    MuseScoreInstrumentSpec(
        id="tuba-bb-treble",
        label_nl="Bes-bas / Tuba in Bb (G-sleutel)",
        musescore_name="Bb Tuba",
        sound_id="brass.tuba",
        category="Koperblazers",
        midi_program=59,
        transpose_diatonic=-15,
        transpose_chromatic=-26,
        keywords=("bes-bas", "bes bas", "bb tuba", "bb bass"),
    ),
    # --- Strijkers ---
    MuseScoreInstrumentSpec(
        id="violin",
        label_nl="Viool",
        musescore_name="Violin",
        sound_id="strings.violin",
        category="Strijkers",
        midi_program=41,
        keywords=("viool", "violin", "violine"),
    ),
    MuseScoreInstrumentSpec(
        id="viola",
        label_nl="Altviool",
        musescore_name="Viola",
        sound_id="strings.viola",
        category="Strijkers",
        midi_program=42,
        keywords=("altviool", "viola", "bratsche"),
    ),
    MuseScoreInstrumentSpec(
        id="cello",
        label_nl="Cello",
        musescore_name="Violoncello",
        sound_id="strings.cello",
        category="Strijkers",
        midi_program=43,
        keywords=("cello", "violoncello"),
    ),
    MuseScoreInstrumentSpec(
        id="contrabass",
        label_nl="Contrabas",
        musescore_name="Contrabass",
        sound_id="strings.contrabass",
        category="Strijkers",
        midi_program=44,
        transpose_diatonic=-7,
        transpose_chromatic=-12,
        keywords=("contrabas", "contrabass", "double bass"),
    ),
    # --- Zang ---
    MuseScoreInstrumentSpec(
        id="voice",
        label_nl="Zang / Vocals",
        musescore_name="Voice",
        sound_id="voice.vocals",
        category="Zang",
        midi_program=53,
        keywords=("zang", "voice", "vocals", "sopraan", "alt", "tenor", "bariton zang"),
    ),
    # --- Toetsen & Snaar ---
    MuseScoreInstrumentSpec(
        id="piano",
        label_nl="Piano",
        musescore_name="Piano",
        sound_id="keyboard.piano",
        category="Toetsen & Snaar",
        midi_program=1,
        keywords=("piano", "klavier"),
    ),
    MuseScoreInstrumentSpec(
        id="accordion",
        label_nl="Accordeon",
        musescore_name="Accordion",
        sound_id="keyboard.accordion",
        category="Toetsen & Snaar",
        midi_program=22,
        keywords=("accordeon", "accordion", "akkordeon"),
    ),
    MuseScoreInstrumentSpec(
        id="guitar",
        label_nl="Gitaar",
        musescore_name="Classical Guitar",
        sound_id="pluck.guitar.nylon-string",
        category="Toetsen & Snaar",
        midi_program=25,
        transpose_diatonic=-7,
        transpose_chromatic=-12,
        keywords=("gitaar", "guitar", "gitarre"),
    ),
    MuseScoreInstrumentSpec(
        id="glockenspiel",
        label_nl="Klokkenspel / Glockenspiel",
        musescore_name="Glockenspiel",
        sound_id="pitched-percussion.glockenspiel",
        category="Slagwerk",
        midi_program=10,
        transpose_diatonic=14,
        transpose_chromatic=24,
        keywords=("klokkenspel", "glockenspiel", "bells"),
    ),
    MuseScoreInstrumentSpec(
        id="xylophone",
        label_nl="Xylofoon",
        musescore_name="Xylophone",
        sound_id="pitched-percussion.xylophone",
        category="Slagwerk",
        midi_program=14,
        transpose_diatonic=7,
        transpose_chromatic=12,
        keywords=("xylofoon", "xylophone"),
    ),
    MuseScoreInstrumentSpec(
        id="marimba",
        label_nl="Marimba",
        musescore_name="Marimba",
        sound_id="pitched-percussion.marimba",
        category="Slagwerk",
        midi_program=13,
        keywords=("marimba",),
    ),
)

_BY_ID: dict[str, MuseScoreInstrumentSpec] = {spec.id: spec for spec in MUSESCORE_INSTRUMENTS}


def list_musescore_instruments() -> list[dict]:
    """Geef de volledige MuseScore-instrumentenlijst terug voor de webapp/CLI."""
    return [spec.to_dict() for spec in MUSESCORE_INSTRUMENTS]


def get_instrument_spec(instrument_id: str | None) -> MuseScoreInstrumentSpec | None:
    """Zoek een instrument op exact ID, label of zoekterm."""
    if not instrument_id or not instrument_id.strip():
        return None
    raw = instrument_id.strip()
    key = raw.lower()
    if key in _BY_ID:
        return _BY_ID[key]

    # Exacte match op label_nl of musescore_name (handig bij HTML datalist/selectie)
    for spec in MUSESCORE_INSTRUMENTS:
        if key in {spec.label_nl.lower(), spec.musescore_name.lower()}:
            return spec

    # Substring match via keywords
    return match_instrument_from_text(raw)


def match_instrument_from_text(text: str | None) -> MuseScoreInstrumentSpec | None:
    """Herken het best passende MuseScore-instrument uit een OCR-partijnaam of zoekterm."""
    if not text or not text.strip():
        return None
    low = text.strip().lower()

    # Kies de langste (meest specifieke) keyword-match (bijv. 'alt-sax' vóór 'sax')
    best_spec: MuseScoreInstrumentSpec | None = None
    best_len = 0
    for spec in MUSESCORE_INSTRUMENTS:
        candidates = (spec.id, spec.label_nl.lower(), spec.musescore_name.lower()) + spec.keywords
        for kw in candidates:
            if kw and kw in low and len(kw) > best_len:
                best_spec = spec
                best_len = len(kw)
    return best_spec


def build_music21_instrument(
    spec: MuseScoreInstrumentSpec,
    part_name_override: str | None = None,
) -> instrument.Instrument:
    """Bouw een music21 Instrument met MuseScore-naam, MIDI-programma en exacte transpositie."""
    inst = instrument.Instrument()
    inst.instrumentName = spec.musescore_name
    inst.partName = part_name_override or spec.musescore_name
    inst.midiProgram = spec.midi_program - 1  # music21 gebruikt 0-gebaseerd (0..127)
    if spec.transpose_chromatic != 0 or spec.transpose_diatonic != 0:
        generic_steps = spec.transpose_diatonic + (1 if spec.transpose_diatonic >= 0 else -1)
        inst.transposition = interval.intervalFromGenericAndChromatic(
            generic_steps, spec.transpose_chromatic
        )
    return inst
