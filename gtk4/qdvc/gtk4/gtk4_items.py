"""The pages of single items (ItemPages.swift, EvidencePane.swift,
DeductivePages.swift, AttributeSheetsPage.swift): a code's evidence, a
protocol's items, an a priori code's codebook entry with its links and
evidence, an attribute sheet's questions, and a person's card."""

from __future__ import annotations

from gi.repository import Adw, Gtk

from .. import textfold
from ..records import (
    AttributeSheetQuestion, AttributeSheetTarget, CodeKind, Keys, QuestionType, Requirement,
)
from . import gtk4_widgets as w


def quote_card(win, sel, show_codes: bool = True, memo_code: str = None) -> Gtk.Widget:
    """A selection as a card: its quote, page and speaker, its codes, the
    memo for one code, and Show in File."""
    s = win.session
    card = w.vbox(spacing=6)
    card.add_css_class("card")
    card.add_css_class("card-pad")
    q = s.quote_text(sel) or "(text not available)"
    head = w.hbox(spacing=8)
    if sel.first is not None and sel.first.page is not None:
        head.append(w.label(f"p. {sel.first.page + 1}", "dim"))
    if s.is_lost(sel.key):
        head.append(w.label("Not found after the file changed", "lost"))
    head.append(w.label("", hexpand=True))
    head.append(w.button("Show in File", lambda: s.show_selection(sel.key), "flat"))
    card.append(head)
    card.append(w.label(q[:1500] + ("…" if len(q) > 1500 else ""), wrap=True, selectable=True))
    if show_codes:
        tags = s.tags_of(sel.key)
        if tags:
            chips = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6)
            for t in tags:
                b = Gtk.Button(child=w.hbox(w.dot(t.colour), w.label(t.name), spacing=6))
                b.add_css_class("flat")
                b.connect("clicked", lambda _b, k=t.key: s.show_tag(k))
                chips.append(b)
            card.append(chips)
    if memo_code:
        card.append(w.label("Interpretation", "caption", "dim"))
        card.append(w.text_view(s.evidence_memo(memo_code, sel.key),
                                lambda t: s.set_evidence_memo(memo_code, sel.key, t), height=54))
    return card


class Page:
    def __init__(self, win):
        self.win = win
        self.s = win.session
        self.body = w.vbox(spacing=16, margin_top=18, margin_bottom=40, margin_start=24, margin_end=24)
        self.clamp = Adw.Clamp(child=self.body, maximum_size=900)
        self.widget = w.scrolled(self.clamp)
        self._signature = None

    def refresh(self) -> None:
        sig = self.signature()
        if sig == self._signature:
            return
        self._signature = sig
        w.clear(self.body)
        self.build()

    def signature(self):
        return self.s.change_count

    def soft_refresh(self) -> None:
        pass


class CodePage(Page):
    def __init__(self, win, key: str):
        super().__init__(win)
        self.key = key
        self.refresh()

    def build(self) -> None:
        s = self.s
        c = s.project.code(self.key)
        if c is None:
            return
        files = s.index.files_for_code.get(c.key, set())
        self.body.append(w.hbox(w.dot(c.colour), w.label(c.name, "title-1", wrap=True, hexpand=True),
                                w.badge(s.wid(c.key))))
        self.body.append(w.label(f"{c.kind.label} · {len(c.evidence)} piece{'' if len(c.evidence) == 1 else 's'} of "
                                 f"evidence · {len(files)} file{'' if len(files) == 1 else 's'}", "dim"))
        if c.description:
            self.body.append(w.label(c.description, wrap=True))
        if c.kind is CodeKind.OPEN:
            if not c.evidence:
                self.body.append(w.label("No evidence yet. Select text in a file and apply this code.", "dim"))
            by_file: dict = {}
            for e in c.evidence:
                sel = s.project.selection(e.target)
                if sel is not None:
                    by_file.setdefault(sel.file_key, []).append(sel)
            for f in s.project.sorted_files:
                if f.key not in by_file:
                    continue
                self.body.append(w.hbox(w.label(f.display_title, "heading", hexpand=True), w.badge(s.wid(f.key)),
                                        w.label(str(len(by_file[f.key])), "dim")))
                for sel in sorted(by_file[f.key], key=lambda x: x.first.sort_key() if x.first else ()):
                    self.body.append(quote_card(self.win, sel, memo_code=c.key))
        else:
            if not c.evidence:
                self.body.append(w.label("Not built from any codes yet. Add codes from the inspector of another code "
                                         "(Evidence For), or choose them below.", "dim", wrap=True))
            for e in c.evidence:
                child = s.project.code(e.target)
                if child is None:
                    continue
                card = w.vbox(spacing=6)
                card.add_css_class("card")
                card.add_css_class("card-pad")
                card.append(w.hbox(w.dot(child.colour), w.label(child.name, "heading", hexpand=True),
                                   w.badge(s.wid(child.key)),
                                   w.button("Open", lambda k=child.key: s.show_code(k), "flat"),
                                   w.button("", lambda k=child.key: s.perform(
                                       "Remove Evidence", lambda p: p.remove_evidence(c.key, k)), "flat",
                                       icon_name="list-remove-symbolic", tooltip="Remove from this code")))
                card.append(w.label(f"{len(child.evidence)} piece{'' if len(child.evidence) == 1 else 's'} of "
                                    "evidence", "dim"))
                card.append(w.label("Interpretation", "caption", "dim"))
                card.append(w.text_view(e.memo, lambda t, k=child.key: s.edit(lambda p: p.set_memo(c.key, k, t)),
                                        height=54))
                self.body.append(card)
            layer = s.project.layer(s.index.layer_of.get(c.key))
            candidates = [x for x in (layer.codes.values() if layer else [])
                          if x.key != c.key and not c.has_evidence(x.key) and s.project.evidence_problem(c.key, x.key)
                          is None]
            if candidates:
                names = sorted(candidates, key=lambda x: textfold.standard_key(x.name))
                dd = Gtk.DropDown.new_from_strings([f"{s.wid(x.key)} {x.name}" for x in names])
                self.body.append(w.hbox(dd, w.button("Add as Evidence", lambda: s.add_evidence(
                    c.key, names[dd.get_selected()].key), "suggested-action")))


class ProtocolPage(Page):
    """A protocol's page: for reading, until Edit opens its editor (Done
    closes it again). It opens in the editor only when that was asked for
    (Edit Items, a protocol just made: Session.edit_protocol_items)."""

    def __init__(self, win, key: str):
        super().__init__(win)
        self.key = key
        self.editing = self.s.take_protocol_edit(key)
        self.refresh()

    def signature(self):
        pr = self.s.project.protocols.get(self.key)
        if not self.editing:
            return (False, self.s.change_count, self.s.show_real_names)
        return (True, self.s.change_count if pr is None else tuple(i.key for i in pr.items), self.s.undo_name)

    def set_editing(self, editing: bool) -> None:
        self.editing = editing
        self._signature = None
        self.refresh()

    def build(self) -> None:
        if self.editing:
            self.build_editor()
        else:
            self.build_reader()

    def _usage(self, pr) -> Gtk.Widget:
        s = self.s
        files = len(s.files_following(self.key))
        segments = sum(s.segment_count(i.key) for i in pr.items)
        return w.label(f"Followed by {files} file{'' if files == 1 else 's'} · {segments} "
                       f"segment{'' if segments == 1 else 's'} marked", "caption", "dim")

    def build_reader(self) -> None:
        s = self.s
        pr = s.project.protocols.get(self.key)
        if pr is None:
            return
        self.body.append(w.hbox(w.label(pr.title or "Untitled", "title-1", wrap=True, selectable=True,
                                        hexpand=True),
                                w.badge(s.wid(pr.key)),
                                w.button("Edit", lambda: self.set_editing(True), icon_name="document-edit-symbolic",
                                         tooltip="Edit the protocol's title, description and items"),
                                spacing=10))
        if pr.description:
            self.body.append(w.label(pr.description, wrap=True, selectable=True))
        self.body.append(self._usage(pr))
        self.body.append(Gtk.Separator())
        self.body.append(w.label("Items", "title-3"))
        if not pr.items:
            self.body.append(w.label("No items yet. Click Edit to add them.", "dim"))
        for n, item in enumerate(pr.items, 1):
            count = s.segment_count(item.key)
            text = w.vbox(w.label(item.label or "Untitled", "heading", wrap=True, selectable=True), spacing=4,
                          hexpand=True)
            if item.text:
                text.append(w.label(item.text, wrap=True, selectable=True))
            text.append(w.label("not marked yet" if count == 0 else f"{count} segment{'' if count == 1 else 's'}",
                                "caption", "dim"))
            number = w.label(f"{n}.", "heading", "numeric", width_chars=3, xalign=1.0)
            number.set_valign(Gtk.Align.START)
            self.body.append(w.hbox(number, text, spacing=10))

    def build_editor(self) -> None:
        s = self.s
        pr = s.project.protocols.get(self.key)
        if pr is None:
            return
        self.body.append(w.hbox(w.label("Editing", "dim", hexpand=True),
                                w.button("Done", lambda: self.set_editing(False), "suggested-action",
                                         tooltip="Back to reading the protocol")))
        g = w.preferences_group("Protocol", "A predefined set of items (the questions of an interview protocol, the "
                                "sections of an article) whose prompts and responses you mark in the files on a "
                                "deductive layer (Q and A).")
        g.add(w.entry_row("Title", pr.title, lambda t: s.edit_protocol(self.key, lambda x: setattr(x, "title", t))))
        self.body.append(g)
        self.body.append(w.vbox(w.label("Description", "heading"),
                                w.text_view(pr.description, lambda t: s.edit_protocol(
                                    self.key, lambda x: setattr(x, "description", t))), spacing=6))
        self.body.append(w.label("Items", "title-3"))
        for n, item in enumerate(pr.items, 1):
            card = w.vbox(spacing=6)
            card.add_css_class("card")
            card.add_css_class("card-pad")
            label = Gtk.Entry(text=item.label, placeholder_text="Short label (Q3, Findings)", hexpand=True)
            label.connect("changed", lambda e, k=item.key: s.edit_protocol(
                self.key, lambda x: setattr(x.item(k), "label", e.get_text())))
            count = s.segment_count(item.key)
            card.append(w.hbox(w.label(str(n), "title-3", "numeric"), label,
                               w.label(f"{count} segment{'' if count == 1 else 's'}", "dim"),
                               w.button("", lambda k=item.key: s.move_protocol_item(self.key, k, -1), "flat",
                                        icon_name="go-up-symbolic", tooltip="Move up", sensitive=n > 1),
                               w.button("", lambda k=item.key: s.move_protocol_item(self.key, k, 1), "flat",
                                        icon_name="go-down-symbolic", tooltip="Move down",
                                        sensitive=n < len(pr.items)),
                               w.button("", lambda k=item.key: self.win.delete_protocol_item(k), "flat",
                                        icon_name="user-trash-symbolic", tooltip="Delete this item")))
            card.append(w.text_view(item.text, lambda t, k=item.key: s.edit_protocol(
                self.key, lambda x: setattr(x.item(k), "text", t)), height=50))
            self.body.append(card)
        self.body.append(w.button("Add Item", lambda: s.add_protocol_item(self.key), "suggested-action",
                                  icon_name="list-add-symbolic"))


class AprioriCodePage(Page):
    def __init__(self, win, key: str):
        super().__init__(win)
        self.key = key
        self.refresh()

    def signature(self):
        return (self.s.index.apriori_evidence_count.get(self.key), len(self.s.links_to(self.key)), self.s.undo_name,
                self.s.project.apriori_codes.get(self.key).colour if self.key in self.s.project.apriori_codes else "")

    def build(self) -> None:
        s = self.s
        c = s.project.apriori_codes.get(self.key)
        if c is None:
            return
        self.body.append(w.hbox(w.dot(c.colour), w.label(c.name, "title-1", hexpand=True), w.badge(s.wid(c.key))))
        g = w.preferences_group("Codebook Entry", "Defined before coding, from theory, literature or the research "
                                "questions; applied on deductive layers.")

        def setter(field):
            return lambda t: s.edit_apriori_code(self.key, lambda x: setattr(x, field, t))
        g.add(w.entry_row("Name", c.name, lambda t: setter("name")(t) if textfold.trim(t) else None))
        g.add(w.entry_row("Source", c.source, setter("source")))
        self.body.append(g)
        for field, title in (("definition", "Definition"), ("included", "Included: when to use it"),
                             ("excluded", "Excluded: when not to use it"), ("example", "Ideal example"),
                             ("counter_example", "Counter-example: a near miss")):
            self.body.append(w.vbox(w.label(title, "heading"), w.text_view(getattr(c, field), setter(field)),
                                    spacing=6))
        links = s.links_to(self.key)
        lg = w.preferences_group("Linked Open and Theorising Codes", "Where what emerged from the data meets this "
                                 "code: link from a code's inspector.")
        for code, link in links:
            row = Adw.ActionRow(title=w.esc(code.name), subtitle=w.esc(link.type.label +
                                                                       (f" · {link.memo}" if link.memo else "")),
                                activatable=True)
            row.connect("activated", lambda _r, k=code.key: s.show_code(k))
            lg.add(row)
        if not links:
            lg.add(Adw.ActionRow(title="None yet"))
        self.body.append(lg)
        self.body.append(w.label("Evidence", "title-3"))
        evidence = s.project.apriori_evidence_of(self.key)
        if not evidence:
            self.body.append(w.label("None yet. Select text on a deductive layer and apply this code.", "dim"))
        for layer_key, e in evidence:
            sel = s.project.selection(e.target)
            if sel is not None:
                self.body.append(quote_card(self.win, sel, memo_code=self.key))


class AttributeSheetPage(Page):
    def __init__(self, win, key: str):
        super().__init__(win)
        self.key = key
        self.refresh()

    def signature(self):
        a = self.s.project.attribute_sheets.get(self.key)
        if a is None:
            return None
        return (tuple((q.key, q.type, q.requirement, q.strict, tuple(q.options)) for q in a.questions),
                tuple(sorted(t.value for t in a.applies_to)), self.s.undo_name)

    def _edit(self, change) -> None:
        def apply(p):
            a = p.attribute_sheets.get(self.key)
            if a is not None:
                change(a)
        self.s.edit(apply)

    def build(self) -> None:
        s = self.s
        a = s.project.attribute_sheets.get(self.key)
        if a is None:
            return
        g = w.preferences_group("Attribute Sheet", "Questions each researcher answers about the items it is "
                                "associated with, in their own response sheet.")
        g.add(w.entry_row("Title", a.title, lambda t: self._edit(lambda x: setattr(x, "title", t))))
        self.body.append(g)
        self.body.append(w.vbox(w.label("Description", "heading"),
                                w.text_view(a.description, lambda t: self._edit(lambda x: setattr(x, "description", t))),
                                spacing=6))
        ag = w.preferences_group("Applies To")
        for t in AttributeSheetTarget:
            row = Adw.SwitchRow(title=t.label)
            row.set_active(t in a.applies_to)

            def toggled(r, _p, t=t):
                def change(p):
                    sheet = p.attribute_sheets[self.key]
                    if r.get_active():
                        sheet.applies_to.add(t)
                    else:
                        sheet.applies_to.discard(t)
                s.perform("Change Attribute Sheet", change)
            row.connect("notify::active", toggled)
            ag.add(row)
        self.body.append(ag)
        self.body.append(w.label("Questions", "title-3"))
        for n, q in enumerate(a.questions, 1):
            self.body.append(self._question_card(n, q, len(a.questions)))
        self.body.append(w.hbox(w.button("Add Question", self._add_question, "suggested-action",
                                         icon_name="list-add-symbolic"),
                                w.button("Show Report", self._report, "flat")))
        self.body.append(w.button("Delete Attribute Sheet…", lambda: self.win.remove_item(self.key),
                                  "destructive-action"))

    def _question_card(self, n: int, q, total: int) -> Gtk.Widget:
        s = self.s
        card = w.vbox(spacing=8)
        card.add_css_class("card")
        card.add_css_class("card-pad")
        label = Gtk.Entry(text=q.label, max_length=16, placeholder_text="Label (16 characters at most)",
                          hexpand=True)

        def set_label(e, k=q.key):
            self._edit(lambda a: setattr(a.question(k), "label", e.get_text()[:16]))
        label.connect("changed", set_label)

        def move(step, k=q.key):
            def change(p):
                qs = p.attribute_sheets[self.key].questions
                i = next(i for i, x in enumerate(qs) if x.key == k)
                j = i + step
                if 0 <= j < len(qs):
                    qs[i], qs[j] = qs[j], qs[i]
            s.perform("Move Question", change)
        card.append(w.hbox(w.label(f"{n}.", "dim", "numeric"), label,
                           w.button("", lambda: move(-1), "flat", icon_name="go-up-symbolic", sensitive=n > 1),
                           w.button("", lambda: move(1), "flat", icon_name="go-down-symbolic", sensitive=n < total),
                           w.button("", lambda k=q.key: s.perform("Delete Question",
                                                                  lambda p: p.delete_question(k, self.key)),
                                    "flat", icon_name="user-trash-symbolic", tooltip="Delete this question")))
        card.append(w.text_view(q.text, lambda t, k=q.key: self._edit(lambda a: setattr(a.question(k), "text", t)),
                                height=44))
        types = list(QuestionType)
        tdd = Gtk.DropDown.new_from_strings([t.label for t in types])
        tdd.set_selected(types.index(q.type))
        reqs = list(Requirement)
        rdd = Gtk.DropDown.new_from_strings([r.label for r in reqs])
        rdd.set_selected(reqs.index(q.requirement))

        def set_type(d, _p, k=q.key):
            if types[d.get_selected()] is not q.type:
                s.perform("Change Question", lambda p: setattr(p.attribute_sheets[self.key].question(k), "type",
                                                                types[d.get_selected()]))

        def set_req(d, _p, k=q.key):
            if reqs[d.get_selected()] is not q.requirement:
                s.perform("Change Question", lambda p: setattr(p.attribute_sheets[self.key].question(k), "requirement",
                                                                reqs[d.get_selected()]))
        tdd.connect("notify::selected", set_type)
        rdd.connect("notify::selected", set_req)
        card.append(w.hbox(tdd, rdd))
        if q.type.uses_options:
            strict = Gtk.CheckButton(label="Strict: only these options (otherwise options can be added while coding)",
                                     active=q.strict)
            strict.connect("toggled", lambda b, k=q.key: s.perform(
                "Change Question", lambda p: setattr(p.attribute_sheets[self.key].question(k), "strict", b.get_active())))
            card.append(strict)
            card.append(w.label("Options, one per line", "caption", "dim"))
            card.append(w.text_view("\n".join(q.options), lambda t, k=q.key: self._edit(
                lambda a: setattr(a.question(k), "options", [x.strip() for x in t.split("\n") if x.strip()])),
                height=70))
        return card

    def _add_question(self) -> None:
        def change(p):
            a = p.attribute_sheets[self.key]
            k = p.new_key(Keys.question)
            a.questions.append(AttributeSheetQuestion(k, f"Question {len(a.questions) + 1}"))
        self.s.perform("Add Question", change)

    def _report(self) -> None:
        self.s.report_attribute_sheet = self.key
        self.s.set_page("attributeSheetReport")


class PersonPage(Page):
    def __init__(self, win, kind: str, key: str):
        super().__init__(win)
        self.kind = kind
        self.key = key
        self.refresh()

    def signature(self):
        return (self.s.undo_name, self.s.show_real_names, self.s.current_researcher, len(self.s.project.responses))

    def build(self) -> None:
        s = self.s
        p = s.project
        person = p.researcher(self.key) if self.kind == "researcher" else p.interviewee(self.key)
        if person is None:
            return
        name = s.person_name(self.key) or "Unnamed"
        mono = w.label("".join(x[0] for x in name.split()[:2]).upper() or "?", "monogram", xalign=0.5,
                       halign=Gtk.Align.CENTER)
        mono.set_valign(Gtk.Align.CENTER)
        self.body.append(w.hbox(mono, w.vbox(w.label(name, "title-1", wrap=True),
                                             w.label(("Researcher" if self.kind == "researcher" else "Interviewee") +
                                                     f" · {s.wid(self.key)}", "dim"), spacing=4), spacing=16))
        g = w.preferences_group("Pseudonym", "Saved in the workspace, which is shared through Git. Real names stay "
                                "in mapping files in the full-texts folder.")

        def set_name(field, text):
            def change(pr):
                x = pr.researcher(self.key) if self.kind == "researcher" else pr.interviewee(self.key)
                if x is not None:
                    setattr(x, field, text)
            s.edit(change)
        g.add(w.entry_row("First name", person.first_name, lambda t: set_name("first_name", t)))
        g.add(w.entry_row("Last name", person.last_name, lambda t: set_name("last_name", t)))
        self.body.append(g)
        rg = w.preferences_group("Real Name")
        if not s.has_real_name_files:
            row = Adw.ActionRow(title="No mapping file", subtitle="Set one up in Project Settings")
            rg.add(row)
        elif not s.show_real_names:
            row = Adw.ActionRow(title="Hidden")
            b = w.button("Show Real Names", lambda: s.set_show_real_names(True), "flat")
            b.set_valign(Gtk.Align.CENTER)
            row.add_suffix(b)
            rg.add(row)
        else:
            rg.add(Adw.ActionRow(title=w.esc(s.real_names.get(self.key, "Not in the mapping file"))))
        self.body.append(rg)
        if self.kind == "researcher":
            here = Adw.SwitchRow(title="This computer's researcher",
                                 subtitle="Selections and answers made here are attributed to them")
            here.set_active(s.current_researcher == self.key)
            here.connect("notify::active", lambda r, _p: s.set_current_researcher(self.key if r.get_active() else None))
            hg = w.preferences_group("")
            hg.add(here)
            self.body.append(hg)
        else:
            cg = w.preferences_group("Consent Form", "A PDF in the full-texts folder, viewed here read-only.")
            row = Adw.ActionRow(title=w.esc(person.consent_form or "None"))
            from .gtk4_dialogs import consent_dialog
            if person.consent_form:
                b = w.button("View", lambda: consent_dialog(self.win, self.key), "flat")
                b.set_valign(Gtk.Align.CENTER)
                row.add_suffix(b)
            c = w.button("Choose…", self._choose_consent, "flat")
            c.set_valign(Gtk.Align.CENTER)
            row.add_suffix(c)
            cg.add(row)
            self.body.append(cg)
        transcripts = sorted({f for f, m in p.speaker_maps.items() if any(a.person == self.key for a in m.assignments)
                              and f in p.files}, key=lambda k: p.files[k].display_title)
        tg = w.preferences_group("Transcripts", "Where they speak (from the speakers of each transcript).")
        for f in transcripts:
            row = Adw.ActionRow(title=w.esc(p.files[f].display_title), subtitle=w.esc(s.wid(f)), activatable=True)
            row.connect("activated", lambda _r, k=f: s.show("file:" + k))
            tg.add(row)
        if not transcripts:
            tg.add(Adw.ActionRow(title="No transcripts", subtitle="Assign speakers in a file's inspector"))
        self.body.append(tg)
        self.body.append(w.button("Delete…", lambda: self.win.remove_item(self.key), "destructive-action"))

    def _choose_consent(self) -> None:
        s = self.s
        if s.full_texts is None:
            self.win.choose_full_texts()
            return
        w.choose_files(self.win, "Choose the Signed Consent Form", s.full_texts_path,
                       lambda paths: s.set_consent_form(self.key, paths[0]), patterns=["*.pdf"], name="PDF",
                       multiple=False)
