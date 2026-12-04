"""End-to-end integratietest van de hele MuziekScan-pijplijn (OpenCV + homr + RapidOCR + music21)."""

from __future__ import annotations

from pathlib import Path

from muziekscan.config import PipelineConfig
from muziekscan.pipeline import run_pipeline
from tests.generate_samples import generate_all_samples


def test_full_end_to_end_pipeline_on_camera_photo(tmp_path: Path):
    samples_dir = tmp_path / "samples"
    out_dir = tmp_path / "output"
    paths = generate_all_samples(samples_dir)
    # Test op de moeilijke camerafoto (perspectief + scheefstand + kunstlichtschaduw)
    camera_photo = paths[1]

    cfg = PipelineConfig(engine="homr", enable_ocr=True, output_dir=out_dir)
    res = run_pipeline([camera_photo], config=cfg, job_name="etude_camera_test")

    assert res.mxl_path is not None and res.mxl_path.exists()
    assert res.musicxml_path is not None and res.musicxml_path.exists()
    assert res.report_path.exists()
    assert res.audit_report.total_measures >= 3
    assert res.pages[0].perspective_applied is True
