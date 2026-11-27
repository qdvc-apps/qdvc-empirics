"""Smoke tests of the GTK 4 front-end.

* With a stub ``gi`` (tests/stubs), every qdvc.gtk4 module must import: this
  runs anywhere, with or without GTK.
* With GTK 4, libadwaita, Poppler's typelib and a display (xvfb-run is
  enough), the main window opens a copy of the shared sample, every page is
  shown, a text selection is coded with a new open code through the
  palette, and the change reaches the workspace file on disk.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(ROOT)
MODULES = sorted(f"qdvc.gtk4.{n[:-3]}" for n in os.listdir(os.path.join(ROOT, "qdvc", "gtk4"))
                 if n.startswith("gtk4_") and n.endswith(".py"))

DRIVER = r'''
import os, sys, time
sys.path.insert(0, ROOT)
os.environ["GSK_RENDERER"] = "cairo"
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import GLib
from qdvc import workspace as W
from qdvc.config import Config
from qdvc.gtk4 import gtk4_app
from qdvc.records import TextSpan

Config().pset(W.load(WS).project.settings.key, "full_texts", TEXTS)
app = gtk4_app.App()
errors = []

def spin(n=30):
    loop = GLib.MainContext.default()
    for _ in range(n):
        while loop.pending():
            loop.iteration(False)
        time.sleep(0.01)

def run():
    try:
        w = app.window
        w.open_path(WS); spin()
        s = w.session
        assert s.project is not None and len(s.project.files) == 4, "opened"
        for page in ["researchers", "layers", "settings", "protocols", "interviewees", "attributeSheets",
                     "aprioriCodes", "openCodes", "theorisingCodes", "codingChart", "interactionsChart",
                     "attributeSheetReport", "protocolResponses", "protocolOutcomes", "files"]:
            s.set_page(page); w._flush_refresh(); spin(5)
            assert w.page_view is not None, page
        # Three lines, then a chart in its own window, flashed, and closed.
        s.set_row_lines(3); w._flush_refresh(); spin(5)
        s.pop_out("interactionsChart"); w._flush_refresh(); spin(5)
        assert "interactionsChart" in w.chart_windows, "popped out"
        assert s.flash_person("r-a11ce000") and s.page == "files", "flash in the chart's window"
        w.chart_windows["interactionsChart"].close(); spin(5)
        assert "interactionsChart" not in s.popped_out, "popped back in"
        s.set_row_lines(1); w._flush_refresh(); spin(5)
        # A protocol opens for reading; Ctrl+W takes it out of the Working Area.
        pr = next(iter(s.project.protocols))
        s.show("protocol:" + pr); w._flush_refresh(); spin(5)
        assert not w.page_view.editing, "protocol for reading"
        w.close_command(); w._flush_refresh(); spin(5)
        assert "protocol:" + pr not in s.working_area, "Ctrl+W"
        f = next(x for x in s.project.sorted_files if x.path.endswith("SF-2026-01.txt"))
        s.set_active_layer(s.project.inductive_layers[0].key)
        s.show("file:" + f.key); w._flush_refresh(); spin()
        text = s.pages(f.key)[0]
        i = text.index("software")
        s.document_selection_changed(f.key, [TextSpan(None, i, 8)])
        s.open_code_palette(); spin(5)
        before = len(s.active_layer.codes)
        s.apply_new_code("Smoke test code"); spin(5)
        assert len(s.active_layer.codes) == before + 1, "new code"
        s.flush_saves()
        found = any("Smoke test code" in open(os.path.join(d, n), encoding="utf-8").read()
                    for d, _, names in os.walk(WS) for n in names if n.endswith(".yml"))
        assert found, "saved to the workspace"
        pdf = next(x for x in s.project.sorted_files if x.path.endswith(".pdf"))
        s.show("file:" + pdf.key); w._flush_refresh(); spin()
        assert s.pages(pdf.key), "PDF text through Poppler"
    except Exception as e:
        import traceback; traceback.print_exc(); errors.append(e)
    app.quit()
    return False

app.connect("activate", lambda *_: GLib.timeout_add(300, run))
app.run([sys.argv[0]])
sys.exit(1 if errors else 0)
'''


def have_display() -> bool:
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        gi.require_version("Poppler", "0.18")
        return True
    except (ImportError, ValueError):
        return False


class StubImportTests(unittest.TestCase):
    def test_every_gtk4_module_imports_with_a_stub_gi(self):
        code = "import importlib\n" + "".join(f"importlib.import_module({m!r})\n" for m in MODULES)
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.join(ROOT, "tests", "stubs"), ROOT]))
        r = subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_double_clicks_are_counted_by_time_and_distance(self):
        # Not from a GestureClick's press count, which GtkTextView resets by
        # claiming every press (gtk4_document.DoubleClick).
        code = (
            "from qdvc.gtk4.gtk4_document import DoubleClick\n"
            "class G:\n"
            "    def __init__(self, t): self.t = t\n"
            "    def get_current_event_time(self): return self.t\n"
            "d = DoubleClick()\n"
            "assert d.time_ms == 400 and d.distance == 5\n"
            "assert not d.press(G(1000), 10, 10)\n"
            "assert d.press(G(1200), 11, 10), 'second press, close in time and place'\n"
            "assert not d.press(G(1300), 11, 10), 'a third press starts again'\n"
            "assert not d.press(G(2000), 50, 10)\n"
            "assert not d.press(G(2100), 80, 10), 'too far'\n"
            "assert not d.press(G(3000), 80, 10)\n"
            "assert not d.press(G(3600), 80, 10), 'too slow'\n"
        )
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.join(ROOT, "tests", "stubs"), ROOT]))
        r = subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_chart_widths_survive_the_preferences_file(self):
        # It gives numbers inside a mapping back as text (gtk4_reports.chart_widths).
        tmp = tempfile.mkdtemp(prefix="empirics-widths-")
        self.addCleanup(shutil.rmtree, tmp, True)
        code = (
            "from pathlib import Path\n"
            "from qdvc.config import Config\n"
            "from qdvc.gtk4.gtk4_reports import chart_widths\n"
            f"p = Path({tmp!r}) / 'config.yml'\n"
            "Config(p).set('chart_widths', {'codingChart': [0, 300, 180]})\n"
            "c = Config(p)\n"
            "assert chart_widths(c, 'codingChart') == [0, 300, 180], chart_widths(c, 'codingChart')\n"
            "assert chart_widths(c, 'interactionsChart') == []\n"
        )
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.join(ROOT, "tests", "stubs"), ROOT]))
        r = subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_entry_point_compiles(self):
        import py_compile
        py_compile.compile(os.path.join(ROOT, "qdvc_empirics.py"), doraise=True)


@unittest.skipUnless(have_display(), "needs GTK 4, libadwaita, Poppler and a display (try xvfb-run)")
class WindowTests(unittest.TestCase):
    def test_pages_coding_and_saving(self):
        tmp = tempfile.mkdtemp(prefix="empirics-smoke-")
        self.addCleanup(shutil.rmtree, tmp, True)
        ws, texts = os.path.join(tmp, "ws"), os.path.join(tmp, "texts")
        shutil.copytree(os.path.join(REPO, "sample-workspace"), ws)
        shutil.copytree(os.path.join(REPO, "sample-full-texts"), texts)
        env = dict(os.environ, XDG_CONFIG_HOME=os.path.join(tmp, "config"),
                   XDG_STATE_HOME=os.path.join(tmp, "state"), GTK_A11Y="none")
        code = f"ROOT = {ROOT!r}\nWS = {ws!r}\nTEXTS = {texts!r}\n" + DRIVER
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
