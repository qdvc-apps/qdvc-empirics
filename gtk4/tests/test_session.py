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
