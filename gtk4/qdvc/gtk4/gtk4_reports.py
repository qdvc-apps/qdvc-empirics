"""The Reports pages (CodingChart.swift, AttributeSheetReport.swift,
ProtocolResponses.swift, ProtocolOutcomes.swift), drawn from the pure
reports in qdvc.reports: the two charts (each also in a window of its own,
ChartWindow), the Attribute Sheet Report, Protocol Responses and Protocol
Outcomes. Each starts with its scrolling content; the choices sit in a bar
below."""

from __future__ import annotations

import math

from gi.repository import Adw, Gio, GLib, Gtk, Pango, PangoCairo

from .. import ui_prefs as U
from ..reports import (
    AttributeSheetReport, CodingChart, InteractionsChart, OutcomeCoding, ProtocolOutcomes, ProtocolResponses,
)
from . import gtk4_widgets as w
from .gtk4_document import _fg, _layout
from .gtk4_lists import fit_lines


class ReportPage:
    def __init__(self, win):
        self.win = win
        self.s = win.session
        self.content = Adw.Bin(hexpand=True, vexpand=True)
        self.bar = w.hbox(spacing=8, margin_start=8, margin_end=8, margin_top=6, margin_bottom=6)
        # The bar scrolls sideways rather than forcing the window wider than the screen.
        bar_scroller = Gtk.ScrolledWindow(child=self.bar, propagate_natural_height=True)
        bar_scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        self.widget = w.vbox(self.content, Gtk.Separator(), bar_scroller, spacing=0)
        self._signature = None

    def refresh(self) -> None:
        sig = self.signature()
        if sig == self._signature:
            return
        self._signature = sig
        self.build()

    def signature(self):
        return (self.s.change_count, self.s.show_real_names, self.s.row_lines)

    def soft_refresh(self) -> None:
        pass

    def dropdown(self, labels: list, selected: int, on_change) -> Gtk.DropDown:
        dd = Gtk.DropDown.new_from_strings(labels or ["—"])
        dd.set_selected(max(0, selected))
        dd.connect("notify::selected", lambda d, _p: on_change(d.get_selected()))
        return dd

    def csv_buttons(self, make_csv, name: str) -> list:
        return [w.button("Copy as CSV", lambda: (w.copy_text(self.widget, make_csv()),
                                                 self.s.notify("Copied as CSV (with pseudonyms).")), "flat"),
                w.button("Save as CSV…", lambda: w.save_text(self.win, make_csv(), name,
                                                             lambda e: w.alert(self.win, "Not Saved", e)), "flat")]


# The charts: Inductive Coding Chart and Interactions Chart ----------------------------------------

CHART_TITLES = {"codingChart": "Inductive Coding Chart", "interactionsChart": "Interactions Chart"}


def chart_widths(config, chart: str) -> list:
    """A chart's column widths from the preferences (0: the usual width).
    The preferences file gives numbers inside a mapping back as text."""
    stored = (config.get("chart_widths", {}) or {}).get(chart, []) or []
    out = []
    for x in stored:
        try:
            out.append(max(0, int(x)))
        except (TypeError, ValueError):
            out.append(0)
    return out


class ChartArea(Gtk.DrawingArea):
    """A chart's columns, links and items (CodingChart.swift). Each item is
    as many lines tall as the Lines menu says, its text centred top to
    bottom however short it is. Click an item to light up what it is linked
    to; double-click to open it. Drag the handle to the right of a column
    (the grip by its heading) to resize it, double-click it for the usual
    width; widths are remembered, per chart."""
    COL_W = 210          # a column's usual width
    MIN_W = 120
    MAX_W = 720
    HANDLE = 6           # how far right of a column's edge its handle is
    GAP = 70
    BOX_H = 22          # one line
    ROW_GAP = 6
    TOP = 36

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.chart = CodingChart()
        self.selected = None
        self.boxes: dict = {}
        self.flashing: set = set()
        self.flash_on = False
        self.lines = 1
        self.widths: list = chart_widths(page.s.config, page.chart)
        self._resizing = None     # (column, width when the drag began)
        self.set_draw_func(self._draw)
        g = Gtk.GestureClick(button=1)
        g.connect("pressed", self._click)
        self.add_controller(g)
        drag = Gtk.GestureDrag(button=1)
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.add_controller(drag)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: self.set_cursor_from_name(
            "col-resize" if self._handle_at(x) is not None else None))
        self.add_controller(motion)

    # Column widths -----------------------------------------------------------------------------

    def col_w(self, c: int) -> int:
        w = self.widths[c] if c < len(self.widths) and self.widths[c] else self.COL_W
        return max(self.MIN_W, min(self.MAX_W, w))

    def col_x(self, c: int) -> int:
        return 12 + sum(self.col_w(k) + self.GAP for k in range(c))

    def _handle_at(self, x: float):
        """The column whose handle is under x, if any."""
        for c in range(len(self.chart.columns)):
            edge = self.col_x(c) + self.col_w(c) + self.HANDLE
            if abs(x - edge) <= 5:
                return c
        return None

    def set_width(self, c: int, width) -> None:
        """A column's new width, or (None) its usual one (stored as 0)."""
        while len(self.widths) <= c:
            self.widths.append(0)
        self.widths[c] = 0 if width is None else int(max(self.MIN_W, min(self.MAX_W, width)))
        self.set_chart(self.chart, self.lines)

    def save_widths(self) -> None:
        s = self.page.s
        all_widths = dict(s.config.get("chart_widths", {}) or {})
        all_widths[self.page.chart] = self.widths
        s.set_pref("chart_widths", all_widths)

    def _drag_begin(self, g, x, y) -> None:
        c = self._handle_at(x)
        if c is None:
            g.set_state(Gtk.EventSequenceState.DENIED)    # a click: the click gesture's
            return
        g.set_state(Gtk.EventSequenceState.CLAIMED)
        self._resizing = (c, self.col_w(c))

    def _drag_update(self, g, dx, dy) -> None:
        if self._resizing is not None:
            c, start = self._resizing
            self.set_width(c, start + dx)

    def _drag_end(self, g, dx, dy) -> None:
        if self._resizing is not None:
            self._resizing = None
            self.save_widths()

    def line_height(self) -> int:
        lay = self.create_pango_layout("Ag")
        lay.set_font_description(Pango.FontDescription.from_string("Sans 9"))
        return max(10, lay.get_pixel_size()[1])

    def box_height(self) -> int:
        return self.BOX_H + (self.lines - 1) * self.line_height()

    def set_chart(self, chart: CodingChart, lines: int) -> None:
        self.chart = chart
        self.lines = max(1, lines)
        bh = self.box_height()
        rows = max((len(c) for c in chart.columns), default=0)
        tallest = rows * (bh + self.ROW_GAP)
        self.boxes = {}
        for ci, col in enumerate(chart.columns):
            x = self.col_x(ci)
            top = self.TOP + max(0, (tallest - len(col) * (bh + self.ROW_GAP)) // 2)
            for ri, key in enumerate(col):
                self.boxes[key] = (x, top + ri * (bh + self.ROW_GAP), self.col_w(ci), bh)
        if self.selected not in self.boxes:
            self.selected = None
        n = len(chart.columns)
        self.set_content_width(24 + sum(self.col_w(c) for c in range(n)) + max(0, n - 1) * self.GAP)
        self.set_content_height(self.TOP + tallest + 20)
        self.queue_draw()

    def headings(self) -> list:
        n = len(self.chart.columns)
        if self.page.chart == "interactionsChart":
            return ["Researchers", "Empirical Files", "Interviewees"][:n]
        levels = n - 2
        return ["Empirical Files", "Open Codes"] + [f"Theorising Codes · Level {i}" if levels > 1
                                                    else "Theorising Codes" for i in range(1, levels + 1)]

    def _colour(self, key: str):
        c = self.page.s.project.code(key)
        return c.colour if c else None

    def _draw(self, area, cr, width, height) -> None:
        s = self.page.s
        heads = self.headings()
        lit = self.chart.connected(self.selected) if self.selected else None
        fg = _fg()
        for ci, _col in enumerate(self.chart.columns):
            x = self.col_x(ci)
            lay = _layout(cr, heads[ci] if ci < len(heads) else "", 9, bold=True, width=self.col_w(ci))
            lay.set_ellipsize(Pango.EllipsizeMode.END)
            cr.set_source_rgba(*fg, 0.6)
            cr.move_to(x, 8)
            PangoCairo.show_layout(cr, lay)
            # The resize handle's grip, by the heading.
            hx = x + self.col_w(ci) + self.HANDLE
            cr.set_source_rgba(*fg, 0.3)
            cr.rectangle(hx - 1.5, 8, 3, 16)
            cr.fill()
        for a, b in self.chart.edges:
            if a not in self.boxes or b not in self.boxes:
                continue
            ax, ay, aw, ah = self.boxes[a]
            bx, by, bw, bh = self.boxes[b]
            on = lit is None or (a in lit and b in lit)
            cr.set_source_rgba(*fg, 0.35 if on else 0.07)
            cr.set_line_width(1.4 if lit and on else 1)
            x1, y1, x2, y2 = ax + aw, ay + ah / 2, bx, by + bh / 2
            cr.move_to(x1, y1)
            cr.curve_to(x1 + 30, y1, x2 - 30, y2, x2, y2)
            cr.stroke()
        for key, (x, y, bw, bh) in self.boxes.items():
            title = s.item_title(key)
            colour = self._colour(key)
            flashing = self.flash_on and key in self.flashing
            on = lit is None or key in lit or flashing
            alpha = 1 if on else 0.3
            if flashing:
                cr.set_source_rgba(0.21, 0.52, 0.89, 0.42)
            elif key == self.selected:
                cr.set_source_rgba(0.21, 0.52, 0.89, 0.18)
            else:
                cr.set_source_rgba(*fg, 0.05)
            cr.rectangle(x, y, bw, bh)
            cr.fill()
            if flashing:
                cr.set_source_rgba(0.21, 0.52, 0.89, 1)
                cr.set_line_width(2.5)
                cr.rectangle(x + 1, y + 1, bw - 2, bh - 2)
                cr.stroke()
            if colour:
                r, g, b = U.rgb(colour)
                cr.set_source_rgba(r, g, b, alpha)
                cr.arc(x + 9, y + bh / 2, 4.5, 0, 2 * math.pi)
                cr.fill()
            lay = _layout(cr, title, 9, width=bw - 60)
            lay.set_ellipsize(Pango.EllipsizeMode.END)
            lay.set_height(-self.lines)        # at most this many lines
            _tw, th = lay.get_pixel_size()
            cr.set_source_rgba(*fg, alpha)
            cr.move_to(x + 20, y + (bh - th) / 2)
            PangoCairo.show_layout(cr, lay)
            wid = s.wid(key)
            lw = _layout(cr, wid, 8, bold=True)
            tw, wh = lw.get_pixel_size()
            cr.set_source_rgba(*fg, 0.55 * alpha)
            cr.move_to(x + bw - tw - 6, y + (bh - wh) / 2)
            PangoCairo.show_layout(cr, lw)

    def _click(self, g, n, x, y) -> None:
        c = self._handle_at(x)
        if c is not None:
            if n == 2:
                self.set_width(c, None)     # double-click a handle: the usual width
                self.save_widths()
            return
        for key, (bx, by, bw, bh) in self.boxes.items():
            if bx <= x <= bx + bw and by <= y <= by + bh:
                if n == 2:
                    self.page.open(key)
                    return
                self.page.select(key)
                return
        self.page.select(None)

    def flash(self, keys: list, scroller: Gtk.ScrolledWindow) -> None:
        """Selects and scrolls to the first of the items, then flashes them
        all a few times."""
        shown = [k for k in keys if k in self.boxes]
        if not shown:
            return
        self.page.select(shown[0])
        self.flashing = set(shown)

        def scroll():
            x, y, bw, bh = self.boxes.get(shown[0], (0, 0, 0, 0))
            for adj, centre in ((scroller.get_hadjustment(), x + bw / 2), (scroller.get_vadjustment(), y + bh / 2)):
                adj.set_value(max(adj.get_lower(), min(adj.get_upper() - adj.get_page_size(),
                                                       centre - adj.get_page_size() / 2)))
            return False
        # After the page (and any items just let in) has been laid out.
        GLib.timeout_add(120, scroll)
        ticks = [0]

        def tick():
            # On, off, on, off, on, off: then done (False stops the timeout).
            ticks[0] += 1
            self.flash_on = ticks[0] < 6 and ticks[0] % 2 == 0
            self.queue_draw()
            if ticks[0] >= 6:
                self.flashing = set()
                return False
            return True
        self.flash_on = True
        self.queue_draw()
        GLib.timeout_add(280, tick)


class ChartPage(ReportPage):
    """Reports › Inductive Coding Chart, or Reports › Interactions Chart:
    researchers, files and interviewees linked where a person is assigned to
    one of a file's speakers. Either can open in a window of its own (Open in
    New Window); its page in the main window then says so."""

    def __init__(self, win, chart: str = "codingChart", own_window: bool = False):
        super().__init__(win)
        self.chart = chart
        self.own_window = own_window
        self.include = False
        self.area = ChartArea(self)
        self.scroller = w.scrolled(self.area, h=True)
        self.content.set_child(self.scroller)
        self.include_switch = Gtk.CheckButton(label="Include items nothing links to")
        self.include_switch.connect("toggled", lambda b: (setattr(self, "include", b.get_active()),
                                                          setattr(self, "_signature", None), self.refresh()))
        self.info = w.label("", "dim")
        self.bar.append(self.include_switch)
        self.bar.append(w.label("", hexpand=True))
        self.bar.append(self.info)
        if not own_window:
            self.bar.append(w.button("Open in New Window", lambda: self.s.pop_out(self.chart), "flat",
                                     icon_name="window-new-symbolic",
                                     tooltip="Show the chart in a window of its own (close that window to bring it "
                                             "back here)"))
        self.refresh()
        self.take_flash()

    def signature(self):
        layer = self.s.inductive_layer
        return (self.s.change_count, self.s.show_real_names, self.s.row_lines, layer.key if layer else None)

    def make(self) -> CodingChart:
        if self.chart == "interactionsChart":
            # Speakers as the files show them, matched by name or saved.
            return InteractionsChart.make(self.s.project, self.include, self.s.speakers_by_file())
        layer = self.s.inductive_layer
        return CodingChart.make(self.s.project, layer.key, self.include) if layer else CodingChart()

    def build(self) -> None:
        chart = self.make()
        self.area.set_chart(chart, self.s.row_lines)
        n = [len(c) for c in chart.columns] + [0, 0, 0]

        def count(k, noun):
            return f"{k} {noun}{'' if k == 1 else 's'}"
        if self.chart == "interactionsChart":
            text = f"{count(n[0], 'researcher')} · {count(n[1], 'file')} · {count(sum(n[2:]), 'interviewee')}"
        else:
            layer = self.s.inductive_layer
            text = layer.name if layer else ""
        if chart.unlinked and not self.include:
            text += f" · {count(chart.unlinked, 'unlinked item')} left out"
        self.info.set_text(text)
        if any(chart.columns):
            self.content.set_child(self.scroller)
        elif self.chart == "interactionsChart":
            self.content.set_child(w.status_page(
                "No Interactions Yet", "Assign each transcript's speakers to researchers and interviewees (in a "
                "file's inspector), and who met whom, in which file, shows here.", U.PAGE_ICONS[self.chart]))
        else:
            self.content.set_child(w.status_page(
                "Nothing to Chart Yet", "Apply open codes to text, and build theorising codes from them.",
                U.PAGE_ICONS[self.chart]))

    def select(self, key) -> None:
        self.area.selected = key
        if not self.own_window:
            self.s.table_selection = key
            self.win.inspector.refresh()
        self.area.queue_draw()

    def open(self, key: str) -> None:
        self.s.open_key(key)
        if self.own_window:
            self.win.present()

    def take_flash(self) -> None:
        """Takes the session's flash request for this chart, if any: shows the
        unlinked items if one of them is asked for, then flashes them."""
        f = self.s.take_flash(self.chart)
        if f is None:
            return
        shown = {k for c in self.make().columns for k in c}
        if not self.include and any(k not in shown for k in f.keys):
            self.include_switch.set_active(True)    # rebuilds with them
        self.area.flash(f.keys, self.scroller)


class ChartPlaceholder:
    """A chart's page in the main window while the chart is in its own
    window."""

    def __init__(self, win, chart: str):
        self.win = win
        self.chart = chart
        title = CHART_TITLES.get(chart, "The chart")
        self.widget = w.status_page(f"The {title} Is in Its Own Window",
                                    "Close that window to bring the chart back here.", "window-new-symbolic",
                                    w.button("Show Window", lambda: win.present_chart_window(chart), "pill"))

    def refresh(self) -> None:
        pass

    def soft_refresh(self) -> None:
        pass


class ChartWindow(Adw.ApplicationWindow):
    """A chart in a window of its own. Closing it (its close button, or
    Ctrl+W) puts the chart back in the main window."""

    def __init__(self, win, chart: str):
        super().__init__(application=win.app, title=CHART_TITLES.get(chart, ""))
        self.win = win
        self.chart = chart
        self.set_default_size(1100, 760)
        self.page = ChartPage(win, chart, own_window=True)
        header = Adw.HeaderBar()
        self.title = Adw.WindowTitle(title=CHART_TITLES.get(chart, ""))
        header.set_title_widget(self.title)
        tv = Adw.ToolbarView(content=self.page.widget)
        tv.add_top_bar(header)
        self.set_content(tv)
        close = Gio.SimpleAction.new("close", None)
        close.connect("activate", lambda *_: self.close())
        self.add_action(close)    # Ctrl+W (win.close) closes this window
        self.connect("close-request", self._closing)
        self.refresh()

    def refresh(self) -> None:
        self.title.set_subtitle(self.win.session.project.settings.title)
        self.page.refresh()

    def _closing(self, *_a) -> bool:
        self.win.chart_window_closed(self.chart)
        return False

# Attribute Sheet Report -----------------------------------------------------------------------------

class AttributeSheetReportPage(ReportPage):
    def __init__(self, win):
        super().__init__(win)
        self.refresh()

    def build(self) -> None:
        s = self.s
        w.clear(self.bar)
        sheets = s.project.sorted_attribute_sheets
        if not sheets:
            self.content.set_child(w.status_page("No Attribute Sheets Yet", "Make one on the Attribute Sheets page.",
                                                 U.PAGE_ICONS["attributeSheetReport"]))
            return
        keys = [a.key for a in sheets]
        if s.report_attribute_sheet not in keys:
            s.report_attribute_sheet = keys[0]
        current = keys.index(s.report_attribute_sheet)
        self.bar.append(w.label("Attribute sheet", "dim"))
        self.bar.append(self.dropdown([f"{s.wid(a.key)} {a.title}" for a in sheets], current,
                                      lambda i: self._choose(keys[i])))
        self.bar.append(w.label("", hexpand=True))
        report = AttributeSheetReport.make(s.project, s.report_attribute_sheet, s.item_title,
                                           lambda r: s.person_name(r) or "")
        for b in self.csv_buttons(lambda: report.csv(s.index.working_id, s.item_title, s.item_kind_label,
                                                     lambda r: s.project.person_name(r) or ""),
                                  "attribute-sheet-report.csv"):
            self.bar.append(b)
        grid = Gtk.Grid(column_spacing=18, row_spacing=8, margin_top=12, margin_start=12, margin_end=12,
                        margin_bottom=12)
        heads = ["No.", "Item", "Kind", "Researcher", "Status"] + [q.label for q in report.attribute_sheet.questions]
        for ci, h in enumerate(heads):
            grid.attach(w.label(h, "heading"), ci, 0, 1, 1)
        for ri, r in enumerate(report.rows, 1):
            cells = [s.wid(r.target), s.item_title(r.target), s.item_kind_label(r.target),
                     s.person_name(r.researcher) or "" if r.researcher else "", r.status]
            for ci, text in enumerate(cells):
                lab = w.label(text, ellipsize=True, max_width_chars=30)
                if ci == 4 and r.status == "Flagged":
                    lab.add_css_class("lost")
                grid.attach(lab, ci, ri, 1, 1)
            flagged = {q.key for q in r.completeness.missing_flagged + r.completeness.missing_blocking} \
                if r.sheet else set()
            for qi, q in enumerate(report.attribute_sheet.questions):
                a = r.answer(q.key)
                text = a.summary if a else ("⚑" if q.key in flagged else "")
                lab = w.label(text, wrap=True, max_width_chars=28)
                if q.key in flagged:
                    lab.add_css_class("lost")
                grid.attach(lab, 5 + qi, ri, 1, 1)
            open_btn = w.button("", lambda t=r.target, rr=r: self._open(t, rr), "flat", icon_name="go-next-symbolic",
                                tooltip="Open this response sheet")
            grid.attach(open_btn, len(heads), ri, 1, 1)
        if not report.rows:
            grid.attach(w.label("Nothing yet. Associate the sheet with items from their inspectors.", "dim"),
                        0, 1, len(heads), 1)
        self.content.set_child(w.scrolled(grid, h=True))

    def _choose(self, key: str) -> None:
        if key != self.s.report_attribute_sheet:
            self.s.report_attribute_sheet = key
            self._signature = None
            self.refresh()

    def _open(self, target: str, row) -> None:
        s = self.s
        from ..records import ResponseID
        if row.sheet is not None and (row.researcher == (s.current_researcher or "") or not s.project.researchers):
            s.emit("sheet", ("response", row.sheet.id))
        else:
            s.open_response_sheet(s.report_attribute_sheet, target)


# Protocol Responses ------------------------------------------------------------------------------------

def _protocol_bar(page, include_layer=True):
    s = page.s
    protocols = s.project.sorted_protocols
    layers = s.project.deductive_layers
    if not protocols:
        return None, None
    pkeys = [p.key for p in protocols]
    if s.report_protocol not in pkeys:
        s.report_protocol = pkeys[0]
    lkeys = [l.key for l in layers]
    if s.report_protocol_layer not in lkeys:
        active = s.active_layer
        s.report_protocol_layer = active.key if active and active.is_deductive else (lkeys[0] if lkeys else None)
    page.bar.append(w.label("Protocol", "dim"))
    page.bar.append(page.dropdown([f"{s.wid(p.key)} {p.title}" for p in protocols], pkeys.index(s.report_protocol),
                                  lambda i: page._choose(protocol=pkeys[i])))
    if include_layer:
        page.bar.append(w.label("in", "dim"))
        page.bar.append(page.dropdown([l.name for l in layers],
                                      lkeys.index(s.report_protocol_layer) if s.report_protocol_layer in lkeys else 0,
                                      lambda i: page._choose(layer=lkeys[i])))
    return s.report_protocol, s.report_protocol_layer


class ProtocolResponsesPage(ReportPage):
    def __init__(self, win):
        super().__init__(win)
        self.refresh()

    def _choose(self, protocol=None, layer=None) -> None:
        if protocol:
            self.s.report_protocol = protocol
        if layer:
            self.s.report_protocol_layer = layer
        self._signature = None
        self.refresh()

    def build(self) -> None:
        s = self.s
        w.clear(self.bar)
        pk, lk = _protocol_bar(self)
        if pk is None or lk is None:
            self.content.set_child(w.status_page("No Protocols Yet", "Make one on the Protocols page, then mark its "
                                                 "items' prompts and responses in the files on a deductive layer.",
                                                 U.PAGE_ICONS["protocolResponses"]))
            return
        report = ProtocolResponses.make(s.project, pk, lk)
        self.bar.append(w.label("", hexpand=True))
        for b in self.csv_buttons(lambda: report.csv(s.index.working_id, s.file_title), "protocol-responses.csv"):
            self.bar.append(b)
        items = report.study_protocol.items
        grid = Gtk.Grid(column_spacing=16, row_spacing=10, margin_top=12, margin_start=12, margin_end=12,
                        margin_bottom=12)
        grid.attach(w.label("File", "heading"), 0, 0, 2, 1)
        for i, item in enumerate(items):
            lab = w.label(f"{i + 1} {item.label}", "heading", wrap=True, max_width_chars=24)
            lab.set_tooltip_text(item.text or None)
            grid.attach(lab, 2 + i, 0, 1, 1)
        for ri, row in enumerate(report.rows, 1):
            grid.attach(w.label(s.wid(row.file), "dim", "numeric"), 0, ri, 1, 1)
            name = w.label(s.file_title(row.file), "plain", ellipsize=True, max_width_chars=24)
            name.set_width_chars(16)
            fit_lines(name, s.row_lines)    # as many lines tall as the Lines menu says
            title = Gtk.Button(child=name, tooltip_text=s.file_title(row.file))
            title.add_css_class("flat")
            title.connect("clicked", lambda _b, f=row.file: s.show("file:" + f))
            grid.attach(title, 1, ri, 1, 1)
            for i, item in enumerate(items):
                cell = row.cell(item.key)
                box = w.vbox(spacing=4)
                summary = Gtk.Button(child=w.label(cell.summary or ("…" if cell.is_marked else ""), "plain",
                                                   wrap=True, max_width_chars=26, xalign=0))
                summary.add_css_class("flat")
                summary.set_tooltip_text("Write or change the summary")
                summary.connect("clicked", lambda _b, f=row.file, it=item.key: self.win.edit_protocol_summary(lk, f, it))
                box.append(summary)
                if cell.is_marked:
                    answer = Gtk.MenuButton(label="Full Answer")
                    answer.add_css_class("flat")
                    answer.set_popover(self._answer_popover(cell))
                    box.append(answer)
                grid.attach(box, 2 + i, ri, 1, 1)
        if not report.rows:
            grid.attach(w.label("No file follows this protocol in this layer yet.", "dim"), 0, 1, 3, 1)
        self.content.set_child(w.scrolled(grid, h=True))

    def _answer_popover(self, cell) -> Gtk.Popover:
        s = self.s
        box = w.vbox(spacing=8, margin_top=10, margin_bottom=10, margin_start=10, margin_end=10)
        for title, keys in (("Prompt", cell.prompts), ("Response", cell.responses)):
            for k in keys:
                sel = s.project.selection(k)
                if sel is None:
                    continue
                q = s.quote_text(sel) or ""
                lab = w.label(q[:1200], wrap=True, selectable=True, max_width_chars=60)
                box.append(w.hbox(w.label(title, "heading", hexpand=True),
                                  w.button("Show in File", lambda kk=k: s.show_selection(kk), "flat")))
                box.append(lab)
        sc = Gtk.ScrolledWindow(child=box, propagate_natural_height=True, max_content_height=420,
                                propagate_natural_width=True)
        return Gtk.Popover(child=sc)


# Protocol Outcomes --------------------------------------------------------------------------------------

class ProtocolOutcomesPage(ReportPage):
    def __init__(self, win):
        super().__init__(win)
        self.refresh()

    def _choose(self, protocol=None, layer=None, coding=None, code_layer=None) -> None:
        s = self.s
        if protocol:
            s.report_protocol = protocol
        if layer:
            s.report_protocol_layer = layer
        if coding:
            s.outcome_coding = coding
            s.outcome_code_layer = None
        if code_layer:
            s.outcome_code_layer = code_layer
        self._signature = None
        self.refresh()

    def build(self) -> None:
        s = self.s
        w.clear(self.bar)
        pk, lk = _protocol_bar(self)
        if pk is None or lk is None:
            self.content.set_child(w.status_page("No Protocols Yet", "Make one on the Protocols page.",
                                                 U.PAGE_ICONS["protocolOutcomes"]))
            return
        codings = list(OutcomeCoding)
        coding = OutcomeCoding(s.outcome_coding)
        self.bar.append(w.label("Codes", "dim"))
        self.bar.append(self.dropdown([c.label for c in codings], codings.index(coding),
                                      lambda i: self._choose(coding=codings[i].value)))
        layers = [l for l in s.project.layers if l.kind is coding.layer_kind]
        lkeys = [l.key for l in layers]
        if s.outcome_code_layer not in lkeys:
            active = s.active_layer
            s.outcome_code_layer = active.key if active and active.key in lkeys else (lkeys[0] if lkeys else None)
        self.bar.append(w.label("from", "dim"))
        self.bar.append(self.dropdown([l.name for l in layers], lkeys.index(s.outcome_code_layer)
                                      if s.outcome_code_layer in lkeys else 0,
                                      lambda i: self._choose(code_layer=lkeys[i])))
        report = ProtocolOutcomes.make(s.project, pk, lk, coding, s.outcome_code_layer) if s.outcome_code_layer \
            else None
        self.bar.append(w.label("", hexpand=True))
        if report is None:
            self.content.set_child(w.status_page("Nothing to Count", "", U.PAGE_ICONS["protocolOutcomes"]))
            return
        for b in self.csv_buttons(lambda: report.csv(s.index.working_id, s.item_title), "protocol-outcomes.csv"):
            self.bar.append(b)
        number = {it.key: i + 1 for i, it in enumerate(report.study_protocol.items)}
        grid = Gtk.Grid(column_spacing=6, row_spacing=4, margin_top=12, margin_start=12, margin_end=12,
                        margin_bottom=12)
        grid.attach(w.label("Code", "heading"), 0, 0, 2, 1)
        for ci, (item, part) in enumerate(report.columns):
            it = report.study_protocol.item(item)
            lab = w.label(f"{number[item]} {it.label if it else ''}\n{part.label}", "caption", xalign=0.5,
                          max_width_chars=12, wrap=True)
            grid.attach(lab, 2 + ci, 0, 1, 1)
        n = len(report.columns)
        grid.attach(w.label("Elsewhere", "caption", xalign=0.5), 2 + n, 0, 1, 1)
        grid.attach(w.label("Total", "caption", xalign=0.5), 3 + n, 0, 1, 1)
        top = max(1, report.max_count)
        for ri, row in enumerate(report.rows, 1):
            grid.attach(w.label(s.wid(row.code), "dim", "numeric"), 0, ri, 1, 1)
            t = s.tag(row.code)
            name = w.label(s.item_title(row.code), ellipsize=True, max_width_chars=26)
            box = w.hbox(w.dot(t.colour) if t else None, name)
            fit_lines(name, s.row_lines, box)    # as many lines tall as the Lines menu says
            grid.attach(box, 1, ri, 1, 1)
            for ci, column in enumerate(report.columns + ["elsewhere"]):
                keys = row.elsewhere if column == "elsewhere" else row.cells.get(column, [])
                grid.attach(self._count(len(keys), keys, top), 2 + ci, ri, 1, 1)
            grid.attach(w.label(str(len(row.instances)), "numeric", xalign=0.5), 3 + n, ri, 1, 1)
        if not report.rows:
            grid.attach(w.label("No codes of this kind in this layer yet.", "dim"), 0, 1, 4, 1)
        self.content.set_child(w.scrolled(grid, h=True))

    def _count(self, count: int, keys: list, top: int) -> Gtk.Widget:
        if count == 0:
            return w.label("·", "dim", xalign=0.5)
        b = Gtk.MenuButton(label=str(count))
        b.add_css_class("flat")
        b.add_css_class("numeric")
        b.set_tooltip_text("Read its instances")
        box = w.vbox(spacing=8, margin_top=10, margin_bottom=10, margin_start=10, margin_end=10)
        for k in keys:
            sel = self.s.project.selection(k)
            if sel is None:
                continue
            box.append(w.hbox(w.label(self.s.file_title(sel.file_key), "heading", hexpand=True),
                              w.button("Show in File", lambda kk=k: self.s.show_selection(kk), "flat")))
            box.append(w.label((self.s.quote_text(sel) or "")[:600], wrap=True, max_width_chars=60))
        sc = Gtk.ScrolledWindow(child=box, propagate_natural_height=True, max_content_height=420,
                                propagate_natural_width=True)
        b.set_popover(Gtk.Popover(child=sc))
        b.set_opacity(0.55 + 0.45 * count / top)
        return b
