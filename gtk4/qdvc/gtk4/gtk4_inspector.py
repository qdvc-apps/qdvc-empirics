"""The inspector, on the right, following the page (InspectorView.swift):
on a file, the Selection tab (quote, speaker, codes with their
interpretation memos, merging, moving, deleting) and the File tab (title,
ID, date, status, protocol per deductive layer, attribute sheets, speakers,
updating, fingerprint); on a code, the code itself; on other pages, the
item or the selected row.

Typing is saved as you go (session.edit: not on Undo) and never rebuilds the
inspector; structural changes do.
"""

from __future__ import annotations

from gi.repository import Adw, Gtk

from .. import textfold
from .. import ui_prefs as U
from ..records import (
    AttributeSheetTarget, CodeKind, CodingStatus,
)
from ..session import item_key, item_kind
from . import gtk4_widgets as w


class Inspector:
    def __init__(self, win):
        self.win = win
        self.s = win.session
        self.body = w.vbox(spacing=18, margin_top=12, margin_bottom=24, margin_start=12, margin_end=12)
        self.tabs = Gtk.Box(halign=Gtk.Align.CENTER, margin_top=8)
        self.tabs.add_css_class("linked")
        self.sel_tab = Gtk.ToggleButton(label="Selection")
        self.file_tab = Gtk.ToggleButton(label="File", group=self.sel_tab)
        self.sel_tab.connect("toggled", self._tab_toggled)
        self.tabs.append(self.sel_tab)
        self.tabs.append(self.file_tab)
        self.scroller = w.scrolled(self.body)
        self.widget = w.vbox(self.tabs, self.scroller, spacing=0)
        self.widget.add_css_class("background")
        self._signature = None
        self._syncing = False

    def _tab_toggled(self, b) -> None:
        if self._syncing:
            return
        self.s.inspector_tab = "selection" if self.sel_tab.get_active() else "file"
        self.refresh()

    def refresh(self, soft: bool = False) -> None:
        s = self.s
        if not s.is_open:
            return
        sig = (s.page, s.inspector_tab, s.focused_selection, s.table_selection, s.change_count,
               s.has_text_selection, tuple(s.text_selection), s.active_layer_key, s.show_real_names,
               tuple(sorted(s.popped_out)))
        if soft or sig == self._signature:
            return
        self._signature = sig
        w.clear(self.body)
        kind, key = item_kind(s.page), item_key(s.page)
        self.tabs.set_visible(kind == "file")
        if kind == "file":
            self._syncing = True
            (self.sel_tab if s.inspector_tab == "selection" else self.file_tab).set_active(True)
            self._syncing = False
            if s.inspector_tab == "selection":
                self._selection(key)
            else:
                self._file(key)
            return
        if s.page in s.popped_out:
            self.body.append(w.label(U.PAGE_LABELS.get(s.page, ""), "title-2", wrap=True))
            self.body.append(w.label("The chart is in its own window.", "dim", wrap=True))
            return
        target = key or s.table_selection
        if target is None:
            self.body.append(w.label(U.PAGE_LABELS.get(s.page, ""), "title-2", wrap=True))
            self.body.append(w.label("Select a row to see it here; double-click to open its page.", "dim",
                                     wrap=True))
            return
        self._item(target)

    # Helpers -------------------------------------------------------------------------------------

    def _title(self, text: str, wid: str = "", subtitle: str = "") -> None:
        row = w.hbox(w.label(text, "title-2", wrap=True, hexpand=True), w.badge(wid) if wid else None)
        self.body.append(row)
        if subtitle:
            self.body.append(w.label(subtitle, "dim", wrap=True))

    def _group(self, title: str, description: str = "") -> Adw.PreferencesGroup:
        g = w.preferences_group(title, description)
        self.body.append(g)
        return g

    def _info_row(self, group, title: str, value: str, selectable: bool = True) -> None:
        row = Adw.ActionRow(title=w.esc(title), subtitle=w.esc(value or "—"))
        row.add_css_class("property")
        if selectable:
            row.set_subtitle_selectable(True)
        group.add(row)

    def _memo(self, text: str, on_change, height: int = 70) -> Gtk.Widget:
        return w.text_view(text, on_change, height=height)

    # Selection tab ---------------------------------------------------------------------------------

    def _selection(self, file: str) -> None:
        s = self.s
        if s.has_text_selection:
            q = s.text_selection_quote
            n = sum(sp.length for sp in s.text_selection)
            self._title("Selected Text", subtitle=f"{n} characters, not yet a selection. Press Return to code it, H "
                        "to highlight it, 0 to mark it irrelevant.")
            lab = w.label(q[:1200] + ("…" if len(q) > 1200 else ""), "quote", wrap=True, selectable=True)
            self.body.append(lab)
            return
        key = s.focused_selection
        sel = s.project.selection(key) if key else None
        if sel is None:
            self._title("No Selection", subtitle="Click a highlight to focus it, or select text to code it.")
            return
        lk = s.index.layer_of.get(key)
        layer = s.project.layer(lk)
        what = "Irrelevant text" if sel.irrelevant else ("Protocol segment" if sel.segment else "Selection")
        self._title(what, subtitle=f"In {layer.name if layer else 'a layer'}"
                    + (f" · by {s.person_name(sel.by)}" if sel.by and s.person_name(sel.by) else ""))
        if s.is_lost(key):
            self.body.append(w.hbox(w.icon("dialog-warning-symbolic"),
                                    w.label("This selection's text could not be found after the file changed. "
                                            "Select the right text and choose Resize Focused, or delete it.",
                                            "lost", wrap=True)))
        q = s.quote_text(sel) or ""
        if q:
            self.body.append(w.label(q[:2000] + ("…" if len(q) > 2000 else ""), "quote", wrap=True,
                                     selectable=True))
        turns = s.turns(sel.file_key)
        if turns and sel.first is not None:
            from .. import interlocutors as TD
            t = TD.turn_at(sel.first.start, turns)
            if t is not None:
                self.body.append(w.label(f"Speaker: {s.speaker_name(t.label, sel.file_key)}", "dim"))
        if sel.segment is not None:
            g = self._group("Protocol Segment")
            self._info_row(g, "Item", s.protocol_item_title(sel.segment.item))
            self._info_row(g, "Part", sel.segment.part.label)
            summary = s.protocol_summary(lk, sel.file_key, sel.segment.item)
            box = w.vbox(w.label("Summary for this file", "heading"),
                         self._memo(summary, lambda t, it=sel.segment.item: s.set_protocol_summary(t, lk, sel.file_key,
                                                                                                   it)), spacing=6)
            self.body.append(box)
            self.body.append(w.hbox(
                w.button("Change Item…", lambda: s.open_protocol_palette(sel.segment.part)),
                w.button("Unmark", lambda: s.clear_segment(key))))
        elif not sel.irrelevant:
            tags = s.tags_of(key, layer)
            noun = "A Priori Codes" if layer and layer.is_deductive else "Open Codes"
            box = w.vbox(w.hbox(w.label(noun, "heading", hexpand=True),
                                w.button("", s.open_code_palette, "flat", icon_name="list-add-symbolic",
                                         tooltip="Add a code (Ctrl+K)")), spacing=8)
            self.body.append(box)
            if not tags:
                box.append(w.label("No code yet.", "dim"))
            for t in tags:
                head = w.hbox(w.dot(t.colour), w.label(t.name, "heading", wrap=True, hexpand=True),
                              w.badge(s.wid(t.key)) if s.wid(t.key) else None,
                              w.button("", lambda k=t.key: s.show_tag(k), "flat", icon_name="go-next-symbolic",
                                       tooltip="Open its page"),
                              w.button("", lambda k=t.key: s.remove_tag(k, key), "flat",
                                       icon_name="list-remove-symbolic", tooltip="Remove this code from the selection"),
                              spacing=6)
                box.append(head)
                box.append(w.label("Interpretation: why this is evidence for it", "caption", "dim"))
                box.append(self._memo(s.evidence_memo(t.key, key),
                                      lambda text, k=t.key: s.set_evidence_memo(k, key, text)))
        actions = w.hbox(spacing=6)
        actions.append(w.button("Mark Relevant" if sel.irrelevant else "Mark Irrelevant", s.toggle_irrelevant))
        for other in s.merge_candidates(key):
            actions.append(w.button(s.merge_title(key, other).replace(" Selection", ""),
                                    lambda o=other: s.merge_selections(key, o),
                                    tooltip="Merge with a selection right next to this one and coded the same way"))
        self.body.append(actions)
        others = [l for l in s.project.layers if l.key != lk and layer and l.kind is layer.kind]
        if others:
            from .gtk4_dialogs import move_to_layer_dialog
            self.body.append(w.button("Move to Layer…", lambda: move_to_layer_dialog(self.win, key)))
        if s.can_edit_text_selection:
            self.body.append(w.button("Edit Text…", s.edit_selected_text))
        self.body.append(w.button("Delete Selection", lambda: self.win.delete_selection(key), "destructive-action"))

    # File tab ------------------------------------------------------------------------------------------

    def _file(self, key: str) -> None:
        s = self.s
        f = s.project.files.get(key)
        if f is None:
            return
        self._title(f.display_title, s.wid(key), f.path)
        g = self._group("Catalogue")
        g.add(w.entry_row("Title", f.title, lambda t: s.edit_file(key, lambda x: setattr(x, "title", t))))
        g.add(w.entry_row("ID", f.custom_id, lambda t: s.edit_file(key, lambda x: setattr(x, "custom_id", t))))
        g.add(w.entry_row("Date (YYYY-MM-DD)", f.date, lambda t: s.edit_file(key, lambda x: setattr(x, "date", t))))
        status = Adw.ComboRow(title="Status", model=Gtk.StringList.new([st.label for st in CodingStatus]))
        status.set_selected(list(CodingStatus).index(f.status))
        status.connect("notify::selected", lambda r, _p: s.set_status(list(CodingStatus)[r.get_selected()], key)
                       if list(CodingStatus)[r.get_selected()] is not f.status else None)
        g.add(status)
        self._info_row(g, "Kind", f.kind.label)
        self._info_row(g, "Added", f.added)
        prog = s.coding_progress(key)
        if prog is not None and prog.total:
            self._info_row(g, f"Progress in {s.active_layer.name if s.active_layer else 'this layer'}",
                           f"coded {prog.fraction(prog.coded):.0%}, irrelevant {prog.fraction(prog.irrelevant):.0%}, "
                           f"still to do {prog.fraction(prog.pending):.0%}", selectable=False)
        if s.project.deductive_layers and s.project.protocols:
            pg = self._group("Protocol", "The protocol the file follows in each deductive layer (set by its first "
                             "segment, or here).")
            protocols = s.project.sorted_protocols
            for L in s.project.deductive_layers:
                labels = ["None"] + [p.title for p in protocols]
                row = Adw.ComboRow(title=w.esc(L.name), model=Gtk.StringList.new(labels))
                current = L.protocols.get(key)
                keys = [None] + [p.key for p in protocols]
                row.set_selected(keys.index(current) if current in keys else 0)
                row.connect("notify::selected", lambda r, _p, lk=L.key, ks=keys, cur=current:
                            s.set_file_protocol(ks[r.get_selected()], lk, key) if ks[r.get_selected()] != cur
                            else None)
                pg.add(row)
        self._sheets(key, AttributeSheetTarget.FILES)
        if f.kind.is_text and s.project.settings.interlocutor_layer:
            sg = self._group("Speakers", "Who each speaker label in the transcript stands for.")
            for c in s.speaker_candidates(key)[:12]:
                p = s.person_for_speaker(c.label, key)
                sg.add(Adw.ActionRow(title=w.esc(c.label), subtitle=w.esc(s.person_name(p) if p else "Not mapped")))
            from .gtk4_dialogs import speakers_dialog
            self.body.append(w.button("Speakers…", lambda: speakers_dialog(self.win, key)))
        fg = self._group("Full-Text")
        self._info_row(fg, "Fingerprint", f.fingerprint or "—")
        self.body.append(w.hbox(w.button("Update from New Version…", lambda: self.win.update_file(key)),
                                w.button("Show in Files", lambda: w.reveal(self.win, s.full_texts.path(f.path))
                                         if s.full_texts else None)))
        self.body.append(w.button("Remove from Project…", lambda: self.win.remove_item(key), "destructive-action"))

    def _sheets(self, target: str, kind) -> None:
        s = self.s
        applicable = [a for a in s.project.sorted_attribute_sheets if kind in a.applies_to]
        if not applicable:
            return
        g = self._group("Attribute Sheets", "Answer each associated sheet; your answers are filed under your name.")
        associated = [a.key for a in s.project.attribute_sheets_for(target)]
        for a in applicable:
            on = a.key in associated
            row = Adw.ActionRow(title=w.esc(a.title), subtitle=w.esc(s.wid(a.key)))
            sw = Gtk.Switch(active=on, valign=Gtk.Align.CENTER, tooltip_text="Associated")
            sw.connect("notify::active", lambda b, _p, k=a.key: s.perform(
                "Associate Attribute Sheet" if b.get_active() else "Dissociate Attribute Sheet",
                (lambda p: p.associate(k, target)) if b.get_active() else (lambda p: p.dissociate(k, target))))
            row.add_suffix(sw)
            if on:
                rid = s.response_id(a.key, target)
                sheet = s.project.responses.get(rid) if rid else None
                from ..records import SheetCompleteness
                done = SheetCompleteness.of(sheet.answers, a) if sheet else None
                state = "Not started" if sheet is None else ("Complete" if done.is_complete else "Flagged")
                b = w.button(state, lambda k=a.key: s.open_response_sheet(k, target), "flat",
                             tooltip="Fill in your response sheet")
                b.set_valign(Gtk.Align.CENTER)
                row.add_suffix(b)
            g.add(row)

    # Items -------------------------------------------------------------------------------------------

    def _item(self, key: str) -> None:
        s = self.s
        p = s.project
        if key in p.files:
            f = p.files[key]
            self._title(f.display_title, s.wid(key), f.path)
            g = self._group("Catalogue")
            for t, v in (("ID", f.custom_id), ("Date", f.date), ("Kind", f.kind.label), ("Status", f.status.label),
                         ("Selections", str(s.index.selection_count.get(key, 0))), ("Added", f.added)):
                self._info_row(g, t, v)
            self.body.append(w.button("Open", lambda: s.open_key(key), "suggested-action"))
            return
        c = p.code(key)
        if c is not None:
            self._code(c)
            return
        if key in p.protocols:
            pr = p.protocols[key]
            self._title(pr.title, s.wid(key), pr.description)
            g = self._group("Files Following It")
            for f, layers in s.files_following(key):
                g.add(Adw.ActionRow(title=w.esc(f.display_title), subtitle=w.esc(", ".join(l.name for l in layers))))
            if not s.files_following(key):
                self.body.append(w.label("No file follows it yet.", "dim"))
            ig = self._group("Items")
            for n, it in enumerate(pr.items, 1):
                ig.add(Adw.ActionRow(title=w.esc(f"{n} {it.label}"),
                                     subtitle=w.esc(f"{s.segment_count(it.key)} segments")))
            return
        if key in p.apriori_codes:
            a = p.apriori_codes[key]
            self._title(a.name, s.wid(key))
            g = self._group("Codebook Entry")
            for t, v in (("Definition", a.definition), ("Included", a.included), ("Excluded", a.excluded),
                         ("Example", a.example), ("Counter-example", a.counter_example), ("Source", a.source)):
                self._info_row(g, t, v)
            self._info_row(g, "Evidence", str(s.index.apriori_evidence_count.get(key, 0)))
            return
        if key in p.attribute_sheets:
            a = p.attribute_sheets[key]
            self._title(a.title, s.wid(key), a.description)
            g = self._group("Where It Is Used")
            n_items = sum(1 for f in p.files.values() if key in f.attribute_sheets) + \
                sum(1 for i in p.interviewees if key in i.attribute_sheets) + \
                sum(1 for L in p.layers for cc in L.codes.values() if key in cc.attribute_sheets)
            self._info_row(g, "Associated items", str(n_items))
            self._info_row(g, "Response sheets", str(sum(1 for r in p.responses if r.attribute_sheet == key)))
            self._info_row(g, "Applies to", ", ".join(t.label for t in AttributeSheetTarget if t in a.applies_to))
            return
        r = p.researcher(key)
        if r is not None:
            self._title(s.person_name(key) or "", s.wid(key), "Researcher (pseudonym)")
            here = Adw.SwitchRow(title="This computer's researcher",
                                 subtitle="Selections and answers made here are attributed to them")
            here.set_active(s.current_researcher == key)
            here.connect("notify::active", lambda row, _p: s.set_current_researcher(key if row.get_active() else None))
            g = self._group("")
            g.add(here)
            layers = [L.name for L in p.layers if L.researcher == key]
            if layers:
                self._info_row(g, "Layers", ", ".join(layers))
            return
        i = p.interviewee(key)
        if i is not None:
            self._title(s.person_name(key) or "", s.wid(key), "Interviewee (pseudonym)")
            g = self._group("")
            self._info_row(g, "Consent form", i.consent_form or "None")
            self._sheets(key, AttributeSheetTarget.INTERVIEWEES)

    def _code(self, c) -> None:
        s = self.s
        key = c.key
        self._title(c.name, s.wid(key), c.kind.label + (f" · quick code {s.quick_slot(key)}"
                                                         if s.quick_slot(key) else ""))
        g = self._group("Code")
        g.add(w.entry_row("Name", c.name, lambda t: s.edit_code(key, lambda x: setattr(x, "name", t))
                          if textfold.trim(t) else None))
        colours = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=12, min_children_per_line=6)
        from ..records import CodePalette
        for colour in CodePalette.colours:
            b = Gtk.Button(child=w.dot(colour), tooltip_text=colour)
            b.add_css_class("flat")
            if colour.upper() == (c.colour or "").upper():
                b.add_css_class("suggested-action")
            b.connect("clicked", lambda _b, col=colour: s.perform("Change Colour",
                                                                  lambda p: setattr(p.code(key), "colour", col)))
            colours.append(b)
        self.body.append(w.vbox(w.label("Colour", "heading"), colours, spacing=6))
        self.body.append(w.vbox(w.label("Description", "heading"),
                                self._memo(c.description, lambda t: s.edit_code(key, lambda x: setattr(x, "description", t))),
                                spacing=6))
        parents = s.index.parents.get(key, [])
        if parents:
            pg = self._group("Evidence For")
            for k in parents:
                row = Adw.ActionRow(title=w.esc(s.item_title(k)), subtitle=w.esc(s.wid(k)), activatable=True)
                row.connect("activated", lambda _r, kk=k: s.show_code(kk))
                pg.add(row)
        if c.kind is CodeKind.OPEN:
            slot_row = Adw.ComboRow(title="Quick code", model=Gtk.StringList.new(["None"] + [str(i) for i in range(1, 10)]))
            slot_row.set_selected(s.quick_slot(key) or 0)
            slot_row.connect("notify::selected", lambda r, _p: s.assign_quick_code(key if r.get_selected() else None,
                                                                                   r.get_selected() or
                                                                                   (s.quick_slot(key) or 1))
                             if (r.get_selected() or None) != s.quick_slot(key) else None)
            g.add(slot_row)
        self._list_editor("Comments", c.comments, lambda items: s.edit_code(key, lambda x: setattr(x, "comments", items)))
        self._list_editor("Questions", c.questions,
                          lambda items: s.edit_code(key, lambda x: setattr(x, "questions", items)),
                          "Unresolved matters, from an interpretive point of view.")
        # Interrelations.
        ig = self._group("Interrelations", "How two or more pieces of its evidence relate.")
        for x in c.interrelations:
            row = Adw.ActionRow(title=w.esc(x.type), subtitle=w.esc(x.description or f"{len(x.members)} members"),
                                activatable=True)
            from .gtk4_dialogs import interrelation_dialog
            row.connect("activated", lambda _r, xk=x.key: interrelation_dialog(self.win, key, xk))
            ig.add(row)
        from .gtk4_dialogs import interrelation_dialog, link_dialog
        self.body.append(w.button("Add Interrelation…", lambda: interrelation_dialog(self.win, key, None)))
        # Links to a priori codes.
        if s.project.apriori_codes:
            lg = self._group("Links to A Priori Codes", "Where what emerged from the data meets theory.")
            for l in c.links:
                apc = s.project.apriori_codes.get(l.apriori_code)
                row = Adw.ActionRow(title=w.esc(apc.name if apc else "?"), subtitle=w.esc(l.type.label +
                                                                                          (f" · {l.memo}" if l.memo else "")),
                                    activatable=True)
                row.connect("activated", lambda _r, lk=l.key: link_dialog(self.win, key, lk))
                lg.add(row)
            self.body.append(w.button("Link to A Priori Code…", lambda: link_dialog(self.win, key, None)))
        self._sheets(key, AttributeSheetTarget.OPEN_CODES if c.kind is CodeKind.OPEN
                     else AttributeSheetTarget.THEORISING_CODES)
        others = [L for L in s.project.inductive_layers if L.key != s.index.layer_of.get(key)]
        if others:
            from .gtk4_dialogs import move_to_layer_dialog
            self.body.append(w.button("Move to Layer…", lambda: move_to_layer_dialog(self.win, key)))
        self.body.append(w.button("Delete Code…", lambda: self.win.remove_item(key), "destructive-action"))

    def _list_editor(self, title: str, items: list, on_change, description: str = "") -> None:
        box = w.vbox(w.label(title, "heading"), spacing=6)
        if description:
            box.append(w.label(description, "caption", "dim", wrap=True))
        current = list(items)

        def update(i, text):
            current[i] = text
            on_change([x for x in current])
        for i, text in enumerate(current):
            row = w.hbox(self._memo(text, lambda t, i=i: update(i, t), height=48),
                         w.button("", lambda i=i: on_change_remove(i), "flat", icon_name="list-remove-symbolic"))
            row.get_first_child().set_hexpand(True)
            box.append(row)

        def on_change_remove(i):
            del current[i]
            on_change([x for x in current])
            self._signature = None
            self.refresh()

        def add():
            current.append("")
            on_change([x for x in current])
            self._signature = None
            self.refresh()
        box.append(w.button(f"Add to {title}", add, "flat", icon_name="list-add-symbolic"))
        self.body.append(box)
