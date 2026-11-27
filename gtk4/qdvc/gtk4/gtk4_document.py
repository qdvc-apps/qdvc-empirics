"""An empirical file's page: the document (text or PDF) with its margins,
the code and protocol palettes, the coding progress bar and the coding bar
(TextCodingView.swift, PDFCodingView.swift, CodingBar.swift, CodingMarks.swift).

Text files are shown in a Gtk.TextView in a reading column (Adw.Clamp)
with drawn margins on either side, all in one scrolled window so they
scroll together: on the left protocol segments (brackets, item labels,
summary bubbles) and speaker turns (a line, the name turned to read
upwards, centred on the visible part); on the right coding stripes in
lanes and the codes' labels. Highlights, dimming and underlines are text
tags, recomputed from the project, so the text itself is never changed by
coding. PDFs are drawn page by page with Poppler from memory, with the same
margins beside each page.

Offsets in the model are UTF-16 (qdvc.u16 converts); Gtk.TextIter offsets
and Poppler's character indices are code points.
"""

from __future__ import annotations

import math
from typing import Optional

from gi.repository import Adw, Gdk, GLib, Gtk, Pango, PangoCairo

from .. import progress as PG
from .. import textfold, u16
from .. import ui_prefs as U
from ..records import FileKind, ProtocolPart, TextSpan
from ..session import PROTOCOL_SEGMENT_COLOUR
from . import gtk4_widgets as w
from .gtk4_lists import fit_lines

LEFT_SEGMENTS = 132
LEFT_SPEAKERS = 30
STRIPE_LANE = 7
STRIPES_BASE = 18
LABELS_WIDTH = 168

READING_FONTS = {"system": "Sans", "serif": "Serif", "mono": "Monospace"}


def _dark() -> bool:
    return Adw.StyleManager.get_default().get_dark()


def _fg() -> tuple:
    return (0.92, 0.92, 0.92) if _dark() else (0.13, 0.13, 0.13)


def _rgba(hexstr: str, alpha: float) -> Gdk.RGBA:
    c = Gdk.RGBA()
    r, g, b = U.rgb(hexstr)
    c.red, c.green, c.blue, c.alpha = r, g, b, alpha
    return c


#: Find: every match, and the current one (GNOME yellow and dark yellow).
FIND_COLOUR = "#f6d32d"
FIND_CURRENT_COLOUR = "#e5a50a"


class DoubleClick:
    """Tells a double-click by its timing and distance, as GTK's settings
    define them. A GestureClick's own press count can't be trusted where
    another gesture claims the press: GtkTextView claims every press (to start
    selecting), which cancels the other gestures on it and resets their
    count, so it never reaches 2."""

    def __init__(self):
        settings = Gtk.Settings.get_default()
        self.time_ms = settings.get_property("gtk-double-click-time") if settings else 400
        self.distance = settings.get_property("gtk-double-click-distance") if settings else 5
        self._last = None

    def press(self, gesture, x: float, y: float) -> bool:
        """Call on every press; True on the second of a double-click."""
        t = gesture.get_current_event_time()
        last = self._last
        if last is not None and 0 <= t - last[0] <= self.time_ms \
                and abs(x - last[1]) <= self.distance and abs(y - last[2]) <= self.distance:
            self._last = None
            return True
        self._last = (t, x, y)
        return False


def _layout(cr, text: str, size: float = 9, bold: bool = False, width: int = -1, markup: bool = False):
    layout = PangoCairo.create_layout(cr)
    fd = Pango.FontDescription.from_string(f"Sans {'Bold ' if bold else ''}{size}")
    layout.set_font_description(fd)
    if markup:
        layout.set_markup(text, -1)
    else:
        layout.set_text(text, -1)
    if width > 0:
        layout.set_width(width * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    return layout


def assign_lanes(ranges: list) -> list:
    """Greedy lanes for vertical ranges [(top, bottom, …)]: overlapping
    ranges sit side by side."""
    ends: list = []
    lanes = []
    for r in ranges:
        top, bottom = r[0], r[1]
        for i, e in enumerate(ends):
            if e <= top:
                ends[i] = bottom
                lanes.append(i)
                break
        else:
            ends.append(bottom)
            lanes.append(len(ends) - 1)
    return lanes


# ---------------------------------------------------------------------------------------------
# Keys shared by the text and PDF views

def handle_coding_key(page, keyval: int, state) -> bool:
    """Single keys while reading (no Ctrl or Alt). Returns True if handled."""
    s = page.win.session
    if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK):
        return False
    name = Gdk.keyval_name(keyval) or ""
    lower = name.lower()
    if name in ("Return", "KP_Enter") or lower == "k":
        return s.open_code_palette()
    if lower in ("1", "2", "3", "4", "5", "6", "7", "8", "9") or name.startswith("KP_") and name[3:].isdigit() \
            and name[3:] != "0":
        if not s.can_code:
            return False
        s.apply_quick_code(int(name[-1]))
        return True
    if lower in ("0", "kp_0"):
        if not s.can_code:
            return False
        s.toggle_irrelevant()
        return True
    if lower == "h":
        if not s.has_text_selection:
            return False
        s.highlight_only()
        return True
    if lower == "q":
        return s.open_protocol_palette(ProtocolPart.PROMPT)
    if lower == "a":
        return s.open_protocol_palette(ProtocolPart.RESPONSE)
    if name == "bracketright":
        s.step_selection(1)
        return True
    if name == "bracketleft":
        s.step_selection(-1)
        return True
    if name in ("Delete", "BackSpace", "KP_Delete"):
        if s.has_text_selection or not s.focused_selection:
            return False
        page.win.delete_selection(s.focused_selection)
        return True
    if name == "Escape":
        s.close_palettes()
        s.focus_selection(None)
        page.view.clear_selection()
        return True
    if lower in ("t", "p", "s") and hasattr(page.view, "select_unit"):
        page.view.select_unit(lower)
        return True
    return False


# ---------------------------------------------------------------------------------------------
# The text view

class TextDocView:
    def __init__(self, page, file_key: str, text: str):
        self.page = page
        self.win = page.win
        self.s = page.win.session
        self.file = file_key
        self.text = text
        self.t = u16.u16(text)
        self._suppress = False
        self._sel_handle = 0
        self._tags: dict = {}
        self._stripe_hits: list = []
        self._label_hits: list = []
        self._bubble_hits: list = []
        self._segment_hits: list = []
        self._speaker_hits: list = []

        self.view = Gtk.TextView(editable=False, cursor_visible=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                 top_margin=24, bottom_margin=120, left_margin=8, right_margin=8, hexpand=True)
        self.view.add_css_class("reading")
        self.buffer = self.view.get_buffer()
        self.buffer.set_text(text)
        self.buffer.place_cursor(self.buffer.get_start_iter())
        self.left = Gtk.DrawingArea(content_width=LEFT_SEGMENTS + LEFT_SPEAKERS)
        self.left.set_draw_func(self._draw_left)
        self.right = Gtk.DrawingArea(content_width=STRIPES_BASE + LABELS_WIDTH)
        self.right.set_draw_func(self._draw_right)
        for da in (self.left, self.right):
            da.connect("resize", lambda *_: da.queue_draw())
        row = w.hbox(self.left, self.view, self.right, spacing=0)
        self.clamp = Adw.Clamp(child=row, maximum_size=self.s.reading_width + LEFT_SEGMENTS + LEFT_SPEAKERS +
                               STRIPES_BASE + LABELS_WIDTH, tightening_threshold=600)
        self.scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True, child=self.clamp)
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.vadj = self.scroller.get_vadjustment()
        self.vadj.connect("value-changed", self._scrolled)
        self.vadj.connect("changed", lambda *_: self.page.hints.queue())
        self.widget = self.scroller

        self.buffer.connect("mark-set", self._mark_set)
        click = Gtk.GestureClick(button=1)
        click.connect("released", self._clicked)
        self.view.add_controller(click)
        # Double-click on a coded highlight: the Inductive Coding Chart, its
        # open codes flashing. Caught first, so it doesn't also select a word.
        self._double = DoubleClick()
        double = Gtk.GestureClick(button=1)
        double.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        double.connect("pressed", self._double_clicked)
        self.view.add_controller(double)
        menu_click = Gtk.GestureClick(button=3)
        menu_click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        menu_click.connect("pressed", self._context_menu)
        self.view.add_controller(menu_click)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, kv, _code, st: handle_coding_key(self.page, kv, st))
        self.view.add_controller(keys)
        for da, fn in ((self.left, self._left_click), (self.right, self._right_click)):
            g = Gtk.GestureClick(button=1)
            g.connect("pressed", fn)
            da.add_controller(g)
        self._sized = False
        self.view.connect("map", lambda *_: GLib.timeout_add(120, self._restore_position))

    # Layout and fonts ---------------------------------------------------------------------

    def apply_prefs(self) -> None:
        cfg = self.s.config
        size = int(cfg.get("reading_size") or 15)
        family = READING_FONTS.get(cfg.get("reading_font"), "Serif")
        spacing = max(100, min(220, int(cfg.get("line_spacing") or 135))) / 100
        tag = self._tag("base", family=family, size_points=size)
        try:
            tag.set_property("line-height", spacing)
        except TypeError:
            self.view.set_pixels_inside_wrap(int(size * (spacing - 1) * 1.3))
        self.view.set_pixels_below_lines(int(size * 0.6))
        self.clamp.set_maximum_size(self.s.reading_width + self._left_width() + self._right_width())

    def _left_width(self) -> int:
        return LEFT_SEGMENTS + LEFT_SPEAKERS

    def _right_width(self) -> int:
        return STRIPES_BASE + (LABELS_WIDTH if self.s.config.get("show_code_names") else 0)

    def focus(self) -> None:
        self.view.grab_focus()

    # Offsets -------------------------------------------------------------------------------

    def _iter(self, u: int):
        return self.buffer.get_iter_at_offset(self.t.to_index(max(0, min(u, self.t.length))))

    def _u(self, it) -> int:
        return self.t.to_u16(it.get_offset())

    def _y_range(self, start: int, end: int):
        a = self.view.get_iter_location(self._iter(start))
        b = self.view.get_iter_location(self._iter(max(start, end - 1)))
        _, top = self.view.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, 0, a.y)
        _, bottom = self.view.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, 0, b.y + b.height)
        return top, max(bottom, top + 4)

    # Decorations -----------------------------------------------------------------------------

    def _tag(self, name: str, **props):
        tag = self._tags.get(name)
        if tag is None:
            tag = self.buffer.create_tag(name, **props)
            self._tags[name] = tag
        return tag

    def refresh(self) -> None:
        """Re-applies highlights, dimming and underlines, and redraws the
        margins."""
        self.apply_prefs()
        b = self.buffer
        start, end = b.get_start_iter(), b.get_end_iter()
        b.remove_all_tags(start, end)
        b.apply_tag(self._tag("base"), start, end)
        s = self.s
        layer = s.active_layer
        strength = max(10, min(80, int(s.config.get("highlight_strength") or 28))) / 100
        dim_tag = self._tag("dim", foreground_rgba=_rgba("#8c8c8c", 0.75))
        # Markdown headings in bold.
        f = s.project.files.get(self.file)
        if f is not None and f.kind is FileKind.MARKDOWN:
            bold = self._tag("bold", weight=Pango.Weight.BOLD)
            pos = 0
            for line in self.text.split("\n"):
                if line.lstrip().startswith("#"):
                    b.apply_tag(bold, b.get_iter_at_offset(pos), b.get_iter_at_offset(pos + len(line)))
                pos += len(line) + 1
        # Speaker headers.
        if s.show_speakers:
            head = self._tag("speaker", weight=Pango.Weight.BOLD, foreground_rgba=_rgba("#77767b", 1))
            for t in s.turns(self.file):
                b.apply_tag(head, self._iter(t.header.start), self._iter(t.header.end))
        # Time indicators, faint.
        for span in s.time_indicators(self.file):
            b.apply_tag(dim_tag, self._iter(span.start), self._iter(span.end))
        if layer is None:
            self._apply_find()
            self._queue_margins()
            return
        selections = layer.selections.get(self.file, [])
        relevant = [x for x in selections if not x.irrelevant]
        # Elementary segments, coloured by their innermost selection and a
        # little stronger where selections overlap; the focused one strongest.
        points = sorted({p for x in relevant for sp in x.spans for p in (sp.start, sp.end)})
        for a, z in zip(points, points[1:]):
            covering = [x for x in relevant if any(sp.start <= a and z <= sp.end for sp in x.spans)]
            if not covering:
                continue
            inner = min(covering, key=lambda x: x.total_length)
            colour = s.selection_colour(inner, layer)
            alpha = min(0.85, strength * (1 + 0.45 * (len(covering) - 1)))
            if s.focused_selection in {x.key for x in covering}:
                alpha = min(0.9, max(alpha, strength * 2.2))
            name = f"hl-{colour}-{int(alpha * 100)}"
            b.apply_tag(self._tag(name, background_rgba=_rgba(colour, alpha)), self._iter(a), self._iter(z))
        for x in selections:
            if x.irrelevant:
                for sp in x.spans:
                    b.apply_tag(dim_tag, self._iter(sp.start), self._iter(sp.end))
                    if x.key == s.focused_selection:
                        b.apply_tag(self._tag("irr-focus", background_rgba=_rgba("#8c8c8c", 0.18)),
                                    self._iter(sp.start), self._iter(sp.end))
        # Other visible layers, as underlines.
        if s.config.get("show_other_layers"):
            for other in s.project.layers:
                if other.key == layer.key or not s.is_layer_visible(other.key):
                    continue
                for x in other.selections.get(self.file, []):
                    if x.irrelevant:
                        continue
                    colour = s.selection_colour(x, other)
                    tag = self._tag(f"ul-{colour}", underline=Pango.Underline.SINGLE,
                                    underline_rgba=_rgba(colour, 0.9))
                    for sp in x.spans:
                        b.apply_tag(tag, self._iter(sp.start), self._iter(sp.end))
        self._apply_find()
        self._queue_margins()

    def _apply_find(self) -> None:
        """Find: every match, the current one stronger, over the coding."""
        s = self.s
        if not s.find_visible or s.open_file_key != self.file:
            return
        b = self.buffer
        table = b.get_tag_table()
        found = self._tag("find", background_rgba=_rgba(FIND_COLOUR, 0.45))
        current = self._tag("find-current", background_rgba=_rgba(FIND_CURRENT_COLOUR, 0.85))
        found.set_priority(table.get_size() - 1)        # above any highlight made since
        current.set_priority(table.get_size() - 1)
        for i, m in enumerate(s.find_matches):
            if m.page is None:
                b.apply_tag(current if i == s.find_current else found, self._iter(m.start), self._iter(m.end))

    def _queue_margins(self) -> None:
        self.left.queue_draw()
        self.right.queue_draw()
        GLib.timeout_add(60, lambda: (self.left.queue_draw(), self.right.queue_draw(), False)[2])

    # Selection, clicks and keys -------------------------------------------------------------------

    def _mark_set(self, buf, it, mark) -> None:
        if self._suppress or mark.get_name() not in ("insert", "selection_bound"):
            return
        if self._sel_handle:
            GLib.source_remove(self._sel_handle)
        self._sel_handle = GLib.timeout_add(60, self._report_selection)

    def _report_selection(self) -> bool:
        self._sel_handle = 0
        bounds = self.buffer.get_selection_bounds()
        spans = []
        if bounds:
            a, z = self._u(bounds[0]), self._u(bounds[1])
            if z > a:
                spans = [TextSpan(None, a, z - a)]
        if spans or self.s.has_text_selection:
            self.s.document_selection_changed(self.file, spans)
        return False

    def clear_selection(self) -> None:
        self._suppress = True
        ins = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        self.buffer.select_range(ins, ins)
        self._suppress = False

    def select(self, start: int, length: int) -> None:
        self.buffer.select_range(self._iter(start), self._iter(start + length))

    def _clicked(self, gesture, n, x, y) -> None:
        if self.buffer.get_selection_bounds():
            return
        bx, by = self.view.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(x), int(y))
        ok, it = self.view.get_iter_at_location(bx, by)
        if ok:
            self.s.document_clicked(self.file, None, self._u(it))

    def _double_clicked(self, gesture, n, x, y) -> None:
        # Counted here, not from n: the text view's own gesture claims each
        # press, which resets this gesture's count (DoubleClick).
        if not self._double.press(gesture, x, y):
            return
        bx, by = self.view.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(x), int(y))
        ok, it = self.view.get_iter_at_location(bx, by)
        if not ok:
            return
        rect = self.view.get_iter_location(it)
        if not (rect.x - 1 <= bx <= rect.x + max(rect.width, 2) + 1 and rect.y <= by <= rect.y + rect.height):
            return   # beside or after the text, not on a character
        if self.s.flash_open_codes_at(self.file, None, self._u(it)):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def select_unit(self, kind: str) -> None:
        caret = self._u(self.buffer.get_iter_at_mark(self.buffer.get_insert()))
        if kind == "t":
            turn = None
            from .. import interlocutors as TD
            turn = TD.turn_at(caret, self.s.turns(self.file))
            if turn is None or turn.body.length == 0:
                self.view.error_bell()
                return
            spans = PG.trim([turn.body], [self.text])
        else:
            i = self.t.to_index(caret)
            a = self.text.rfind("\n", 0, i) + 1
            z = self.text.find("\n", i)
            z = len(self.text) if z < 0 else z
            if kind == "s":
                para = self.text[a:z]
                rel = i - a
                starts = [0]
                for k, ch in enumerate(para):
                    if ch in ".!?…" and k + 1 < len(para) and para[k + 1] == " ":
                        starts.append(k + 2)
                bounds = list(zip(starts, starts[1:] + [len(para)]))
                for sa, sz in bounds:
                    if sa <= rel < sz or sa > rel:
                        a, z = a + sa, a + sz
                        break
            sa, sl = self.t.span_of(a, z)
            spans = PG.trim([TextSpan(None, sa, sl)], [self.text])
        if spans:
            self.select(spans[0].start, spans[0].length)

    def _context_menu(self, gesture, n, x, y) -> None:
        self.view.set_extra_menu(self.win.document_menu(None))

    # Scrolling and positions ---------------------------------------------------------------------

    def _scrolled(self, adj) -> None:
        self.left.queue_draw()
        self.page.hints.queue()
        bx, by = self.view.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, 0, int(adj.get_value()))
        ok, it = self.view.get_iter_at_location(0, max(0, by))
        if ok:
            self.s.remember_position(self.file, self._u(it))

    def hint_marks(self):
        """The active layer's selections in this file as (key, top,
        bottom), and the part on screen, all in the scrolled content's
        coordinates (for CodeHints)."""
        layer = self.s.active_layer
        if layer is None:
            return [], 0, 0
        ok, origin = self.view.compute_point(self.clamp, _point(0, 0))
        dy = origin.y if ok else 0
        marks = []
        for x in layer.selections.get(self.file, []):
            if x.spans:
                top, bottom = self._y_range(x.spans[0].start, x.spans[-1].end)
                marks.append((x.key, top + dy, bottom + dy))
        value = self.vadj.get_value()
        return marks, value, value + self.vadj.get_page_size()

    def _restore_position(self) -> bool:
        pos = self.s.positions.get(self.file)
        req = self.s.reveal
        if req is not None and req.file == self.file and req.spans:
            self.reveal(req.spans)
        elif pos:
            self._scroll_to(pos, top=True)
        self.refresh()
        return False

    def _scroll_to(self, offset: int, top: bool = False, tries: int = 6) -> None:
        # The text view sits whole inside the scroller, so the target is the iter's position in the
        # scrolled content (the clamp). Right after a page is built the layout may not be ready yet.
        loc = self.view.get_iter_location(self._iter(offset))
        x, y = self.view.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, loc.x, loc.y)
        ok, pt = self.view.compute_point(self.clamp, _point(x, y))
        page = self.vadj.get_page_size()
        if not ok or page <= 0 or self.vadj.get_upper() <= page and pt.y > page:
            if tries > 0:
                GLib.timeout_add(80, lambda: (self._scroll_to(offset, top, tries - 1), False)[1])
            return
        target = pt.y - (24 if top else page / 3)
        self.vadj.set_value(max(0, min(target, self.vadj.get_upper() - page)))

    def reveal(self, spans) -> None:
        if spans:
            self._scroll_to(spans[0].start)

    # Margins ---------------------------------------------------------------------------------------

    def _visible(self) -> tuple:
        v = self.vadj.get_value()
        return v, v + self.vadj.get_page_size()

    def _draw_left(self, area, cr, width, height) -> None:
        s = self.s
        self._segment_hits = []
        self._bubble_hits = []
        self._speaker_hits = []
        layer = s.active_layer
        fg = _fg()
        # Protocol segments: the active deductive layer's, or (on an
        # inductive layer) those of every visible deductive layer, lighter.
        sources = []
        if layer is not None and layer.is_deductive:
            sources = [(layer, 1.0)]
        elif layer is not None:
            sources = [(l, 0.45) for l in s.project.deductive_layers if s.is_layer_visible(l.key)]
        items = []
        for L, alpha in sources:
            for x in L.selections.get(self.file, []):
                if x.segment is None or not x.spans:
                    continue
                top, bottom = self._y_range(x.spans[0].start, x.spans[-1].end)
                items.append((top, bottom, x, L, alpha))
        items.sort(key=lambda t: (t[0], t[1]))
        lanes = assign_lanes(items)
        seg_r, seg_g, seg_b = U.rgb(PROTOCOL_SEGMENT_COLOUR)
        label_bottom = -1e9
        for (top, bottom, x, L, alpha), lane in zip(items, lanes):
            bx = LEFT_SEGMENTS - 8 - lane * 6
            focused = x.key == s.focused_selection
            cr.set_source_rgba(seg_r, seg_g, seg_b, alpha * (1 if focused else 0.8))
            cr.set_line_width(2.5 if focused else 1.6)
            if x.segment.part is ProtocolPart.PROMPT:
                cr.set_dash([3, 3])
            else:
                cr.set_dash([])
            cr.move_to(bx + 5, top + 1)
            cr.line_to(bx, top + 1)
            cr.line_to(bx, bottom - 1)
            cr.line_to(bx + 5, bottom - 1)
            cr.stroke()
            cr.set_dash([])
            self._segment_hits.append((bx - 4, top, bx + 6, bottom, x.key, L.key))
            # The item's label and its summary bubble, once per segment.
            title = s.protocol_item_title(x.segment.item)
            ly = max(top, label_bottom + 2)
            layout = _layout(cr, title, 8.5, bold=True, width=LEFT_SEGMENTS - 30)
            lw, lh = layout.get_pixel_size()
            cr.set_source_rgba(seg_r, seg_g, seg_b, alpha)
            cr.move_to(bx - 8 - lw, ly)
            PangoCairo.show_layout(cr, layout)
            part = _layout(cr, x.segment.part.label, 7.5)
            pw, ph = part.get_pixel_size()
            cr.set_source_rgba(*fg, 0.55 * alpha)
            cr.move_to(bx - 8 - pw, ly + lh)
            PangoCairo.show_layout(cr, part)
            summary = s.protocol_summary(L.key, self.file, x.segment.item)
            cy = ly + lh + ph + 7
            cx = bx - 14
            cr.set_source_rgba(seg_r, seg_g, seg_b, alpha)
            cr.arc(cx, cy, 5, 0, 2 * math.pi)
            if summary:
                cr.fill()
            else:
                cr.set_line_width(1.2)
                cr.set_dash([1.5, 1.5])
                cr.stroke()
                cr.set_dash([])
            self._bubble_hits.append((cx - 8, cy - 8, cx + 8, cy + 8, x.segment.item, L.key, summary))
            label_bottom = cy + 6
        # Speaker turns: a line beside each, the name turned to read upwards,
        # centred on the part of the line in view.
        if s.show_speakers and s.project.settings.interlocutor_layer:
            vis_top, vis_bottom = self._visible()
            offset = 0   # the margin starts at the top of the scrolled content
            x0 = LEFT_SEGMENTS + LEFT_SPEAKERS - 6
            for t in s.turns(self.file):
                if t.body.length == 0:
                    continue
                top, bottom = self._y_range(t.header.start, t.body.end)
                shade = s.speaker_shade(t.label, self.file)
                a = {"interviewee": 0.85, "researcher": 0.5, "unknown": 0.32}[shade]
                cr.set_source_rgba(*fg, a * 0.6)
                cr.set_line_width(1.5)
                cr.move_to(x0, top + 2)
                cr.line_to(x0, bottom - 2)
                cr.stroke()
                v_top = max(top, vis_top - offset)
                v_bottom = min(bottom, vis_bottom - offset)
                if v_bottom - v_top < 20:
                    continue
                name = s.speaker_name(t.label, self.file).upper()
                layout = _layout(cr, name, 7.5, bold=True)
                lw, lh = layout.get_pixel_size()
                lw = min(lw, v_bottom - v_top - 4)
                mid = (v_top + v_bottom) / 2
                cr.save()
                cr.set_source_rgba(*fg, a)
                cr.move_to(x0 - 4 - lh, mid + lw / 2)
                cr.rotate(-math.pi / 2)
                layout.set_width(int(lw * Pango.SCALE))
                layout.set_ellipsize(Pango.EllipsizeMode.END)
                PangoCairo.show_layout(cr, layout)
                cr.restore()
                # Double-click the name: the person in the Interactions Chart.
                person = s.person_for_speaker(t.label, self.file)
                if person:
                    self._speaker_hits.append((x0 - 6 - lh, mid - lw / 2 - 2, x0 + 3, mid + lw / 2 + 2, person))

    def _draw_right(self, area, cr, width, height) -> None:
        s = self.s
        self._stripe_hits = []
        self._label_hits = []
        layer = s.active_layer
        if layer is None or not s.config.get("show_stripes"):
            return
        items = []
        for x in layer.selections.get(self.file, []):
            if not x.spans:
                continue
            top, bottom = self._y_range(x.spans[0].start, x.spans[-1].end)
            items.append((top, bottom, x))
        items.sort(key=lambda t: (t[0], t[1]))
        lanes = assign_lanes(items)
        n_lanes = max(lanes, default=-1) + 1
        stripes_w = max(STRIPES_BASE, 6 + n_lanes * STRIPE_LANE)
        labels = []
        for (top, bottom, x), lane in zip(items, lanes):
            sx = 6 + lane * STRIPE_LANE
            focused = x.key == s.focused_selection
            if x.irrelevant:
                cr.set_source_rgba(0.55, 0.55, 0.55, 0.8)
                cr.set_line_width(2)
                cr.set_dash([3, 3])
                cr.move_to(sx + 2, top)
                cr.line_to(sx + 2, bottom)
                cr.stroke()
                cr.set_dash([])
            else:
                colour = s.selection_colour(x, layer)
                r, g, b = U.rgb(colour)
                cr.set_source_rgba(r, g, b, 1.0 if focused else 0.85)
                _rounded(cr, sx, top, 5 if focused else 4, bottom - top, 2)
                cr.fill()
                if x.segment is None:
                    tags = s.tags_of(x.key, layer)
                    if tags:
                        labels.append((top, tags, x.key))
            self._stripe_hits.append((sx - 2, top, sx + 7, bottom, x.key))
        if not s.config.get("show_code_names") or width - stripes_w < 60:
            return
        lx = stripes_w + 4
        avail = int(width - lx - 4)
        next_y = -1e9
        for top, tags, key in labels:
            ids = " · ".join(s.wid(t.key) for t in tags if s.wid(t.key))
            y = max(top, next_y + 3)
            label_top = y
            if ids:
                lay = _layout(cr, ids, 7.5, width=avail)
                r, g, b = U.readable(tags[0].colour, _dark())
                cr.set_source_rgba(r, g, b, 0.9)
                cr.move_to(lx, y)
                PangoCairo.show_layout(cr, lay)
                y += lay.get_pixel_size()[1]
            for t in tags:
                lay = _layout(cr, t.name, 8, bold=True, width=avail)
                r, g, b = U.readable(t.colour, _dark())
                cr.set_source_rgba(r, g, b, 1)
                cr.move_to(lx, y)
                PangoCairo.show_layout(cr, lay)
                y += lay.get_pixel_size()[1]
            self._label_hits.append((lx - 2, label_top - 2, width, y + 2, key))
            next_y = y

    def _left_click(self, gesture, n, x, y) -> None:
        if n == 2:
            for x0, y0, x1, y1, person in self._speaker_hits:
                if x0 <= x <= x1 and y0 <= y <= y1:
                    self.s.flash_person(person)
                    return
        for x0, y0, x1, y1, item, layer, summary in self._bubble_hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                self.win.edit_protocol_summary(layer, self.file, item)
                return
        for x0, y0, x1, y1, key, layer in self._segment_hits:
            if x0 <= x <= x1 and y0 <= y <= y1 and layer == self.s.active_layer_key:
                self.s.focus_selection(key)
                return

    def _right_click(self, gesture, n, x, y) -> None:
        for x0, y0, x1, y1, key in self._stripe_hits + self._label_hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                # Double-click a stripe or a code's name: its open codes in
                # the Inductive Coding Chart.
                if n == 2 and self.s.flash_open_codes_of(key):
                    return
                self.s.focus_selection(key)
                return


def _point(x, y):
    from gi.repository import Graphene
    p = Graphene.Point()
    p.x, p.y = x, y
    return p


def _rounded(cr, x, y, w_, h, r) -> None:
    r = min(r, w_ / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w_ - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w_ - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


# ---------------------------------------------------------------------------------------------
# PDFs

class PdfPageArea(Gtk.DrawingArea):
    def __init__(self, view, index: int):
        super().__init__()
        self.v = view
        self.index = index
        self.set_focusable(False)
        self.set_draw_func(self._draw)
        drag = Gtk.GestureDrag(button=1)
        drag.connect("drag-begin", self._begin)
        drag.connect("drag-update", self._update)
        drag.connect("drag-end", self._end)
        self.add_controller(drag)
        menu = Gtk.GestureClick(button=3)
        menu.connect("pressed", self._menu)
        self.add_controller(menu)
        self._double = DoubleClick()
        double = Gtk.GestureClick(button=1)
        double.connect("pressed", self._double_click)
        self.add_controller(double)
        self._start = None

    # Geometry: page space (Poppler's, points) to widget space.
    def _turn(self) -> int:
        f = self.v.s.project.files.get(self.v.file)
        return f.rotations.get(self.index, 0) if f else 0

    def _to_widget(self, x, y):
        sc = self.v.scale
        pw, ph = self.v.sizes[self.index]
        t = self._turn()
        if t == 90:
            return (ph - y) * sc, x * sc
        if t == 180:
            return (pw - x) * sc, (ph - y) * sc
        if t == 270:
            return y * sc, (pw - x) * sc
        return x * sc, y * sc

    def _to_page(self, wx, wy):
        sc = self.v.scale
        pw, ph = self.v.sizes[self.index]
        x, y = wx / sc, wy / sc
        t = self._turn()
        if t == 90:
            return y, ph - x
        if t == 180:
            return pw - x, ph - y
        if t == 270:
            return pw - y, x
        return x, y

    def widget_size(self):
        pw, ph = self.v.sizes[self.index]
        sc = self.v.scale
        if self._turn() in (90, 270):
            return int(ph * sc), int(pw * sc)
        return int(pw * sc), int(ph * sc)

    def rect_of(self, r):
        x1, y1 = self._to_widget(r.x1, r.y1)
        x2, y2 = self._to_widget(r.x2, r.y2)
        return min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)

    def _draw(self, area, cr, width, height) -> None:
        v = self.v
        page = v.page_obj(self.index)
        cr.set_source_rgb(1, 1, 1)
        cr.rectangle(0, 0, width, height)
        cr.fill()
        if page is None:
            return
        cr.save()
        sc = v.scale
        pw, ph = v.sizes[self.index]
        t = self._turn()
        if t == 90:
            cr.translate(ph * sc, 0)
        elif t == 180:
            cr.translate(pw * sc, ph * sc)
        elif t == 270:
            cr.translate(0, pw * sc)
        cr.rotate(math.radians(t))
        cr.scale(sc, sc)
        page.render(cr)
        cr.restore()
        # Highlights from the active layer, by their characters' boxes.
        s = v.s
        layer = s.active_layer
        strength = max(10, min(80, int(s.config.get("highlight_strength") or 28))) / 100
        for x in (layer.selections.get(v.file, []) if layer is not None else []):
            colour = "#8c8c8c" if x.irrelevant else s.selection_colour(x, layer)
            alpha = (0.25 if x.irrelevant else strength) * (2 if x.key == s.focused_selection else 1)
            r, g, b = U.rgb(colour)
            cr.set_source_rgba(r, g, b, min(0.85, alpha))
            for sp in x.spans:
                if sp.page == self.index:
                    for rx, ry, rw, rh in v.line_boxes(self.index, sp.start, sp.end):
                        cr.rectangle(rx, ry, rw, rh)
            cr.fill()
        # The text being selected.
        sel = v.selection
        if sel is not None and sel[0] == self.index and sel[2] > sel[1]:
            cr.set_source_rgba(0.21, 0.52, 0.89, 0.30)
            for rx, ry, rw, rh in v.line_boxes(self.index, sel[1], sel[2]):
                cr.rectangle(rx, ry, rw, rh)
            cr.fill()
        # Find: every match on this page, the current one stronger.
        if s.find_visible and s.open_file_key == v.file:
            for i, m in enumerate(s.find_matches):
                if m.page != self.index:
                    continue
                r, g, b = U.rgb(FIND_CURRENT_COLOUR if i == s.find_current else FIND_COLOUR)
                cr.set_source_rgba(r, g, b, 0.85 if i == s.find_current else 0.45)
                for rx, ry, rw, rh in v.line_boxes(self.index, m.start, m.end):
                    cr.rectangle(rx, ry, rw, rh)
                cr.fill()

    def _char_at(self, wx, wy, exact: bool = False) -> int:
        """The character nearest a point; with ``exact``, -1 unless the point
        is on (or within a point or two of) a character."""
        x, y = self._to_page(wx, wy)
        rects = self.v.rects(self.index)
        best, best_d = 0, 1e18
        for i, r in enumerate(rects):
            dx = 0 if r.x1 <= x <= r.x2 else min(abs(x - r.x1), abs(x - r.x2))
            dy = 0 if r.y1 <= y <= r.y2 else min(abs(y - r.y1), abs(y - r.y2))
            d = dy * 4 + dx
            if d < best_d:
                best, best_d = i, d
                if d == 0:
                    break
        if exact and best_d > 2:
            return -1
        return best

    def _begin(self, g, x, y) -> None:
        self.v.view.grab_focus()
        self._start = (x, y, self._char_at(x, y))
        self.v.selection = None
        self.queue_draw()

    def _update(self, g, dx, dy) -> None:
        if self._start is None:
            return
        x, y, a = self._start
        b = self._char_at(x + dx, y + dy)
        lo, hi = min(a, b), max(a, b) + 1
        t = self.v.u(self.index)
        self.v.selection = (self.index, t.to_u16(lo), t.to_u16(min(hi, len(t.text))))
        self.queue_draw()

    def _end(self, g, dx, dy) -> None:
        if self._start is None:
            return
        x, y, a = self._start
        self._start = None
        if abs(dx) < 3 and abs(dy) < 3:
            self.v.selection = None
            t = self.v.u(self.index)
            self.v.s.document_clicked(self.v.file, self.index, t.to_u16(a))
            self.queue_draw()
            return
        sel = self.v.selection
        if sel is not None:
            self.v.s.document_selection_changed(self.v.file, [TextSpan(sel[0], sel[1], sel[2] - sel[1])])

    def _double_click(self, g, n, x, y) -> None:
        """Double-click on a coded highlight: the Inductive Coding Chart, its
        open codes flashing. (Counted here, as the drag gesture may claim the
        press: DoubleClick.)"""
        if not self._double.press(g, x, y):
            return
        i = self._char_at(x, y, exact=True)
        if i < 0:
            return
        t = self.v.u(self.index)
        self.v.s.flash_open_codes_at(self.v.file, self.index, t.to_u16(i))

    def _menu(self, g, n, x, y) -> None:
        menu = self.v.win.document_menu(self.index)
        pop = Gtk.PopoverMenu.new_from_model(menu)
        pop.set_parent(self)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        pop.set_has_arrow(False)
        pop.popup()


class PdfMargin(Gtk.DrawingArea):
    def __init__(self, view, index: int, side: str):
        super().__init__()
        self.v = view
        self.index = index
        self.side = side
        self.hits: list = []
        self.set_draw_func(self._draw)
        g = Gtk.GestureClick(button=1)
        g.connect("pressed", self._click)
        self.add_controller(g)

    def _boxes(self, x):
        top, bottom = None, None
        for sp in x.spans:
            if sp.page != self.index:
                continue
            for rx, ry, rw, rh in self.v.line_boxes(self.index, sp.start, sp.end):
                top = ry if top is None else min(top, ry)
                bottom = ry + rh if bottom is None else max(bottom, ry + rh)
        return top, bottom

    def _draw(self, area, cr, width, height) -> None:
        s = self.v.s
        layer = s.active_layer
        self.hits = []
        if layer is None:
            return
        if self.side == "right":
            if not s.config.get("show_stripes"):
                return
            items = []
            for x in layer.selections.get(self.v.file, []):
                top, bottom = self._boxes(x)
                if top is not None:
                    items.append((top, bottom, x))
            items.sort(key=lambda t: (t[0], t[1]))
            lanes = assign_lanes(items)
            n = max(lanes, default=-1) + 1
            lx = 8 + n * STRIPE_LANE
            next_y = -1e9
            for (top, bottom, x), lane in zip(items, lanes):
                sx = 4 + lane * STRIPE_LANE
                if x.irrelevant:
                    cr.set_source_rgba(0.55, 0.55, 0.55, 0.8)
                    cr.set_dash([3, 3])
                    cr.set_line_width(2)
                    cr.move_to(sx + 2, top)
                    cr.line_to(sx + 2, bottom)
                    cr.stroke()
                    cr.set_dash([])
                else:
                    r, g, b = U.rgb(s.selection_colour(x, layer))
                    cr.set_source_rgba(r, g, b, 0.9)
                    _rounded(cr, sx, top, 4, max(4, bottom - top), 2)
                    cr.fill()
                self.hits.append((sx - 2, top, sx + 7, bottom, x.key))
                first_page = x.spans and x.spans[0].page == self.index
                if s.config.get("show_code_names") and not x.irrelevant and x.segment is None and first_page \
                        and width - lx > 50:
                    y = max(top, next_y + 3)
                    for t in s.tags_of(x.key, layer):
                        lay = _layout(cr, t.name, 8, bold=True, width=int(width - lx - 2))
                        r, g, b = U.readable(t.colour, _dark())
                        cr.set_source_rgba(r, g, b, 1)
                        cr.move_to(lx, y)
                        PangoCairo.show_layout(cr, lay)
                        y += lay.get_pixel_size()[1]
                    next_y = y
        else:
            sources = [(layer, 1.0)] if layer.is_deductive else \
                [(l, 0.45) for l in s.project.deductive_layers if s.is_layer_visible(l.key)]
            r, g, b = U.rgb(PROTOCOL_SEGMENT_COLOUR)
            next_y = -1e9
            for L, alpha in sources:
                for x in L.selections.get(self.v.file, []):
                    if x.segment is None:
                        continue
                    top, bottom = self._boxes(x)
                    if top is None:
                        continue
                    bx = width - 8
                    cr.set_source_rgba(r, g, b, alpha)
                    cr.set_line_width(1.6)
                    cr.set_dash([3, 3] if x.segment.part is ProtocolPart.PROMPT else [])
                    cr.move_to(bx + 5, top)
                    cr.line_to(bx, top)
                    cr.line_to(bx, bottom)
                    cr.line_to(bx + 5, bottom)
                    cr.stroke()
                    cr.set_dash([])
                    self.hits.append((bx - 4, top, bx + 6, bottom, x.key))
                    if x.spans[0].page != self.index:
                        continue
                    y = max(top, next_y + 2)
                    lay = _layout(cr, s.segment_title(x.segment), 8, bold=True, width=int(width - 22))
                    lw, lh = lay.get_pixel_size()
                    cr.move_to(bx - 8 - lw, y)
                    PangoCairo.show_layout(cr, lay)
                    summary = s.protocol_summary(L.key, self.v.file, x.segment.item)
                    cy = y + lh + 7
                    cr.arc(bx - 14, cy, 5, 0, 2 * math.pi)
                    if summary:
                        cr.fill()
                    else:
                        cr.set_dash([1.5, 1.5])
                        cr.stroke()
                        cr.set_dash([])
                    self.hits.append((bx - 22, cy - 8, bx - 6, cy + 8, ("bubble", x.segment.item, L.key)))
                    next_y = cy + 6

    def _click(self, g, n, x, y) -> None:
        for x0, y0, x1, y1, key in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                if isinstance(key, tuple):
                    self.v.win.edit_protocol_summary(key[2], self.v.file, key[1])
                elif n == 2 and self.v.s.flash_open_codes_of(key):
                    pass    # a stripe's open codes, in the Inductive Coding Chart
                else:
                    self.v.s.focus_selection(key)
                return


class PdfDocView:
    def __init__(self, page, file_key: str, document, pages: list):
        self.page = page
        self.win = page.win
        self.s = page.win.session
        self.file = file_key
        self.doc = document
        self.texts = pages
        self._pages: dict = {}
        self._rects: dict = {}
        self._u: dict = {}
        self.sizes = []
        for i in range(len(pages)):
            p = self.page_obj(i)
            size = p.get_size() if p is not None else (612, 792)
            self.sizes.append((size[0], size[1]) if isinstance(size, tuple) else (size.width, size.height))
        self.scale = 1.2
        self.selection = None
        self.rows = []
        self.view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, focusable=True,
                            margin_top=18, margin_bottom=60)
        for i in range(len(pages)):
            left = PdfMargin(self, i, "left")
            left.set_size_request(LEFT_SEGMENTS, -1)
            area = PdfPageArea(self, i)
            right = PdfMargin(self, i, "right")
            right.set_size_request(STRIPES_BASE + LABELS_WIDTH, -1)
            row = w.hbox(left, area, right, spacing=6, halign=Gtk.Align.CENTER)
            self.rows.append((left, area, right))
            self.view.append(row)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, kv, _code, st: handle_coding_key(self.page, kv, st))
        self.view.add_controller(keys)
        self.scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True, child=self.view)
        self.scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.widget = self.scroller
        self.scroller.connect("notify::width", lambda *_: self._fit())
        self.scroller.get_vadjustment().connect("value-changed", lambda *_: self.page.hints.queue())
        self._hint_marks = None
        self.scroller.get_vadjustment().connect("changed", self._layout_changed)
        GLib.idle_add(lambda: (self._fit(), False)[1])

    def page_obj(self, i: int):
        if i not in self._pages:
            try:
                self._pages[i] = self.doc.get_page(i)
            except Exception:
                self._pages[i] = None
        return self._pages[i]

    def rects(self, i: int) -> list:
        if i not in self._rects:
            p = self.page_obj(i)
            rects = []
            if p is not None:
                try:
                    ok, rects = p.get_text_layout()
                    rects = list(rects or [])
                except Exception:
                    rects = []
            self._rects[i] = rects
        return self._rects[i]

    def u(self, i: int):
        if i not in self._u:
            self._u[i] = u16.U16(self.texts[i] if i < len(self.texts) else "")
        return self._u[i]

    def line_boxes(self, i: int, start: int, end: int) -> list:
        """Widget-space boxes for characters [start, end) (UTF-16) of a
        page, joined line by line."""
        t = self.u(i)
        rects = self.rects(i)
        a, z = t.to_index(start), t.to_index(end)
        area = self.rows[i][1]
        out = []
        for k in range(a, min(z, len(rects))):
            if k < len(t.text) and t.text[k] == "\n":
                continue
            x, y, wd, ht = area.rect_of(rects[k])
            if wd <= 0 or ht <= 0:
                continue
            if out and abs(out[-1][1] - y) < ht * 0.5 and x >= out[-1][0] - 1:
                ox, oy, ow, oh = out[-1]
                nx2 = max(ox + ow, x + wd)
                out[-1] = (ox, min(oy, y), nx2 - ox, max(oy + oh, y + ht) - min(oy, y))
            else:
                out.append((x, y, wd, ht))
        return out

    def _fit(self) -> None:
        width = self.scroller.get_width()
        if width <= 0:
            return
        avail = max(300, min(width - LEFT_SEGMENTS - STRIPES_BASE - LABELS_WIDTH - 40, self.s.reading_width + 160))
        widest = max(((ph if area._turn() in (90, 270) else pw) for (pw, ph), (_, area, _) in
                      zip(self.sizes, self.rows)), default=612)
        self.scale = max(0.4, avail / widest)
        for left, area, right in self.rows:
            ww, hh = area.widget_size()
            area.set_size_request(ww, hh)
            left.set_size_request(LEFT_SEGMENTS, hh)
            right.set_size_request(STRIPES_BASE + LABELS_WIDTH, hh)
        self.refresh()

    def refresh(self) -> None:
        self._hint_marks = None  # positions move with the scale and the selections
        for left, area, right in self.rows:
            ww, hh = area.widget_size()
            if area.get_width() and abs(area.get_width() - ww) > 1:
                area.set_size_request(ww, hh)
                left.set_size_request(LEFT_SEGMENTS, hh)
                right.set_size_request(STRIPES_BASE + LABELS_WIDTH, hh)
            area.queue_draw()
            left.queue_draw()
            right.queue_draw()

    def apply_prefs(self) -> None:
        self._fit()

    def clear_selection(self) -> None:
        self.selection = None
        self.refresh()

    def focus(self) -> None:
        self.view.grab_focus()

    def _layout_changed(self, *_) -> None:
        self._hint_marks = None
        self.page.hints.queue()

    def hint_marks(self):
        """The active layer's selections in this file as (key, top,
        bottom), one per page a selection is on, and the part on screen, in
        the scrolled content's coordinates (for CodeHints)."""
        layer = self.s.active_layer
        adj = self.scroller.get_vadjustment()
        value = adj.get_value()
        if layer is None:
            return [], 0, 0
        if self._hint_marks is not None:
            return self._hint_marks, value, value + adj.get_page_size()
        offsets = {}
        marks = []
        for x in layer.selections.get(self.file, []):
            pages = {}
            for sp in x.spans:
                if sp.page is None or sp.page >= len(self.rows):
                    continue
                for _bx, by, _bw, bh in self.line_boxes(sp.page, sp.start, sp.end):
                    a, z = pages.get(sp.page, (by, by + bh))
                    pages[sp.page] = (min(a, by), max(z, by + bh))
            for i, (a, z) in pages.items():
                if i not in offsets:
                    ok, pt = self.rows[i][1].compute_point(self.view, _point(0, 0))
                    offsets[i] = pt.y if ok else None
                if offsets[i] is not None:
                    marks.append((x.key, a + offsets[i], z + offsets[i]))
        self._hint_marks = marks
        return marks, value, value + adj.get_page_size()

    def reveal(self, spans) -> None:
        if not spans or spans[0].page is None:
            return
        i = spans[0].page
        if i >= len(self.rows):
            return
        boxes = self.line_boxes(i, spans[0].start, spans[0].end)
        area = self.rows[i][1]
        ok, pt = area.compute_point(self.view, _point(0, boxes[0][1] if boxes else 0))
        if ok:
            adj = self.scroller.get_vadjustment()
            adj.set_value(max(0, pt.y - adj.get_page_size() / 3))


# ---------------------------------------------------------------------------------------------
# Palettes

class CodePalette(Gtk.Box):
    """Return, K or Ctrl+K: type to find a code (by name, description or
    working identifier, "oc 12") or a new code's name; Return applies,
    Ctrl+Return makes a new code with the name typed."""

    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER,
                         valign=Gtk.Align.START, margin_top=12, width_request=440)
        self.win = win
        self.s = win.session
        self.add_css_class("card")
        self.add_css_class("palette")
        self.entry = Gtk.SearchEntry(hexpand=True)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.add_css_class("navigation-sidebar")
        self.list.connect("row-activated", lambda _l, row: self._activate(row.data))
        sc = Gtk.ScrolledWindow(child=self.list, propagate_natural_height=True, max_content_height=320)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.hint = w.label("", "caption", "dim")
        self.append(self.entry)
        self.append(sc)
        self.append(self.hint)
        self.entry.connect("search-changed", lambda *_: self.fill())
        self.entry.connect("activate", lambda *_: self._activate_selected())
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.entry.add_controller(keys)
        self.rows: list = []

    def open(self) -> None:
        self.entry.set_text("")
        noun = self.s.code_noun
        self.entry.set_placeholder_text(f"Apply {noun} to the selection…" if self.s.has_text_selection
                                        else f"Add an {noun} to the selection…")
        self.hint.set_text(f"Return apply   ↑↓ choose   Ctrl+Return new {noun} with this name   Esc close")
        self.fill()
        self.set_visible(True)
        self.entry.grab_focus()

    def _rank(self, tag, q: str):
        squeezed = q.replace(" ", "").lower()
        if self.s.wid(tag.key).replace(" ", "").lower() == squeezed:
            return 0
        n = textfold.fold_chars(tag.name)
        fq = textfold.fold_chars(q)
        if n.startswith(fq):
            return 0
        words = n.replace("-", " ").replace("/", " ").split()
        if any(wd.startswith(fq) for wd in words):
            return 1
        if fq in n:
            return 2
        if fq in textfold.fold_chars(tag.detail or ""):
            return 3
        return None

    def fill(self) -> None:
        w.clear(self.list)
        q = textfold.trim_spaces(self.entry.get_text())
        tags = [t for t in self.s.active_tags if t is not None]
        if not q:
            quick = [next((t for t in tags if t.key == k), None) for k in self.s.quick_codes]
            quick = [t for t in quick if t is not None]
            rest = sorted((t for t in tags if t.key not in self.s.quick_codes),
                          key=lambda t: textfold.standard_key(t.name))
            rows = [("tag", t) for t in quick + rest]
        else:
            ranked = [(self._rank(t, q), t) for t in tags]
            ranked = sorted(((r, t) for r, t in ranked if r is not None),
                            key=lambda rt: (rt[0], textfold.standard_key(rt[1].name)))
            rows = [("tag", t) for _, t in ranked]
            if not any(textfold.same_name(t.name, q) for t in tags):
                rows.append(("new", q))
        applied = set()
        if self.s.focused_selection and not self.s.has_text_selection:
            applied = {t.key for t in self.s.tags_of(self.s.focused_selection)}
        self.rows = rows
        lines = self.s.row_lines    # each row as many lines tall as the Lines menu says
        for kind, data in rows:
            if kind == "tag":
                slot = self.s.quick_slot(data.key)
                name = w.label(data.name, ellipsize=True, hexpand=True)
                box = w.hbox(w.dot(data.colour), name,
                             w.label(self.s.wid(data.key), "dim", "caption"),
                             w.icon("object-select-symbolic", "Already on this selection") if data.key in applied
                             else None,
                             w.label(str(slot), "quick-slot") if slot else None, spacing=8)
                if data.detail:
                    box.set_tooltip_text(data.detail)
                fit_lines(name, lines, box)
            else:
                name = w.label(f"New {self.s.code_noun} “{data}”", ellipsize=True, hexpand=True)
                box = w.hbox(w.icon("list-add-symbolic"), name, spacing=8)
                fit_lines(name, lines, box)
            box.add_css_class("palette-row")
            row = Gtk.ListBoxRow(child=box)
            row.data = (kind, data)
            self.list.append(row)
        first = self.list.get_row_at_index(0)
        if first is not None:
            self.list.select_row(first)

    def _key(self, ctrl, keyval, code, state) -> bool:
        name = Gdk.keyval_name(keyval)
        if name == "Escape":
            self.win.session.close_palettes()
            return True
        if name in ("Down", "Up"):
            row = self.list.get_selected_row()
            i = row.get_index() if row else -1
            nxt = self.list.get_row_at_index(max(0, i + (1 if name == "Down" else -1)))
            if nxt is not None:
                self.list.select_row(nxt)
                nxt.grab_focus()
                self.entry.grab_focus()
            return True
        if name in ("Return", "KP_Enter") and state & Gdk.ModifierType.CONTROL_MASK:
            q = textfold.trim(self.entry.get_text())
            if q:
                self.s.apply_new_code(q)
            return True
        return False

    def _activate_selected(self) -> None:
        row = self.list.get_selected_row()
        if row is not None:
            self._activate(row.data)

    def _activate(self, data) -> None:
        kind, value = data
        if kind == "tag":
            self.s.apply_code(value.key)
        else:
            self.s.apply_new_code(value)
        self.win.refocus_document()


class ProtocolPalette(Gtk.Box):
    """Q and A on a deductive layer: mark the text as an item's prompt or
    response; type a number or words to filter, Tab switches the part."""

    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER,
                         valign=Gtk.Align.START, margin_top=12, width_request=460)
        self.win = win
        self.s = win.session
        self.add_css_class("card")
        self.add_css_class("palette")
        self.prompt_btn = Gtk.ToggleButton(label="Prompt (Q)")
        self.response_btn = Gtk.ToggleButton(label="Response (A)", group=self.prompt_btn)
        self.prompt_btn.connect("toggled", lambda *_: self.fill())
        self.entry = Gtk.SearchEntry(hexpand=True)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.add_css_class("navigation-sidebar")
        self.list.connect("row-activated", lambda _l, row: self._mark(row.data))
        sc = Gtk.ScrolledWindow(child=self.list, propagate_natural_height=True, max_content_height=340)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        parts = w.hbox(self.prompt_btn, self.response_btn, spacing=0)
        parts.add_css_class("linked")
        self.append(w.hbox(self.entry, parts))
        self.append(sc)
        self.append(w.label("Return mark   ↑↓ choose   Tab prompt / response   Esc close", "caption", "dim"))
        self.entry.connect("search-changed", lambda *_: self.fill())
        self.entry.connect("activate", lambda *_: self._mark_selected())
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.entry.add_controller(keys)

    @property
    def part(self) -> ProtocolPart:
        return ProtocolPart.PROMPT if self.prompt_btn.get_active() else ProtocolPart.RESPONSE

    def open(self) -> None:
        part = self.s.protocol_palette or ProtocolPart.RESPONSE
        (self.prompt_btn if part is ProtocolPart.PROMPT else self.response_btn).set_active(True)
        self.entry.set_text("")
        self.entry.set_placeholder_text("Protocol item…")
        self.fill()
        self.set_visible(True)
        self.entry.grab_focus()

    def fill(self) -> None:
        w.clear(self.list)
        s = self.s
        file = s.text_selection_file or (s.index.file_of.get(s.focused_selection) if s.focused_selection else None) \
            or s.open_file_key or ""
        q = textfold.fold_chars(textfold.trim(self.entry.get_text()))
        current = None
        if s.focused_selection and not s.has_text_selection:
            sel = s.project.selection(s.focused_selection)
            current = sel.segment if sel else None
        for pr in s.segment_protocols(file):
            if not pr.items:
                self.list.append(Gtk.ListBoxRow(child=w.label(f"{pr.title} has no items yet", "dim"),
                                                activatable=False))
                continue
            for n, item in enumerate(pr.items, 1):
                text = f"{n} {item.label} {item.text}"
                if q and not (textfold.fold_chars(text).find(q) >= 0 or str(n) == q):
                    continue
                box = w.hbox(w.label(str(n), "numeric", width_chars=2),
                             w.vbox(w.label(item.label or "Untitled", ellipsize=True),
                                    w.label(item.text, "caption", "dim", ellipsize=True) if item.text else None,
                                    spacing=0, hexpand=True),
                             w.icon("object-select-symbolic", "This selection's item now")
                             if current is not None and current.item == item.key and current.part is self.part
                             else None, spacing=8)
                box.add_css_class("palette-row")
                row = Gtk.ListBoxRow(child=box)
                row.data = item.key
                self.list.append(row)
        first = self.list.get_row_at_index(0)
        if first is not None:
            self.list.select_row(first)

    def _key(self, ctrl, keyval, code, state) -> bool:
        name = Gdk.keyval_name(keyval)
        if name == "Escape":
            self.s.close_palettes()
            return True
        if name in ("Tab", "ISO_Left_Tab"):
            (self.response_btn if self.prompt_btn.get_active() else self.prompt_btn).set_active(True)
            return True
        if name in ("Down", "Up"):
            row = self.list.get_selected_row()
            i = row.get_index() if row else -1
            nxt = self.list.get_row_at_index(max(0, i + (1 if name == "Down" else -1)))
            if nxt is not None:
                self.list.select_row(nxt)
            return True
        return False

    def _mark_selected(self) -> None:
        row = self.list.get_selected_row()
        if row is not None and getattr(row, "data", None):
            self._mark(row.data)

    def _mark(self, item) -> None:
        if item:
            self.s.mark_segment(item, self.part)
            self.win.refocus_document()


# ---------------------------------------------------------------------------------------------
# Progress and coding bar

class ProgressStrip(Gtk.DrawingArea):
    def __init__(self, session, file: str):
        super().__init__(content_height=4, hexpand=True)
        self.s = session
        self.file = file
        self.value: Optional[PG.CodingProgress] = None
        self.set_draw_func(self._draw)

    def update(self) -> None:
        self.value = self.s.coding_progress(self.file)
        v = self.value
        if v is None or v.total == 0:
            self.set_tooltip_text(None)
        else:
            self.set_tooltip_text(f"Coded {v.fraction(v.coded):.0%} · irrelevant {v.fraction(v.irrelevant):.0%} · "
                                  f"still to do {v.fraction(v.pending):.0%} (in {self.s.active_layer.name if self.s.active_layer else 'this layer'})")
        self.queue_draw()

    def _draw(self, area, cr, width, height) -> None:
        cr.set_source_rgba(*_fg(), 0.08)
        cr.rectangle(0, 0, width, height)
        cr.fill()
        v = self.value
        if v is None or v.total == 0:
            return
        x = 0.0
        for part, colour in ((v.coded, U.STATUS_COLOURS["coded"]), (v.irrelevant, "#9a9996")):
            wd = width * v.fraction(part)
            cr.set_source_rgb(*U.rgb(colour))
            cr.rectangle(x, 0, wd, height)
            cr.fill()
            x += wd


class CodingBar(Gtk.Box):
    def __init__(self, page):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.page = page
        self.win = page.win
        self.s = page.win.session
        self.add_css_class("codingbar")
        self.left = w.hbox(spacing=6, hexpand=True)
        self.quick = w.hbox(spacing=2)
        keys = Gtk.MenuButton(icon_name="input-keyboard-symbolic", tooltip_text="Keyboard shortcuts for coding")
        keys.add_css_class("flat")
        keys.set_popover(self._keys_popover())
        self.append(self.left)
        self.append(self.quick)
        self.append(keys)

    def _keys_popover(self) -> Gtk.Popover:
        rows = [("Return or K", "Apply a code to the selection (opens the palette): open codes on inductive layers, "
                                "a priori codes on deductive ones"),
                ("1 … 9", "Apply quick code 1–9 (each layer has its own)"),
                ("Q / A", "Mark as a protocol prompt / response (deductive layers)"),
                ("0", "Mark irrelevant (or relevant again)"), ("H", "Highlight without a code"),
                ("T", "Select the speaker's turn (Interlocutor layer)"), ("P / S", "Select the paragraph / sentence"),
                ("] / [", "Next / previous selection"), ("Delete", "Delete the focused selection"),
                ("Esc", "Clear the selection"), ("Ctrl+K", "Code palette (from anywhere)"),
                ("Ctrl+Alt+] / [", "Next / previous file"), ("Ctrl+Alt+N", "Next file not yet coded"),
                ("Ctrl+plus / minus", "Larger / smaller text"), ("Ctrl+Z", "Undo any coding step")]
        grid = Gtk.Grid(column_spacing=14, row_spacing=5, margin_top=12, margin_bottom=12, margin_start=12,
                        margin_end=12)
        grid.attach(w.label("Coding keys", "heading"), 0, 0, 2, 1)
        grid.attach(w.label("Single keys work while the document has the focus.", "caption", "dim"), 0, 1, 2, 1)
        for i, (k, what) in enumerate(rows, 2):
            grid.attach(w.label(k, "heading"), 0, i, 1, 1)
            lab = w.label(what, "dim", wrap=True)
            lab.set_max_width_chars(48)
            grid.attach(lab, 1, i, 1, 1)
        return Gtk.Popover(child=grid)

    def refresh(self) -> None:
        s = self.s
        w.clear(self.left)
        w.clear(self.quick)
        noun = s.code_noun
        a_noun = "an " + noun
        if s.has_text_selection:
            self.left.append(w.button(f"Apply {s.code_noun_title}…", s.open_code_palette, "suggested-action",
                                      icon_name="list-add-symbolic",
                                      tooltip=f"Apply {a_noun} to the selected text (Return or K)"))
            if s.active_is_deductive:
                self.left.append(self._segment_menu("Protocol"))
            self.left.append(w.button("Highlight", s.highlight_only, "flat",
                                      tooltip=f"Make a selection without {a_noun} yet (H)"))
            self.left.append(w.button("Irrelevant", s.toggle_irrelevant, "flat",
                                      tooltip="Mark the text as irrelevant in this layer (0)"))
            if s.focused_selection:
                self.left.append(w.button("Resize Focused", s.resize_focused_to_text_selection, "flat",
                                          tooltip="Give the focused selection the text now selected"))
            if s.can_edit_text_selection:
                self.left.append(w.button("Edit Text…", s.edit_selected_text, "flat",
                                          tooltip="Correct the text itself (a typo in a transcript)"))
        elif s.focused_selection and s.project.selection(s.focused_selection):
            sel = s.project.selection(s.focused_selection)
            key = sel.key
            if sel.irrelevant:
                self.left.append(w.hbox(w.icon("view-conceal-symbolic"), w.label("Irrelevant", "dim")))
                self.left.append(w.button("Mark Relevant", s.toggle_irrelevant, "flat"))
            elif sel.segment is not None:
                self.left.append(w.label(s.segment_title(sel.segment), "heading", ellipsize=True))
                self.left.append(self._segment_menu("Change"))
                self.left.append(w.button("Unmark", lambda: s.clear_segment(key), "flat",
                                          tooltip="Make this a plain selection again"))
            else:
                tags = s.tags_of(key)
                if not tags:
                    self.left.append(w.label(f"No {noun} yet", "dim"))
                for t in tags[:4]:
                    chip = Gtk.Button(child=w.hbox(w.dot(t.colour), w.label(t.name, ellipsize=True), spacing=6))
                    chip.add_css_class("flat")
                    chip.set_tooltip_text(f"{s.wid(t.key)} {t.name}: open its page")
                    chip.connect("clicked", lambda _b, k=t.key: s.show_tag(k))
                    self.left.append(chip)
                if len(tags) > 4:
                    self.left.append(w.label(f"+{len(tags) - 4}", "dim"))
                self.left.append(w.button("", s.open_code_palette, "flat", icon_name="list-add-symbolic",
                                          tooltip=f"Add {a_noun} to this selection (Ctrl+K)"))
            for other in s.merge_candidates(key):
                self.left.append(w.button("Merge", lambda o=other: s.merge_selections(key, o), "flat",
                                          tooltip=s.merge_title(key, other) + ": with a selection right next to this "
                                          "one and coded the same way. Their memos are kept, joined."))
            self.left.append(w.button("", lambda: self.win.delete_selection(key), "flat",
                                      icon_name="user-trash-symbolic", tooltip="Delete this selection (Delete)"))
        else:
            self.left.append(w.label("Select text", "dim"))
        # Quick codes on the right.
        for slot, key in enumerate(s.quick_codes, 1):
            t = s.tag(key) if key else None
            if t is None:
                continue
            b = Gtk.Button(child=w.hbox(w.label(str(slot), "quick-slot"), w.dot(t.colour),
                                        w.label(t.name, ellipsize=True, max_width_chars=14), spacing=4))
            b.add_css_class("flat")
            b.set_tooltip_text(f"{slot}: {t.name}")
            b.set_sensitive(s.can_code)
            b.connect("clicked", lambda _b, n=slot: s.apply_quick_code(n))
            menu = Gtk.GestureClick(button=3)
            menu.connect("pressed", lambda *_a, n=slot, k=key: self.win.quick_code_menu(n, k))
            b.add_controller(menu)
            self.quick.append(b)

    def _segment_menu(self, title: str) -> Gtk.Widget:
        box = w.hbox(spacing=0)
        box.add_css_class("linked")
        box.append(w.button(f"{title}: Prompt", lambda: self.s.open_protocol_palette(ProtocolPart.PROMPT),
                            tooltip="Mark the text as a protocol prompt (Q)"))
        box.append(w.button("Response", lambda: self.s.open_protocol_palette(ProtocolPart.RESPONSE),
                            tooltip="Mark the text as a protocol response (A)"))
        return box


# ---------------------------------------------------------------------------------------------
# The page

class FindBar:
    """Ctrl+F: the find bar above a file. Return or Ctrl+G for the next
    match, Shift+Return or Ctrl+Shift+G for the previous, Esc or Done to
    close. Searches as you type, ignoring case and accents."""

    def __init__(self, page):
        self.page = page
        s = self.s = page.s
        self.entry = Gtk.SearchEntry(placeholder_text="Find in this file", width_chars=28)
        self.status = w.label("", "dim", "caption", "numeric")
        self.prev = w.button("", lambda: s.find_next(-1), "flat", icon_name="go-up-symbolic",
                             tooltip="Previous match (Shift+Return, Ctrl+Shift+G)")
        self.next = w.button("", lambda: s.find_next(1), "flat", icon_name="go-down-symbolic",
                             tooltip="Next match (Return, Ctrl+G)")
        done = w.button("Done", s.hide_find, "flat", tooltip="Close (Esc)")
        self.widget = w.hbox(self.entry, self.status, self.prev, self.next, w.label("", hexpand=True), done,
                             spacing=6)
        self.widget.add_css_class("toolbar")
        self._syncing = False
        self._shown = False
        self.entry.connect("search-changed", self._changed)
        self.entry.connect("activate", lambda *_: s.find_next(1))
        self.entry.connect("next-match", lambda *_: s.find_next(1))
        self.entry.connect("previous-match", lambda *_: s.find_next(-1))
        self.entry.connect("stop-search", lambda *_: s.hide_find())
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.entry.add_controller(keys)

    def _changed(self, entry) -> None:
        if not self._syncing:
            self.s.set_find_query(entry.get_text())

    def _key(self, ctrl, keyval, code, state) -> bool:
        if Gdk.keyval_name(keyval) in ("Return", "KP_Enter") and state & Gdk.ModifierType.SHIFT_MASK:
            self.s.find_next(-1)
            return True
        return False

    def focus(self) -> None:
        self.entry.grab_focus()

    def refresh(self) -> None:
        s = self.s
        visible = s.find_visible
        self.widget.set_visible(visible)
        if not visible:
            if self._shown:
                self._shown = False
                self.page.focus()
            return
        if self.entry.get_text() != s.find_query and not self.entry.has_focus():
            self._syncing = True
            self.entry.set_text(s.find_query)
            self._syncing = False
        status = s.find_status
        self.status.set_text(status)
        if status == "Not found":
            self.status.add_css_class("warning")
        else:
            self.status.remove_css_class("warning")
        self.prev.set_sensitive(bool(s.find_matches))
        self.next.set_sensitive(bool(s.find_matches))
        if not self._shown:
            self._shown = True
            GLib.idle_add(lambda: (self.focus(), False)[1])


class CodeHints:
    """The hints at the top-right and bottom-right corners of a file: the
    open codes of selections above and below what is on screen (and not
    also on screen), nearest first, up to three each and then "and N more".
    Clicking one shows its nearest selection. Only for an inductive layer."""

    LIMIT = 3

    def __init__(self, page):
        self.page = page
        self.s = page.s
        self.top = self._panel(Gtk.Align.START)
        self.bottom = self._panel(Gtk.Align.END)
        self._shown = (None, None)
        self._queued = False

    def _panel(self, valign) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, halign=Gtk.Align.END, valign=valign,
                      margin_top=10, margin_bottom=10, margin_end=18, visible=False)
        box.add_css_class("card")
        box.add_css_class("code-hints")
        return box

    def widgets(self) -> tuple:
        return self.top, self.bottom

    def queue(self) -> None:
        """Recomputes once the view has settled (scrolling sends many
        changes)."""
        if self._queued:
            return
        self._queued = True

        def run():
            self._queued = False
            view = self.page.view
            if view is None or not hasattr(view, "hint_marks"):
                self.show([], [])
            else:
                self.update(*view.hint_marks())
            return False
        GLib.idle_add(run)

    def update(self, marks, top: float, bottom: float) -> None:
        layer = self.s.active_layer
        if layer is None or not layer.is_inductive or bottom <= top:
            self.show([], [])
            return
        from ..reports import offscreen_codes
        above, below = offscreen_codes(marks, top, bottom, self.s.open_codes_of)
        self.show(above, below)

    def show(self, above, below) -> None:
        key = (tuple(above), tuple(below))
        if key == self._shown:
            return
        self._shown = key
        self._fill(self.top, "Above", above)
        self._fill(self.bottom, "Below", below)

    def _row(self, code, selection, after=None) -> Gtk.Button:
        c = self.s.project.code(code)
        name = c.name if c is not None else code
        content = w.hbox(w.dot(c.colour if c is not None else "#8e8e93"),
                         w.label(name, ellipsize=True, max_width_chars=28), spacing=6)
        b = Gtk.Button(child=content)
        b.add_css_class("flat")
        b.set_tooltip_text(f"Show “{name}”")

        def go(*_):
            if after is not None:
                after()
            self.s.show_selection(selection)
        b.connect("clicked", go)
        return b

    def _fill(self, box: Gtk.Box, caption: str, hints) -> None:
        w.clear(box)
        box.set_visible(bool(hints))
        if not hints:
            return
        box.append(w.label(caption, "caption", "dim", margin_start=6, margin_top=2))
        for code, sel in hints[:self.LIMIT]:
            box.append(self._row(code, sel))
        rest = hints[self.LIMIT:]
        if rest:
            pop = Gtk.Popover()
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            for code, sel in rest:
                inner.append(self._row(code, sel, after=pop.popdown))
            sc = Gtk.ScrolledWindow(child=inner, propagate_natural_height=True, max_content_height=360,
                                    propagate_natural_width=True)
            sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            pop.set_child(sc)
            more = Gtk.MenuButton(label=f"and {len(rest)} more", popover=pop, always_show_arrow=False)
            more.add_css_class("flat")
            more.set_halign(Gtk.Align.START)
            box.append(more)


class DocumentPage:
    def __init__(self, win, file_key: str):
        self.win = win
        self.s = win.session
        self.file = file_key
        self.view = None
        self.progress = ProgressStrip(self.s, file_key)
        self.bar = CodingBar(self)
        self.palette = CodePalette(win)
        self.palette.set_visible(False)
        self.protocol_palette = ProtocolPalette(win)
        self.protocol_palette.set_visible(False)
        self.overlay = Gtk.Overlay(hexpand=True, vexpand=True)
        self.overlay.add_overlay(self.palette)
        self.overlay.add_overlay(self.protocol_palette)
        self.hints = CodeHints(self)
        for hw in self.hints.widgets():
            self.overlay.add_overlay(hw)
        self.find = FindBar(self)
        self.widget = w.vbox(self.find.widget, self.overlay, self.progress, self.bar, spacing=0)
        self._state = None
        self.load()

    def load(self) -> None:
        state = self.s.document_state(self.file)
        self._state = state[0]
        f = self.s.project.files.get(self.file)
        if state[0] == "text":
            self.view = TextDocView(self, self.file, state[1])
            self.overlay.set_child(self.view.widget)
        elif state[0] == "pdf":
            self.view = PdfDocView(self, self.file, state[1], self.s.pages(self.file) or [])
            self.overlay.set_child(self.view.widget)
        else:
            self.view = None
            self.hints.show([], [])
            if state[0] == "no_full_texts":
                page = w.status_page("Where Are the Full-Texts?",
                                     "This computer doesn't know where this project's full-texts folder is yet.",
                                     "folder-symbolic",
                                     w.button("Choose Full-Texts Folder…", self.win.choose_full_texts,
                                              "suggested-action", "pill"))
            elif state[0] == "missing":
                page = w.status_page("File Not Found", f"“{state[1]}” isn't in the full-texts folder. It may have "
                                     "been moved or renamed; update the file to point at it, or choose the right "
                                     "full-texts folder.", "dialog-warning-symbolic",
                                     w.button("Update File…", lambda: self.win.update_file(self.file), "pill"))
            else:
                page = w.status_page(f.display_title if f else "", state[1], "x-office-document-symbolic")
            self.overlay.set_child(page)
        self.refresh()

    def refresh(self) -> None:
        state = self.s.document_state(self.file)
        if state[0] != self._state:
            self.load()
            return
        if self.view is not None:
            self.view.refresh()
        self.hints.queue()
        self.find.refresh()
        self.progress.update()
        self.bar.refresh()
        self.sync_palettes()

    def apply_prefs(self) -> None:
        if self.view is not None:
            self.view.apply_prefs()
            self.view.refresh()

    def sync_palettes(self) -> None:
        if self.s.palette_visible and not self.palette.get_visible():
            self.protocol_palette.set_visible(False)
            self.palette.open()
        elif not self.s.palette_visible and self.palette.get_visible():
            self.palette.set_visible(False)
            self.focus()
        if self.s.protocol_palette is not None and not self.protocol_palette.get_visible():
            self.palette.set_visible(False)
            self.protocol_palette.open()
        elif self.s.protocol_palette is None and self.protocol_palette.get_visible():
            self.protocol_palette.set_visible(False)
            self.focus()

    def focus(self) -> None:
        if self.view is not None:
            self.view.focus()

    def reveal(self, req) -> None:
        if self.view is not None and req.file == self.file:
            self.view.reveal(req.spans)

    def clear_text_selection(self) -> None:
        if self.view is not None:
            self.view.clear_selection()
