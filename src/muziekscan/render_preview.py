"""Visuele bladmuziek-preview van geëxporteerde MusicXML via Verovio (vector-SVG, 100% cross-platform)."""

from __future__ import annotations

from pathlib import Path

import verovio


def render_musicxml_preview_pngs(
    musicxml_path: Path,
    out_dir: Path,
    max_pages: int = 4,
    page_width: int = 2100,
    page_height: int = 2970,
    scale: int = 42,
) -> list[Path]:
    """Render een MusicXML-bestand naar haarscherpe SVG-pagina's (werkt op Windows/Linux/macOS zonder Cairo DLL)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tk = verovio.toolkit(initFont=False)
    data_dir = Path(verovio.__file__).resolve().parent / "data"
    if data_dir.exists():
        tk.setResourcePath(str(data_dir))
    tk.setOptions(
        {
            "pageWidth": page_width,
            "pageHeight": page_height,
            "scale": scale,
            "adjustPageHeight": True,
            "breaks": "auto",
            "footer": "none",
        }
    )
    if not tk.loadFile(str(musicxml_path)):
        return []

    total_pages = min(max_pages, tk.getPageCount())
    rendered: list[Path] = []
    for p_idx in range(1, total_pages + 1):
        svg_str = tk.renderToSVG(p_idx)
        # Voeg een witte achtergrond toe zodat het SVG-blad in zowel lichte als donkere modus strak oogt
        if "<svg " in svg_str and 'style="background' not in svg_str:
            svg_str = svg_str.replace("<svg ", '<svg style="background:#ffffff;" ', 1)
        out_svg = out_dir / f"rendered_page_{p_idx:02d}.svg"
        out_svg.write_text(svg_str, encoding="utf-8")
        rendered.append(out_svg)
    return rendered
