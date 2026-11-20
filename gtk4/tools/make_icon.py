#!/usr/bin/env python3
"""Generate the GNOME app icons in data/icons/ (no dependencies):

  hicolor/scalable/apps/qdvc.empirics.gtk4app.svg           full colour, 128 px grid
  hicolor/symbolic/apps/qdvc.empirics.gtk4app-symbolic.svg  16 px symbolic

The design follows the macOS edition's (a well-worked open book: pages swept
with highlighter, a coding stripe in the margin, paper flags and a ribbon)
in GNOME's icon style: flat shapes, a darker base edge, no glass.

    python3 tools/make_icon.py            # writes data/icons/
    python3 tools/make_icon.py --preview  # also build/icon-preview.png (needs rsvg-convert)
"""

import argparse
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_ID = "qdvc.empirics.gtk4app"
ICONS = ROOT / "data" / "icons" / "hicolor"

COVER, COVER_EDGE = "#2e6e72", "#1e4c50"
PAGE, PAGE_SHADE, LINE = "#fffdf8", "#e9e0d2", "#9a9996"
HIGHLIGHTS = ["#f6d32d", "#99c1f1", "#8ff0a4", "#ffbe6f"]
FLAGS = ["#e66100", "#3584e4", "#c061cb"]
RIBBON = "#c01c28"


def colour_svg() -> str:
    p = ['<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128">']
    # Flags poking out of the top edge, behind the book.
    for i, (x, c) in enumerate(zip((30, 44, 86), FLAGS)):
        p.append(f'<rect x="{x}" y="{14 - (i % 2) * 4}" width="9" height="22" rx="1.5" fill="{c}"/>')
    # The cover, with its darker base edge.
    p.append(f'<path d="M8 30q0-6 6-6h100q6 0 6 6v76q0 6-6 6H14q-6 0-6-6z" fill="{COVER_EDGE}"/>')
    p.append(f'<path d="M8 28q0-6 6-6h100q6 0 6 6v74q0 6-6 6H14q-6 0-6-6z" fill="{COVER}"/>')
    # The two pages, meeting at the gutter.
    p.append(f'<path d="M14 26h46q4 0 4 4v72q-6-4-14-4H14z" fill="{PAGE}"/>')
    p.append(f'<path d="M114 26H68q-4 0-4 4v72q6-4 14-4h36z" fill="{PAGE}"/>')
    p.append(f'<path d="M58 28h6v74q-3-2-6-2z" fill="{PAGE_SHADE}"/>')
    p.append(f'<path d="M64 28h6v72q-3 0-6 2z" fill="{PAGE_SHADE}"/>')
    # Lines of text, some swept with highlighter.
    marks = {1: 0, 2: 0, 5: 1, 7: 2}
    for row in range(9):
        y = 34 + row * 7
        if row in marks:
            p.append(f'<rect x="19" y="{y - 2}" width="34" height="6" rx="1.5" fill="{HIGHLIGHTS[marks[row]]}"/>')
        width = 34 if row % 4 != 3 else 22
        p.append(f'<rect x="20" y="{y}" width="{width}" height="2" rx="1" fill="{LINE}"/>')
    for row in range(9):
        y = 34 + row * 7
        if row in (3, 4):
            p.append(f'<rect x="73" y="{y - 2}" width="30" height="6" rx="1.5" fill="{HIGHLIGHTS[3]}"/>')
        width = 30 if row % 3 != 2 else 20
        p.append(f'<rect x="74" y="{y}" width="{width}" height="2" rx="1" fill="{LINE}"/>')
    # Coding stripes in the right page's margin.
    p.append(f'<rect x="107" y="40" width="3" height="16" rx="1.5" fill="{HIGHLIGHTS[3]}"/>')
    p.append(f'<rect x="107" y="60" width="3" height="22" rx="1.5" fill="#62a0ea"/>')
    # The ribbon bookmark hanging below.
    p.append(f'<path d="M92 98h8v22l-4-4-4 4z" fill="{RIBBON}"/>')
    p.append("</svg>")
    return "\n".join(p) + "\n"


def symbolic_svg() -> str:
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">\n'
            '<g fill="#241f31">\n'
            '<path d="M1 3.5Q1 2.5 2 2.5h4.5q1.5 0 1.5 1.5v10q-1-1-2.5-1H1z" opacity="0.9"/>\n'
            '<path d="M15 3.5q0-1-1-1H9.5Q8 2.5 8 4v10q1-1 2.5-1H15z" opacity="0.9"/>\n'
            '</g>\n'
            '<g fill="#ffffff">\n'
            '<rect x="2.5" y="5" width="4" height="1" rx="0.5"/>\n'
            '<rect x="2.5" y="7.5" width="4" height="1" rx="0.5"/>\n'
            '<rect x="9.5" y="5" width="4" height="1" rx="0.5"/>\n'
            '</g>\n</svg>\n')


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--preview", action="store_true")
    args = ap.parse_args()
    scalable = ICONS / "scalable" / "apps" / f"{APP_ID}.svg"
    symbolic = ICONS / "symbolic" / "apps" / f"{APP_ID}-symbolic.svg"
    for path, text in ((scalable, colour_svg()), (symbolic, symbolic_svg())):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        print("wrote", path.relative_to(ROOT))
    if args.preview:
        if not shutil.which("rsvg-convert"):
            raise SystemExit("--preview needs rsvg-convert (apt install librsvg2-bin)")
        (ROOT / "build").mkdir(exist_ok=True)
        out = ROOT / "build" / "icon-preview.png"
        subprocess.run(["rsvg-convert", "-w", "512", "-h", "512", str(scalable), "-o", str(out)], check=True)
        print("wrote", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
