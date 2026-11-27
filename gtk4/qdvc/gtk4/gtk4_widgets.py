"""Shared widgets and helpers: CSS, small widgets, badges, file and alert
dialogs, the text dialog, the GLib scheduler and the Poppler PDF loader."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from .. import ui_prefs as U  # noqa: E402

CSS = """
.badge { font-size: 0.78em; font-weight: 700; padding: 0 6px; border-radius: 999px;
         background: alpha(currentColor, 0.10); font-feature-settings: "tnum"; }
.code-badge { font-size: 0.78em; font-weight: 700; padding: 0 6px; border-radius: 999px; color: white; }
.chip { padding: 2px 8px; border-radius: 999px; background: alpha(currentColor, 0.08); }
.chip-dot { min-width: 10px; min-height: 10px; border-radius: 999px; }
.quick-slot { font-size: 0.8em; font-feature-settings: "tnum"; opacity: 0.6; }
.numeric { font-feature-settings: "tnum"; }
.plain { font-weight: normal; }
.mono { font-family: monospace; }
.title-1 { font-size: 1.6em; font-weight: 800; }
.dim { opacity: 0.6; }
.codingbar { padding: 4px 8px; border-top: 1px solid alpha(currentColor, 0.12); }
.palette { padding: 6px; background-color: @popover_bg_color; color: @popover_fg_color;
           box-shadow: 0 1px 3px 1px alpha(black, 0.12), 0 2px 14px 3px alpha(black, 0.10); }
.palette-row { padding: 4px 6px; border-radius: 6px; }
.code-hints { padding: 4px; background-color: alpha(@popover_bg_color, 0.94); color: @popover_fg_color;
              box-shadow: 0 1px 3px 1px alpha(black, 0.10); }
.code-hints button { padding: 1px 6px; min-height: 22px; }
.quote { padding: 8px 10px; border-radius: 8px; background: alpha(currentColor, 0.05); }
.lost { color: @warning_color; }
.sidebar-progress { padding: 6px 12px 10px 12px; }
.monogram { min-width: 72px; min-height: 72px; border-radius: 999px; background: alpha(@accent_bg_color, 0.85);
            color: white; font-size: 1.9em; font-weight: 700; }
.card-pad { padding: 12px; }
.question-col { font-weight: 600; }
.disagree { color: @warning_color; }
"""


def install_css() -> None:
    provider = Gtk.CssProvider()
    if hasattr(provider, "load_from_string"):
        provider.load_from_string(CSS)
    else:
        provider.load_from_data(CSS.encode())
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                              Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def esc(text) -> str:
    """Escaped for Pango markup (Adwaita row titles and subtitles are markup)."""
    return GLib.markup_escape_text(str(text or ""))


def label(text: str = "", *classes: str, xalign: float = 0.0, wrap: bool = False, ellipsize: bool = False,
          selectable: bool = False, markup: bool = False, width_chars: int = -1, **kw) -> Gtk.Label:
    lab = Gtk.Label(xalign=xalign, **kw)
    if markup:
        lab.set_markup(text)
    else:
        lab.set_text(text)
    if wrap:
        lab.set_wrap(True)
        lab.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if ellipsize:
        lab.set_ellipsize(Pango.EllipsizeMode.END)
    if selectable:
        lab.set_selectable(True)
    if width_chars > 0:
        lab.set_width_chars(width_chars)
    for c in classes:
        lab.add_css_class(c)
    return lab


def hbox(*children, spacing: int = 6, **kw) -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing, **kw)
    for c in children:
        if c is not None:
            b.append(c)
    return b


def vbox(*children, spacing: int = 6, **kw) -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, **kw)
    for c in children:
        if c is not None:
            b.append(c)
    return b


def clear(box: Gtk.Widget) -> None:
    if isinstance(box, (Gtk.ListBox, Gtk.FlowBox)):
        # Their headers are children too, but not removable ones.
        box.remove_all()
        return
    child = box.get_first_child()
    while child is not None:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def button(text: str, callback, *classes: str, icon_name: str = None, tooltip: str = None,
           sensitive: bool = True) -> Gtk.Button:
    if icon_name and not text:
        b = Gtk.Button(icon_name=icon_name)
    elif icon_name:
        b = Gtk.Button(child=Adw.ButtonContent(icon_name=icon_name, label=text))
    else:
        b = Gtk.Button(label=text)
    for c in classes:
        b.add_css_class(c)
    if tooltip:
        b.set_tooltip_text(tooltip)
    b.set_sensitive(sensitive)
    if callback is not None:
        b.connect("clicked", lambda *_: callback())
    return b


def icon(name: str, tooltip: str = None, size: int = 16) -> Gtk.Image:
    im = Gtk.Image(icon_name=name, pixel_size=size)
    if tooltip:
        im.set_tooltip_text(tooltip)
    return im


def badge(text: str) -> Gtk.Label:
    lab = label(text, "badge", xalign=0.5)
    lab.set_valign(Gtk.Align.CENTER)
    return lab


_COLOUR_CLASSES: dict = {}


def colour_class(hexstr: str) -> str:
    """A CSS class giving a code's colour as background (for badges and
    dots), installed on first use."""
    key = (hexstr or "#8e8e93").upper().lstrip("#")
    name = "c-" + key
    if name not in _COLOUR_CLASSES:
        r, g, b = U.readable("#" + key)
        css = (f".{name} {{ background-color: #{key}; }} "
               f".{name}-text {{ color: rgb({int(r * 255)},{int(g * 255)},{int(b * 255)}); }}")
        p = Gtk.CssProvider()
        if hasattr(p, "load_from_string"):
            p.load_from_string(css)
        else:
            p.load_from_data(css.encode())
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(display, p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        _COLOUR_CLASSES[name] = p
    return name


def code_badge(text: str, colour: str) -> Gtk.Label:
    lab = label(text, "code-badge", colour_class(colour), xalign=0.5)
    lab.set_valign(Gtk.Align.CENTER)
    return lab


def dot(colour: str) -> Gtk.Box:
    d = Gtk.Box(valign=Gtk.Align.CENTER)
    d.add_css_class("chip-dot")
    d.add_css_class(colour_class(colour))
    return d


def scrolled(child: Gtk.Widget, h: bool = False) -> Gtk.ScrolledWindow:
    sw = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
    sw.set_policy(Gtk.PolicyType.AUTOMATIC if h else Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    sw.set_child(child)
    return sw


def status_page(title: str, description: str, icon_name: str, *buttons) -> Adw.StatusPage:
    sp = Adw.StatusPage(title=title, description=description, icon_name=icon_name, vexpand=True)
    if buttons:
        box = hbox(*buttons, spacing=12, halign=Gtk.Align.CENTER)
        sp.set_child(box)
    return sp


def preferences_group(title: str = "", description: str = "") -> Adw.PreferencesGroup:
    g = Adw.PreferencesGroup()
    if title:
        g.set_title(esc(title))
    if description:
        g.set_description(esc(description))
    return g


def text_view(text: str, on_change=None, height: int = 80, monospace: bool = False) -> Gtk.Widget:
    """A framed multi-line text field; on_change(text) as you type."""
    tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=6, bottom_margin=6, left_margin=8,
                      right_margin=8, accepts_tab=False, monospace=monospace)
    tv.get_buffer().set_text(text or "")
    if on_change is not None:
        buf = tv.get_buffer()
        buf.connect("changed", lambda b: on_change(b.get_text(b.get_start_iter(), b.get_end_iter(), False)))
    frame = Gtk.Frame(child=tv)
    frame.set_size_request(-1, height)
    return frame


def entry_row(title: str, text: str, on_change=None) -> Adw.EntryRow:
    row = Adw.EntryRow(title=esc(title))
    row.set_text(text or "")
    if on_change is not None:
        row.connect("changed", lambda r: on_change(r.get_text()))
    return row


def copy_text(widget: Gtk.Widget, text: str) -> None:
    widget.get_clipboard().set(text)


# Dialogs ---------------------------------------------------------------------------------

def alert(parent: Gtk.Widget, heading: str, body: str = "", responses=None, on_response=None,
          default: str = None) -> Adw.AlertDialog:
    """responses: (id, label, appearance: None | 'suggested' | 'destructive')."""
    d = Adw.AlertDialog(heading=heading, body=body)
    responses = responses or [("ok", "OK", None)]
    for rid, text, appearance in responses:
        d.add_response(rid, text)
        if appearance == "suggested":
            d.set_response_appearance(rid, Adw.ResponseAppearance.SUGGESTED)
        elif appearance == "destructive":
            d.set_response_appearance(rid, Adw.ResponseAppearance.DESTRUCTIVE)
    d.set_default_response(default or responses[-1][0])
    d.set_close_response("cancel" if any(r[0] == "cancel" for r in responses) else responses[0][0])
    if on_response is not None:
        d.connect("response", lambda _d, rid: on_response(rid))
    d.present(parent)
    return d


def confirm(parent, heading: str, body: str, action_label: str, on_yes, destructive: bool = True) -> None:
    alert(parent, heading, body, [("cancel", "Cancel", None),
                                  ("ok", action_label, "destructive" if destructive else "suggested")],
          lambda rid: on_yes() if rid == "ok" else None)


def ask_text(parent, heading: str, body: str, initial: str, action_label: str, on_text, multiline: bool = False,
             placeholder: str = "") -> None:
    """An alert with a text field (one line, or a few)."""
    d = Adw.AlertDialog(heading=heading, body=body)
    if multiline:
        tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=6, bottom_margin=6, left_margin=6,
                          right_margin=6)
        tv.get_buffer().set_text(initial or "")
        frame = Gtk.Frame(child=scrolled(tv))
        frame.set_size_request(360, 120)
        d.set_extra_child(frame)

        def get():
            b = tv.get_buffer()
            return b.get_text(b.get_start_iter(), b.get_end_iter(), False)
    else:
        e = Gtk.Entry(text=initial or "", activates_default=True, placeholder_text=placeholder)
        d.set_extra_child(e)

        def get():
            return e.get_text()
    d.add_response("cancel", "Cancel")
    d.add_response("ok", action_label)
    d.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    d.set_default_response("ok")
    d.set_close_response("cancel")
    d.connect("response", lambda _d, rid: on_text(get()) if rid == "ok" else None)
    d.present(parent)


def _filters(name: str, patterns) -> Gio.ListStore:
    store = Gio.ListStore.new(Gtk.FileFilter)
    f = Gtk.FileFilter(name=name)
    for pat in patterns:
        f.add_pattern(pat)
        f.add_pattern(pat.upper())
    store.append(f)
    a = Gtk.FileFilter(name="All files")
    a.add_pattern("*")
    store.append(a)
    return store


FULL_TEXT_PATTERNS = ["*.txt", "*.text", "*.md", "*.markdown", "*.mdown", "*.mkd", "*.pdf"]


def choose_files(parent, title: str, folder, on_paths, patterns=None, name="Plain text, Markdown and PDF",
                 multiple: bool = True) -> None:
    d = Gtk.FileDialog(title=title, modal=True, filters=_filters(name, patterns or FULL_TEXT_PATTERNS))
    if folder:
        d.set_initial_folder(Gio.File.new_for_path(str(folder)))

    def done(dlg, res):
        try:
            if multiple:
                model = dlg.open_multiple_finish(res)
                files = [model.get_item(i) for i in range(model.get_n_items())] if model else []
            else:
                f = dlg.open_finish(res)
                files = [f] if f else []
        except GLib.Error:
            return
        paths = [f.get_path() for f in files if f is not None and f.get_path()]
        if paths:
            on_paths(paths)
    if multiple:
        d.open_multiple(parent, None, done)
    else:
        d.open(parent, None, done)


def choose_folder(parent, title: str, accept: str, on_path, folder=None) -> None:
    d = Gtk.FileDialog(title=title, modal=True, accept_label=accept)
    if folder:
        d.set_initial_folder(Gio.File.new_for_path(str(folder)))

    def done(dlg, res):
        try:
            f = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if f is not None and f.get_path():
            on_path(f.get_path())
    d.select_folder(parent, None, done)


def choose_save(parent, title: str, suggested: str, on_path, folder=None) -> None:
    d = Gtk.FileDialog(title=title, modal=True, initial_name=suggested)
    if folder:
        d.set_initial_folder(Gio.File.new_for_path(str(folder)))

    def done(dlg, res):
        try:
            f = dlg.save_finish(res)
        except GLib.Error:
            return
        if f is not None and f.get_path():
            on_path(f.get_path())
    d.save(parent, None, done)


def save_text(parent, text: str, suggested: str, on_error=None) -> None:
    def write(path):
        try:
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
        except OSError as e:
            if on_error:
                on_error(f"The file could not be saved: {e}")
    choose_save(parent, "Save as CSV", suggested, write)


def reveal(parent, path) -> None:
    """Shows a file or folder in the file manager (the portal, in the Flatpak)."""
    launcher = Gtk.FileLauncher(file=Gio.File.new_for_path(str(path)))
    try:
        launcher.open_containing_folder(parent, None, lambda *_: None)
    except GLib.Error:
        pass


# Scheduler and PDFs ----------------------------------------------------------------------------

class GLibScheduler:
    """Session.scheduler backed by GLib timeouts."""

    class Handle:
        def __init__(self, delay, fn):
            self.id = GLib.timeout_add(int(delay * 1000), self._fire, fn)

        def _fire(self, fn):
            self.id = 0
            fn()
            return False

        def cancel(self):
            if self.id:
                GLib.source_remove(self.id)
                self.id = 0

    def __call__(self, delay, fn):
        return GLibScheduler.Handle(delay, fn)


def poppler():
    """The Poppler module, or None if it isn't available."""
    try:
        gi.require_version("Poppler", "0.18")
        from gi.repository import Poppler
        return Poppler
    except (ImportError, ValueError):
        return None


def load_pdf(data: bytes):
    """(document, [page text], [page rotation]) with Poppler, from memory, so
    nothing could ever be written back to the file."""
    P = poppler()
    if P is None:
        raise RuntimeError("Poppler isn't available")
    doc = P.Document.new_from_bytes(GLib.Bytes.new(data), None)
    pages, rotations = [], []
    for i in range(doc.get_n_pages()):
        page = doc.get_page(i)
        pages.append(page.get_text() or "")
        rotations.append(0)
    return doc, pages, rotations
