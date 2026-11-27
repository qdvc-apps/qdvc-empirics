"""The session (the port of AppModel): opening, coding, undo and redo,
saving, editing a full-text and undoing it, and finding PDF selections
again in another extractor's page text. No GTK needed."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
GTK4 = HERE.parent
ROOT = GTK4.parent
sys.path.insert(0, str(GTK4))

from qdvc import workspace as W  # noqa: E402
from qdvc.config import Config  # noqa: E402
from qdvc.records import CodeKind, FileKind, ProtocolPart, TextSpan  # noqa: E402
from qdvc.reports import InteractionsChart  # noqa: E402
from qdvc.session import Session  # noqa: E402
from qdvc import u16  # noqa: E402


def span_of(text, s):
    i = text.index(s)
    a, n = u16.u16(text).span_of(i, i + len(s))
    return TextSpan(None, a, n)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="empirics-session-"))
        self.ws = self.tmp / "workspace"
        self.texts = self.tmp / "full-texts"
        shutil.copytree(ROOT / "sample-workspace", self.ws)
        shutil.copytree(ROOT / "sample-full-texts", self.texts)
        self.config = Config(self.tmp / "config.yml")
        self.events = []
        self.s = Session(self.config, pdf_loader=self.fake_pdf)
        self.s.subscribe(lambda k, a: self.events.append((k, a)))
        key = W.load(self.ws).project.settings.key
        self.config.pset(key, "full_texts", str(self.texts))
        self.assertTrue(self.s.open(self.ws))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    pdf_pages = None

    def fake_pdf(self, data):
        pages = self.pdf_pages or ["page one text", "page two text"]
        return object(), list(pages), [0] * len(pages)

    def interview(self):
        return next(f for f in self.s.project.sorted_files if f.path.endswith("SF-2026-02.txt"))


class SessionTests(Base):
    def test_open_restores_and_lists(self):
        self.assertTrue(self.s.is_open)
        self.assertEqual(self.s.page, "files")
        self.assertIsNotNone(self.s.full_texts)
        self.assertEqual(len(self.s.project.files), 4)
        self.assertEqual(self.config.recent[0][0], str(self.ws))

    def test_code_text_undo_redo_and_save(self):
        f = self.interview()
        self.s.show("file:" + f.key)
        text = self.s.pages(f.key)[0]
        self.s.set_active_layer(self.s.project.inductive_layers[0].key)
        before = self.s.project.clone()
        # Text not yet selected anywhere in the sample's inductive layer.
        words = text.split()
        phrase = " ".join(words[-4:])
        self.s.document_selection_changed(f.key, [span_of(text, phrase)])
        self.s.apply_new_code("Brand new code")
        code = self.s.project.code_named("Brand new code", self.s.active_layer_key)
        self.assertIsNotNone(code)
        self.assertEqual(len(code.evidence), 1)
        sel = self.s.project.selection(code.evidence[0].target)
        self.assertEqual(sel.quote, phrase)
        self.assertEqual(self.s.focused_selection, sel.key)
        self.assertFalse(self.s.has_text_selection)
        self.assertIn(code.key, self.s.quick_codes)
        self.s.undo()
        self.assertEqual(self.s.project, before)
        self.s.redo()
        self.assertIsNotNone(self.s.project.code_named("Brand new code", self.s.active_layer_key))
        self.s.flush_saves()
        reloaded = W.load(self.ws).project
        self.assertEqual(reloaded, self.s.project)

    def test_rules_show_a_notice(self):
        f = self.interview()
        self.s.show("file:" + f.key)
        self.s.set_active_layer(self.s.project.deductive_layers[0].key)
        open_code = next(c for L in self.s.project.inductive_layers for c in L.codes.values()
                         if c.kind is CodeKind.OPEN)
        self.s.document_selection_changed(f.key, [TextSpan(None, 0, 4)])
        before = self.s.project
        self.s.apply_code(open_code.key)
        self.assertIs(self.s.project, before)
        self.assertTrue(any(k == "notice" and a.warning for k, a in self.events))

    def test_edit_full_text_and_undo(self):
        f = self.interview()
        self.s.show("file:" + f.key)
        path = self.texts / f.path
        original = path.read_bytes()
        text = self.s.pages(f.key)[0]
        target = span_of(text, text.split()[0])
        self.assertTrue(self.s.save_text_edit(f.key, target.start, target.length, "EDITED"))
        self.assertIn(b"EDITED", path.read_bytes())
        self.assertNotEqual(self.s.project.files[f.key].fingerprint, f.fingerprint)
        self.s.undo()
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.s.project.files[f.key].fingerprint, f.fingerprint)
        self.s.redo()
        self.assertIn(b"EDITED", path.read_bytes())

    def test_protocol_segment_and_summary(self):
        f = self.interview()
        self.s.show("file:" + f.key)
        d = self.s.project.deductive_layers[0].key
        self.s.set_active_layer(d)
        pr = self.s.project.protocols[next(iter(self.s.project.protocols))]
        text = self.s.pages(f.key)[0]
        tail = span_of(text, " ".join(text.split()[-2:]))
        self.s.document_selection_changed(f.key, [tail])
        self.assertTrue(self.s.open_protocol_palette(ProtocolPart.RESPONSE))
        self.assertEqual(self.s.protocol_palette, ProtocolPart.RESPONSE)
        self.s.mark_segment(pr.items[-1].key, ProtocolPart.RESPONSE)
        s = self.s.project.selection(self.s.focused_selection)
        self.assertEqual(s.segment.item, pr.items[-1].key)
        self.s.set_protocol_summary("In short.", d, f.key, pr.items[-1].key)
        self.assertEqual(self.s.protocol_summary(d, f.key, pr.items[-1].key), "In short.")

    def test_navigation_and_working_area(self):
        files = self.s.project.sorted_files
        self.s.show("file:" + files[0].key)
        self.s.show("file:" + files[1].key)
        self.assertEqual(self.s.working_area[-2:], ["file:" + files[0].key, "file:" + files[1].key])
        self.s.go_back()
        self.assertEqual(self.s.page, "file:" + files[0].key)
        self.s.go_forward()
        self.assertEqual(self.s.page, "file:" + files[1].key)
        self.s.step_file(1)
        self.assertEqual(self.s.page, "file:" + files[2].key)
        self.assertNotIn("file:" + files[1].key, self.s.working_area)

    def test_outside_changes_reload(self):
        title = self.s.project.settings.title
        p = W.load(self.ws).project
        p.settings.title = title + " (edited elsewhere)"
        W.save(p, {("project",)}, self.ws)
        self.s.check_for_outside_changes(force=True)
        self.assertTrue(self.s.project.settings.title.endswith("(edited elsewhere)"))


class ChartAndTabTests(Base):
    def coded_selection(self):
        """A selection of the active (inductive) layer with open codes, in a text file."""
        s = self.s
        layer = next(l for l in s.project.layers if l.key == s.active_layer_key)
        for f, lst in layer.selections.items():
            if s.project.files[f].kind is not FileKind.PDF:
                for x in lst:
                    if s.index.codes_for_selection.get(x.key) and not x.irrelevant:
                        return f, x
        self.fail("the sample has no coded selection")

    def setUp(self):
        super().setUp()
        self.s.set_active_layer(self.s.project.inductive_layers[0].key)

    def test_interactions_chart_is_a_page(self):
        self.s.set_page("interactionsChart")
        self.assertEqual(self.s.page, "interactionsChart")

    def test_double_click_on_highlight_flashes_its_open_codes(self):
        s = self.s
        f, x = self.coded_selection()
        span = x.spans[0]
        self.assertTrue(s.flash_open_codes_at(f, span.page, span.start))
        self.assertEqual(s.page, "codingChart")
        flash = s.take_flash("codingChart")
        self.assertIsNotNone(flash)
        self.assertEqual(set(flash.keys), set(s.index.codes_for_selection[x.key]))
        self.assertIsNone(s.take_flash("codingChart"))   # taken once
        self.assertTrue(any(k == "flash" for k, _ in self.events))

    def test_double_click_elsewhere_does_nothing(self):
        s = self.s
        f, _ = self.coded_selection()
        page = s.page
        layer = s.active_layer
        covered = {(sp.start, sp.end) for x in layer.selections.get(f, []) for sp in x.spans}
        free = next(o for o in range(0, 100000) if not any(a <= o < b for a, b in covered))
        self.assertEqual(s.open_codes_at(f, None, free), [])
        self.assertFalse(s.flash_open_codes_at(f, None, free))
        self.assertEqual(s.page, page)

    def test_underlines_and_margin_flash_too_switching_the_chart_layer(self):
        s = self.s
        f, x = self.coded_selection()
        inductive = s.active_layer_key
        span = x.spans[0]
        # On a deductive layer, the inductive layer's open codes are underlines.
        s.set_active_layer(s.project.deductive_layers[0].key)
        s.set_layer_visible(inductive, True)
        self.assertEqual(set(s.open_codes_at(f, span.page, span.start)), set(s.index.codes_for_selection[x.key]))
        s.set_layer_visible(inductive, False)
        self.assertEqual(s.open_codes_at(f, span.page, span.start), [])
        # A stripe or a code's name: the selection's open codes, in a chart of
        # their layer (made active only if the chart showed another).
        self.assertTrue(s.flash_open_codes_of(x.key))
        self.assertEqual(s.inductive_layer.key, inductive)     # the chart shows their layer
        self.assertEqual(s.page, "codingChart")
        self.assertEqual(set(s.take_flash("codingChart").keys), set(s.index.codes_for_selection[x.key]))
        self.assertFalse(s.flash_open_codes_of("s-0000dead"))

    def test_double_click_on_speaker_flashes_the_person(self):
        s = self.s
        self.assertTrue(s.flash_person("r-a11ce000"))
        self.assertEqual(s.page, "interactionsChart")
        self.assertEqual(s.take_flash("interactionsChart").keys, ["r-a11ce000"])
        self.assertFalse(s.flash_person("r-0000dead"))
        self.assertFalse(s.flash_person(None))

    def test_speakers_matched_by_name_count_without_saved_assignments(self):
        # As the margin and the file inspector show them: a speaker whose label
        # is a person's name is that person, saved or not.
        s = self.s
        del s.project.speaker_maps["f-1e7e0001"]
        speakers = s.speakers_by_file()
        self.assertEqual(speakers["f-1e7e0001"], {"r-a11ce000", "i-05a17400"})
        self.assertIn("f-1e7e0001", s.transcripts_of("i-05a17400"))
        chart = InteractionsChart.make(s.project, speakers=speakers)
        self.assertIn(("r-a11ce000", "f-1e7e0001"), chart.edges)
        self.assertIn(("f-1e7e0001", "i-05a17400"), chart.edges)
        # With the Interlocutor layer off, only what is saved.
        s.project.settings.interlocutor_layer = False
        self.assertNotIn("f-1e7e0001", s.speakers_by_file())

    def test_popped_out_chart_takes_the_flash_without_changing_page(self):
        s = self.s
        s.pop_out("interactionsChart")
        self.assertIn("interactionsChart", s.popped_out)
        self.assertIn(("popout", ("interactionsChart", True)), self.events)
        s.set_page("files")
        s.flash_person("i-05a17400")
        self.assertEqual(s.page, "files")
        self.assertEqual(s.take_flash("interactionsChart").keys, ["i-05a17400"])
        s.pop_in("interactionsChart")
        self.assertNotIn("interactionsChart", s.popped_out)
        s.pop_out("codingChart")
        self.events.clear()
        s.close()
        self.assertIn(("popout", ("codingChart", False)), self.events)
        self.assertEqual(s.popped_out, set())

    def test_close_tab_moves_along_the_working_area(self):
        s = self.s
        files = [f.key for f in s.project.sorted_files[:3]]
        s.clear_working_area()
        for k in files:
            s.show("file:" + k)
        s.show("file:" + files[1])
        self.assertEqual(s.working_area_tab, "file:" + files[1])
        self.assertTrue(s.close_working_area_tab())
        self.assertEqual(s.working_area, ["file:" + files[0], "file:" + files[2]])
        self.assertEqual(s.page, "file:" + files[2])          # the one after it
        self.assertTrue(s.close_working_area_tab())
        self.assertEqual(s.page, "file:" + files[0])          # at the end: the one before
        self.assertTrue(s.close_working_area_tab())
        self.assertEqual(s.page, "files")                      # none left: the list page
        self.assertEqual(s.working_area, [])
        self.assertFalse(s.close_working_area_tab())           # on a list page: nothing
        self.assertEqual(s.page, "files")
        self.assertEqual(self.config.pstrings(s.pkey, "working_area"), [])

    def test_row_lines_are_clamped_and_remembered(self):
        s = self.s
        self.assertEqual(s.row_lines, 1)
        s.set_row_lines(3)
        self.assertEqual(s.row_lines, 3)
        self.assertEqual(Config(self.tmp / "config.yml").get("row_lines"), 3)
        s.set_row_lines(9)
        self.assertEqual(s.row_lines, 4)
        s.set_row_lines(0)
        self.assertEqual(s.row_lines, 1)

    def test_protocol_pages_open_for_reading_unless_editing_was_asked_for(self):
        s = self.s
        pr = next(iter(s.project.protocols))
        s.show("protocol:" + pr)
        self.assertFalse(s.take_protocol_edit(pr))
        s.edit_protocol_items(pr)
        self.assertEqual(s.page, "protocol:" + pr)
        self.assertTrue(s.take_protocol_edit(pr))
        self.assertFalse(s.take_protocol_edit(pr))
        s.new_protocol()
        new = s.page.split(":", 1)[1]
        self.assertNotEqual(new, pr)
        self.assertTrue(s.take_protocol_edit(new))


class FindTests(Base):
    def test_find_in_ignores_case_and_accents_with_exact_offsets(self):
        from qdvc.session import find_in
        self.assertEqual(find_in("Café crème, CAFE", "cafe"), [(0, 4), (12, 16)])
        self.assertEqual(find_in("Straße", "strasse"), [(0, 6)])    # one character folds into two
        self.assertEqual(find_in("abc", ""), [])

    def test_find_in_a_file_steps_round_and_follows_the_file(self):
        s = self.s
        f = next(k for k, x in s.project.files.items() if x.kind is FileKind.TEXT)
        s.set_page("files")
        s.show_find()
        self.assertFalse(s.find_visible)                          # only on a file's page
        s.show("file:" + f)
        s.show_find()
        self.assertTrue(s.find_visible)
        text = s.pages(f)[0]
        word = next(w for w in text.split() if len(w) > 4 and w.isalpha())
        s.set_find_query(word.upper())
        n = len(s.find_matches)
        self.assertGreater(n, 0)
        m = s.find_matches[0]
        self.assertEqual(u16.sub(text, m.start, m.length).lower(), word.lower())
        self.assertEqual(s.find_status, f"1 of {n}")
        self.assertEqual(s.reveal.spans, [m])                     # the first match is shown
        s.find_next(-1)
        self.assertEqual(s.find_current, n - 1)                   # round the start
        s.find_next(1)
        self.assertEqual(s.find_current, 0)
        s.set_find_query("zzqqxx-not-there")
        self.assertEqual(s.find_status, "Not found")
        s.set_page("files")
        self.assertFalse(s.find_visible)                          # gone with the file
        self.assertTrue(any(k == "find" for k, _ in self.events))


class PDFRefindTests(Base):
    def test_pdf_selection_found_again_in_memory_only(self):
        pdf = next(f for f in self.s.project.files.values() if f.kind is FileKind.PDF)
        layer = self.s.project.inductive_layers[0].key
        pdfkit_page = "Coding as interpretation. The parts are read in the light of the whole."
        start = pdfkit_page.index("read in the light")
        quote = "read in the light"

        def add(p):
            p.add_selection(layer, pdf.key, [TextSpan(0, start, len(quote))], quote=quote)
        self.s.perform("Add", add)
        self.s.flush_saves()
        on_disk = W.load(self.ws).project
        self.s.close()
        # Poppler's text of the same page: different spacing and wrapping.
        self.pdf_pages = ["Coding as interpretation.\nThe parts are\nread in the light of the whole."]
        self.assertTrue(self.s.open(self.ws))
        self.s.show("file:" + pdf.key)
        sel = next(s for s in self.s.project.layer(layer).selections[pdf.key])
        self.assertEqual(self.pdf_pages[0][sel.spans[0].start:sel.spans[0].end], quote)
        self.assertEqual(W.load(self.ws).project, on_disk)   # nothing written by opening it
        self.assertFalse(self.s._dirty)


if __name__ == "__main__":
    unittest.main()
