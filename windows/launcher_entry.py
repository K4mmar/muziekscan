"""PyInstaller entrypoint voor de zelfstandige MuziekScan Windows-app."""

from __future__ import annotations

import multiprocessing
import os
import sys
import traceback
from pathlib import Path


def _write_crash(tb: str) -> Path:
    log_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MuziekScan"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "desktop.log"
    with log_file.open("a", encoding="utf-8") as f:
        f.write(f"[CRASH]\n{tb}\n")
    return log_file


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass and hasattr(os, "add_dll_directory"):
            os.add_dll_directory(meipass)
            for sub in ("verovio.libs", "verovio", os.path.join("onnxruntime", "capi")):
                dll_dir = os.path.join(meipass, sub)
                if os.path.isdir(dll_dir):
                    os.add_dll_directory(dll_dir)
    try:
        from muziekscan.desktop import main

        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        tb = traceback.format_exc()
        log_file = _write_crash(tb)
        if sys.stderr is not None:
            sys.stderr.write(tb)
        if os.environ.get("CI", "").lower() != "true" and os.environ.get("MUZIEKSCAN_NO_DIALOG") != "1":
            try:
                import ctypes

                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"MuziekScan kon niet starten.\n\nZie logbestand:\n{log_file}\n\n{tb[-600:]}",
                    "MuziekScan Fout",
                    0x10,
                )
            except Exception:
                pass
        raise SystemExit(1)
