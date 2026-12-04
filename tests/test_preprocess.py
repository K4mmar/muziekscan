"""Unit-tests voor OpenCV-voorbewerking (scheefstand, belichting, perspectief, header)."""

from __future__ import annotations

import cv2
import numpy as np

from muziekscan.config import PreprocessConfig
from muziekscan.preprocess import preprocess_page


def _make_synthetic_staff_image(angle_deg: float = 0.0, add_shadow: bool = False) -> np.ndarray:
    h, w = 1400, 1000
    img = np.full((h, w, 3), 255, dtype=np.uint8)
    # Teken 4 notenbalken (elk 5 horizontale lijnen)
    for staff_y in (300, 560, 820, 1080):
        for line_i in range(5):
            y = staff_y + line_i * 14
            cv2.line(img, (90, y), (910, y), (15, 15, 15), 2)

    if add_shadow:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        shade = 0.55 + 0.45 * (xx / w)
        img = np.clip(img.astype(np.float32) * shade[:, :, None], 0, 255).astype(np.uint8)

    if abs(angle_deg) > 1e-3:
        mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle_deg, 1.0)
        img = cv2.warpAffine(
            img, mat, (w, h), borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255)
        )
    return img


def test_deskew_recovers_tilt_angle():
    # Roteer beeld met +4.0 graden; deskew moet ~ -4.0 graden terugdraaien
    tilted = _make_synthetic_staff_image(angle_deg=4.0, add_shadow=True)
    cfg = PreprocessConfig(
        enable_perspective_correction=False,
        enable_deskew=True,
        enable_illumination_normalization=True,
        enable_dewarp=False,
        target_width=1000,
        save_debug_images=False,
    )
    res = preprocess_page(tilted, config=cfg)
    assert abs(res.skew_angle_deg - (-4.0)) < 0.6, f"Verwachtte ~-4.0°, kreeg {res.skew_angle_deg}°"
    # Schaduw links vs rechts moet na normalisatie vrijwel gelijk zijn
    left_bg = float(np.percentile(res.normalized_gray[:, 20:80], 95))
    right_bg = float(np.percentile(res.normalized_gray[:, 920:980], 95))
    assert abs(left_bg - right_bg) < 25.0


def test_header_crop_stops_above_first_staff():
    clean = _make_synthetic_staff_image(angle_deg=0.0)
    cfg = PreprocessConfig(
        enable_perspective_correction=False,
        enable_dewarp=False,
        target_width=1000,
        save_debug_images=False,
    )
    res = preprocess_page(clean, config=cfg)
    assert 200 <= res.first_staff_y <= 320
    assert res.header_crop.shape[0] <= 350


def test_dewarp_flattens_wavy_book_spine_staff():
    # Maak een notenbalk met een sterke boekrug-golf (25px omlaag links en rechts, boog in het midden)
    base = _make_synthetic_staff_image(angle_deg=0.0)
    h, w = base.shape[:2]
    xs_norm = np.linspace(-1.0, 1.0, w, dtype=np.float32)
    wave_y = (22.0 * (xs_norm**2) - 8.0 * (xs_norm**3)).astype(np.float32)
    map_x, map_y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    wavy = cv2.remap(
        base,
        map_x,
        map_y - wave_y[np.newaxis, :],
        interpolation=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )

    cfg = PreprocessConfig(
        enable_perspective_correction=False,
        enable_deskew=False,
        enable_illumination_normalization=False,
        enable_dewarp=True,
        target_width=1000,
        save_debug_images=False,
    )
    res = preprocess_page(wavy, config=cfg)
    assert res.dewarp_applied is True
    assert res.dewarp_max_shift_px >= 10.0
