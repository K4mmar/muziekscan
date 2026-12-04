"""Pluggable OMR-engine abstractie."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass
class OMRResult:
    """Resultaat van een OMR-engine voor één pagina."""

    engine_name: str
    musicxml_path: Path
    elapsed_seconds: float
    stdout: str = ""
    stderr: str = ""


class OMREngine(ABC):
    """Basisklasse voor elke OMR-engine (homr, Audiveris, oemer, ...)."""

    name: str = "base"

    @abstractmethod
    def is_available(self) -> bool:
        """Geef aan of deze engine op dit systeem geïnstalleerd en bruikbaar is."""

    @abstractmethod
    def recognize(self, image_path: Path, output_dir: Path) -> OMRResult:
        """Zet één opgeschoonde pagina-afbeelding om naar een ruw MusicXML-bestand."""
