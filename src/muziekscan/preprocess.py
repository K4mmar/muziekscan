"""OpenCV-voorbewerking voor foto's van bladmuziek.

Stappen:
1. Paginarand-detectie & perspectiefcorrectie (4-punts warp)
2. Belichtings- en schaduwnormalisatie (achtergrond-divisie)
3. Nauwkeurige scheefstandcorrectie (deskew via horizontale projectie op notenbalken)
4. Zachte krommingscorrectie (dewarp van licht gebogen notenbalken op een lessenaar)
5. Adaptieve drempelwaarde (binarisatie) voor binaire engines/inspectie
6. Header-uitsnede boven de eerste notenbalk voor lokale OCR (titel, componist, tempo)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .config import PreprocessConfig


@dataclass
class PreprocessResult:
    """Uitkomst van de beeldvoorbewerking van één pagina."""

    omr_image: np.ndarray  # Afbeelding die naar de OMR-engine gaat (BGR of gray)
    normalized_gray: np.ndarray  # Schone genormaliseerde grijstinten
    binary_image: np.ndarray  # Strak zwart-wit (adaptieve drempelwaarde)
    header_crop: np.ndarray  # Bovenkant van de pagina (boven eerste notenbalk) voor OCR
    perspective_applied: bool = False
    skew_angle_deg: float = 0.0
    dewarp_applied: bool = False
    dewarp_max_shift_px: float = 0.0
    first_staff_y: int = 0
    debug_paths: dict[str, Path] = field(default_factory=dict)


def _order_quad_points(pts: np.ndarray) -> np.ndarray:
    """Orden 4 hoekpunten als: linksboven, rechtsboven, rechtsonder, linksonder."""
    rect = np.zeros((4, 2), dtype=np.float32)
    s = pts.sum(axis=1)
    diff = np.diff(pts, axis=1).ravel()
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def _detect_page_quad(image_bgr: np.ndarray) -> np.ndarray | None:
    """Detecteer de 4 hoekpunten van een gefotografeerd muziekblad, indien aanwezig."""
    h, w = image_bgr.shape[:2]
    img_area = float(h * w)

    scale = min(1.0, 900.0 / max(h, w))
    small = cv2.resize(image_bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)

    # Combineer Canny en Otsu-drempel voor zowel donkere als lichte achtergronden
    edges = cv2.Canny(blurred, 40, 140)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)

    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None

    small_area = float(small.shape[0] * small.shape[1])
    contours = sorted(contours, key=cv2.contourArea, reverse=True)[:5]

    for cnt in contours:
        area_ratio = cv2.contourArea(cnt) / small_area
        # Alleen een echt blad op een achtergrond (niet een klein symbool, en niet al 97% beeldvullend)
        if not (0.30 <= area_ratio <= 0.96):
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            quad = approx.reshape(4, 2).astype(np.float32) / scale
            # Controleer dat alle 4 zijden een redelijke lengte hebben
            ordered = _order_quad_points(quad)
            top_w = np.linalg.norm(ordered[1] - ordered[0])
            bot_w = np.linalg.norm(ordered[2] - ordered[3])
            left_h = np.linalg.norm(ordered[3] - ordered[0])
            right_h = np.linalg.norm(ordered[2] - ordered[1])
            if min(top_w, bot_w, left_h, right_h) > 0.25 * min(w, h):
                return ordered

    return None


def _apply_perspective_warp(image_bgr: np.ndarray, quad: np.ndarray) -> np.ndarray:
    """Voer 4-punts perspectiefcorrectie uit naar een vlakke rechthoek."""
    tl, tr, br, bl = quad
    width_a = np.linalg.norm(br - bl)
    width_b = np.linalg.norm(tr - tl)
    max_w = max(1, int(round(max(width_a, width_b))))

    height_a = np.linalg.norm(tr - br)
    height_b = np.linalg.norm(tl - bl)
    max_h = max(1, int(round(max(height_a, height_b))))

    dst = np.array(
        [[0, 0], [max_w - 1, 0], [max_w - 1, max_h - 1], [0, max_h - 1]],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(quad, dst)
    warped = cv2.warpPerspective(
        image_bgr,
        matrix,
        (max_w, max_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )
    return warped


def _resize_to_target(image: np.ndarray, target_width: int) -> np.ndarray:
    """Schaal te kleine/extreem grote afbeeldingen, maar behoud scherpe 300-DPI scans voor kleine stichnoten."""
    if target_width <= 0:
        return image
    h, w = image.shape[:2]
    # Laat scherpe scans rondom werkresolutie (2100..3000 px) ongemoeid om kleine stichnoten scherp te houden
    if int(target_width * 0.85) <= w <= int(target_width * 1.20):
        return image
    scale = target_width / float(w)
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
    new_h = max(1, int(round(h * scale)))
    return cv2.resize(image, (target_width, new_h), interpolation=interp)


def _normalize_illumination(gray: np.ndarray) -> np.ndarray:
    """Verwijder schaduwen en vergeling via lokale achtergrondschatting (background division)."""
    h, w = gray.shape[:2]
    # Gebruik een grote morfologische closing op een verkleind beeld om papierachtergrond te schatten
    down_scale = min(1.0, 500.0 / max(h, w))
    small = cv2.resize(
        gray,
        (max(16, int(w * down_scale)), max(16, int(h * down_scale))),
        interpolation=cv2.INTER_AREA,
    )
    ksize = max(15, (min(small.shape) // 16) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize))
    bg_small = cv2.morphologyEx(small, cv2.MORPH_CLOSE, kernel)
    bg_small = cv2.GaussianBlur(bg_small, (ksize, ksize), 0)
    bg = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_CUBIC)

    # Divisie: schaduwrijk grijs papier wordt egaal wit, zwarte inkt blijft donker
    gray_f = gray.astype(np.float32)
    bg_f = np.maximum(bg.astype(np.float32), 1.0)
    normalized = np.clip((gray_f / bg_f) * 255.0, 0, 255).astype(np.uint8)

    # Zachte contraststrekking zodat papier echt wit (255) is zonder dunne lijnen te verliezen
    p_low, p_high = np.percentile(normalized, (1.0, 96.0))
    if p_high - p_low > 20:
        stretched = (normalized.astype(np.float32) - p_low) * (255.0 / (p_high - p_low))
        normalized = np.clip(stretched, 0, 255).astype(np.uint8)

    return normalized


def _rotate_gray(gray: np.ndarray, angle_deg: float) -> np.ndarray:
    """Roteer grijstintafbeelding rond het midden met witte randopvulling."""
    h, w = gray.shape[:2]
    center = (w / 2.0, h / 2.0)
    mat = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    return cv2.warpAffine(
        gray,
        mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=255,
    )


def _estimate_skew_angle(gray: np.ndarray, max_angle: float = 15.0) -> float:
    """Schat de scheefstandhoek via horizontale projectie-variantie (ideaal voor notenbalken)."""
    h, w = gray.shape[:2]
    scale = min(1.0, 900.0 / max(h, w))
    small = cv2.resize(
        gray,
        (max(32, int(w * scale)), max(32, int(h * scale))),
        interpolation=cv2.INTER_AREA,
    )
    # Inverteer zodat zwarte notenbalken hoge waarden hebben
    inv = 255 - small
    # Benadruk dunne horizontale structuren (notenbalklijnen)
    _, thresh = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    sh, sw = thresh.shape
    center = (sw / 2.0, sh / 2.0)

    def score_angle(angle: float) -> float:
        mat = cv2.getRotationMatrix2D(center, angle, 1.0)
        rot = cv2.warpAffine(
            thresh, mat, (sw, sh), flags=cv2.INTER_NEAREST, borderValue=0
        )
        proj = rot.sum(axis=1, dtype=np.float64)
        # Variantie van de eerste afgeleide piekt extreem scherp wanneer 5 balklijnen exact horizontaal liggen
        diff = np.diff(proj)
        return float(np.dot(diff, diff))

    # Grove zoektocht (stappen van 0.5 graad)
    coarse_angles = np.arange(-max_angle, max_angle + 0.01, 0.5)
    best_coarse = max(coarse_angles, key=score_angle)

    # Fijne zoektocht rondom de beste grove hoek (stappen van 0.1 graad)
    fine_angles = np.arange(best_coarse - 0.6, best_coarse + 0.61, 0.1)
    best_angle = float(max(fine_angles, key=score_angle))
    return best_angle


def _straighten_nonuniform_tilt(gray: np.ndarray, max_angle: float = 10.0) -> tuple[np.ndarray, bool]:
    """Corrigeer ongelijkmatige scheefstand (bijv. boekpagina: boven +1°, onder -4°).

    Meet per horizontale strook de lokale scheefstandhoek van de notenbalken en past
    een gladde 2D-remap toe wanneer boven- en onderkant meer dan 0.8° van elkaar verschillen.
    """
    h, w = gray.shape[:2]
    if h < 400 or w < 400:
        return gray, False

    num_bands = 5
    band_h = h // num_bands
    band_centers: list[float] = []
    band_angles: list[float] = []

    for i in range(num_bands):
        y0 = i * band_h
        y1 = (i + 1) * band_h if i < num_bands - 1 else h
        band = gray[y0:y1, :]
        # Sla bijna lege margestroken over
        ink_ratio = float((band < 180).mean())
        if ink_ratio < 0.015 or ink_ratio > 0.35:
            continue
        ang = _estimate_skew_angle(band, max_angle=max_angle)
        band_centers.append(0.5 * (y0 + y1))
        band_angles.append(ang)

    if len(band_angles) < 2:
        return gray, False

    angle_spread = max(band_angles) - min(band_angles)
    if angle_spread < 0.8:
        return gray, False

    # Interpoleer glad een lokale hoek angle(y) voor elke rij y van de pagina
    ys_full = np.arange(h, dtype=np.float64)
    if len(band_angles) >= 3:
        poly = np.polyfit(band_centers, band_angles, deg=min(2, len(band_angles) - 1))
        angles_y = np.polyval(poly, ys_full)
    else:
        angles_y = np.interp(ys_full, band_centers, band_angles)

    # Begrens om extreme randvervorming te voorkomen
    angles_y = np.clip(angles_y, -max_angle, max_angle)
    # In OpenCV getRotationMatrix2D(+theta) draait de afbeelding tegen de klok in,
    # dus bron-y = y + (x - cx) * tan(theta)
    tan_y = np.tan(np.deg2rad(angles_y)).astype(np.float32)

    xs = (np.arange(w, dtype=np.float32) - (w / 2.0))[np.newaxis, :]
    ys = np.arange(h, dtype=np.float32)[:, np.newaxis]
    map_x = np.broadcast_to(np.arange(w, dtype=np.float32)[np.newaxis, :], (h, w)).copy()
    map_y = ys + tan_y[:, np.newaxis] * xs

    straightened = cv2.remap(
        gray,
        map_x,
        map_y,
        interpolation=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=255,
    )
    return straightened, True


def _dewarp_staff_curvature(gray: np.ndarray) -> tuple[np.ndarray, bool, float]:
    """Trek golvende of gebogen notenbalken (telefoonfoto / boekrug) strak horizontaal recht.

    Isoleert eerst uitsluitend de horizontale notenbalklijnen (via morfologische opening,
    zodat titels en nootkoppen niet storen), volgt de verticale golfbeweging over 28
    verticale stroken via 1D-kruiscorrelatie en past een gladde 4e-graads curve-remap toe
    met constante randextrapolatie.
    """
    h, w = gray.shape[:2]
    num_strips = 28
    strip_w = w // num_strips
    if strip_w < 20 or h < 160:
        return gray, False, 0.0

    # 1. Isoleer uitsluitend dunne horizontale notenbalklijnen (negeer titels, nootkoppen, stokken)
    bs = max(15, (min(h, w) // 25) | 1)
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, bs, 10
    )
    inv = (binary < 128).astype(np.uint8)
    horiz_len = max(15, min(45, w // 70))
    staff_mask = cv2.morphologyEx(
        inv, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (horiz_len, 1))
    ).astype(np.float32)

    # 2. Verzamel alleen stroken die echt notenbalklijnen bevatten
    active_xs: list[float] = []
    active_profiles: list[np.ndarray] = []
    for i in range(num_strips):
        x0 = i * strip_w
        x1 = (i + 1) * strip_w if i < num_strips - 1 else w
        strip = staff_mask[:, x0:x1]
        if float(strip.mean()) < 0.002:
            continue
        prof = strip.mean(axis=1)
        # Zachte verticale smoothing (3px) maakt kruiscorrelatie ongevoelig voor 1px ruis
        prof = cv2.GaussianBlur(prof.reshape(-1, 1), (1, 5), 0).ravel()
        prof = prof - prof.mean()
        if float(np.linalg.norm(prof)) < 1e-5:
            continue
        active_xs.append(0.5 * (x0 + x1))
        active_profiles.append(prof)

    if len(active_profiles) < 5:
        return gray, False, 0.0

    # 3. Volg verticale verschuiving tussen opeenvolgende actieve notenbalk-stroken
    max_local_shift = max(12, min(80, int(h * 0.045)))
    rel_shifts = [0.0]
    confidences: list[float] = []

    for i in range(1, len(active_profiles)):
        prev_p = active_profiles[i - 1]
        curr_p = active_profiles[i]
        norm = float(np.linalg.norm(prev_p) * np.linalg.norm(curr_p))
        if norm < 1e-6:
            rel_shifts.append(0.0)
            confidences.append(0.0)
            continue

        best_lag = 0
        best_corr = -1.0
        for lag in range(-max_local_shift, max_local_shift + 1):
            if lag == 0:
                c = float(np.dot(prev_p, curr_p)) / norm
            elif lag > 0:
                c = float(np.dot(prev_p[:-lag], curr_p[lag:])) / norm
            else:
                k = -lag
                c = float(np.dot(prev_p[k:], curr_p[:-k])) / norm
            if c > best_corr:
                best_corr = c
                best_lag = lag

        rel_shifts.append(float(best_lag) if best_corr > 0.30 else 0.0)
        confidences.append(best_corr)

    if not confidences or float(np.mean(confidences)) < 0.40:
        return gray, False, 0.0

    cum_shifts = np.cumsum(rel_shifts)
    xs = np.array(active_xs, dtype=np.float64)
    x_min, x_max = float(xs[0]), float(xs[-1])
    span = max(1.0, x_max - x_min)
    xs_norm = 2.0 * (xs - x_min) / span - 1.0

    # Fit gladde 4e-graads polynoom (pakt zowel S-golven als asymmetrische boekrug-bochten)
    deg = min(4, max(2, len(active_profiles) // 4))
    poly_coeffs = np.polyfit(xs_norm, cum_shifts, deg)

    # Evalueer over volledige breedte met constante extrapolatie buiten de uiterste notenbalk-stroken
    x_full = np.clip(np.arange(w, dtype=np.float64), x_min, x_max)
    x_full_norm = 2.0 * (x_full - x_min) / span - 1.0
    dy_x = np.polyval(poly_coeffs, x_full_norm)
    dy_x -= float(np.median(dy_x))

    max_shift = float(np.max(np.abs(dy_x)))
    # Pas toe bij duidelijke golf/kromming (tussen 2.0px en 12% van de hoogte)
    if max_shift < 2.0 or max_shift > h * 0.12:
        return gray, False, max_shift

    map_x, map_y = np.meshgrid(
        np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32)
    )
    map_y = map_y + dy_x.astype(np.float32)[np.newaxis, :]
    dewarped = cv2.remap(
        gray,
        map_x,
        map_y,
        interpolation=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=255,
    )
    return dewarped, True, max_shift


def _binarize(gray: np.ndarray, block_size: int = 35, c: int = 12) -> np.ndarray:
    """Adaptieve drempelwaarde voor strak zwart-wit zonder schaduwresten."""
    bs = max(11, block_size | 1)  # Moet oneven zijn
    return cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        bs,
        c,
    )


def _detect_first_staff_y(binary: np.ndarray) -> int:
    """Vind de y-positie van de eerste echte 5-lijns notenbalk (zonder door vette titels getriggerd te worden)."""
    h, w = binary.shape[:2]
    inv = (binary < 128).astype(np.uint8)
    # Tel het aandeel donkere pixels per horizontale lijn
    row_fraction = inv.sum(axis=1) / float(w)
    candidate_rows = np.where(row_fraction > 0.32)[0]

    # Groepeer aaneengesloten rijen tot afzonderlijke lijn-centra (een balklijn is 1-5 px dik,
    # terwijl een vette titel een enkel dik blok vormt en geen 5 gescheiden dunne lijnen).
    line_centers: list[int] = []
    if len(candidate_rows) > 0:
        group_start = int(candidate_rows[0])
        prev = int(candidate_rows[0])
        for y in candidate_rows[1:]:
            yi = int(y)
            if yi - prev <= 2:
                prev = yi
            else:
                thickness = prev - group_start + 1
                if thickness <= max(10, int(h * 0.005)):
                    line_centers.append((group_start + prev) // 2)
                group_start = yi
                prev = yi
        thickness = prev - group_start + 1
        if thickness <= max(10, int(h * 0.005)):
            line_centers.append((group_start + prev) // 2)

    centers_arr = np.array(line_centers, dtype=np.int32)
    # Een echte notenbalk bestaat uit 4-5 aaneengesloten balklijnen met regelmatige onderlinge afstand (5..40 px)
    min_gap = max(4, int(h * 0.0015))
    max_gap = max(30, int(h * 0.015))
    for i in range(len(centers_arr) - 3):
        if centers_arr[i] < int(h * 0.04):
            continue
        group = centers_arr[i : i + 5]
        if len(group) < 4:
            continue
        diffs = np.diff(group[:4])
        if np.all((diffs >= min_gap) & (diffs <= max_gap)):
            return int(max(0, group[0] - int(h * 0.015)))

    # Fallback: bovenste 18% van de pagina
    return int(h * 0.18)


def preprocess_page(
    image_bgr: np.ndarray,
    config: PreprocessConfig | None = None,
    debug_dir: Path | None = None,
    page_tag: str = "page_01",
) -> PreprocessResult:
    """Voer de volledige OpenCV-voorbewerking uit op één pagina."""
    cfg = config or PreprocessConfig()
    debug_paths: dict[str, Path] = {}

    working_bgr = image_bgr.copy()
    perspective_applied = False

    # 1. Perspectiefcorrectie (paginaranden)
    if cfg.enable_perspective_correction:
        quad = _detect_page_quad(working_bgr)
        if quad is not None:
            working_bgr = _apply_perspective_warp(working_bgr, quad)
            perspective_applied = True

    # 2. Consistente werkresolutie
    working_bgr = _resize_to_target(working_bgr, cfg.target_width)
    gray = cv2.cvtColor(working_bgr, cv2.COLOR_BGR2GRAY)

    # 3. Belichtings- en schaduwnormalisatie
    if cfg.enable_illumination_normalization:
        gray = _normalize_illumination(gray)

    # 4. Scheefstandcorrectie (globaal + lokaal per band voor gebogen boekpagina's)
    skew_angle = 0.0
    if cfg.enable_deskew:
        skew_angle = _estimate_skew_angle(gray, max_angle=cfg.max_skew_angle)
        if abs(skew_angle) >= 0.15:
            gray = _rotate_gray(gray, skew_angle)
        gray, nonuniform_applied = _straighten_nonuniform_tilt(gray, max_angle=min(10.0, cfg.max_skew_angle))
    else:
        nonuniform_applied = False

    # 5. Zachte krommingscorrectie (dewarp)
    dewarp_applied = nonuniform_applied
    dewarp_max_shift = 0.0
    if cfg.enable_dewarp:
        gray, curve_applied, dewarp_max_shift = _dewarp_staff_curvature(gray)
        dewarp_applied = dewarp_applied or curve_applied

    # 6. Adaptieve binarisatie
    binary = _binarize(gray, block_size=cfg.adaptive_block_size, c=cfg.adaptive_c)

    # 7. Header-uitsnede voor OCR (titel, componist, tempo)
    first_staff_y = _detect_first_staff_y(binary)
    header_y_end = max(int(gray.shape[0] * 0.08), min(first_staff_y, int(gray.shape[0] * 0.35)))
    header_crop = gray[:header_y_end, :].copy()

    # Kies welke afbeelding naar de OMR-engine gaat
    omr_image = binary if cfg.enable_binarization else gray

    # Sla optioneel debug-afbeeldingen op voor inspectie/UI
    if cfg.save_debug_images and debug_dir is not None:
        debug_dir.mkdir(parents=True, exist_ok=True)
        orig_path = debug_dir / f"{page_tag}_01_original.png"
        norm_path = debug_dir / f"{page_tag}_02_normalized.png"
        bin_path = debug_dir / f"{page_tag}_03_binary.png"
        hdr_path = debug_dir / f"{page_tag}_04_header.png"

        cv2.imwrite(str(orig_path), image_bgr)
        cv2.imwrite(str(norm_path), gray)
        cv2.imwrite(str(bin_path), binary)
        cv2.imwrite(str(hdr_path), header_crop)

        debug_paths = {
            "original": orig_path,
            "normalized": norm_path,
            "binary": bin_path,
            "header": hdr_path,
        }

    return PreprocessResult(
        omr_image=omr_image,
        normalized_gray=gray,
        binary_image=binary,
        header_crop=header_crop,
        perspective_applied=perspective_applied,
        skew_angle_deg=skew_angle,
        dewarp_applied=dewarp_applied,
        dewarp_max_shift_px=dewarp_max_shift,
        first_staff_y=first_staff_y,
        debug_paths=debug_paths,
    )
