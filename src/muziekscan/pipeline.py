"""Hoofdpijplijn: foto's/PDF -> OpenCV -> OMR (homr + Audiveris consensus) + OCR -> music21 -> MuseScore (.mxl) + Verovio preview."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import cv2

from .config import PipelineConfig
from .io_utils import load_inputs
from .ocr import HeaderMetadata, extract_header_metadata, extract_page_annotations
from .omr import AudiverisEngine, get_omr_engine
from .omr.consensus import ConsensusStats, merge_homr_with_audiveris
from .postprocess import AuditReport, export_score, merge_page_musicxmls, postprocess_score
from .preprocess import PreprocessResult, preprocess_page
from .render_preview import render_musicxml_preview_pngs
from .splitter import detect_songs_on_page


@dataclass
class PageReport:
    """Samenvatting van één verwerkte pagina."""

    page_index: int
    source_name: str
    source_page_number: int
    perspective_applied: bool
    skew_angle_deg: float
    dewarp_applied: bool
    dewarp_max_shift_px: float
    omr_elapsed_seconds: float
    debug_paths: dict[str, str] = field(default_factory=dict)


@dataclass
class PipelineResult:
    """Eindresultaat van een volledige MuziekScan-conversie."""

    job_name: str
    engine_name: str
    total_elapsed_seconds: float
    mxl_path: Path | None
    musicxml_path: Path | None
    report_path: Path
    work_dir: Path
    header_metadata: HeaderMetadata
    audit_report: AuditReport
    pages: list[PageReport]
    rendered_preview_paths: list[Path] = field(default_factory=list)
    consensus_stats: dict = field(default_factory=dict)
    split_results: list["PipelineResult"] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "job_name": self.job_name,
            "engine_name": self.engine_name,
            "total_elapsed_seconds": round(self.total_elapsed_seconds, 2),
            "mxl_path": str(self.mxl_path) if self.mxl_path else None,
            "musicxml_path": str(self.musicxml_path) if self.musicxml_path else None,
            "report_path": str(self.report_path),
            "rendered_preview_paths": [str(p) for p in self.rendered_preview_paths],
            "consensus_stats": self.consensus_stats,
            "split_results": [sr.to_dict() for sr in self.split_results],
            "header_metadata": {
                "title": self.header_metadata.title,
                "composer": self.header_metadata.composer,
                "arranger": self.header_metadata.arranger,
                "part_name": self.header_metadata.part_name,
                "tempo_text": self.header_metadata.tempo_text,
                "tempo_bpm": self.header_metadata.tempo_bpm,
                "cue_labels": self.header_metadata.cue_labels,
                "raw_lines": self.header_metadata.raw_lines,
            },
            "audit_report": self.audit_report.to_dict(),
            "pages": [
                {
                    "page_index": p.page_index,
                    "source_name": p.source_name,
                    "source_page_number": p.source_page_number,
                    "perspective_applied": p.perspective_applied,
                    "skew_angle_deg": round(p.skew_angle_deg, 2),
                    "dewarp_applied": p.dewarp_applied,
                    "dewarp_max_shift_px": round(p.dewarp_max_shift_px, 2),
                    "omr_elapsed_seconds": round(p.omr_elapsed_seconds, 2),
                    "debug_paths": p.debug_paths,
                }
                for p in self.pages
            ],
        }


def _safe_stem(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_.")
    return cleaned or "muziekstuk"


def _run_loaded_pages(
    loaded_pages,
    cfg: PipelineConfig,
    stem: str,
    override_title: str | None = None,
) -> PipelineResult:
    """Verwerk een lijst reeds ingeladen pagina's tot één MuseScore-bestand."""
    t_start = time.perf_counter()
    out_root = Path(cfg.output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    work_dir = out_root / f"{stem}_work"
    debug_dir = work_dir / "debug"
    omr_dir = work_dir / "omr"
    preview_dir = work_dir / "preview"
    work_dir.mkdir(parents=True, exist_ok=True)

    # 2. OMR-engine(s) klaarzetten
    use_dual_consensus = cfg.engine == "auto"
    primary_engine_name = "homr" if use_dual_consensus else cfg.engine
    engine = get_omr_engine(primary_engine_name)
    if not engine.is_available():
        raise RuntimeError(
            f"OMR-engine '{primary_engine_name}' is niet beschikbaar. Controleer de installatie."
        )

    audiveris_engine = AudiverisEngine() if use_dual_consensus else None
    audiveris_ready = bool(audiveris_engine and audiveris_engine.is_available())
    effective_engine_label = (
        "auto (homr + audiveris)" if (use_dual_consensus and audiveris_ready) else engine.name
    )

    page_reports: list[PageReport] = []
    raw_xml_paths: list[Path] = []
    audiveris_xml_paths: list[Path | None] = []
    header_meta = HeaderMetadata(title=override_title) if override_title else HeaderMetadata()

    for page in loaded_pages:
        page_tag = f"page_{page.page_index + 1:02d}"

        # 3. OpenCV voorbewerking
        prep: PreprocessResult = preprocess_page(
            page.image_bgr,
            config=cfg.preprocess,
            debug_dir=debug_dir if cfg.preprocess.save_debug_images else None,
            page_tag=page_tag,
        )

        # 4. Lokale OCR op de kop van pagina 1 + cue-labels & sectiekoppen op de pagina
        if cfg.enable_ocr:
            if page.page_index == 0 and not override_title:
                try:
                    header_meta = extract_header_metadata(prep.header_crop)
                except Exception:
                    header_meta = HeaderMetadata()
            try:
                anns = extract_page_annotations(prep.normalized_gray)
                header_meta.page_annotations.extend(anns)
                for ann in anns:
                    if ann.kind == "cue_label" and ann.text not in header_meta.cue_labels:
                        header_meta.cue_labels.append(ann.text)
            except Exception:
                pass

        # Sla de opgeschoonde afbeelding op voor OMR
        omr_input_path = omr_dir / f"{page_tag}_clean.png"
        omr_dir.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(omr_input_path), prep.omr_image)

        # 5. Primaire OMR uitvoeren
        omr_res = engine.recognize(omr_input_path, omr_dir / page_tag)
        raw_xml_paths.append(omr_res.musicxml_path)
        omr_elapsed = omr_res.elapsed_seconds

        # 5b. Optioneel: Audiveris als secundaire consensus-engine draaien (in 'auto' modus)
        aud_xml: Path | None = None
        if audiveris_ready and audiveris_engine is not None:
            try:
                aud_res = audiveris_engine.recognize(omr_input_path, omr_dir / f"{page_tag}_audiveris")
                aud_xml = aud_res.musicxml_path
                omr_elapsed += aud_res.elapsed_seconds
            except Exception:
                aud_xml = None
        audiveris_xml_paths.append(aud_xml)

        page_reports.append(
            PageReport(
                page_index=page.page_index,
                source_name=page.source_path.name,
                source_page_number=page.source_page_number,
                perspective_applied=prep.perspective_applied,
                skew_angle_deg=prep.skew_angle_deg,
                dewarp_applied=prep.dewarp_applied,
                dewarp_max_shift_px=prep.dewarp_max_shift_px,
                omr_elapsed_seconds=omr_elapsed,
                debug_paths={k: str(v) for k, v in prep.debug_paths.items()},
            )
        )

    # 6. Samenvoegen + optioneel Dual-Engine Consensus + music21 nacontrole
    merged_score, measure_to_page = merge_page_musicxmls(raw_xml_paths)

    consensus_summary = {
        "enabled": use_dual_consensus and audiveris_ready,
        "measures_replaced": 0,
        "wedges_enriched": 0,
        "fermatas_enriched": 0,
        "notes": [],
    }
    if use_dual_consensus and audiveris_ready:
        valid_aud_paths = [p for p in audiveris_xml_paths if p is not None]
        if len(valid_aud_paths) == 1 and len(raw_xml_paths) == 1:
            merged_score, c_stats = merge_homr_with_audiveris(
                merged_score,
                valid_aud_paths[0],
                beat_tolerance=cfg.postprocess.beat_tolerance,
            )
            consensus_summary["measures_replaced"] = c_stats.measures_replaced_from_secondary
            consensus_summary["wedges_enriched"] = c_stats.wedges_enriched
            consensus_summary["fermatas_enriched"] = c_stats.fermatas_enriched
            consensus_summary["notes"] = c_stats.notes

    checked_score, audit_report = postprocess_score(
        merged_score,
        measure_to_page=measure_to_page,
        header_metadata=header_meta,
        config=cfg.postprocess,
    )

    # 7. Exporteren naar .mxl en .musicxml direct in output_dir
    exported = export_score(
        checked_score,
        output_dir=out_root,
        stem=stem,
        export_mxl=cfg.export_mxl,
        export_musicxml=cfg.export_musicxml,
    )

    # 8. Visuele MuseScore-preview renderen met Verovio
    rendered_previews: list[Path] = []
    if exported.get("musicxml") is not None:
        try:
            rendered_previews = render_musicxml_preview_pngs(
                exported["musicxml"], preview_dir, max_pages=4
            )
        except Exception:
            rendered_previews = []

    total_elapsed = time.perf_counter() - t_start
    report_path = out_root / f"{stem}_rapport.json"

    result = PipelineResult(
        job_name=stem,
        engine_name=effective_engine_label,
        total_elapsed_seconds=total_elapsed,
        mxl_path=exported.get("mxl"),
        musicxml_path=exported.get("musicxml"),
        report_path=report_path,
        work_dir=work_dir,
        header_metadata=header_meta,
        audit_report=audit_report,
        pages=page_reports,
        rendered_preview_paths=rendered_previews,
        consensus_stats=consensus_summary,
    )

    report_path.write_text(
        json.dumps(result.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return result


def run_pipeline(
    input_paths: Sequence[Path],
    config: PipelineConfig | None = None,
    job_name: str | None = None,
) -> PipelineResult:
    """Draai de complete MuziekScan-pijplijn op één of meerdere foto's/PDF's.

    Als `config.split_songs` aan staat en een pagina meerdere losse nummers bevat,
    wordt elk nummer afzonderlijk rechtgezet, herkend en geëxporteerd naar zijn eigen .mxl.
    """
    from dataclasses import replace

    from .io_utils import LoadedPage

    t_all = time.perf_counter()
    cfg = config or PipelineConfig()
    paths = [Path(p) for p in input_paths]
    if not paths:
        raise ValueError("Geef minimaal één invoerbestand op.")

    stem = _safe_stem(job_name or paths[0].stem)
    loaded_pages = load_inputs(paths, pdf_dpi=cfg.pdf_dpi)

    # Controleer bij enkelpagina-invoer of er meerdere losse nummers op de pagina staan
    if cfg.split_songs and len(loaded_pages) == 1:
        detected_songs = detect_songs_on_page(loaded_pages[0].image_bgr)
        if len(detected_songs) >= 2:
            sub_results: list[PipelineResult] = []
            sub_prep_cfg = replace(cfg.preprocess, enable_perspective_correction=False)
            sub_cfg = replace(cfg, split_songs=False, preprocess=sub_prep_cfg)

            for song in detected_songs:
                song_stem = _safe_stem(song.title)
                sub_page = LoadedPage(
                    page_index=0,
                    source_path=loaded_pages[0].source_path,
                    source_page_number=loaded_pages[0].source_page_number,
                    image_bgr=song.crop_bgr,
                )
                sub_res = _run_loaded_pages(
                    [sub_page],
                    cfg=sub_cfg,
                    stem=song_stem,
                    override_title=song.title,
                )
                sub_results.append(sub_res)

            # Maak een ondiepe kopie zodat sub_results[0].split_results leeg blijft (geen oneindige recursie!)
            primary = replace(
                sub_results[0],
                split_results=sub_results,
                total_elapsed_seconds=time.perf_counter() - t_all,
            )
            return primary

    return _run_loaded_pages(loaded_pages, cfg=cfg, stem=stem)
