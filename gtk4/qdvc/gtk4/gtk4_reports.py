"""The Reports pages (CodingChart.swift, AttributeSheetReport.swift,
ProtocolResponses.swift, ProtocolOutcomes.swift), drawn from the pure
reports in qdvc.reports. Each starts with its scrolling content; the
choices sit in a bar below."""

from __future__ import annotations

import math

from gi.repository import Adw, Gtk, Pango, PangoCairo

from .. import ui_prefs as U
from ..reports import AttributeSheetReport, CodingChart, OutcomeCoding, ProtocolOutcomes, ProtocolResponses
from . import gtk4_widgets as w
from .gtk4_document import _fg, _layout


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
        return (self.s.change_count, self.s.show_real_names)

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


# Inductive Coding Chart ----------------------------------------------------------------------------

class ChartArea(Gtk.DrawingArea):
    COL_W = 210
    GAP = 70
    ROW_H = 28

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.chart = CodingChart()
        self.selected = None
        self.boxes: dict = {}
        self.set_draw_func(self._draw)
        g = Gtk.GestureClick(button=1)
        g.connect("pressed", self._click)
        self.add_controller(g)

    def set_chart(self, chart: CodingChart) -> None:
        self.chart = chart
        rows = max((len(c) for c in chart.columns), default=0)
        self.set_content_width(24 + len(chart.columns) * (self.COL_W + self.GAP))
        self.set_content_height(40 + rows * self.ROW_H + 20)
        self.queue_draw()

    def _title(self, key: str) -> tuple:
        s = self.page.s
        if key in s.project.files:
            return s.project.files[key].display_title, None, U.ITEM_ICONS["file"]
        c = s.project.code(key)
        return (c.name if c else key), (c.colour if c else None), None

    def _draw(self, area, cr, width, height) -> None:
        s = self.page.s
        levels = len(self.chart.columns) - 2
        heads = ["Empirical Files", "Open Codes"] + [f"Theorising Codes · Level {i}" if levels > 1
                                                      else "Theorising Codes" for i in range(1, levels + 1)]
        self.boxes = {}
        lit = self.chart.connected(self.selected) if self.selected else None
        fg = _fg()
        for ci, col in enumerate(self.chart.columns):
            x = 12 + ci * (self.COL_W + self.GAP)
            lay = _layout(cr, heads[ci] if ci < len(heads) else "", 9, bold=True)
            cr.set_source_rgba(*fg, 0.6)
            cr.move_to(x, 8)
            PangoCairo.show_layout(cr, lay)
            for ri, key in enumerate(col):
                y = 36 + ri * self.ROW_H
                self.boxes[key] = (x, y, self.COL_W, self.ROW_H - 6)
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
            title, colour, _ = self._title(key)
            on = lit is None or key in lit
            alpha = 1 if on else 0.3
            if key == self.selected:
                cr.set_source_rgba(0.21, 0.52, 0.89, 0.18)
            else:
                cr.set_source_rgba(*fg, 0.05)
            cr.rectangle(x, y, bw, bh)
            cr.fill()
            if colour:
                r, g, b = U.rgb(colour)
                cr.set_source_rgba(r, g, b, alpha)
                cr.arc(x + 9, y + bh / 2, 4.5, 0, 2 * math.pi)
                cr.fill()
            lay = _layout(cr, title, 9, width=bw - 60)
            lay.set_ellipsize(Pango.EllipsizeMode.END)
            lay.set_height(-1)
            cr.set_source_rgba(*fg, alpha)
            cr.move_to(x + 20, y + 4)
            PangoCairo.show_layout(cr, lay)
            wid = s.wid(key)
            lw = _layout(cr, wid, 8, bold=True)
            tw, _th = lw.get_pixel_size()
            cr.set_source_rgba(*fg, 0.55 * alpha)
            cr.move_to(x + bw - tw - 6, y + 5)
            PangoCairo.show_layout(cr, lw)

    def _click(self, g, n, x, y) -> None:
        for key, (bx, by, bw, bh) in self.boxes.items():
            if bx <= x <= bx + bw and by <= y <= by + bh:
                if n == 2:
                    self.page.s.open_key(key)
                    return
                self.selected = key
                self.page.s.table_selection = key
                self.page.win.inspector.refresh()
                self.queue_draw()
                return
        self.selected = None
        self.queue_draw()


class CodingChartPage(ReportPage):
    def __init__(self, win):
        super().__init__(win)
        self.include = False
        self.area = ChartArea(self)
        self.content.set_child(w.scrolled(self.area, h=True))
        self.include_switch = Gtk.CheckButton(label="Include items nothing links to")
        self.include_switch.connect("toggled", lambda b: (setattr(self, "include", b.get_active()),
                                                          setattr(self, "_signature", None), self.refresh()))
        self.info = w.label("", "dim")
        self.bar.append(self.include_switch)
        self.bar.append(w.label("", hexpand=True))
        self.bar.append(self.info)
        self.refresh()

    def build(self) -> None:
        layer = self.s.inductive_layer
        if layer is None:
            return
        chart = CodingChart.make(self.s.project, layer.key, self.include)
        self.area.set_chart(chart)
        self.info.set_text(f"{layer.name} · {chart.unlinked} unlinked item{'' if chart.unlinked == 1 else 's'} left "
                           "out" if not self.include else layer.name)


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
            grid.attach(w.hbox(w.dot(t.colour) if t else None, w.label(s.item_title(row.code), ellipsize=True,
                                                                        max_width_chars=26)), 1, ri, 1, 1)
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
