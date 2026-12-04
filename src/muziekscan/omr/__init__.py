"""OMR-engine registry voor MuziekScan."""

from __future__ import annotations

from .audiveris_engine import AudiverisEngine
from .base import OMREngine, OMRResult
from .homr_engine import HomrEngine
from .oemer_engine import OemerEngine


def get_omr_engine(name: str = "homr") -> OMREngine:
    """Geef de gevraagde OMR-engine terug."""
    key = name.strip().lower()
    if key == "homr":
        return HomrEngine(skip_title=True)
    if key == "audiveris":
        return AudiverisEngine()
    if key == "oemer":
        return OemerEngine()
    raise ValueError(f"Onbekende OMR-engine '{name}'. Kies uit: homr, audiveris, oemer.")


def list_engines_status() -> dict[str, bool]:
    """Toon welke OMR-engines momenteel beschikbaar zijn op dit systeem."""
    homr_ok = HomrEngine().is_available()
    aud_ok = AudiverisEngine().is_available()
    return {
        "auto": homr_ok,
        "homr": homr_ok,
        "audiveris": aud_ok,
        "oemer": OemerEngine().is_available(),
    }


__all__ = [
    "OMREngine",
    "OMRResult",
    "HomrEngine",
    "AudiverisEngine",
    "OemerEngine",
    "get_omr_engine",
    "list_engines_status",
]
