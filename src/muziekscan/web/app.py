"""FastAPI backend voor MuziekScan met drag-and-drop conversie en volledig remote mappenbeheer."""

from __future__ import annotations

import inspect
import io
import json
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..config import PipelineConfig, PostprocessConfig, PreprocessConfig
from ..instruments import list_musescore_instruments
from ..io_utils import IMAGE_EXTENSIONS, PDF_EXTENSIONS
from ..omr import list_engines_status
from ..pipeline import run_pipeline


STATIC_DIR = Path(__file__).parent / "static"


def _sanitize_segment(seg: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "_", seg).strip()
    if not cleaned or cleaned in {".", ".."}:
        raise HTTPException(status_code=400, detail="Ongeldige map- of bestandsnaam.")
    return cleaned


def _resolve_rel_path(root: Path, rel_path: str = "", sanitize_last: bool = False) -> Path:
    """Resolveer een relatief pad veilig binnen `root` (bescherming tegen path traversal)."""
    root_resolved = root.resolve()
    raw_parts = [p for p in rel_path.replace("\\", "/").split("/") if p not in {"", "."}]
    if any(p == ".." for p in raw_parts):
        raise HTTPException(status_code=400, detail="Ongeldig pad.")
    if sanitize_last and raw_parts:
        raw_parts[-1] = _sanitize_segment(raw_parts[-1])
    candidate = (root_resolved.joinpath(*raw_parts)).resolve() if raw_parts else root_resolved
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise HTTPException(status_code=400, detail="Pad valt buiten de toegestane map.")
    return candidate


def _rel_posix(root: Path, target: Path) -> str:
    rel = target.resolve().relative_to(root.resolve())
    return "" if str(rel) == "." else rel.as_posix()


def _list_directory(root: Path, folder_kind: str, rel_subpath: str = "") -> dict:
    root.mkdir(parents=True, exist_ok=True)
    target_dir = _resolve_rel_path(root, rel_subpath)
    if not target_dir.exists() or not target_dir.is_dir():
        raise HTTPException(status_code=404, detail="Map niet gevonden.")

    current_rel = _rel_posix(root, target_dir)
    folders = []
    files = []

    entries = sorted(
        target_dir.iterdir(),
        key=lambda p: (not p.is_dir(), p.name.lower()),
    )
    for p in entries:
        stat = p.stat()
        rel = _rel_posix(root, p)
        if p.is_dir():
            try:
                child_count = sum(1 for _ in p.iterdir())
            except OSError:
                child_count = 0
            folders.append(
                {
                    "name": p.name,
                    "path": rel,
                    "type": "dir",
                    "item_count": child_count,
                    "modified_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    "zip_url": f"/api/folders/{folder_kind}/zip?path={quote(rel)}",
                }
            )
        elif p.is_file():
            files.append(
                {
                    "name": p.name,
                    "path": rel,
                    "type": "file",
                    "size_bytes": stat.st_size,
                    "modified_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    "ext": p.suffix.lower(),
                    "download_url": f"/api/files/{folder_kind}/{quote(rel)}",
                }
            )

    return {
        "root": str(root.resolve()),
        "current_path": current_rel,
        "folders": folders,
        "files": files,
    }


def _get_local_ips() -> list[str]:
    ips: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip:
                ips.append(ip)
    except Exception:
        pass
    return ips


class ConvertFromSamplesRequest(BaseModel):
    filenames: list[str]
    job_name: str | None = None
    target_subdir: str = ""
    engine: Literal["auto", "homr", "audiveris", "oemer"] = "auto"
    mode: Literal["conservative", "mark_only", "aggressive"] = "conservative"
    cue_mode: Literal["cue", "play", "remove"] = "cue"
    instrument_id: str | None = None
    enable_ocr: bool = True
    split_songs: bool = True


class MkdirRequest(BaseModel):
    path: str


class RenameRequest(BaseModel):
    old_path: str
    new_path: str


def create_app(
    samples_dir: Path | None = None,
    output_dir: Path | None = None,
) -> FastAPI:
    samples_root = Path(samples_dir or os.environ.get("MUZIEKSCAN_SAMPLES_DIR", "samples")).resolve()
    output_root = Path(output_dir or os.environ.get("MUZIEKSCAN_OUTPUT_DIR", "output")).resolve()
    samples_root.mkdir(parents=True, exist_ok=True)
    output_root.mkdir(parents=True, exist_ok=True)

    def _get_root(kind: str) -> Path:
        if kind == "samples":
            return samples_root
        if kind == "output":
            return output_root
        raise HTTPException(status_code=404, detail="Onbekende map-categorie (kies samples of output).")

    fastapi_kwargs: dict = {"title": "MuziekScan", "version": "0.1.0"}
    if "telemetry" in inspect.signature(FastAPI.__init__).parameters:
        fastapi_kwargs["telemetry"] = {
            "tracing": False,
            "metrics": False,
            "logs": False,
            "operation_spans": False,
            "auto_configure": False,
        }
    app = FastAPI(**fastapi_kwargs)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    jobs: dict[str, dict] = {}
    jobs_lock = threading.Lock()

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        html_path = STATIC_DIR / "index.html"
        return HTMLResponse(html_path.read_text(encoding="utf-8"))

    @app.get("/api/status")
    def status() -> dict:
        return {
            "engines": list_engines_status(),
            "samples_dir": str(samples_root),
            "output_dir": str(output_root),
            "local_ips": _get_local_ips(),
        }

    @app.get("/api/instruments")
    def instruments_list() -> dict:
        return {"instruments": list_musescore_instruments()}

    def _hydrate_saved_report(report_path: Path) -> dict:
        data = json.loads(report_path.read_text(encoding="utf-8"))
        mxl_raw = data.get("mxl_path")
        xml_raw = data.get("musicxml_path")
        mxl_p = Path(mxl_raw) if mxl_raw else None
        xml_p = Path(xml_raw) if xml_raw else None
        if mxl_p and not mxl_p.is_absolute():
            mxl_p = (output_root.parent / mxl_p).resolve()
        if xml_p and not xml_p.is_absolute():
            xml_p = (output_root.parent / xml_p).resolve()

        def _safe_out_url(p: Path | None) -> str | None:
            if p is None or not p.exists():
                return None
            try:
                return f"/api/files/output/{quote(_rel_posix(output_root, p))}"
            except ValueError:
                return None

        def _safe_dbg_url(raw_p: str) -> str | None:
            p = Path(raw_p)
            if not p.is_absolute():
                p = (output_root.parent / p).resolve()
            if not p.exists():
                return None
            try:
                return f"/api/debug/{quote(_rel_posix(output_root, p))}"
            except ValueError:
                return None

        data["mxl_download_url"] = _safe_out_url(mxl_p)
        data["musicxml_download_url"] = _safe_out_url(xml_p)
        data["report_download_url"] = _safe_out_url(report_path)
        data["rendered_preview_urls"] = [
            u for u in (_safe_dbg_url(rp) for rp in data.get("rendered_preview_paths", [])) if u
        ]
        for page in data.get("pages", []):
            p_urls = {}
            for k, rp in (page.get("debug_paths") or {}).items():
                u = _safe_dbg_url(rp)
                if u:
                    p_urls[k] = u
            page["preview_urls"] = p_urls
        data.setdefault("split_results", [])
        return data

    @app.get("/api/recent")
    def list_recent_conversions(limit: int = Query(default=12, ge=1, le=50)) -> dict:
        reports = sorted(
            output_root.glob("*_rapport.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:limit]
        items = []
        for rp in reports:
            try:
                raw = json.loads(rp.read_text(encoding="utf-8"))
                hm = raw.get("header_metadata") or {}
                ar = raw.get("audit_report") or {}
                stem = raw.get("job_name") or rp.name.removesuffix("_rapport.json")
                mxl_candidate = output_root / f"{stem}.mxl"
                items.append(
                    {
                        "report_file": rp.name,
                        "job_name": stem,
                        "title": hm.get("title") or stem,
                        "instrument": ar.get("detected_instrument") or hm.get("part_name") or "",
                        "total_measures": ar.get("total_measures", 0),
                        "valid_measures": ar.get("valid_measures", 0),
                        "flagged_measures": ar.get("flagged_measures", 0),
                        "cue_measures": ar.get("cue_measures", 0),
                        "elapsed_seconds": raw.get("total_elapsed_seconds", 0),
                        "modified_at": datetime.fromtimestamp(rp.stat().st_mtime).strftime("%d-%m %H:%M"),
                        "mxl_download_url": (
                            f"/api/files/output/{quote(mxl_candidate.name)}"
                            if mxl_candidate.exists()
                            else None
                        ),
                    }
                )
            except Exception:
                continue
        return {"items": items}

    @app.get("/api/recent/{report_file}")
    def get_recent_conversion(report_file: str) -> dict:
        target = _resolve_rel_path(output_root, report_file)
        if not target.exists() or not target.is_file() or not target.name.endswith("_rapport.json"):
            raise HTTPException(status_code=404, detail="Rapport niet gevonden.")
        return _hydrate_saved_report(target)

    # --- Generiek remote mappen- & bestandsbeheer voor samples/ en output/ ---

    @app.get("/api/folders/{kind}")
    def list_folder(kind: str, path: str = Query(default="")) -> dict:
        root = _get_root(kind)
        return _list_directory(root, kind, path)

    @app.post("/api/folders/{kind}/mkdir")
    def make_folder(kind: str, req: MkdirRequest) -> dict:
        root = _get_root(kind)
        target = _resolve_rel_path(root, req.path, sanitize_last=True)
        target.mkdir(parents=True, exist_ok=True)
        return {"created": _rel_posix(root, target)}

    @app.post("/api/folders/{kind}/rename")
    def rename_item(kind: str, req: RenameRequest) -> dict:
        root = _get_root(kind)
        src = _resolve_rel_path(root, req.old_path)
        dst = _resolve_rel_path(root, req.new_path, sanitize_last=True)
        if src == root:
            raise HTTPException(status_code=400, detail="De hoofdmap kan niet hernoemd worden.")
        if not src.exists():
            raise HTTPException(status_code=404, detail="Bronbestand of -map bestaat niet.")
        if dst.exists():
            raise HTTPException(status_code=409, detail="Doelnaam bestaat al.")
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        return {"old_path": _rel_posix(root, src), "new_path": _rel_posix(root, dst)}

    @app.get("/api/folders/{kind}/zip")
    def download_folder_zip(
        kind: str,
        path: str = Query(default=""),
        include_work: bool = Query(default=False),
    ) -> StreamingResponse:
        root = _get_root(kind)
        target_dir = _resolve_rel_path(root, path)
        if not target_dir.exists() or not target_dir.is_dir():
            raise HTTPException(status_code=404, detail="Map niet gevonden.")

        skip_work_dirs = (
            kind == "output"
            and not include_work
            and not target_dir.name.endswith("_work")
        )
        stored_exts = {".png", ".jpg", ".jpeg", ".webp", ".zip", ".mxl", ".pdf"}

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(target_dir.rglob("*")):
                if not item.is_file():
                    continue
                rel_parts = item.relative_to(target_dir).parts
                if skip_work_dirs and any(part.endswith("_work") for part in rel_parts[:-1]):
                    continue
                comp = (
                    zipfile.ZIP_STORED
                    if item.suffix.lower() in stored_exts
                    else zipfile.ZIP_DEFLATED
                )
                zf.write(item, arcname=item.relative_to(target_dir).as_posix(), compress_type=comp)
        buf.seek(0)
        zip_name = f"{target_dir.name or kind}.zip"
        return StreamingResponse(
            buf,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{zip_name}"',
                "Content-Length": str(buf.getbuffer().nbytes),
            },
        )

    @app.delete("/api/folders/{kind}/item")
    def delete_item(kind: str, path: str = Query(...)) -> dict:
        root = _get_root(kind)
        target = _resolve_rel_path(root, path)
        if target == root:
            raise HTTPException(status_code=400, detail="De hoofdmap kan niet verwijderd worden.")
        if not target.exists():
            raise HTTPException(status_code=404, detail="Bestand of map niet gevonden.")
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        return {"deleted": path}

    # --- Backward-compatible & subpath-ondersteunende bestand endpoints ---

    @app.get("/api/files/{kind}")
    def list_files_flat_compat(kind: str, path: str = Query(default="")) -> dict:
        root = _get_root(kind)
        data = _list_directory(root, kind, path)
        return {
            "directory": data["root"],
            "current_path": data["current_path"],
            "folders": data["folders"],
            "files": data["files"],
        }

    @app.post("/api/files/{kind}")
    async def upload_files_to_folder(
        kind: str,
        files: list[UploadFile] = File(...),
        path: str = Query(default=""),
    ) -> dict:
        root = _get_root(kind)
        target_dir = _resolve_rel_path(root, path)
        target_dir.mkdir(parents=True, exist_ok=True)

        allowed = (IMAGE_EXTENSIONS | PDF_EXTENSIONS) if kind == "samples" else None
        saved = []
        for uf in files:
            safe = _sanitize_segment(Path(uf.filename or "upload.bin").name)
            if allowed is not None and Path(safe).suffix.lower() not in allowed:
                raise HTTPException(
                    status_code=400,
                    detail=f"Niet-ondersteund bestandstype voor {safe}. Gebruik foto's of PDF.",
                )
            dest = (target_dir / safe).resolve()
            if root not in dest.parents:
                raise HTTPException(status_code=400, detail="Ongeldig doelpad.")
            with dest.open("wb") as out_f:
                shutil.copyfileobj(uf.file, out_f)
            saved.append(_rel_posix(root, dest))
        return {"uploaded": saved}

    @app.api_route("/api/files/{kind}/{rel_path:path}", methods=["GET", "HEAD"])
    def download_file_by_path(kind: str, rel_path: str) -> FileResponse:
        root = _get_root(kind)
        target = _resolve_rel_path(root, rel_path)
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="Bestand niet gevonden.")
        return FileResponse(target, filename=target.name)

    @app.delete("/api/files/{kind}/{rel_path:path}")
    def delete_file_by_path(kind: str, rel_path: str) -> dict:
        root = _get_root(kind)
        target = _resolve_rel_path(root, rel_path)
        if target == root or not target.exists():
            raise HTTPException(status_code=404, detail="Bestand niet gevonden.")
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        return {"deleted": rel_path}

    @app.get("/api/debug/{work_rel:path}")
    def get_debug_image(work_rel: str) -> FileResponse:
        target = _resolve_rel_path(output_root, work_rel)
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="Preview niet gevonden.")
        return FileResponse(target)

    # --- Conversie-endpoints ---

    def _format_pipeline_response(res) -> dict:
        data = res.to_dict()
        rel_mxl = _rel_posix(output_root, res.mxl_path) if res.mxl_path else None
        rel_xml = _rel_posix(output_root, res.musicxml_path) if res.musicxml_path else None
        rel_rep = _rel_posix(output_root, res.report_path)

        data["mxl_download_url"] = f"/api/files/output/{quote(rel_mxl)}" if rel_mxl else None
        data["musicxml_download_url"] = f"/api/files/output/{quote(rel_xml)}" if rel_xml else None
        data["report_download_url"] = f"/api/files/output/{quote(rel_rep)}"
        data["rendered_preview_urls"] = [
            f"/api/debug/{quote(_rel_posix(output_root, p))}"
            for p in res.rendered_preview_paths
        ]

        for page in data["pages"]:
            preview_urls = {}
            for key, raw_path in page.get("debug_paths", {}).items():
                rel_dbg = _rel_posix(output_root, Path(raw_path))
                preview_urls[key] = f"/api/debug/{quote(rel_dbg)}"
            page["preview_urls"] = preview_urls

        if res.split_results:
            data["split_results"] = [_format_pipeline_response(sr) for sr in res.split_results]
        else:
            data["split_results"] = []
        return data

    @app.post("/api/convert")
    async def convert_uploaded(
        files: list[UploadFile] = File(...),
        job_name: str = Form(default=""),
        samples_subdir: str = Form(default=""),
        output_subdir: str = Form(default=""),
        engine: str = Form(default="auto"),
        mode: str = Form(default="conservative"),
        cue_mode: str = Form(default="cue"),
        instrument_id: str = Form(default=""),
        enable_ocr: bool = Form(default=True),
        split_songs: bool = Form(default=True),
        save_to_samples: bool = Form(default=True),
    ) -> dict:
        if not files:
            raise HTTPException(status_code=400, detail="Upload minimaal één foto of PDF.")

        allowed = IMAGE_EXTENSIONS | PDF_EXTENSIONS
        saved_paths: list[Path] = []
        tmp_dir: Path | None = None

        try:
            target_samples_dir = (
                _resolve_rel_path(samples_root, samples_subdir)
                if save_to_samples
                else None
            )
            if target_samples_dir is not None:
                target_samples_dir.mkdir(parents=True, exist_ok=True)
            else:
                tmp_dir = Path(tempfile.mkdtemp(prefix="muziekscan_upload_"))

            target_output_dir = _resolve_rel_path(output_root, output_subdir)
            target_output_dir.mkdir(parents=True, exist_ok=True)

            for uf in files:
                safe = _sanitize_segment(Path(uf.filename or "pagina.jpg").name)
                if Path(safe).suffix.lower() not in allowed:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Niet-ondersteund bestandstype: {safe}",
                    )
                dest = (
                    (target_samples_dir / safe).resolve()
                    if target_samples_dir is not None
                    else (tmp_dir / safe)
                )
                with dest.open("wb") as out_f:
                    shutil.copyfileobj(uf.file, out_f)
                saved_paths.append(dest)

            cfg = PipelineConfig(
                engine=engine,  # type: ignore[arg-type]
                enable_ocr=enable_ocr,
                split_songs=split_songs,
                output_dir=target_output_dir,
                preprocess=PreprocessConfig(save_debug_images=True),
                postprocess=PostprocessConfig(
                    mode=mode,  # type: ignore[arg-type]
                    cue_mode=cue_mode,  # type: ignore[arg-type]
                    instrument_id=instrument_id.strip() or None,
                ),
            )
            res = run_pipeline(
                saved_paths,
                config=cfg,
                job_name=job_name.strip() or None,
            )
            return _format_pipeline_response(res)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        finally:
            if tmp_dir and tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)

    @app.post("/api/convert-from-samples")
    def convert_from_samples(req: ConvertFromSamplesRequest) -> dict:
        if not req.filenames:
            raise HTTPException(status_code=400, detail="Kies minimaal één bestand uit samples/.")
        paths = []
        for fn in req.filenames:
            p = _resolve_rel_path(samples_root, fn)
            if not p.exists() or not p.is_file():
                raise HTTPException(status_code=404, detail=f"Bestand niet gevonden in samples/: {fn}")
            paths.append(p)

        target_output_dir = _resolve_rel_path(output_root, req.target_subdir)
        target_output_dir.mkdir(parents=True, exist_ok=True)

        cfg = PipelineConfig(
            engine=req.engine,
            enable_ocr=req.enable_ocr,
            split_songs=req.split_songs,
            output_dir=target_output_dir,
            preprocess=PreprocessConfig(save_debug_images=True),
            postprocess=PostprocessConfig(
                mode=req.mode,
                cue_mode=req.cue_mode,
                instrument_id=(req.instrument_id or "").strip() or None,
            ),
        )
        try:
            res = run_pipeline(paths, config=cfg, job_name=req.job_name or None)
            return _format_pipeline_response(res)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    # --- Asynchrone background-jobs (voorkomt Cloudflare 100s timeouts bij grote/gesplitste PDF's) ---

    def _start_bg_job(
        saved_paths: list[Path],
        cfg: PipelineConfig,
        job_name: str | None,
        cleanup_dir: Path | None = None,
    ) -> str:
        job_id = uuid.uuid4().hex[:12]
        with jobs_lock:
            jobs[job_id] = {
                "job_id": job_id,
                "status": "running",
                "started_at": time.time(),
                "result": None,
                "error": None,
            }

        def _worker() -> None:
            try:
                res = run_pipeline(saved_paths, config=cfg, job_name=job_name)
                formatted = _format_pipeline_response(res)
                with jobs_lock:
                    jobs[job_id]["status"] = "done"
                    jobs[job_id]["result"] = formatted
            except Exception as exc:
                with jobs_lock:
                    jobs[job_id]["status"] = "error"
                    jobs[job_id]["error"] = str(exc)
            finally:
                if cleanup_dir and cleanup_dir.exists():
                    shutil.rmtree(cleanup_dir, ignore_errors=True)

        threading.Thread(target=_worker, daemon=True).start()
        return job_id

    @app.get("/api/jobs/{job_id}")
    def get_job_status(job_id: str) -> dict:
        with jobs_lock:
            job = jobs.get(job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="Taak niet gevonden.")
            return {
                "job_id": job["job_id"],
                "status": job["status"],
                "elapsed_seconds": round(time.time() - job["started_at"], 1),
                "result": job["result"],
                "error": job["error"],
            }

    @app.post("/api/jobs/convert")
    async def start_convert_uploaded_job(
        files: list[UploadFile] = File(...),
        job_name: str = Form(default=""),
        samples_subdir: str = Form(default=""),
        output_subdir: str = Form(default=""),
        engine: str = Form(default="auto"),
        mode: str = Form(default="conservative"),
        cue_mode: str = Form(default="cue"),
        instrument_id: str = Form(default=""),
        enable_ocr: bool = Form(default=True),
        split_songs: bool = Form(default=True),
        save_to_samples: bool = Form(default=True),
    ) -> dict:
        if not files:
            raise HTTPException(status_code=400, detail="Upload minimaal één foto of PDF.")

        allowed = IMAGE_EXTENSIONS | PDF_EXTENSIONS
        saved_paths: list[Path] = []
        tmp_dir: Path | None = None

        target_samples_dir = (
            _resolve_rel_path(samples_root, samples_subdir) if save_to_samples else None
        )
        if target_samples_dir is not None:
            target_samples_dir.mkdir(parents=True, exist_ok=True)
        else:
            tmp_dir = Path(tempfile.mkdtemp(prefix="muziekscan_upload_"))

        target_output_dir = _resolve_rel_path(output_root, output_subdir)
        target_output_dir.mkdir(parents=True, exist_ok=True)

        for uf in files:
            safe = _sanitize_segment(Path(uf.filename or "pagina.jpg").name)
            if Path(safe).suffix.lower() not in allowed:
                raise HTTPException(status_code=400, detail=f"Niet-ondersteund bestandstype: {safe}")
            dest = (
                (target_samples_dir / safe).resolve()
                if target_samples_dir is not None
                else (tmp_dir / safe)
            )
            with dest.open("wb") as out_f:
                shutil.copyfileobj(uf.file, out_f)
            saved_paths.append(dest)

        cfg = PipelineConfig(
            engine=engine,  # type: ignore[arg-type]
            enable_ocr=enable_ocr,
            split_songs=split_songs,
            output_dir=target_output_dir,
            preprocess=PreprocessConfig(save_debug_images=True),
            postprocess=PostprocessConfig(
                mode=mode,  # type: ignore[arg-type]
                cue_mode=cue_mode,  # type: ignore[arg-type]
                instrument_id=instrument_id.strip() or None,
            ),
        )
        job_id = _start_bg_job(saved_paths, cfg, job_name.strip() or None, cleanup_dir=tmp_dir)
        return {"job_id": job_id, "status": "running"}

    @app.post("/api/jobs/convert-from-samples")
    def start_convert_from_samples_job(req: ConvertFromSamplesRequest) -> dict:
        if not req.filenames:
            raise HTTPException(status_code=400, detail="Kies minimaal één bestand uit samples/.")
        paths = []
        for fn in req.filenames:
            p = _resolve_rel_path(samples_root, fn)
            if not p.exists() or not p.is_file():
                raise HTTPException(status_code=404, detail=f"Bestand niet gevonden in samples/: {fn}")
            paths.append(p)

        target_output_dir = _resolve_rel_path(output_root, req.target_subdir)
        target_output_dir.mkdir(parents=True, exist_ok=True)

        cfg = PipelineConfig(
            engine=req.engine,
            enable_ocr=req.enable_ocr,
            split_songs=req.split_songs,
            output_dir=target_output_dir,
            preprocess=PreprocessConfig(save_debug_images=True),
            postprocess=PostprocessConfig(
                mode=req.mode,
                cue_mode=req.cue_mode,
                instrument_id=(req.instrument_id or "").strip() or None,
            ),
        )
        job_id = _start_bg_job(paths, cfg, req.job_name or None)
        return {"job_id": job_id, "status": "running"}

    return app


app = create_app()
