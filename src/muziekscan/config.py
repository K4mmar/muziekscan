"""Configuratie voor de MuziekScan-pijplijn."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


@dataclass
class PreprocessConfig:
    """Instellingen voor OpenCV-beeldvoorbewerking."""

    enable_perspective_correction: bool = True
    enable_deskew: bool = True
    enable_illumination_normalization: bool = True
    enable_dewarp: bool = True
    enable_binarization: bool = False  # homr werkt vaak beter op schone grijstinten; binair wordt optioneel aangeboden
    target_width: int = 2600
    max_skew_angle: float = 15.0
    adaptive_block_size: int = 35
    adaptive_c: int = 12
    save_debug_images: bool = True


@dataclass
class PostprocessConfig:
    """Instellingen voor music21-nacontrole, stichnoten (cue notes) en conservatief herstel."""

    mode: Literal["conservative", "mark_only", "aggressive"] = "conservative"
    cue_mode: Literal["cue", "play", "remove"] = "cue"
    instrument_id: str | None = None
    normalize_full_measure_rests: bool = True
    promote_underfull_grace_notes: bool = True
    mark_issues_in_score: bool = True
    highlight_color: str = "#D93025"  # Rood in MuseScore voor afwijkende maten
    enforce_accidental_scope: bool = True
    allow_anacrusis: bool = True
    beat_tolerance: float = 0.01  # In quarterLength (kwartnoten)
    conservative_fill_max_gap: float = 0.5  # Max gat (in kwartnoten) om conservatief aan te vullen met rust


@dataclass
class PipelineConfig:
    """Hoofdconfiguratie voor een MuziekScan-run."""

    engine: Literal["auto", "homr", "audiveris", "oemer"] = "auto"
    enable_ocr: bool = True
    split_songs: bool = True
    pdf_dpi: int = 300
    export_mxl: bool = True
    export_musicxml: bool = True
    homr_use_gpu: bool = True
    preprocess: PreprocessConfig = field(default_factory=PreprocessConfig)
    postprocess: PostprocessConfig = field(default_factory=PostprocessConfig)
    output_dir: Path = Path("output")
