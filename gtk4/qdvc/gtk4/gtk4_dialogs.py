"""Dialogs (Sheets.swift, EditTextSheet.swift, UpdateFileSheet.swift,
AttributeSheetsPage.swift's response sheet, SettingsView.swift): each an
Adw.Dialog with Cancel and the action in its header bar, or an
Adw.AlertDialog for questions."""

from __future__ import annotations

import os
from pathlib import Path

from gi.repository import Adw, Gtk

from .. import fulltexts as FT
from .. import textfold, u16
from .. import ui_prefs as U
from ..config import FONT_LABELS, MARGIN_LABELS
from ..records import (
    Answer, CodeKind, FileKind, Interviewee, Keys, LinkType, QuestionType, Researcher, ResponseSheet,
    SpeakerAssignment, SpeakerMap,
)
from ..textedits import quote
from . import gtk4_widgets as w


def _dialog(parent, title: str, body: Gtk.Widget, action_label: str = None, on_action=None, width: int = 560,
            height: int = 560, destructive: bool = False) -> Adw.Dialog:
    d = Adw.Dialog(title=title, content_width=width, content_height=height)
    header = Adw.HeaderBar(show_end_title_buttons=action_label is None, show_start_title_buttons=False)
    if action_label is not None:
        cancel = w.button("Cancel", lambda: d.close())
        header.pack_start(cancel)
        act = w.button(action_label, lambda: on_action(d), "destructive-action" if destructive else "suggested-action")
        header.pack_end(act)
        d.action_button = act
    tv = Adw.ToolbarView(content=body)
    tv.add_top_bar(header)
    d.set_child(tv)
    d.present(parent)
    return d


def _page(*children) -> Gtk.Widget:
    box = w.vbox(*children, spacing=16, margin_top=12, margin_bottom=18, margin_start=18, margin_end=18)
    return w.scrolled(box)


# New project ------------------------------------------------------------------------------------------

def new_project_dialog(win, folder) -> None:
    s = win.session
    state = {"folder": folder, "texts": None}
    title = Adw.EntryRow(title="Title")
    first = Adw.EntryRow(title="Your first name (a pseudonym)")
    last = Adw.EntryRow(title="Your last name (a pseudonym)")
    ws_row = Adw.ActionRow(title="Workspace (for Git)", subtitle=w.esc(folder or "Choose an empty folder"))
    ft_row = Adw.ActionRow(title="Full-texts folder (never in Git)", subtitle="Choose the folder")

    def choose_ws():
        w.choose_folder(win, "Workspace Folder", "Choose", lambda p: (state.__setitem__("folder", p),
                                                                    ws_row.set_subtitle(w.esc(p)),
                                                                    title.set_text(title.get_text() or
                                                                                   os.path.basename(p))))

    def choose_ft():
        w.choose_folder(win, "Full-Texts Folder", "Choose", lambda p: (state.__setitem__("texts", p),
                                                                     ft_row.set_subtitle(w.esc(p))))
    for row, fn in ((ws_row, choose_ws), (ft_row, choose_ft)):
        b = w.button("Choose…", fn, "flat")
        b.set_valign(Gtk.Align.CENTER)
        row.add_suffix(b)
    if folder:
        title.set_text(os.path.basename(folder))
    g1 = w.preferences_group("Project")
    g1.add(title)
    g2 = w.preferences_group("Folders", "The workspace holds the analysis as small YAML files, for Git. The "
                             "full-texts folder holds the transcripts, PDFs and consent forms, and is never in the "
                             "workspace.")
    g2.add(ws_row)
    g2.add(ft_row)
    g3 = w.preferences_group("You", "Optional: you become the project's first researcher, attributed on this "
                             "computer.")
    g3.add(first)
    g3.add(last)

    def create(d):
        from .. import workspace as W
        f, t = state["folder"], state["texts"]
        if not f or not t:
            w.alert(d, "Choose Both Folders", "A project needs a workspace folder and a full-texts folder.")
            return
        if W.is_workspace(f):
            w.alert(d, "Already a Project", "That folder already holds a QDVC Empirics project: open it instead.")
            return
        if not W.is_empty_folder(f) and Path(f).exists():
            w.alert(d, "Choose an Empty Folder", "The workspace must start empty.")
            return
        d.close()
        if s.create_project(f, title.get_text(), t, first.get_text(), last.get_text()):
            win.stack.set_visible_child_name("main")
            win._rebuild_page()
            win._refresh_all()
    _dialog(win, "New Project", _page(g1, g2, g3), "Create", create, height=600)


# Files ----------------------------------------------------------------------------------------------------

def add_files_dialog(win, paths: list) -> None:
    s = win.session
    checks = []
    g = w.preferences_group(f"{len(paths)} file{'' if len(paths) == 1 else 's'} not in the project yet")
    for path in paths:
        row = Adw.ActionRow(title=w.esc(os.path.basename(path)), subtitle=w.esc(path))
        cb = Gtk.CheckButton(active=True, valign=Gtk.Align.CENTER)
        row.add_prefix(cb)
        row.set_activatable_widget(cb)
        checks.append((cb, path))
        g.add(row)

    def add(d):
        d.close()
        s.add_files([p for cb, p in checks if cb.get_active()])
    _dialog(win, "Add Files", _page(g), "Add", add)


def update_file_dialog(win, key: str) -> None:
    """Updating a file from a new version of its full-text: choose it, check
    what becomes of every selection, then confirm (UpdateFileSheet.swift)."""
    s = win.session
    f = s.project.files.get(key)
    ft = s.full_texts
    if f is None or ft is None:
        return

    def chosen(paths):
        path = paths[0]
        rel = ft.relative_path(path)
        if rel is None:
            w.alert(win, "Not in the Full-Texts Folder", "The new version must be inside the full-texts folder (it "
                    "is never copied there).")
            return
        kind = FileKind.for_path(rel)
        if kind is None or kind.is_text != f.kind.is_text:
            w.alert(win, "Another Sort of File", "Choose the same sort of file: text or Markdown for a text file, a "
                    "PDF for a PDF.")
            return
        other = s.project.file_at(rel)
        if other is not None and other.key != key:
            w.alert(win, "Already Catalogued", f"“{rel}” is already another file in the project.")
            return
        try:
            data = ft.data(rel)
        except OSError as e:
            w.alert(win, "Can't Read It", str(e))
            return
        if kind is FileKind.PDF:
            if s.pdf_loader is None:
                w.alert(win, "Can't Read It", "PDFs can’t be read here: Poppler (for Python) isn’t available.")
                return
            try:
                _, new_pages, _ = s.pdf_loader(data)
            except Exception:
                w.alert(win, "Can't Read It", f"“{rel}” can't be read as a PDF.")
                return
        else:
            new_pages = [FT.normalised_text(data)]
        old_pages = None
        cached = s.documents.pages.get(key)
        if cached is not None and s.documents.fingerprints.get(key) == f.fingerprint:
            old_pages = cached
        else:
            try:
                old_data = ft.data(f.path)
                if FT.fingerprint(old_data) == f.fingerprint:
                    old_pages = s.pages(key)
            except OSError:
                pass
        checks = FT.check(s.project, key, new_pages, old_pages)
        _review(rel, kind, FT.fingerprint(data), new_pages, checks)

    def _review(rel, kind, fp, new_pages, checks):
        counts = {}
        for c in checks:
            counts[c.fate[0]] = counts.get(c.fate[0], 0) + 1
        summary = ", ".join(f"{n} {name}" for name, n in (("unchanged", counts.get("unchanged", 0)),
                                                          ("moved", counts.get("moved", 0)),
                                                          ("unchecked", counts.get("unverified", 0)),
                                                          ("not found", counts.get("lost", 0))) if n)
        g = w.preferences_group(f"Selections in every layer: {summary or 'none'}",
                                "Commit the workspace to Git first: the diff then shows exactly what moved, and the "
                                "previous version can be restored.")
        labels = {"unchanged": "Unchanged", "moved": "Moved", "unverified": "Unchecked", "lost": "Not found"}
        for c in checks:
            layer = s.project.layer(c.layer)
            names = ", ".join(t.name for t in s.tags_of(c.selection)) or ("irrelevant" if c.irrelevant else "")
            row = Adw.ActionRow(title=w.esc((c.quote or "(no text)")[:120]),
                                subtitle=w.esc(f"{labels[c.fate[0]]} · {layer.name if layer else ''}"
                                               + (f" · {names}" if names else "")))
            g.add(row)
        speakers = w.preferences_group("Speakers")
        m = s.project.speaker_maps.get(key)
        if m and kind is not FileKind.PDF:
            from .. import interlocutors as TD
            found = {c.speaker for c in TD.candidates(new_pages[0])}
            for a in m.assignments:
                speakers.add(Adw.ActionRow(title=w.esc(a.label),
                                           subtitle="Found" if TD.normalise(a.label) in found else
                                           "Not found in the new version (its mapping is kept)"))
        delete = Gtk.CheckButton(label="Delete the selections that weren't found (otherwise they are kept, flagged)")

        def confirm(d):
            d.close()
            lost = [c.selection for c in checks if c.fate[0] == "lost"]

            def change(p):
                FT.apply_checks(checks, p, delete.get_active())
                fl = p.files[key]
                fl.path = rel
                fl.kind = kind
                fl.fingerprint = fp
            if s.perform("Update File", change):
                if not delete.get_active():
                    s.lost_selections |= set(lost)
                s.notify(f"“{f.display_title}” now points at {rel}.")
        body = [w.label(f"New version: {rel}", "heading"), g]
        if m:
            body.append(speakers)
        body.append(delete)
        _dialog(win, "Update File", _page(*body), "Update", confirm, height=620)
    w.choose_files(win, f"New Version of “{f.display_title}”", ft.path(os.path.dirname(f.path)) if "/" in f.path
                   else s.full_texts_path, chosen, multiple=False)


def edit_text_dialog(win, file: str, start: int, length: int) -> None:
    """Correcting part of a text file in place: write the new text, see what
    happens to the selections, then confirm (EditTextSheet.swift)."""
    s = win.session
    f = s.project.files.get(file)
    pages = s.pages(file)
    if f is None or not pages:
        return
    old = u16.sub(pages[0], start, length)
    tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=8, bottom_margin=8, left_margin=8, right_margin=8)
    tv.get_buffer().set_text(old)
    frame = Gtk.Frame(child=w.scrolled(tv))
    frame.set_size_request(-1, 160)
    impact = w.label("", "dim", wrap=True)

    def text():
        b = tv.get_buffer()
        return b.get_text(b.get_start_iter(), b.get_end_iter(), False)

    def update(*_a):
        i = s.project.text_edit_impact(file, start, length, text())
        parts = []
        if i.resized:
            parts.append(f"{i.resized} selection{'' if i.resized == 1 else 's'} take{'s' if i.resized == 1 else ''} "
                         "in the new text")
        if i.moved:
            parts.append(f"{i.moved} move{'s' if i.moved == 1 else ''} with it")
        if i.emptied:
            parts.append(f"{len(i.emptied)} would be left with no text and {'is' if len(i.emptied) == 1 else 'are'} "
                         "deleted")
        impact.set_text(("In every layer: " + "; ".join(parts) + ".") if parts else "No selection is affected.")
    tv.get_buffer().connect("changed", update)
    update()

    def save(d):
        new = text()
        if new == old:
            d.close()
            return
        w.confirm(d, "Save the Edit to the Full-Text?",
                  f"“{f.file_name}” in the full-texts folder is rewritten in its own encoding and line endings, and "
                  "the workspace follows. Undo writes the previous text back.", "Save",
                  lambda: (d.close(), s.save_text_edit(file, start, length, new)), destructive=False)
    _dialog(win, "Edit Text", _page(w.label(f"Before: {old[:600]}", "quote", wrap=True), frame, impact), "Save…",
            save, height=440)


def consent_dialog(win, interviewee: str) -> None:
    """A consent form, viewed read-only inside the app (never handed to
    another app, which could save it)."""
    s = win.session
    i = s.project.interviewee(interviewee)
    ft = s.full_texts
    if i is None or not i.consent_form or ft is None:
        return
    if s.pdf_loader is None:
        w.alert(win, "Can't Show It", "PDFs can’t be read here: Poppler (for Python) isn’t available.")
        return
    try:
        doc, pages, _ = s.pdf_loader(ft.data(i.consent_form))
    except Exception:
        w.alert(win, "Can't Show It", f"“{i.consent_form}” can't be read as a PDF.")
        return
    box = w.vbox(spacing=12, margin_top=12, margin_bottom=12, halign=Gtk.Align.CENTER)
    for n in range(doc.get_n_pages()):
        page = doc.get_page(n)
        width, height = page.get_size()
        area = Gtk.DrawingArea(content_width=int(width * 0.9), content_height=int(height * 0.9))

        def draw(_a, cr, wd, ht, page=page):
            cr.set_source_rgb(1, 1, 1)
            cr.paint()
            cr.scale(0.9, 0.9)
            page.render(cr)
        area.set_draw_func(draw)
        box.append(area)
    _dialog(win, f"Consent Form · {s.person_name(interviewee)}", w.scrolled(box, h=True), width=640, height=760)


# People, layers, codes -----------------------------------------------------------------------------------

def person_dialog(win, page: str, key) -> None:
    s = win.session
    first = Adw.EntryRow(title="First name (a pseudonym)")
    last = Adw.EntryRow(title="Last name (a pseudonym)")
    g = w.preferences_group("", "Saved in the workspace, which is shared through Git: use pseudonyms. Real names can "
                            "be mapped in a file in the full-texts folder (Project Settings).")
    g.add(first)
    g.add(last)
    noun = "Researcher" if page == "researchers" else "Interviewee"

    def add(d):
        if not textfold.trim(first.get_text() + last.get_text()):
            return
        d.close()
        made = {}

        def change(p):
            if page == "researchers":
                k = p.new_key(Keys.researcher)
                p.researchers.append(Researcher(k, textfold.trim(first.get_text()), textfold.trim(last.get_text())))
            else:
                k = p.new_key(Keys.interviewee)
                p.interviewees.append(Interviewee(k, textfold.trim(first.get_text()), textfold.trim(last.get_text())))
            made["k"] = k
        s.perform(f"Add {noun}", change)
        if made.get("k"):
            s.table_selection = made["k"]
            s.emit("changed")
    _dialog(win, f"Add {noun}", _page(g), "Add", add, height=300)


def move_to_layer_dialog(win, key: str) -> None:
    s = win.session
    lk = s.index.layer_of.get(key)
    here = s.project.layer(lk)
    if here is None:
        return
    comp = s.project.component(key)
    others = [l for l in s.project.layers if l.key != lk and l.kind is here.kind]
    if not others:
        w.alert(win, "No Other Layer", f"There is no other {here.kind.label.lower()} layer to move to.")
        return
    dd = Gtk.DropDown.new_from_strings([l.name for l in others])
    text = (f"Everything linked to it moves too: {len(comp.selections)} selection"
            f"{'' if len(comp.selections) == 1 else 's'} and {s.code_counts(list(comp.codes))}.")

    def move(d):
        d.close()
        s.move_to_layer(key, others[dd.get_selected()].key)
    _dialog(win, f"Move to Another Layer", _page(w.label(text, wrap=True), w.hbox(w.label("Move to"), dd)), "Move",
            move, height=260)


def interrelation_dialog(win, code: str, key) -> None:
    s = win.session
    c = s.project.code(code)
    if c is None:
        return
    existing = next((x for x in c.interrelations if x.key == key), None) if key else None
    types = list(s.project.settings.interrelation_types) or ["Compare", "Contrast"]
    entry = Gtk.Entry(text=existing.type if existing else types[0], placeholder_text="Type (Compare, Contrast…)")
    type_box = w.hbox(entry, spacing=6)
    for t in types:
        type_box.append(w.button(t, lambda t=t: entry.set_text(t), "flat"))
    members = set(existing.members) if existing else set()
    checks = []
    g = w.preferences_group("Members", "Two or more pieces of its evidence.")
    for e in c.evidence:
        if c.kind is CodeKind.OPEN:
            sel = s.project.selection(e.target)
            title = (s.quote_text(sel) or "")[:100] if sel else e.target
            sub = s.file_title(sel.file_key) if sel else ""
        else:
            title, sub = s.item_title(e.target), s.wid(e.target)
        row = Adw.ActionRow(title=w.esc(title), subtitle=w.esc(sub))
        cb = Gtk.CheckButton(active=e.target in members, valign=Gtk.Align.CENTER)
        row.add_prefix(cb)
        row.set_activatable_widget(cb)
        checks.append((cb, e.target))
        g.add(row)
    desc = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=6, bottom_margin=6, left_margin=6, right_margin=6)
    desc.get_buffer().set_text(existing.description if existing else "")
    frame = Gtk.Frame(child=desc)
    frame.set_size_request(-1, 100)

    def save(d):
        chosen = [t for cb, t in checks if cb.get_active()]
        b = desc.get_buffer()
        text = b.get_text(b.get_start_iter(), b.get_end_iter(), False)
        d.close()
        if existing is None:
            s.perform("Add Interrelation", lambda p: p.add_interrelation(code, entry.get_text().strip() or types[0],
                                                                         chosen, text))
        else:
            def change(p):
                x = next(x for x in p.code(code).interrelations if x.key == key)
                x.type, x.members, x.description = entry.get_text().strip() or x.type, chosen, text
            s.perform("Change Interrelation", change)
    body = [type_box, g, w.label("Commentary", "heading"), frame]
    d = _dialog(win, "Interrelation", _page(*body), "Save", save, height=600)
    if existing is not None:
        header_delete = w.button("Delete", lambda: (d.close(), s.perform(
            "Delete Interrelation", lambda p: setattr(p.code(code), "interrelations",
                                                      [x for x in p.code(code).interrelations if x.key != key]))),
            "destructive-action")
        body_box = d.get_child()
        body_box.add_bottom_bar(w.hbox(header_delete, margin_top=6, margin_bottom=6, margin_start=12))


def link_dialog(win, code: str, link_key) -> None:
    s = win.session
    c = s.project.code(code)
    if c is None:
        return
    existing = next((l for l in c.links if l.key == link_key), None) if link_key else None
    apcs = s.project.sorted_apriori_codes
    if existing is None:
        apcs = [a for a in apcs if not any(l.apriori_code == a.key for l in c.links)]
    if not apcs:
        w.alert(win, "Nothing to Link To", "Every a priori code is linked already, or there are none yet.")
        return
    dd = Gtk.DropDown.new_from_strings([f"{s.wid(a.key)} {a.name}" for a in apcs])
    if existing is not None:
        dd.set_selected(next(i for i, a in enumerate(apcs) if a.key == existing.apriori_code))
        dd.set_sensitive(False)
    types = list(LinkType)
    tdd = Gtk.DropDown.new_from_strings([t.label for t in types])
    tdd.set_selected(types.index(existing.type) if existing else 0)
    memo = Gtk.Entry(text=existing.memo if existing else "", placeholder_text="Memo: how it bears on it")

    def save(d):
        d.close()
        apc = apcs[dd.get_selected()].key
        t = types[tdd.get_selected()]
        if existing is None:
            s.perform("Link to A Priori Code", lambda p: p.add_link(code, apc, t, memo.get_text()))
        else:
            link = existing.clone()
            link.type, link.memo = t, memo.get_text()
            s.perform("Change Link", lambda p: p.update_link(link, code))
    d = _dialog(win, "Link to A Priori Code", _page(w.hbox(w.label("A priori code"), dd),
                                                    w.hbox(w.label("How"), tdd), memo), "Save", save, height=300)
    if existing is not None:
        d.get_child().add_bottom_bar(w.hbox(w.button("Remove Link", lambda: (d.close(), s.perform(
            "Remove Link", lambda p: p.delete_link(link_key, code))), "destructive-action"), margin_top=6,
            margin_bottom=6, margin_start=12))


def speakers_dialog(win, file: str) -> None:
    """Which person each speaker label in a transcript stands for, and which
    header-like labels aren't speakers at all."""
    s = win.session
    cands = s.speaker_candidates(file)
    m = s.project.speaker_maps.get(file) or SpeakerMap(file)
    people = [(None, "Not mapped"), ("__none__", "Not a speaker")] + \
             [(r.key, f"{s.person_name(r.key)} (researcher)") for r in s.project.researchers] + \
             [(i.key, f"{s.person_name(i.key)} (interviewee)") for i in s.project.interviewees]
    rows = []
    g = w.preferences_group("Speaker labels found in the transcript",
                            "Researchers are shown lighter in the margin, interviewees darker.")
    from .. import interlocutors as TD
    ignored = {TD.normalise(x) for x in m.ignored}
    for c in cands:
        row = Adw.ComboRow(title=w.esc(c.label), subtitle=f"{c.count} turn{'' if c.count == 1 else 's'}",
                           model=Gtk.StringList.new([label for _, label in people]))
        current = m.person(c.label)
        if c.speaker in ignored:
            row.set_selected(1)
        elif current:
            keys = [k for k, _ in people]
            row.set_selected(keys.index(current) if current in keys else 0)
        else:
            sug = TD.suggest(c.label, s.project.researchers, s.project.interviewees)
            if sug:
                row.set_subtitle(f"{c.count} turns · suggested: {s.person_name(sug)}")
        rows.append((row, c))
        g.add(row)
    if not cands:
        g.add(Adw.ActionRow(title="No speaker headers found", subtitle="Headers are short lines such as “John Smith:” "
                            "starting each turn."))

    def save(d):
        d.close()
        assignments, ign = [], []
        for row, c in rows:
            k = people[row.get_selected()][0]
            if k == "__none__":
                ign.append(c.label)
            elif k:
                assignments.append(SpeakerAssignment(c.label, k))
        keep = [a for a in m.assignments if TD.normalise(a.label) not in {c.speaker for c in cands}]

        def change(p):
            new = SpeakerMap(file, keep + assignments, ign)
            if new.is_empty:
                p.speaker_maps.pop(file, None)
            else:
                p.speaker_maps[file] = new
        s.perform("Assign Speakers", change)
    _dialog(win, "Speakers", _page(g), "Save", save)


def response_sheet_dialog(win, rid) -> None:
    """A researcher's response sheet: one row per question; blocking
    questions must be answered to save; new options join open lists."""
    s = win.session
    sheet = s.project.attribute_sheets.get(rid.attribute_sheet)
    if sheet is None:
        return
    current = s.project.responses.get(rid)
    answers = dict(current.answers) if current else {}
    getters = {}
    body = [w.label(f"About {s.item_title(rid.target)} · by {s.person_name(rid.researcher) or 'the project'}",
                    "dim", wrap=True)]
    for q in sheet.questions:
        box = w.vbox(spacing=6)
        req = {"mandatory-blocking": " (required)", "mandatory-non-blocking": " (flagged until answered)"}.get(
            q.requirement.value, "")
        box.append(w.label(q.label + req, "heading"))
        if q.text:
            box.append(w.label(q.text, "dim", wrap=True))
        a = answers.get(q.key)
        if q.type is QuestionType.TEXT:
            tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=6, bottom_margin=6, left_margin=6,
                              right_margin=6)
            tv.get_buffer().set_text(a.value if a else "")
            frame = Gtk.Frame(child=tv)
            frame.set_size_request(-1, 70)
            box.append(frame)
            getters[q.key] = lambda tv=tv: Answer.text(tv.get_buffer().get_text(
                tv.get_buffer().get_start_iter(), tv.get_buffer().get_end_iter(), False))
        elif q.type is QuestionType.CHOOSE_ONE:
            group = None
            buttons = []
            for opt in q.options:
                b = Gtk.CheckButton(label=opt, active=bool(a and a.value == opt), group=group)
                group = group or b
                buttons.append((b, opt))
                box.append(b)
            other = None
            if not q.strict:
                other = Gtk.Entry(placeholder_text="Another option", text=a.value if a and a.value not in q.options
                                  else "")
                box.append(other)

            def get_one(buttons=buttons, other=other):
                if other is not None and other.get_text().strip():
                    return Answer.one(other.get_text().strip())
                for b, opt in buttons:
                    if b.get_active():
                        return Answer.one(opt)
                return Answer.one("")
            getters[q.key] = get_one
        else:
            buttons = []
            chosen = set(a.value) if a else set()
            for opt in q.options:
                b = Gtk.CheckButton(label=opt, active=opt in chosen)
                buttons.append((b, opt))
                box.append(b)
            other = None
            if not q.strict:
                extra = [v for v in chosen if v not in q.options]
                other = Gtk.Entry(placeholder_text="Other options, comma-separated", text=", ".join(extra))
                box.append(other)

            def get_many(buttons=buttons, other=other):
                vals = [opt for b, opt in buttons if b.get_active()]
                if other is not None:
                    vals += [x.strip() for x in other.get_text().split(",") if x.strip() and x.strip() not in vals]
                return Answer.many(vals)
            getters[q.key] = get_many
        body.append(box)

    def save(d):
        sheet_ = ResponseSheet(rid, {k: g() for k, g in getters.items()})
        if s.perform("Save Response Sheet", lambda p: p.save_sheet(sheet_)):
            d.close()
    _dialog(win, sheet.title, _page(*body), "Save", save, height=640)


# Preferences and shortcuts ----------------------------------------------------------------------------------

def preferences(win) -> None:
    s = win.session
    cfg = s.config
    d = Adw.PreferencesDialog()
    page = Adw.PreferencesPage(title="Reading", icon_name="format-text-plaintext-symbolic")
    g = Adw.PreferencesGroup(title="Reading", description="Remembered on this computer.")
    fonts = list(FONT_LABELS)
    font = Adw.ComboRow(title="Font", model=Gtk.StringList.new([FONT_LABELS[f] for f in fonts]))
    font.set_selected(fonts.index(cfg.get("reading_font")) if cfg.get("reading_font") in fonts else 1)
    font.connect("notify::selected", lambda r, _p: s.set_pref("reading_font", fonts[r.get_selected()]))
    g.add(font)
    size = Adw.SpinRow.new_with_range(10, 28, 1)
    size.set_title("Text size")
    size.set_value(cfg.get("reading_size"))
    size.connect("notify::value", lambda r, _p: s.set_pref("reading_size", int(r.get_value())))
    g.add(size)
    margins = list(MARGIN_LABELS)
    m = Adw.ComboRow(title="Margins", subtitle="Narrow margins give a wide reading column",
                     model=Gtk.StringList.new([MARGIN_LABELS[x] for x in margins]))
    m.set_selected(margins.index(cfg.get("margins")) if cfg.get("margins") in margins else 1)
    m.connect("notify::selected", lambda r, _p: s.set_pref("margins", margins[r.get_selected()]))
    g.add(m)
    spacing = Adw.SpinRow.new_with_range(100, 220, 5)
    spacing.set_title("Line spacing (%)")
    spacing.set_value(cfg.get("line_spacing"))
    spacing.connect("notify::value", lambda r, _p: s.set_pref("line_spacing", int(r.get_value())))
    g.add(spacing)
    strength = Adw.SpinRow.new_with_range(10, 80, 2)
    strength.set_title("Highlight strength (%)")
    strength.set_value(cfg.get("highlight_strength"))
    strength.connect("notify::value", lambda r, _p: s.set_pref("highlight_strength", int(r.get_value())))
    g.add(strength)
    page.add(g)
    g2 = Adw.PreferencesGroup(title="Coding")
    for name, title, sub in (("show_stripes", "Coding stripes", "One per selection, in the right margin"),
                             ("show_code_names", "Code labels", "Beside the stripes, when there is room"),
                             ("show_other_layers", "Other layers", "Visible layers' selections as underlines")):
        row = Adw.SwitchRow(title=title, subtitle=sub)
        row.set_active(bool(cfg.get(name)))
        row.connect("notify::active", lambda r, _p, n=name: s.set_pref(n, r.get_active()))
        g2.add(row)
    page.add(g2)
    g3 = Adw.PreferencesGroup(title="Start")
    welcome = Adw.SwitchRow(title="Show the welcome page at launch", subtitle="Off: reopen the last project")
    welcome.set_active(bool(cfg.get("show_welcome")))
    welcome.connect("notify::active", lambda r, _p: cfg.set("show_welcome", r.get_active()))
    g3.add(welcome)
    page.add(g3)
    d.add(page)
    privacy = Adw.PreferencesPage(title="Privacy", icon_name="channel-secure-symbolic")
    pg = Adw.PreferencesGroup(title="Remembered on This Computer",
                              description="Where each project's full-texts are, and who you are in it. Never in the "
                                          "workspace.")
    for key, title, texts, researcher in cfg.remembered():
        row = Adw.ActionRow(title=w.esc(title or key), subtitle=w.esc(texts or "No full-texts folder"))
        b = w.button("Forget", lambda k=key, r=row: (cfg.forget_project(k), r.set_sensitive(False)), "flat")
        b.set_valign(Gtk.Align.CENTER)
        row.add_suffix(b)
        pg.add(row)
    privacy.add(pg)
    rg = Adw.PreferencesGroup(title="Recent Projects")
    clear = Adw.ActionRow(title="Clear the list of recent projects")
    cb = w.button("Clear", lambda: (cfg.clear_recent(), win._fill_recent()), "flat")
    cb.set_valign(Gtk.Align.CENTER)
    clear.add_suffix(cb)
    rg.add(clear)
    privacy.add(rg)
    d.add(privacy)
    d.present(win)


def shortcuts(win) -> None:
    body = w.vbox(spacing=14, margin_top=12, margin_bottom=18, margin_start=18, margin_end=18)
    sections: dict = {}
    for section, title, action, accels in U.SHORTCUTS:
        sections.setdefault(section, []).append((title, accels))
    for section, rows in sections.items():
        g = Adw.PreferencesGroup(title=w.esc(section))
        for title, accels in rows:
            row = Adw.ActionRow(title=w.esc(title))
            labels = []
            for a in accels:
                ok, key, mods = Gtk.accelerator_parse(a)
                labels.append(Gtk.accelerator_get_label(key, mods) if ok else a)
            row.add_suffix(w.label(" / ".join(labels), "dim"))
            g.add(row)
        body.append(g)
    _dialog(win, "Keyboard Shortcuts", w.scrolled(body), width=560, height=640)
