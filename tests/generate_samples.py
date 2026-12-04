"""Genereert realistische synthetische test-bladmuziek in samples/ via music21 + verovio + OpenCV."""

from __future__ import annotations

from pathlib import Path

import cairosvg
import cv2
import numpy as np
import verovio
from music21 import clef, key, metadata, meter, note, pitch, stream, tempo


def _build_etude_score() -> stream.Score:
    """Bouw een 4/4 enkelvoudige partij in G-groot met kruisen, mollen, hersteltekens en rusten."""
    sc = stream.Score()
    sc.metadata = metadata.Metadata()
    sc.metadata.title = "Avondetude in G"
    sc.metadata.composer = "J. van der Berg"

    part = stream.Part(id="P1")
    part.partName = "Trompet in Bes"

    # Maat 1: G-groot, 4/4, met expliciet herstelteken op F (F-natural) en daarna nog een F
    m1 = stream.Measure(number=1)
    m1.append(clef.TrebleClef())
    m1.append(key.KeySignature(1))  # 1 kruis (F#)
    m1.append(meter.TimeSignature("4/4"))
    m1.append(tempo.MetronomeMark(text="Moderato", number=104))
    m1.append(note.Note("G4", quarterLength=1.0))
    m1.append(note.Note("A4", quarterLength=1.0))
    fn = note.Note("F4", quarterLength=1.0)
    fn.pitch.accidental = pitch.Accidental("natural")
    m1.append(fn)
    m1.append(note.Note("G4", quarterLength=1.0))
    part.append(m1)

    # Maat 2: achtsten + gepunteerde kwart + achtste
    m2 = stream.Measure(number=2)
    m2.append(note.Note("B4", quarterLength=1.5))
    m2.append(note.Note("C5", quarterLength=0.5))
    m2.append(note.Note("D5", quarterLength=0.5))
    m2.append(note.Note("C5", quarterLength=0.5))
    m2.append(note.Note("B4", quarterLength=1.0))
    part.append(m2)

    # Maat 3: C-kruis gevolgd door C-herstelteken + rust
    m3 = stream.Measure(number=3)
    m3.append(note.Note("A4", quarterLength=1.0))
    cs = note.Note("C#5", quarterLength=1.0)
    m3.append(cs)
    cn = note.Note("C5", quarterLength=1.0)
    cn.pitch.accidental = pitch.Accidental("natural")
    m3.append(cn)
    m3.append(note.Rest(quarterLength=1.0))
    part.append(m3)

    # Maat 4: slotmaat met halve noot + twee kwartnoten
    m4 = stream.Measure(number=4)
    m4.append(note.Note("B4", quarterLength=1.0))
    m4.append(note.Note("A4", quarterLength=1.0))
    m4.append(note.Note("G4", quarterLength=2.0))
    part.append(m4)

    sc.insert(0, part)
    return sc


def _build_waltz_bass_score() -> stream.Score:
    """Bouw een 3/4 wals in F-groot (F-sleutel) met opmaat en herstelteken op B."""
    sc = stream.Score()
    sc.metadata = metadata.Metadata()
    sc.metadata.title = "Wals voor Bastrombone"
    sc.metadata.composer = "H. Vermeulen"

    part = stream.Part(id="P1")
    part.partName = "Trombone"

    # Opmaat (1 tel in 3/4)
    m0 = stream.Measure(number=0)
    m0.append(clef.BassClef())
    m0.append(key.KeySignature(-1))  # 1 mol (Bb)
    m0.append(meter.TimeSignature("3/4"))
    m0.append(tempo.MetronomeMark(text="Andante", number=96))
    m0.append(note.Note("C3", quarterLength=1.0))
    part.append(m0)

    m1 = stream.Measure(number=1)
    m1.append(note.Note("F3", quarterLength=1.0))
    m1.append(note.Note("A3", quarterLength=1.0))
    m1.append(note.Note("B-3", quarterLength=1.0))
    part.append(m1)

    m2 = stream.Measure(number=2)
    bn = note.Note("B3", quarterLength=1.0)
    bn.pitch.accidental = pitch.Accidental("natural")
    m2.append(bn)
    m2.append(note.Note("C4", quarterLength=1.0))
    m2.append(note.Note("A3", quarterLength=1.0))
    part.append(m2)

    m3 = stream.Measure(number=3)
    m3.append(note.Note("G3", quarterLength=1.0))
    m3.append(note.Note("F3", quarterLength=1.0))
    part.append(m3)

    sc.insert(0, part)
    return sc


def _render_score_to_png(score: stream.Score, out_png: Path) -> np.ndarray:
    """Render een music21 Score naar een scherpe PNG via Verovio (Bravura-gravure)."""
    tmp_xml = out_png.with_suffix(".tmp.musicxml")
    score.write("musicxml", fp=str(tmp_xml))
    try:
        tk = verovio.toolkit()
        tk.setOptions(
            {
                "pageWidth": 1800,
                "pageHeight": 1200,
                "scale": 48,
                "adjustPageHeight": True,
                "breaks": "auto",
            }
        )
        tk.loadFile(str(tmp_xml))
        svg_str = tk.renderToSVG(1)
    finally:
        if tmp_xml.exists():
            tmp_xml.unlink()

    png_bytes = cairosvg.svg2png(bytestring=svg_str.encode("utf-8"), background_color="white", scale=1.5)
    arr = np.frombuffer(png_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    cv2.imwrite(str(out_png), bgr)
    return bgr


def _simulate_camera_photo(clean_bgr: np.ndarray) -> np.ndarray:
    """Simuleer een smartphonefoto: lichte scheefstand, perspectief op donkere tafel, kunstlichtschaduw."""
    h, w = clean_bgr.shape[:2]

    # 1. Voeg ongelijkmatige warme kunstlicht-schaduwgradient toe op het papier
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    grad = 0.72 + 0.28 * (1.0 - (xx / w) * 0.55 - (yy / h) * 0.45)
    paper = clean_bgr.astype(np.float32)
    # Lichte vergeling onder kunstlicht (iets minder blauw)
    paper[:, :, 0] *= grad * 0.90
    paper[:, :, 1] *= grad * 0.96
    paper[:, :, 2] *= grad * 1.00
    paper = np.clip(paper, 0, 255).astype(np.uint8)

    # 2. Plaats het blad in perspectief op een donkere houten tafel/lessenaar
    pad_x, pad_y = int(w * 0.14), int(h * 0.16)
    canvas_w, canvas_h = w + 2 * pad_x, h + 2 * pad_y
    canvas = np.full((canvas_h, canvas_w, 3), (42, 48, 58), dtype=np.uint8)

    src_pts = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)
    # Licht trapezoïde + ~3.5 graden scheefstand
    dst_pts = np.array(
        [
            [pad_x + w * 0.04, pad_y + h * 0.02],
            [pad_x + w * 0.97, pad_y + h * 0.06],
            [pad_x + w * 0.99, pad_y + h * 0.98],
            [pad_x - w * 0.01, pad_y + h * 0.94],
        ],
        dtype=np.float32,
    )
    M = cv2.getPerspectiveTransform(src_pts, dst_pts)
    warped = cv2.warpPerspective(paper, M, (canvas_w, canvas_h), borderMode=cv2.BORDER_CONSTANT, borderValue=(42, 48, 58))

    # Masker zodat de donkere achtergrond strak rondom het blad zit
    mask_src = np.full((h, w), 255, dtype=np.uint8)
    mask_dst = cv2.warpPerspective(mask_src, M, (canvas_w, canvas_h))
    canvas[mask_dst > 128] = warped[mask_dst > 128]

    # Lichte camerakorrel
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 3.0, canvas.shape).astype(np.float32)
    noisy = np.clip(canvas.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    return noisy


def generate_all_samples(samples_dir: Path) -> list[Path]:
    """Genereer de volledige synthetische testset in samples_dir."""
    samples_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []

    p1 = samples_dir / "01_etude_schoon.png"
    bgr1 = _render_score_to_png(_build_etude_score(), p1)
    created.append(p1)

    p2 = samples_dir / "02_etude_scheef_schaduw.jpg"
    cam_bgr = _simulate_camera_photo(bgr1)
    cv2.imwrite(str(p2), cam_bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
    created.append(p2)

    p3 = samples_dir / "03_wals_bassleutel_3_4.png"
    _render_score_to_png(_build_waltz_bass_score(), p3)
    created.append(p3)

    return created


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent / "samples"
    paths = generate_all_samples(root)
    for p in paths:
        print(f"Gegenereerd: {p}")
