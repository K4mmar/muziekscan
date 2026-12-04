"""Optionele pluggable OMR-engine: Audiveris (Java, sterk op strakke scans)."""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

from .base import OMREngine, OMRResult


class AudiverisEngine(OMREngine):
    """Adapter voor een lokaal geïnstalleerde Audiveris CLI."""

    name = "audiveris"

    def __init__(self, binary: str | None = None, timeout_seconds: int = 300) -> None:
        self.binary = binary
        self.timeout_seconds = timeout_seconds

    def _find_binary(self) -> str | None:
        if self.binary and Path(self.binary).exists():
            return self.binary
        found = shutil.which("audiveris") or shutil.which("Audiveris")
        if found:
            return found
        local_candidates = [
            Path.home() / ".local" / "bin" / "audiveris",
            Path.home() / ".local" / "opt" / "audiveris" / "opt" / "audiveris" / "bin" / "Audiveris",
            Path("C:/Program Files/Audiveris/Audiveris.exe"),
            Path("C:/Program Files/Audiveris/bin/Audiveris.bat"),
        ]
        for cand in local_candidates:
            if cand.exists():
                return str(cand)
        return None

    def is_available(self) -> bool:
        return self._find_binary() is not None

    def recognize(self, image_path: Path, output_dir: Path) -> OMRResult:
        binary = self._find_binary()
        if not binary:
            raise RuntimeError(
                "Audiveris is niet geïnstalleerd op dit systeem. "
                "Gebruik --engine homr of installeer Audiveris (Java) en zet 'audiveris' op je PATH."
            )

        output_dir.mkdir(parents=True, exist_ok=True)
        cmd = [binary, "-batch", "-export", "-output", str(output_dir), str(image_path)]

        t0 = time.perf_counter()
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=self.timeout_seconds,
            check=False,
        )
        elapsed = time.perf_counter() - t0

        candidates = list(output_dir.rglob("*.mxl")) + list(output_dir.rglob("*.musicxml"))
        if proc.returncode != 0 or not candidates:
            raise RuntimeError(
                f"Audiveris is mislukt (exit {proc.returncode}) voor {image_path.name}.\n"
                f"STDERR:\n{proc.stderr[-1500:]}"
            )

        return OMRResult(
            engine_name=self.name,
            musicxml_path=candidates[0],
            elapsed_seconds=elapsed,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
