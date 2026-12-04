"""Command-line interface voor MuziekScan (convert, benchmark, web)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import PipelineConfig, PostprocessConfig, PreprocessConfig
from .instruments import list_musescore_instruments
from .io_utils import IMAGE_EXTENSIONS, PDF_EXTENSIONS
from .omr import list_engines_status
from .pipeline import run_pipeline


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="muziekscan",
        description="Zet foto's of PDF's van bladmuziek om naar MuseScore (.mxl / .musicxml).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # convert
    p_conv = sub.add_parser("convert", help="Zet één of meerdere foto's/PDF's om naar één MuseScore-bestand.")
    p_conv.add_argument("inputs", nargs="+", type=Path, help="Foto's of PDF('s) in leesvolgorde.")
    p_conv.add_argument("-o", "--output", type=Path, default=Path("output"), help="Uitvoermap (standaard: output).")
    p_conv.add_argument("--name", type=str, default=None, help="Naam voor het uitvoerbestand (zonder extensie).")
    p_conv.add_argument("--engine", choices=["auto", "homr", "audiveris", "oemer"], default="auto", help="OMR-engine (standaard: auto = homr + Audiveris consensus).")
    p_conv.add_argument(
        "--mode",
        choices=["conservative", "mark_only", "aggressive"],
        default="conservative",
        help="Nacontrole-modus voor music21.",
    )
    p_conv.add_argument(
        "--cue-mode",
        choices=["cue", "play", "remove"],
        default="cue",
        help="Hoe om te gaan met kleine stichnoten (cue notes): cue=kleine noten+rust, play=meespelen, remove=weglaten.",
    )
    p_conv.add_argument(
        "--instrument",
        type=str,
        default=None,
        help="Optioneel MuseScore-instrument (bijv. 'alto-saxophone', 'trumpet-bb', 'flugelhorn-bb'). Zie `muziekscan instruments`.",
    )
    p_conv.add_argument("--no-ocr", action="store_true", help="Sla titel/componist/tempo OCR over.")
    p_conv.add_argument("--no-split-songs", action="store_true", help="Splits meerdere nummers op één pagina NIET op.")
    p_conv.add_argument("--binary-omr", action="store_true", help="Stuur zwart-wit i.p.v. grijstint naar OMR.")

    # benchmark
    p_bench = sub.add_parser("benchmark", help="Draai een batch-benchmark op alle foto's/PDF's in een map.")
    p_bench.add_argument("folder", type=Path, nargs="?", default=Path("samples"), help="Map met testfoto's/PDF's.")
    p_bench.add_argument("-o", "--output", type=Path, default=Path("output"), help="Uitvoermap.")
    p_bench.add_argument("--engine", choices=["auto", "homr", "audiveris", "oemer"], default="auto", help="OMR-engine.")
    p_bench.add_argument(
        "--mode",
        choices=["conservative", "mark_only", "aggressive"],
        default="conservative",
        help="Nacontrole-modus voor music21.",
    )
    p_bench.add_argument(
        "--cue-mode",
        choices=["cue", "play", "remove"],
        default="cue",
        help="Stichnoten-modus (cue, play, remove).",
    )
    p_bench.add_argument(
        "--instrument",
        type=str,
        default=None,
        help="Optioneel standaard MuseScore-instrument voor alle bestanden in de benchmark.",
    )
    p_bench.add_argument("--no-ocr", action="store_true", help="Sla OCR over.")

    # web
    p_web = sub.add_parser("web", help="Start de lokale/remote webapp met drag-and-drop en bestandsbeheer.")
    p_web.add_argument("--host", type=str, default="0.0.0.0", help="Bind-adres (standaard 0.0.0.0 voor remote toegang).")
    p_web.add_argument("--port", type=int, default=8000, help="Poort (standaard 8000).")
    p_web.add_argument("--samples-dir", type=Path, default=Path("samples"), help="Map voor eigen bladmuziek.")
    p_web.add_argument("--output-dir", type=Path, default=Path("output"), help="Map voor MuseScore-uitvoer.")

    # desktop
    p_desk = sub.add_parser("desktop", help="Start MuziekScan als zelfstandig desktopvenster (pywebview).")
    p_desk.add_argument("--samples-dir", type=Path, default=None, help="Map voor eigen bladmuziek.")
    p_desk.add_argument("--output-dir", type=Path, default=None, help="Map voor MuseScore-uitvoer.")

    # status & instruments
    sub.add_parser("status", help="Toon beschikbare OMR-engines op dit systeem.")
    sub.add_parser("instruments", help="Toon alle ondersteunde MuseScore-instrumenten en hun ID.")

    return parser


def _cmd_convert(args: argparse.Namespace) -> int:
    cfg = PipelineConfig(
        engine=args.engine,
        enable_ocr=not args.no_ocr,
        split_songs=not args.no_split_songs,
        output_dir=args.output,
        preprocess=PreprocessConfig(enable_binarization=args.binary_omr),
        postprocess=PostprocessConfig(
            mode=args.mode,
            cue_mode=args.cue_mode,
            instrument_id=args.instrument,
        ),
    )
    res = run_pipeline(args.inputs, config=cfg, job_name=args.name)
    items = res.split_results if res.split_results else [res]
    if res.split_results:
        print(f"\n[OK] {len(items)} losse nummers herkend en gesplitst in {res.total_elapsed_seconds:.1f}s ({res.engine_name})")
    for item in items:
        ar = item.audit_report
        if not res.split_results:
            print(f"\n[OK] Conversie voltooid in {item.total_elapsed_seconds:.1f}s ({item.engine_name})")
        else:
            print(f"\n--- {item.header_metadata.title or item.job_name} ({item.total_elapsed_seconds:.1f}s) ---")
        if item.header_metadata.title:
            print(f"  Titel:     {item.header_metadata.title}")
        if item.header_metadata.composer:
            print(f"  Componist: {item.header_metadata.composer}")
        if item.header_metadata.tempo_text:
            print(f"  Tempo:     {item.header_metadata.tempo_text}")
        print(
            f"  Maten:     {ar.total_measures} totaal | "
            f"{ar.valid_measures} ok | "
            f"{ar.auto_fixed_measures} auto-aangevuld | "
            f"{ar.flagged_measures} te controleren"
        )
        if item.mxl_path:
            print(f"  MuseScore: {item.mxl_path}")
        if item.musicxml_path:
            print(f"  MusicXML:  {item.musicxml_path}")
        print(f"  Rapport:   {item.report_path}")
        if ar.issues:
            print("  Aandachtspunten:")
            for issue in ar.issues:
                print(f"    - [{issue.severity}] {issue.message}")
    return 0


def _cmd_benchmark(args: argparse.Namespace) -> int:
    folder: Path = args.folder
    if not folder.exists() or not folder.is_dir():
        print(f"Map bestaat niet: {folder}", file=sys.stderr)
        return 1

    valid_exts = IMAGE_EXTENSIONS | PDF_EXTENSIONS
    files = sorted(
        p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in valid_exts
    )
    if not files:
        print(f"Geen foto's of PDF's gevonden in {folder}.")
        return 1

    print(f"Benchmark gestart op {len(files)} bestand(en) in {folder} met engine '{args.engine}'...\n")
    rows = []
    for f in files:
        cfg = PipelineConfig(
            engine=args.engine,
            enable_ocr=not args.no_ocr,
            output_dir=args.output,
            postprocess=PostprocessConfig(
            mode=args.mode,
            cue_mode=args.cue_mode,
            instrument_id=args.instrument,
        ),
        )
        try:
            res = run_pipeline([f], config=cfg, job_name=f.stem)
            ar = res.audit_report
            row = {
                "file": f.name,
                "status": "ok",
                "seconds": round(res.total_elapsed_seconds, 2),
                "measures": ar.total_measures,
                "valid": ar.valid_measures,
                "auto_fixed": ar.auto_fixed_measures,
                "flagged": ar.flagged_measures,
                "title_ocr": res.header_metadata.title or "",
                "mxl": str(res.mxl_path) if res.mxl_path else "",
            }
            print(
                f"  [OK]   {f.name:30s} | {row['seconds']:5.1f}s | "
                f"{ar.valid_measures}/{ar.total_measures} ok | "
                f"{ar.flagged_measures} check | {ar.auto_fixed_measures} fix"
            )
        except Exception as exc:
            row = {"file": f.name, "status": "error", "error": str(exc)}
            print(f"  [FAIL] {f.name:30s} | {exc}")
        rows.append(row)

    summary_path = args.output / "benchmark_summary.json"
    args.output.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nBenchmark-overzicht opgeslagen in: {summary_path}")
    return 0


def _cmd_web(args: argparse.Namespace) -> int:
    import uvicorn

    from .web.app import create_app

    app = create_app(samples_dir=args.samples_dir, output_dir=args.output_dir)
    print(f"MuziekScan webapp gestart op http://{args.host}:{args.port}")
    print(f"  Eigen stukken (samples): {args.samples_dir.resolve()}")
    print(f"  MuseScore uitvoer:       {args.output_dir.resolve()}")
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "status":
        print(json.dumps(list_engines_status(), indent=2))
        return 0
    if args.command == "instruments":
        for inst in list_musescore_instruments():
            print(f"{inst['id']:22s} | {inst['label_nl']:38s} | {inst['musescore_name']} ({inst['sound_id']})")
        return 0
    if args.command == "convert":
        return _cmd_convert(args)
    if args.command == "benchmark":
        return _cmd_benchmark(args)
    if args.command == "web":
        return _cmd_web(args)
    if args.command == "desktop":
        from .desktop import launch_desktop

        return launch_desktop(samples_dir=args.samples_dir, output_dir=args.output_dir)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
