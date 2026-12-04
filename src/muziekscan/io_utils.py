"""Inladen van afbeeldingen (met EXIF-oriëntatie) en meerpagina-PDF's."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np
from PIL import Image, ImageOps


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
PDF_EXTENSIONS = {".pdf"}


@dataclass
class LoadedPage:
    """Eén ingeladen pagina als BGR-afbeelding."""

    page_index: int
    source_path: Path
    source_page_number: int  # 1-gebaseerd binnen het bronbestand
    image_bgr: np.ndarray


def load_image_bgr(path: Path) -> np.ndarray:
    """Laad een afbeelding met correcte EXIF-rotatie als OpenCV BGR-array."""
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)
        rgb = img.convert("RGB")
        arr = np.array(rgb, dtype=np.uint8)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def load_pdf_pages_bgr(path: Path, dpi: int = 300) -> list[np.ndarray]:
    """Render elke pagina van een PDF naar een BGR-afbeelding op de opgegeven DPI."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    scale = dpi / 72.0
    pages: list[np.ndarray] = []
    try:
        for idx in range(len(pdf)):
            page = pdf[idx]
            bitmap = page.render(scale=scale)
            pil_img = bitmap.to_pil().convert("RGB")
            arr = np.array(pil_img, dtype=np.uint8)
            pages.append(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
    finally:
        pdf.close()
    return pages


def load_inputs(paths: Sequence[Path], pdf_dpi: int = 300) -> list[LoadedPage]:
    """Laad één of meerdere foto's en/of PDF's in volgorde tot een lijst pagina's."""
    loaded: list[LoadedPage] = []
    global_idx = 0

    for raw_path in paths:
        path = Path(raw_path)
        if not path.exists():
            raise FileNotFoundError(f"Bestand niet gevonden: {path}")

        ext = path.suffix.lower()
        if ext in IMAGE_EXTENSIONS:
            bgr = load_image_bgr(path)
            loaded.append(
                LoadedPage(
                    page_index=global_idx,
                    source_path=path,
                    source_page_number=1,
                    image_bgr=bgr,
                )
            )
            global_idx += 1
        elif ext in PDF_EXTENSIONS:
            for pdf_page_idx, bgr in enumerate(load_pdf_pages_bgr(path, dpi=pdf_dpi), start=1):
                loaded.append(
                    LoadedPage(
                        page_index=global_idx,
                        source_path=path,
                        source_page_number=pdf_page_idx,
                        image_bgr=bgr,
                    )
                )
                global_idx += 1
        else:
            raise ValueError(
                f"Niet-ondersteund bestandsformaat '{ext}' voor {path.name}. "
                f"Gebruik een afbeelding ({', '.join(sorted(IMAGE_EXTENSIONS))}) of PDF."
            )

    if not loaded:
        raise ValueError("Geen pagina's gevonden in de opgegeven invoer.")
    return loaded
