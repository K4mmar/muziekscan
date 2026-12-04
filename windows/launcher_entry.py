"""PyInstaller entrypoint voor de zelfstandige MuziekScan Windows-app."""

from __future__ import annotations

import multiprocessing

from muziekscan.desktop import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
