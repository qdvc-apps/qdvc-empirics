#!/usr/bin/env python3
"""QDVC Empirics (GTK 4 / libadwaita edition): entry point.

Checks Python, GTK 4, libadwaita ≥ 1.5 and Poppler (for PDFs) before
loading the front-end. A workspace folder may be given:
qdvc-empirics ~/Research/zoom-fatigue
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main() -> int:
    if sys.version_info < (3, 10):
        print("QDVC Empirics needs Python 3.10 or later.", file=sys.stderr)
        return 1
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw
    except (ImportError, ValueError) as e:
        print(f"QDVC Empirics needs GTK 4 and libadwaita for Python (PyGObject): {e}", file=sys.stderr)
        return 1
    if (Adw.get_major_version(), Adw.get_minor_version()) < (1, 5):
        print("QDVC Empirics needs libadwaita 1.5 or later.", file=sys.stderr)
        return 1
    try:
        gi.require_version("Poppler", "0.18")
        from gi.repository import Poppler  # noqa: F401
    except (ImportError, ValueError):
        # Text and Markdown files still work; a PDF's page says what is missing.
        print("QDVC Empirics: Poppler for Python (gir1.2-poppler-0.18) is missing, so PDFs can't be shown.",
              file=sys.stderr)
    from qdvc.gtk4.gtk4_app import main as run
    return run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
