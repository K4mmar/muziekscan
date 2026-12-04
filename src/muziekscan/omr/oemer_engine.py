"""Optionele pluggable OMR-engine: oemer (Python deep learning)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

from .base import OMREngine, OMRResult


class OemerEngine(OMREngine):
    """Adapter voor een lokaal geïnstalleerde `oemer` CLI."""

    name = "oemer"

    def __init__(self, timeout_seconds: int = 420) -> None:
        self.timeout_seconds = timeout_seconds

    def _find_binary(self) -> str | None:
        exe_dir = Path(sys.executable).resolve().parent
        for cand in (
            exe_dir / "oemer.exe",
            exe_dir / "oemer",
            exe_dir / "Scripts" / "oemer.exe",
            exe_dir / "Scripts" / "oemer",
        ):
            if cand.exists() and cand.is_file():
                return str(cand)
        return shutil.which("oemer")

    def is_available(self) -> bool:
        return self._find_binary() is not None

    def recognize(self, image_path: Path, output_dir: Path) -> OMRResult:
        binary = self._find_binary()
        if not binary:
            raise RuntimeError(
                "oemer is niet geïnstalleerd in deze Python-omgeving. "
                "Gebruik --engine homr of installeer oemer."
            )

        output_dir.mkdir(parents=True, exist_ok=True)
        cmd = [binary, str(image_path), "-o", str(output_dir)]

        t0 = time.perf_counter()
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=self.timeout_seconds,
            check=False,
        )
        elapsed = time.perf_counter() - t0

        candidates = list(output_dir.glob("*.musicxml")) + list(output_dir.glob("*.xml"))
        if proc.returncode != 0 or not candidates:
            raise RuntimeError(
                f"oemer is mislukt (exit {proc.returncode}) voor {image_path.name}.\n"
                f"STDERR:\n{proc.stderr[-1500:]}"
            )

        return OMRResult(
            engine_name=self.name,
            musicxml_path=candidates[0],
            elapsed_seconds=elapsed,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
