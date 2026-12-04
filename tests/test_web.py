"""Tests voor de FastAPI webapp en remote mappenbeheer (samples/ en output/)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from muziekscan.web.app import create_app


def test_remote_samples_and_output_folder_management(tmp_path: Path):
    samples_dir = tmp_path / "samples"
    output_dir = tmp_path / "output"
    app = create_app(samples_dir=samples_dir, output_dir=output_dir)
    client = TestClient(app)

    # Status & MuseScore instrumenten-endpoint
    st = client.get("/api/status")
    assert st.status_code == 200
    assert st.json()["engines"]["homr"] is True
    inst_resp = client.get("/api/instruments")
    assert inst_resp.status_code == 200
    insts = inst_resp.json()["instruments"]
    assert any(i["id"] == "alto-saxophone" and i["sound_id"] == "wind.reed.saxophone.alto" for i in insts)

    # Maak submap aan in samples/
    mk = client.post("/api/folders/samples/mkdir", json={"path": "trompet/marsen"})
    assert mk.status_code == 200
    assert mk.json()["created"] == "trompet/marsen"

    # Upload een foto direct in de submap
    resp = client.post(
        "/api/files/samples?path=trompet/marsen",
        files=[("files", ("test_blad.png", b"\x89PNG\r\n\x1a\nfake", "image/png"))],
    )
    assert resp.status_code == 200
    assert "trompet/marsen/test_blad.png" in resp.json()["uploaded"]

    # Lijst submap op en download bestand weer terug
    lst = client.get("/api/folders/samples?path=trompet/marsen").json()
    assert any(f["name"] == "test_blad.png" for f in lst["files"])
    dl = client.get("/api/files/samples/trompet/marsen/test_blad.png")
    assert dl.status_code == 200
    assert dl.content.startswith(b"\x89PNG")

    # Hernoem/verplaats bestand binnen samples/
    ren = client.post(
        "/api/folders/samples/rename",
        json={"old_path": "trompet/marsen/test_blad.png", "new_path": "trompet/test_hernoemd.png"},
    )
    assert ren.status_code == 200
    assert (samples_dir / "trompet" / "test_hernoemd.png").exists()

    # Download hele map als ZIP
    zp = client.get("/api/folders/samples/zip?path=trompet")
    assert zp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zp.content)) as zf:
        assert "test_hernoemd.png" in zf.namelist()

    # Simuleer een .mxl in output/submap en haal die remote op
    (output_dir / "concert").mkdir(parents=True)
    (output_dir / "concert" / "stuk.mxl").write_bytes(b"PK\x03\x04fake-mxl")
    out_lst = client.get("/api/folders/output?path=concert").json()
    assert any(f["name"] == "stuk.mxl" for f in out_lst["files"])
    dl_out = client.get("/api/files/output/concert/stuk.mxl")
    assert dl_out.status_code == 200
    assert dl_out.content == b"PK\x03\x04fake-mxl"

    # Verwijder hele map remote
    assert client.delete("/api/folders/samples/item?path=trompet").status_code == 200
    assert not (samples_dir / "trompet").exists()


def test_homr_windows_exe_detection(tmp_path: Path, monkeypatch):
    from muziekscan.omr.homr_engine import HomrEngine

    scripts_dir = tmp_path / ".venv" / "Scripts"
    scripts_dir.mkdir(parents=True)
    fake_py = scripts_dir / "python.exe"
    fake_homr = scripts_dir / "homr.exe"
    fake_py.write_text("", encoding="utf-8")
    fake_homr.write_text("", encoding="utf-8")

    monkeypatch.setattr("muziekscan.omr.homr_engine.sys.executable", str(fake_py))
    monkeypatch.setattr("muziekscan.omr.homr_engine.shutil.which", lambda _: None)

    eng = HomrEngine()
    assert eng._find_binary() == str(fake_homr)
    assert eng.is_available() is True


def test_frozen_app_dirs_and_homr_worker(tmp_path: Path, monkeypatch):
    from muziekscan import desktop
    from muziekscan.omr.homr_engine import HomrEngine

    fake_home = tmp_path / "userhome"
    (fake_home / "Documents").mkdir(parents=True)
    monkeypatch.setattr("muziekscan.desktop.Path.home", lambda: fake_home)
    monkeypatch.setattr("muziekscan.desktop.sys.frozen", True, raising=False)

    s_dir, o_dir = desktop._default_app_dirs()
    assert s_dir == fake_home / "Documents" / "MuziekScan" / "samples"
    assert o_dir == fake_home / "Documents" / "MuziekScan" / "output"
    assert s_dir.is_dir() and o_dir.is_dir()

    monkeypatch.setattr("muziekscan.omr.homr_engine.sys.executable", "C:/MuziekScan/MuziekScan.exe")
    monkeypatch.setattr("muziekscan.omr.homr_engine.sys.frozen", True, raising=False)
    monkeypatch.setattr("muziekscan.omr.homr_engine.shutil.which", lambda _: None)
    eng = HomrEngine()
    assert eng.is_available() is True
