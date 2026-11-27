"""The list pages (ListPages.swift, DeductivePages.swift, QuestionColumns.swift):
plain tables (Gtk.ColumnView) sortable by their column headings, with a
filter and add and remove buttons in a bar at the bottom. Selecting a row
shows it in the inspector; activating it (double-click or Return) opens its
page and puts it in the Working Area.

The tables of items attribute sheets apply to (files, interviewees, open and
theorising codes) can show any question of those sheets as a column of its
own (Columns in the bar): the choice is saved in the workspace
(table_columns), so everyone sharing it sees the same columns. A cell shows
the answer when everyone who answered agrees, otherwise each answer with
its researcher's initials, in orange, and everyone's answer as a tooltip.
"""

from __future__ import annotations

from gi.repository import Gio, GObject, Gtk, Pango

from .. import textfold
from .. import ui_prefs as U
from ..records import AttributeSheet, AttributeSheetTarget, CodeKind, Interviewee, Keys, Researcher
from . import gtk4_widgets as w

NUMERIC = frozenset({"no", "selections", "evidence", "files", "questions", "items", "links", "transcripts", "sheets"})
WIDTH_CHARS = {"title": 22, "description": 26, "definition": 26, "path": 22, "first": 14, "last": 14, "real": 14,
               "applies": 12, "consent": 12, "parents": 10, "built": 10, "no": 5}

#: The list pages whose rows follow the header bar's Lines menu.
LINES_PAGES = frozenset({"files", "openCodes", "theorisingCodes"})

TARGET_OF_PAGE = {"files": AttributeSheetTarget.FILES, "interviewees": AttributeSheetTarget.INTERVIEWEES,
                  "openCodes": AttributeSheetTarget.OPEN_CODES,
                  "theorisingCodes": AttributeSheetTarget.THEORISING_CODES}


class Row(GObject.Object):
    def __init__(self, key: str, values: dict, sort: dict, tips: dict = None, colour: str = None,
                 warn: set = None):
        super().__init__()
        self.key = key
        self.values = values
        self.sort = sort
        self.tips = tips or {}
        self.colour = colour
        self.warn = warn or set()


def fit_lines(lab: Gtk.Label, lines: int, box: Gtk.Widget = None) -> None:
    """Makes a cell N lines tall: its text wraps onto up to N lines (then
    ends with an ellipsis), and the cell is that tall even when its text is
    shorter, the text centred top to bottom. One line leaves it as it was."""
    if lines <= 1:
        return
    lab.set_wrap(True)
    lab.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    lab.set_lines(lines)
    lab.set_ellipsize(Pango.EllipsizeMode.END)
    lab.set_yalign(0.5)
    line = lab.create_pango_layout("Ag").get_pixel_size()[1]
    (box or lab).set_size_request(-1, lines * line)
    if box is not None:
        lab.set_valign(Gtk.Align.CENTER)


def initials(name: str) -> str:
    return "".join(p[0] for p in name.split() if p)[:3].upper()


class ListPage:
    def __init__(self, win, page: str):
        self.win = win
        self.s = win.session
        self.page = page
        self.store = Gio.ListStore(item_type=Row)
        self.filter = Gtk.CustomFilter.new(self._match)
        self.filtered = Gtk.FilterListModel(model=self.store, filter=self.filter)
        self.view = Gtk.ColumnView(show_row_separators=True, reorderable=True, hexpand=True, vexpand=True)
        self.view.add_css_class("data-table")
        self.sorted = Gtk.SortListModel(model=self.filtered, sorter=self.view.get_sorter())
        self.selection = Gtk.SingleSelection(model=self.sorted, autoselect=False, can_unselect=True)
        self.selection.connect("notify::selected-item", self._selected)
        self.view.set_model(self.selection)
        self.view.connect("activate", self._activate)
        self.query = Gtk.SearchEntry(placeholder_text="Filter", width_chars=22)
        self.query.connect("search-changed", lambda *_: self.filter.changed(Gtk.FilterChange.DIFFERENT))
        self.count = w.label("", "dim", "numeric")
        bar = w.hbox(spacing=6, margin_start=8, margin_end=8, margin_top=6, margin_bottom=6)
        bar.append(self.query)
        for b in self._bar_buttons():
            bar.append(b)
        bar.append(w.label("", hexpand=True))
        bar.append(self.count)
        if page in TARGET_OF_PAGE:
            self.columns_button = Gtk.MenuButton(label="Columns", tooltip_text="Attribute sheet questions shown as "
                                                 "columns (saved in the workspace, for everyone)")
            bar.append(self.columns_button)
        else:
            self.columns_button = None
        self.empty = w.status_page("", "", U.PAGE_ICONS.get(page, "view-list-symbolic"))
        self.stack = Gtk.Stack()
        self.stack.add_named(w.scrolled(self.view, h=True), "table")
        self.stack.add_named(self.empty, "empty")
        bottom = w.vbox(Gtk.Separator(), bar, spacing=0)
        self.widget = w.vbox(self.stack, bottom, spacing=0)
        self._columns_signature = None
        self._loading = False
        self.refresh()

    # Columns ----------------------------------------------------------------------------------

    def _spec(self) -> list:
        """[(id, title, expand)] for the page."""
        p = self.page
        if p == "files":
            return [("no", "No.", False), ("title", "Title", True), ("id", "ID", False), ("date", "Date", False),
                    ("kind", "Kind", False), ("status", "Status", False), ("selections", "Selections", False),
                    ("sheets", "Attribute Sheets", False), ("path", "Path", True)]
        if p == "researchers":
            return [("no", "No.", False), ("first", "First Name (pseudonym)", True),
                    ("last", "Last Name (pseudonym)", True), ("real", "Real Name", True),
                    ("here", "On This Computer", False)]
        if p == "interviewees":
            return [("no", "No.", False), ("first", "First Name (pseudonym)", True),
                    ("last", "Last Name (pseudonym)", True), ("real", "Real Name", True),
                    ("transcripts", "Transcripts", False), ("consent", "Consent Form", True),
                    ("sheets", "Attribute Sheets", False)]
        if p == "attributeSheets":
            return [("no", "No.", False), ("title", "Title", True), ("applies", "Applies To", True),
                    ("questions", "Questions", False), ("sheets", "Response Sheets", False)]
        if p in ("openCodes", "theorisingCodes"):
            spec = [("no", "No.", False), ("name", "Name", True), ("evidence", "Evidence", False),
                    ("files", "Files", False)]
            if p == "theorisingCodes":
                spec.append(("built", "Built From", True))
            else:
                spec.append(("parents", "Theorising Codes", True))
            return spec + [("links", "A Priori Links", False), ("description", "Description", True),
                           ("sheets", "Attribute Sheets", False)]
        if p == "protocols":
            return [("no", "No.", False), ("title", "Title", True), ("items", "Items", False),
                    ("files", "Files Following", False), ("description", "Description", True)]
        if p == "aprioriCodes":
            return [("no", "No.", False), ("name", "Name", True), ("definition", "Definition", True),
                    ("evidence", "Evidence", False), ("files", "Files", False), ("links", "Linked Codes", False)]
        return []

    def _question_columns(self) -> list:
        target = TARGET_OF_PAGE.get(self.page)
        if target is None:
            return []
        out = []
        for qk in self.s.project.settings.table_columns.get(target, []):
            for sheet in self.s.project.attribute_sheets.values():
                q = sheet.question(qk)
                if q is not None:
                    out.append((sheet, q))
        return out

    def _build_columns(self) -> None:
        sig = (tuple(self._spec()), tuple((s.key, q.key, q.label) for s, q in self._question_columns()),
               self.s.show_real_names, self.lines)
        if sig == self._columns_signature:
            return
        self._columns_signature = sig
        while self.view.get_columns().get_n_items():
            self.view.remove_column(self.view.get_columns().get_item(0))
        for cid, title, expand in self._spec():
            if cid == "real" and not (self.s.has_real_name_files and self.s.show_real_names):
                continue
            self.view.append_column(self._column(cid, title, expand))
        for sheet, q in self._question_columns():
            col = self._column("q:" + q.key, f"{self.s.wid(sheet.key)} {q.label}", False)
            col.set_resizable(True)
            self.view.append_column(col)

    @property
    def lines(self) -> int:
        """How many lines tall the rows are (the Lines menu, on the pages
        that follow it)."""
        return self.s.row_lines if self.page in LINES_PAGES else 1

    def _column(self, cid: str, title: str, expand: bool) -> Gtk.ColumnViewColumn:
        factory = Gtk.SignalListItemFactory()
        lines = self.lines

        def setup(_f, item):
            # Rows are measured before they are bound, so text columns ask for a sensible width.
            if cid == "name":
                name = w.label("", ellipsize=True)
                name.set_width_chars(22)
                box = w.hbox(w.dot("#8e8e93"), name, spacing=8)
                fit_lines(name, lines, box)
                item.set_child(box)
            else:
                lab = w.label("", ellipsize=True)
                lab.set_width_chars(WIDTH_CHARS.get(cid, 4 if cid in NUMERIC else 14))
                if cid in NUMERIC:
                    lab.add_css_class("numeric")
                fit_lines(lab, lines)
                item.set_child(lab)

        def bind(_f, item):
            row = item.get_item()
            child = item.get_child()
            text = row.values.get(cid, "")
            if cid == "name":
                dot, lab = child.get_first_child(), child.get_last_child()
                for c in list(dot.get_css_classes()):
                    if c.startswith("c-"):
                        dot.remove_css_class(c)
                dot.add_css_class(w.colour_class(row.colour or "#8e8e93"))
                lab.set_text(text)
            else:
                child.set_text(text)
                if cid in row.warn:
                    child.add_css_class("disagree")
                else:
                    child.remove_css_class("disagree")
            tip = row.tips.get(cid)
            child.set_tooltip_text(tip if tip else None)
        factory.connect("setup", setup)
        factory.connect("bind", bind)
        col = Gtk.ColumnViewColumn(title=title, factory=factory, expand=expand, resizable=True)

        def compare(a, b, _data=None):
            x, y = a.sort.get(cid, a.values.get(cid, "")), b.sort.get(cid, b.values.get(cid, ""))
            if isinstance(x, str):
                x, y = textfold.standard_key(x), textfold.standard_key(y)
            return (x > y) - (x < y)
        col.set_sorter(Gtk.CustomSorter.new(compare, None))
        return col

    # Rows ---------------------------------------------------------------------------------------

    def _rows(self) -> list:
        s = self.s
        p = s.project
        idx = s.index
        page = self.page
        rows = []

        def no(key):
            wid = s.wid(key)
            num = int(wid.split()[-1]) if wid and wid.split()[-1].isdigit() else 0
            return wid, num
        if page == "files":
            for f in p.sorted_files:
                wid, num = no(f.key)
                n = idx.selection_count.get(f.key, 0)
                rows.append(Row(f.key, {"no": wid, "title": f.display_title, "id": f.custom_id, "date": f.date,
                                        "kind": f.kind.label, "status": f.status.label, "selections": str(n),
                                        "sheets": str(len(f.attribute_sheets)) if f.attribute_sheets else "",
                                        "path": f.path},
                                {"no": num, "selections": n, "sheets": len(f.attribute_sheets)}))
        elif page == "researchers":
            for r in p.researchers:
                wid, num = no(r.key)
                rows.append(Row(r.key, {"no": wid, "first": r.first_name, "last": r.last_name,
                                        "real": s.real_names.get(r.key, ""),
                                        "here": "✓" if r.key == s.current_researcher else ""}, {"no": num}))
        elif page == "interviewees":
            spoken = self._transcripts()
            for i in p.interviewees:
                wid, num = no(i.key)
                n = len(spoken.get(i.key, []))
                rows.append(Row(i.key, {"no": wid, "first": i.first_name, "last": i.last_name,
                                        "real": s.real_names.get(i.key, ""), "transcripts": str(n) if n else "",
                                        "consent": i.consent_form,
                                        "sheets": str(len(i.attribute_sheets)) if i.attribute_sheets else ""},
                                {"no": num, "transcripts": n, "sheets": len(i.attribute_sheets)}))
        elif page == "attributeSheets":
            for a in p.sorted_attribute_sheets:
                wid, num = no(a.key)
                n = sum(1 for r in p.responses if r.attribute_sheet == a.key)
                applies = ", ".join(t.label for t in AttributeSheetTarget if t in a.applies_to)
                rows.append(Row(a.key, {"no": wid, "title": a.title, "applies": applies,
                                        "questions": str(len(a.questions)), "sheets": str(n)},
                                {"no": num, "questions": len(a.questions), "sheets": n}))
        elif page in ("openCodes", "theorisingCodes"):
            layer = s.inductive_layer
            kind = CodeKind.OPEN if page == "openCodes" else CodeKind.THEORISING
            for c in (layer.codes.values() if layer else []):
                if c.kind is not kind:
                    continue
                wid, num = no(c.key)
                nf = len(idx.files_for_code.get(c.key, ()))
                values = {"no": wid, "name": c.name, "evidence": str(len(c.evidence)), "files": str(nf),
                          "links": str(len(c.links)) if c.links else "",
                          "description": " ".join(c.description.split()),
                          "sheets": str(len(c.attribute_sheets)) if c.attribute_sheets else ""}
                if kind is CodeKind.THEORISING:
                    values["built"] = ", ".join(s.wid(e.target) or s.item_title(e.target) for e in c.evidence)
                else:
                    values["parents"] = ", ".join(s.wid(k) for k in idx.parents.get(c.key, []))
                rows.append(Row(c.key, values, {"no": num, "evidence": len(c.evidence), "files": nf,
                                                "links": len(c.links), "sheets": len(c.attribute_sheets)},
                                colour=c.colour, tips={"description": c.description}))
        elif page == "protocols":
            for pr in p.sorted_protocols:
                wid, num = no(pr.key)
                nf = len(s.files_following(pr.key))
                rows.append(Row(pr.key, {"no": wid, "title": pr.title, "items": str(len(pr.items)),
                                         "files": str(nf), "description": " ".join(pr.description.split())},
                                {"no": num, "items": len(pr.items), "files": nf}))
        elif page == "aprioriCodes":
            for c in p.sorted_apriori_codes:
                wid, num = no(c.key)
                ne = idx.apriori_evidence_count.get(c.key, 0)
                nf = len(idx.files_for_apriori.get(c.key, ()))
                nl = len(s.links_to(c.key))
                rows.append(Row(c.key, {"no": wid, "name": c.name, "definition": " ".join(c.definition.split()),
                                        "evidence": str(ne), "files": str(nf), "links": str(nl) if nl else ""},
                                {"no": num, "evidence": ne, "files": nf, "links": nl}, colour=c.colour,
                                tips={"definition": c.definition}))
        # Question columns.
        questions = self._question_columns()
        if questions:
            for row in rows:
                for sheet, q in questions:
                    answers = p.answers(sheet.key, q.key, row.key)
                    cid = "q:" + q.key
                    if not answers:
                        row.values[cid] = ""
                        continue
                    texts = [a.summary for _, a in answers]
                    if len(set(texts)) == 1:
                        row.values[cid] = texts[0]
                    else:
                        row.values[cid] = " · ".join(f"{a.summary} ({initials(s.person_name(r) or '') or '?'})"
                                                     for r, a in answers)
                        row.warn.add(cid)
                    row.tips[cid] = "\n".join(f"{s.person_name(r) or 'Anyone'}: {a.summary}" for r, a in answers)
        return rows

    def _transcripts(self) -> dict:
        """Person key -> files they speak in (saved, or matched by name)."""
        out: dict = {}
        for f, people in self.s.speakers_by_file().items():
            for person in people:
                out.setdefault(person, set()).add(f)
        return out

    def refresh(self) -> None:
        self._build_columns()
        selected = self.s.table_selection
        rows = self._rows()
        self._loading = True
        self.store.splice(0, self.store.get_n_items(), rows)
        self._loading = False
        n = len(rows)
        self.count.set_text(f"{n} {'item' if n == 1 else 'items'}")
        if n == 0:
            title, description = self._empty_text()
            self.empty.set_title(title)
            self.empty.set_description(description)
            self.stack.set_visible_child_name("empty")
        else:
            self.stack.set_visible_child_name("table")
        if selected:
            for i in range(self.sorted.get_n_items()):
                if self.sorted.get_item(i).key == selected:
                    self._loading = True
                    self.selection.set_selected(i)
                    self._loading = False
                    break
        if self.columns_button is not None:
            self.columns_button.set_popover(self._columns_popover())

    def _empty_text(self) -> tuple:
        p = self.page
        s = self.s
        if p == "files":
            return ("No Empirical Files Yet", "Add transcripts, field notes and PDFs from the full-texts folder (Ctrl+N "
                    "or Ctrl+Shift+A). They stay there; the workspace only catalogues them.")
        if p == "researchers":
            return ("No Researchers Yet", "Researchers are known by pseudonyms. Add yourself, then choose “This "
                    "Computer's Researcher” so your selections and answers are attributed to you.")
        if p == "interviewees":
            return ("No Interviewees Yet", "Interviewees are known by pseudonyms; their consent forms stay in the "
                    "full-texts folder.")
        if p == "attributeSheets":
            return ("No Attribute Sheets Yet", "Questions to answer about files, interviewees and codes.")
        if p in ("openCodes", "theorisingCodes"):
            layer = s.inductive_layer
            noun = "Open Codes" if p == "openCodes" else "Theorising Codes"
            return (f"No {noun} Yet", f"In {layer.name if layer else 'this layer'}. Select text in a file and press "
                    "Return to code it." if p == "openCodes" else
                    "Theorising codes are built from open codes (and other theorising codes).")
        if p == "protocols":
            return ("No Protocols Yet", "An interview protocol, or an article's structure: items whose prompts and "
                    "responses you mark in the files on a deductive layer.")
        if p == "aprioriCodes":
            return ("No A Priori Codes Yet", "Codes defined before coding, with their codebook entries, applied on "
                    "deductive layers.")
        return ("Nothing Here", "")

    def _columns_popover(self) -> Gtk.Popover:
        target = TARGET_OF_PAGE[self.page]
        shown = list(self.s.project.settings.table_columns.get(target, []))
        box = w.vbox(spacing=4, margin_top=10, margin_bottom=10, margin_start=10, margin_end=10)
        sheets = [a for a in self.s.project.sorted_attribute_sheets if target in a.applies_to]
        if not sheets:
            box.append(w.label(f"No attribute sheet applies to {target.label.lower()} yet.", "dim"))
        for sheet in sheets:
            box.append(w.label(f"{self.s.wid(sheet.key)} {sheet.title}", "heading"))
            for q in sheet.questions:
                cb = Gtk.CheckButton(label=q.label, active=q.key in shown)
                cb.set_tooltip_text(q.text or None)
                cb.connect("toggled", lambda b, k=q.key: self._toggle_question(target, k, b.get_active()))
                box.append(cb)
        return Gtk.Popover(child=w.scrolled(box) if len(sheets) > 3 else box)

    def _toggle_question(self, target, key: str, on: bool) -> None:
        def change(p):
            cols = list(p.settings.table_columns.get(target, []))
            if on and key not in cols:
                cols.append(key)
            if not on:
                cols = [c for c in cols if c != key]
            if cols:
                p.settings.table_columns[target] = cols
            else:
                p.settings.table_columns.pop(target, None)
        self.s.perform("Show Column" if on else "Hide Column", change)

    # Bar, selection and activation ---------------------------------------------------------------

    def _bar_buttons(self) -> list:
        p = self.page
        add_labels = {"files": "Add Files…", "researchers": "Add Researcher…", "interviewees": "Add Interviewee…",
                      "attributeSheets": "New Attribute Sheet", "openCodes": "New Open Code…",
                      "theorisingCodes": "New Theorising Code…", "protocols": "New Protocol",
                      "aprioriCodes": "New A Priori Code"}
        out = []
        if p in add_labels:
            out.append(w.button("", self.add, "flat", icon_name="list-add-symbolic",
                                tooltip=add_labels[p] + " (Ctrl+N)"))
            self.remove_button = w.button("", self.remove, "flat", icon_name="list-remove-symbolic",
                                          tooltip="Remove the selected item")
            out.append(self.remove_button)
        if p == "files":
            out.append(w.button("Find New Files…", self.win.scan_files, "flat",
                                tooltip="List files in the full-texts folder that aren't catalogued yet"))
        return out

    def add(self) -> None:
        s = self.s
        p = self.page
        if p == "files":
            self.win.add_files()
        elif p in ("openCodes", "theorisingCodes"):
            self.win.new_code(CodeKind.OPEN if p == "openCodes" else CodeKind.THEORISING)
        elif p == "protocols":
            s.new_protocol()
        elif p == "aprioriCodes":
            s.new_apriori_code()
        elif p == "attributeSheets":
            made = {}

            def change(pr):
                k = pr.new_key(Keys.attribute_sheet)
                pr.attribute_sheets[k] = AttributeSheet(k, "New Attribute Sheet")
                made["k"] = k
            s.perform("New Attribute Sheet", change)
            if made.get("k"):
                s.show("attributeSheet:" + made["k"])
        elif p in ("researchers", "interviewees"):
            from .gtk4_dialogs import person_dialog
            person_dialog(self.win, p, None)

    def remove(self) -> None:
        item = self.selection.get_selected_item()
        if item is None:
            return
        self.win.remove_item(item.key)

    def _match(self, row) -> bool:
        q = textfold.trim(self.query.get_text()) if hasattr(self, "query") else ""
        if not q:
            return True
        return any(textfold.contains_ci(v, q) for v in row.values.values())

    def _selected(self, *_a) -> None:
        if self._loading:
            return
        item = self.selection.get_selected_item()
        self.s.table_selection = item.key if item is not None else None
        self.win.inspector.refresh()

    def _activate(self, view, position) -> None:
        item = self.sorted.get_item(position)
        if item is not None:
            self.s.open_key(item.key)

    def focus(self) -> None:
        self.view.grab_focus()
