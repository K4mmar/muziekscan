"""Standaard OMR-engine: homr (Python-native deep learning, sterk op camerafoto's)."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .base import OMREngine, OMRResult


class HomrEngine(OMREngine):
    """Wrapper rond de `homr` CLI in de actieve Python-omgeving."""

    name = "homr"

    def __init__(self, skip_title: bool = True, timeout_seconds: int = 300) -> None:
        self.skip_title = skip_title
        self.timeout_seconds = timeout_seconds

    def _find_binary(self) -> str | None:
        exe_dir = Path(sys.executable).resolve().parent
        candidates = [
            exe_dir / "homr.exe",
            exe_dir / "homr",
            exe_dir / "Scripts" / "homr.exe",
            exe_dir / "Scripts" / "homr",
        ]
        for cand in candidates:
            if cand.exists() and cand.is_file():
                return str(cand)
        return shutil.which("homr")

    def _has_python_module(self) -> bool:
        return importlib.util.find_spec("homr.main") is not None

    def is_available(self) -> bool:
        return self._find_binary() is not None or self._has_python_module()

    def recognize(self, image_path: Path, output_dir: Path) -> OMRResult:
        binary = self._find_binary()
        if binary:
            cmd = [binary]
        elif getattr(sys, "frozen", False) and self._has_python_module():
            cmd = [sys.executable, "--homr-worker"]
        elif self._has_python_module():
            cmd = [
                sys.executable,
                "-c",
                "import sys; from homr.main import main; sys.exit(main())",
            ]
        else:
            raise RuntimeError(
                "homr is niet gevonden in de huidige Python-omgeving. "
                "Installeer met: uv pip install homr"
            )

        output_dir.mkdir(parents=True, exist_ok=True)
        # homr schrijft <stem>.musicxml naast de invoerafbeelding; kopieer invoer naar werkmap
        work_image = output_dir / image_path.name
        if work_image.resolve() != image_path.resolve():
            shutil.copy2(image_path, work_image)

        if self.skip_title:
            cmd.append("--no-title")
        cmd.append(str(work_image))

        t0 = time.perf_counter()
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=self.timeout_seconds,
            check=False,
        )
        elapsed = time.perf_counter() - t0

        expected_xml = work_image.with_suffix(".musicxml")
        if proc.returncode != 0 or not expected_xml.exists():
            raise RuntimeError(
                f"homr is mislukt (exit {proc.returncode}) voor {image_path.name}.\n"
                f"STDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-1500:]}"
            )

        return OMRResult(
            engine_name=self.name,
            musicxml_path=expected_xml,
            elapsed_seconds=elapsed,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
