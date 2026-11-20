"""The Layers and Project Settings pages (Pages.swift)."""

from __future__ import annotations

from gi.repository import Adw, Gtk

from ..records import LayerKind
from . import gtk4_widgets as w
from .gtk4_items import Page


class LayersPage(Page):
    def __init__(self, win):
        super().__init__(win)
        self.refresh()

    def signature(self):
        s = self.s
        return (tuple((l.key, l.kind, l.selection_count, len(l.codes)) for l in s.project.layers),
                s.active_layer_key, tuple(sorted(s.hidden_layers)), s.undo_name, s.project.settings.interlocutor_layer)

    def build(self) -> None:
        s = self.s
        p = s.project
        self.body.append(w.label("Layers", "title-1"))
        self.body.append(w.label("Each layer is deductive (it applies protocols and a priori codes defined "
                                 "beforehand) or inductive (it holds the open and theorising codes that emerge from "
                                 "the data). Selections and codes live in exactly one layer: a theoretical lens, one "
                                 "researcher's reading. A layer's kind can change only while nothing is coded in it.",
                                 "dim", wrap=True))
        for n, L in enumerate(p.layers):
            g = w.preferences_group(f"{L.name}{'  (coding here)' if L.key == s.active_layer_key else ''}",
                                    f"{L.kind.label} · {L.selection_count} selections · {len(L.codes)} codes")
            name = w.entry_row("Name", L.name, lambda t, k=L.key: s.edit(
                lambda pr: setattr(pr.layer(k), "name", t) if t.strip() else None))
            g.add(name)
            desc = w.entry_row("Description", L.description, lambda t, k=L.key: s.edit(
                lambda pr: setattr(pr.layer(k), "description", t)))
            g.add(desc)
            kinds = list(LayerKind)
            kind = Adw.ComboRow(title="Kind", model=Gtk.StringList.new([k.label for k in kinds]))
            kind.set_selected(kinds.index(L.kind))
            kind.set_sensitive(L.is_empty)
            kind.connect("notify::selected", lambda r, _p, k=L.key, cur=L.kind: s.perform(
                "Change Layer Kind", lambda pr: pr.set_layer_kind(k, kinds[r.get_selected()]))
                if kinds[r.get_selected()] is not cur else None)
            g.add(kind)
            people = [None] + [r.key for r in p.researchers]
            res = Adw.ComboRow(title="Researcher", model=Gtk.StringList.new(
                ["None"] + [s.person_name(r.key) or "Unnamed" for r in p.researchers]))
            res.set_selected(people.index(L.researcher) if L.researcher in people else 0)
            res.connect("notify::selected", lambda r, _p, k=L.key, people=people: s.perform(
                "Set Layer Researcher", lambda pr: setattr(pr.layer(k), "researcher", people[r.get_selected()] or ""))
                if (people[r.get_selected()] or "") != (p.layer(k).researcher or "") else None)
            g.add(res)
            visible = Adw.SwitchRow(title="Show beside the active layer", subtitle="As underlines in documents")
            visible.set_active(s.is_layer_visible(L.key))
            visible.set_sensitive(L.key != s.active_layer_key)
            visible.connect("notify::active", lambda r, _p, k=L.key: s.set_layer_visible(k, r.get_active()))
            g.add(visible)
            actions = w.hbox(
                w.button("Code Here", lambda k=L.key: s.set_active_layer(k), "flat",
                         sensitive=L.key != s.active_layer_key),
                w.button("", lambda k=L.key, n=n: s.perform("Move Layer", lambda pr: pr.move_layer(k, n - 1)), "flat",
                         icon_name="go-up-symbolic", tooltip="Move up", sensitive=n > 0),
                w.button("", lambda k=L.key, n=n: s.perform("Move Layer", lambda pr: pr.move_layer(k, n + 1)), "flat",
                         icon_name="go-down-symbolic", tooltip="Move down", sensitive=n < len(p.layers) - 1),
                w.button("Delete Layer…", lambda k=L.key: self.win.delete_layer(k), "flat", "destructive-action"),
                spacing=6)
            g.set_header_suffix(actions)
            self.body.append(g)
        add = w.hbox(w.button("New Inductive Layer…", lambda: self._new(LayerKind.INDUCTIVE), "suggested-action"),
                     w.button("New Deductive Layer…", lambda: self._new(LayerKind.DEDUCTIVE)), spacing=8)
        self.body.append(add)
        ig = w.preferences_group("Interlocutor Layer", "Finds conversational turns from speaker header lines and "
                                 "shows who is speaking beside each turn. Map speakers to people in a file's "
                                 "inspector.")
        on = Adw.SwitchRow(title="Interlocutor layer")
        on.set_active(p.settings.interlocutor_layer)
        on.connect("notify::active", lambda r, _p: s.perform(
            "Interlocutor Layer", lambda pr: setattr(pr.settings, "interlocutor_layer", r.get_active()))
            if r.get_active() != p.settings.interlocutor_layer else None)
        ig.add(on)
        self.body.append(ig)

    def _new(self, kind: LayerKind) -> None:
        w.ask_text(self.win, f"New {kind.label} Layer", "A theoretical lens, or one researcher's reading.", "",
                   "Create", lambda name: self.s.add_layer(name.strip(), kind) if name.strip() else None)


class SettingsPage(Page):
    def __init__(self, win):
        super().__init__(win)
        self.refresh()

    def signature(self):
        s = self.s
        st = s.project.settings
        return (s.undo_name, st.store_quotes, tuple(st.interrelation_types), st.researcher_names_file,
                st.interviewee_names_file, str(s.full_texts_path), s.real_names_problem)

    def build(self) -> None:
        s = self.s
        st = s.project.settings
        self.body.append(w.label("Project Settings", "title-1"))
        g = w.preferences_group("Project")
        g.add(w.entry_row("Title", st.title, lambda t: s.edit(lambda p: setattr(p.settings, "title", t))))
        self.body.append(g)
        self.body.append(w.vbox(w.label("Description", "heading"),
                                w.text_view(st.description, lambda t: s.edit(
                                    lambda p: setattr(p.settings, "description", t))), spacing=6))
        fg = w.preferences_group("Folders", "The workspace holds the analysis and goes into Git; the full-texts "
                                 "folder holds transcripts, PDFs and consent forms and never does. Where the full-texts "
                                 "are is remembered on this computer only.")
        ws = Adw.ActionRow(title="Workspace", subtitle=w.esc(str(s.workspace)))
        ws.add_suffix(w.button("Show", lambda: w.reveal(self.win, s.workspace), "flat"))
        fg.add(ws)
        ft = Adw.ActionRow(title="Full-texts folder", subtitle=w.esc(str(s.full_texts_path or "Not set on this computer")))
        b = w.button("Choose…", self.win.choose_full_texts, "flat")
        b.set_valign(Gtk.Align.CENTER)
        ft.add_suffix(b)
        fg.add(ft)
        self.body.append(fg)
        qg = w.preferences_group("Quotes")
        quotes = Adw.SwitchRow(title="Store quotes in the workspace",
                               subtitle="Each selection's text, so the YAML reads well and selections can be found "
                                        "again if a file changes. Off: only positions and a checksum.")
        quotes.set_active(st.store_quotes)
        quotes.connect("notify::active", lambda r, _p: self._quotes(r.get_active()))
        qg.add(quotes)
        self.body.append(qg)
        types = w.preferences_group("Interrelation Types", "Offered when you relate pieces of a code's evidence.")
        types.add(w.entry_row("Types (comma-separated)", ", ".join(st.interrelation_types), lambda t: s.edit(
            lambda p: setattr(p.settings, "interrelation_types", [x.strip() for x in t.split(",") if x.strip()]))))
        self.body.append(types)
        rg = w.preferences_group("Real Names", "Optional mapping files (CSV: key, pseudonym, real first and last "
                                 "names) in the full-texts folder. They are only read; names stay in memory and show "
                                 "only while Show Real Names is on.")
        for which, label, path in (("researchers", "Researchers", st.researcher_names_file),
                                   ("interviewees", "Interviewees", st.interviewee_names_file)):
            row = Adw.ActionRow(title=label, subtitle=w.esc(path or "No mapping file"))
            for text, fn in (("Choose…", lambda wh=which: self._choose(wh)),
                             ("Save Template…", lambda wh=which: self._template(wh)),
                             ("Clear", lambda wh=which: s.set_names_file(wh, ""))):
                b = w.button(text, fn, "flat")
                b.set_valign(Gtk.Align.CENTER)
                if text == "Clear" and not path:
                    b.set_sensitive(False)
                row.add_suffix(b)
            rg.add(row)
        self.body.append(rg)
        if s.real_names_problem:
            self.body.append(w.label(s.real_names_problem, "lost", wrap=True))

    def _quotes(self, on: bool) -> None:
        s = self.s
        if on == s.project.settings.store_quotes:
            return

        def change(p):
            p.settings.store_quotes = on
            if not on:
                for L in p.layers:
                    for lst in L.selections.values():
                        for x in lst:
                            x.quote = ""
            else:
                for L in p.layers:
                    for f, lst in L.selections.items():
                        pages = s.pages(f)
                        if pages is None:
                            continue
                        from ..textedits import quote
                        for x in lst:
                            if not x.irrelevant:
                                x.quote = quote(x.spans, pages)
        s.perform("Store Quotes" if on else "Don't Store Quotes", change)

    def _choose(self, which: str) -> None:
        s = self.s
        if s.full_texts is None:
            self.win.choose_full_texts()
            return
        w.choose_files(self.win, "Choose the Mapping File", s.full_texts_path,
                       lambda paths: s.choose_names_file(which, paths[0]), patterns=["*.csv"], name="CSV",
                       multiple=False)

    def _template(self, which: str) -> None:
        s = self.s
        name = "researchers-real-names.csv" if which == "researchers" else "interviewees-real-names.csv"
        w.choose_save(self.win, "Save a Mapping File to Fill In", name, lambda path: s.save_names_template(which, path),
                      folder=s.full_texts_path)
