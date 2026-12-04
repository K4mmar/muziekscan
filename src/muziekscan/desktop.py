"""Zelfstandige Windows/Desktop-app launcher voor MuziekScan (native pywebview of eigen Edge-appvenster)."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

from .config import PipelineConfig


def _find_free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def _default_app_dirs() -> tuple[Path, Path]:
    if getattr(sys, "frozen", False):
        docs = Path.home() / "Documents"
        base = (docs if docs.exists() else Path.home()) / "MuziekScan"
    else:
        base = Path.cwd()
    samples = base / "samples"
    output = base / "output"
    samples.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    return samples, output


def _wait_for_server(url: str, server_error: list[str], timeout_s: float = 25.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if server_error:
            return False
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def _find_edge_binary() -> str | None:
    found = shutil.which("msedge")
    if found:
        return found
    for cand in (
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ):
        if cand.exists():
            return str(cand)
    return None


def _log(msg: str) -> None:
    try:
        log_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MuziekScan"
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / "desktop.log").open("a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
    except Exception:
        pass
    try:
        if sys.stdout is not None:
            print(msg, flush=True)
    except Exception:
        pass


def launch_desktop(
    samples_dir: Path | None = None,
    output_dir: Path | None = None,
    width: int = 1260,
    height: int = 860,
) -> int:
    """Start de lokale server op een vrije poort en open MuziekScan in een native desktopvenster."""
    _ensure_std_streams()
    import uvicorn
    from .web.app import create_app

    default_samples, default_output = _default_app_dirs()
    s_dir = samples_dir or default_samples
    o_dir = output_dir or default_output

    host = "127.0.0.1"
    port = _find_free_port(host)
    url = f"http://{host}:{port}"

    _log(f"MuziekScan server starten op {url} (samples={s_dir}, output={o_dir})")
    app = create_app(samples_dir=s_dir, output_dir=o_dir)
    config = uvicorn.Config(app, host=host, port=port, log_config=None)
    server = uvicorn.Server(config)

    server_error: list[str] = []

    def _run_server() -> None:
        try:
            server.run()
        except Exception:
            server_error.append(traceback.format_exc())

    server_thread = threading.Thread(target=_run_server, daemon=True)
    server_thread.start()

    if not _wait_for_server(f"{url}/api/status", server_error, timeout_s=25.0):
        detail = server_error[0] if server_error else "Timeout na 25 seconden."
        raise RuntimeError(f"Lokale MuziekScan-server kon niet starten:\n{detail}")

    _log(f"Server actief op {url}")

    try:
        import webview  # type: ignore[import-not-found]
        from urllib.parse import unquote, urlparse

        if hasattr(webview, "settings") and isinstance(webview.settings, dict):
            webview.settings["ALLOW_DOWNLOADS"] = True

        downloads_dir = Path.home() / "Downloads"
        initial_dir = str(downloads_dir if downloads_dir.exists() else o_dir)

        class DesktopBridge:
            def __init__(self) -> None:
                self._window = None

            def save_file(self, url_path: str, suggested_name: str = "") -> dict:
                if self._window is None:
                    return {"saved": False, "error": "Venster nog niet gereed."}
                full_url = url_path if url_path.startswith("http") else f"{url}{url_path}"
                parsed_name = unquote(Path(urlparse(full_url).path).name)
                req = urllib.request.Request(full_url, method="GET")
                with urllib.request.urlopen(req, timeout=60) as resp:
                    cd = resp.headers.get("Content-Disposition", "")
                    cd_name = ""
                    if "filename=" in cd:
                        cd_name = cd.split("filename=", 1)[1].split(";", 1)[0].strip().strip('"')
                    fname = suggested_name.strip() or cd_name or parsed_name or "muziekscan_export"
                    payload = resp.read()

                save_dialog = (
                    getattr(getattr(webview, "FileDialog", None), "SAVE", None)
                    or getattr(webview, "SAVE_DIALOG", 30)
                )
                picked = self._window.create_file_dialog(
                    save_dialog,
                    directory=initial_dir,
                    save_filename=fname,
                )
                if not picked:
                    return {"saved": False, "cancelled": True}
                dest_str = picked[0] if isinstance(picked, (list, tuple)) else str(picked)
                dest = Path(dest_str)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(payload)
                return {"saved": True, "path": str(dest)}

            def open_output_folder(self) -> dict:
                target = str(o_dir)
                if hasattr(os, "startfile"):
                    os.startfile(target)  # type: ignore[attr-defined]
                return {"opened": True, "path": target}

        bridge = DesktopBridge()
        _log("Native pywebview-venster openen (ALLOW_DOWNLOADS=True)...")
        bridge._window = webview.create_window(
            "MuziekScan",
            url,
            width=width,
            height=height,
            min_size=(880, 620),
            resizable=True,
            js_api=bridge,
        )
        webview.start()
        _log("pywebview-venster gesloten.")
    except Exception as exc:
        _log(f"pywebview niet beschikbaar ({exc}); schakel over op Edge app-venster.")
        edge = _find_edge_binary()
        if edge:
            # Eigen user-data-dir zorgt dat Edge een eigen proces blijft en niet direct terugkeert!
            profile_dir = (
                Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
                / "MuziekScan"
                / "edge_profile"
            )
            profile_dir.mkdir(parents=True, exist_ok=True)
            _log(f"Edge app-venster openen: {edge}")
            proc = subprocess.Popen(
                [
                    edge,
                    f"--app={url}",
                    f"--window-size={width},{height}",
                    f"--user-data-dir={profile_dir}",
                    "--no-first-run",
                ]
            )
            proc.wait()
        else:
            _log(f"Openen in standaardbrowser: {url}")
            webbrowser.open(url)
            try:
                while server_thread.is_alive():
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
    finally:
        server.should_exit = True

    return 0


def _ensure_std_streams() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _run_smoke_test() -> int:
    _ensure_std_streams()
    import pypdfium2
    import verovio
    from rapidocr_onnxruntime import RapidOCR

    from .omr.homr_engine import HomrEngine
    from .web.app import STATIC_DIR, create_app

    assert (STATIC_DIR / "index.html").is_file(), f"Missing index.html in {STATIC_DIR}"
    assert HomrEngine().is_available(), "HomrEngine is not available in frozen bundle"
    app = create_app()
    assert app is not None
    assert pypdfium2 is not None and verovio is not None and RapidOCR is not None
    _log("SMOKE_OK")
    return 0


def main(argv: list[str] | None = None) -> int:
    import argparse
    import multiprocessing

    multiprocessing.freeze_support()
    args = list(sys.argv[1:] if argv is None else argv)

    # Verborgen worker-entrypoint zodat een gebundelde MuziekScan.exe zelf `homr` kan draaien
    if args and args[0] == "--homr-worker":
        _ensure_std_streams()
        sys.argv = ["homr", *args[1:]]
        from homr.main import main as homr_main

        return int(homr_main() or 0)

    if args and args[0] == "--smoke-test":
        return _run_smoke_test()

    parser = argparse.ArgumentParser(description="MuziekScan Desktop App")
    parser.add_argument("--samples-dir", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    ns = parser.parse_args(args)
    try:
        return launch_desktop(samples_dir=ns.samples_dir, output_dir=ns.output_dir)
    except Exception:
        tb = traceback.format_exc()
        _log(f"FATALE FOUT:\n{tb}")
        log_path = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MuziekScan" / "desktop.log"
        if os.environ.get("CI", "").lower() != "true" and os.environ.get("MUZIEKSCAN_NO_DIALOG") != "1":
            try:
                import ctypes

                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"MuziekScan kon niet starten.\n\nZie logbestand:\n{log_path}\n\n{tb[-600:]}",
                    "MuziekScan Fout",
                    0x10,
                )
            except Exception:
                pass
        raise


if __name__ == "__main__":
    raise SystemExit(main())
