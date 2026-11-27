#!/usr/bin/env python3
"""Render the app to PNG files without a desktop, for checking the UI.

    xvfb-run -a python3 tools/snapshot.py OUTDIR [--dark] [--width W --height H] [--steps a,b]

Copies the shared sample workspace and full-texts to a temporary folder,
opens them with a throwaway config, codes a little, visits every page and
the dialogs, and saves a screenshot after each step (OUTDIR/NN-name.png).
Exits non-zero if any step raised.
"""

import argparse
import os
import shutil
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("GSK_RENDERER", "cairo")
os.environ.setdefault("GTK_A11Y", "none")

parser = argparse.ArgumentParser()
parser.add_argument("outdir")
parser.add_argument("--dark", action="store_true")
parser.add_argument("--width", type=int, default=1440)
parser.add_argument("--height", type=int, default=900)
parser.add_argument("--steps", default="all")
args = parser.parse_args()

tmp = tempfile.mkdtemp(prefix="qdvc-empirics-snap-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(tmp, "config")
workspace = os.path.join(tmp, "workspace")
texts = os.path.join(tmp, "full-texts")
shutil.copytree(os.path.join(os.path.dirname(ROOT), "sample-workspace"), workspace)
shutil.copytree(os.path.join(os.path.dirname(ROOT), "sample-full-texts"), texts)
os.makedirs(args.outdir, exist_ok=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from qdvc import workspace as W  # noqa: E402
from qdvc.config import Config  # noqa: E402
from qdvc.gtk4 import gtk4_app  # noqa: E402
from qdvc.records import ProtocolPart, TextSpan  # noqa: E402

cfg = Config()
cfg.set("window_width", args.width)
cfg.set("window_height", args.height)
cfg.set("show_welcome", True)
cfg.pset(W.load(workspace).project.settings.key, "full_texts", texts)
app = gtk4_app.App()
counter = [0]
failures = []


def settle(ms=300):
    import time
    end = time.time() + ms / 1000
    ctx = GLib.MainContext.default()
    while time.time() < end:
        ctx.iteration(False)
        time.sleep(0.005)


def shoot(name, widget=None):
    widget = widget or app.window
    node = None
    for _ in range(10):        # a page swapped in may need a few frames before it paints
        settle()
        paintable = Gtk.WidgetPaintable.new(widget)
        snap = Gtk.Snapshot()
        paintable.snapshot(snap, widget.get_width(), widget.get_height())
        node = snap.to_node()
        if node is not None:
            break
    if node is None:
        print("nothing to render for", name)
        failures.append(name)
        return
    texture = app.window.get_native().get_renderer().render_texture(node, None)
    counter[0] += 1
    path = os.path.join(args.outdir, f"{counter[0]:02d}-{name}.png")
    texture.save_to_png(path)
    print("saved", path)


def dialog_shot(name):
    """The topmost Adw.Dialog, rendered on its own."""
    dlg = app.window.get_visible_dialog() if hasattr(app.window, "get_visible_dialog") else None
    if dlg is None:
        shoot(name)
        return
    shoot(name)
    dlg.close() if hasattr(dlg, "close") else dlg.force_close()


STEPS = []


def step(fn):
    STEPS.append(fn)
    return fn


def win():
    return app.window


def s():
    return app.window.session


def first_file(suffix):
    return next(f for f in s().project.sorted_files if f.path.endswith(suffix))


@step
def welcome():
    win()._fill_recent()
    shoot("welcome")


@step
def files():
    win().open_path(workspace)
    shoot("files")


@step
def files_inspector():
    f = first_file("SF-2026-01.txt")
    s().table_selection = f.key
    win().page_view.refresh()
    win().inspector.refresh()
    shoot("files-inspector")


@step
def transcript():
    s().set_active_layer(s().project.inductive_layers[0].key)
    s().show("file:" + first_file("SF-2026-01.txt").key)
    shoot("transcript")


@step
def transcript_focused():
    layer = s().active_layer
    f = first_file("SF-2026-01.txt")
    sel = next(x for x in layer.selections[f.key] if not x.irrelevant)
    s().show_selection(sel.key)
    shoot("transcript-focused")


@step
def palette():
    f = first_file("SF-2026-01.txt")
    text = s().pages(f.key)[0]
    i = text.index("software")
    s().document_selection_changed(f.key, [TextSpan(None, i, 8)])
    s().open_code_palette()
    shoot("code-palette")


@step
def apply_new_code():
    win().page_view.palette.entry.set_text("Software limits")
    s().apply_new_code("Software limits")
    shoot("coded")


@step
def deductive_layer():
    s().close_palettes()
    s().set_active_layer(s().project.deductive_layers[0].key)
    shoot("deductive")


@step
def protocol_palette():
    f = first_file("SF-2026-01.txt")
    text = s().pages(f.key)[0]
    i = text.rindex(".") - 30
    s().document_selection_changed(f.key, [TextSpan(None, i, 20)])
    s().open_protocol_palette(ProtocolPart.RESPONSE)
    shoot("protocol-palette")


@step
def file_tab():
    s().close_palettes()
    s().inspector_tab = "file"
    s().focus_selection(None)
    s().inspector_tab = "file"
    win().inspector.refresh()
    shoot("file-inspector")


@step
def markdown():
    s().set_active_layer(s().project.inductive_layers[0].key)
    s().show("file:" + first_file("field-notes.md").key)
    shoot("markdown")


@step
def pdf():
    s().show("file:" + first_file("coding-note.pdf").key)
    shoot("pdf")


@step
def pages():
    for page in ("researchers", "layers", "settings", "protocols", "interviewees", "attributeSheets", "aprioriCodes",
                 "openCodes", "theorisingCodes", "codingChart", "interactionsChart", "attributeSheetReport",
                 "protocolResponses", "protocolOutcomes"):
        s().set_page(page)
        win()._flush_refresh()
        shoot(page)


@step
def three_lines():
    s().set_row_lines(3)
    for page in ("files", "openCodes", "codingChart", "interactionsChart", "protocolResponses", "protocolOutcomes"):
        s().set_page(page)
        win()._flush_refresh()
        shoot(page + "-3-lines")
    s().set_row_lines(1)


@step
def items():
    p = s().project
    code = next(c for c in p.inductive_layers[0].codes.values())
    s().show_code(code.key)
    win()._flush_refresh()
    shoot("code-page")
    s().show("protocol:" + next(iter(p.protocols)))
    win()._flush_refresh()
    shoot("protocol-page")
    s().edit_protocol_items(next(iter(p.protocols)))
    win()._flush_refresh()
    shoot("protocol-page-editing")
    s().show("aprioriCode:" + next(iter(p.apriori_codes)))
    win()._flush_refresh()
    shoot("apriori-page")
    s().show("attributeSheet:" + next(iter(p.attribute_sheets)))
    win()._flush_refresh()
    shoot("attribute-sheet-page")
    s().show("interviewee:" + p.interviewees[0].key)
    win()._flush_refresh()
    shoot("person-page")


@step
def dialogs():
    from qdvc.gtk4 import gtk4_dialogs as D
    p = s().project
    D.preferences(win())
    shoot("preferences")
    D.shortcuts(win())
    shoot("shortcuts")
    f = first_file("SF-2026-01.txt")
    D.speakers_dialog(win(), f.key)
    shoot("speakers")
    sheet = next(iter(p.attribute_sheets.values()))
    from qdvc.records import ResponseID
    D.response_sheet_dialog(win(), ResponseID(sheet.key, f.key, p.researchers[0].key))
    shoot("response-sheet")
    D.edit_text_dialog(win(), f.key, 0, 20)
    shoot("edit-text")
    code = next(c for c in p.inductive_layers[0].codes.values() if c.evidence)
    D.interrelation_dialog(win(), code.key, None)
    shoot("interrelation")
    D.new_project_dialog(win(), None)
    shoot("new-project")


def run_steps():
    wanted = None if args.steps == "all" else set(args.steps.split(","))
    for fn in STEPS:
        if wanted and fn.__name__ not in wanted:
            continue
        try:
            fn()
            for _ in range(30):
                GLib.MainContext.default().iteration(False)
        except Exception:
            traceback.print_exc()
            failures.append(fn.__name__)
    app.quit()
    return False


def activate(_a):
    if args.dark:
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    GLib.timeout_add(900, run_steps)


app.connect("activate", activate)
app.run([])
shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("FAILED:", ", ".join(failures))
    sys.exit(1)
