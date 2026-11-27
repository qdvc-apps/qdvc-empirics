"""The core: ports of the macOS edition's CoreTests and TextEditTests
(macos/Tests/EmpiricsCoreTests), byte parity with the shared sample, and
the offline rules. Keep them in step with the Swift tests."""

import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
GTK4 = HERE.parent
ROOT = GTK4.parent
sys.path.insert(0, str(GTK4))

from qdvc import fulltexts as FT  # noqa: E402
from qdvc import interlocutors as TD  # noqa: E402
from qdvc import progress as PG  # noqa: E402
from qdvc import realnames as RN  # noqa: E402
from qdvc import u16  # noqa: E402
from qdvc import workspace as W  # noqa: E402
from qdvc.model import Project, ProjectIndex, WorkingIDs  # noqa: E402
from qdvc.records import (  # noqa: E402
    Answer, AttributeSheet, AttributeSheetQuestion, AttributeSheetTarget as AT, CodeKind, CodingStatus, Evidence,
    FileKind, Interviewee, Keys, LayerKind, LinkType, ProtocolPart, ProtocolSegment, QuestionType, Requirement,
    Researcher, ResponseID, ResponseSheet, RuleError, SheetCompleteness, SpeakerAssignment, SpeakerMap, TextSpan,
)
from qdvc.reports import (  # noqa: E402
    AttributeSheetReport, CodingChart, InteractionsChart, OutcomeCoding, ProtocolOutcomes, ProtocolResponses,
    ResponseCell, offscreen_codes,
)
from qdvc.textedits import quote  # noqa: E402

SAMPLE = ROOT / "sample-workspace"
SAMPLE_TEXTS = ROOT / "sample-full-texts"


def T(start, length, page=None):
    return TextSpan(page, start, length)


def find(text, s):
    i = text.index(s)
    a, n = u16.u16(text).span_of(i, i + len(s))
    return T(a, n)


class SHA256Tests(unittest.TestCase):
    def test_known_vectors(self):
        self.assertEqual(FT.fingerprint(b""), "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
        self.assertEqual(FT.fingerprint(b"abc"),
                         "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")


class TurnDetectorTests(unittest.TestCase):
    transcript = (
        "Alice Bob\n"
        "I now like to ask you a little bit about the user interface for QDVC Empirics. Do you think it's user "
        "friendly?\n\n"
        "John Smith:\n"
        "Well, it's certainly an improvement over alternatives. The existing crop of QDA software is very limited. "
        "But I'm still getting used to the user interface of QDVC Empirics, to be honest.\n\n"
        "ALICE BOB:\n"
        "Which part of the user interface is taking the longest to get used to?\n\n"
        "John Smith\n\n"
        "Oh, that's a hard one. I can't remember off the top of my head. Is it okay if I pull it up on my laptop "
        "here?")

    def test_candidates(self):
        c = TD.candidates(self.transcript)
        self.assertEqual([x.speaker for x in c], ["alice bob", "john smith"])
        self.assertEqual([x.count for x in c], [2, 2])
        self.assertEqual(c[0].label, "Alice Bob")

    def test_turns(self):
        turns = TD.turns(self.transcript, {"alice bob", "john smith"})
        self.assertEqual([t.speaker for t in turns], ["alice bob", "john smith", "alice bob", "john smith"])

        def body(t):
            return u16.sub(self.transcript, t.body.start, t.body.length)
        self.assertTrue(body(turns[0]).startswith("I now like"))
        self.assertTrue(body(turns[0]).endswith("user friendly?"))
        self.assertTrue(body(turns[1]).startswith("Well, it's"))
        self.assertEqual(body(turns[2]), "Which part of the user interface is taking the longest to get used to?")
        self.assertTrue(body(turns[3]).startswith("Oh, that's"))
        self.assertEqual(turns[2].label, "ALICE BOB")
        self.assertEqual(TD.turn_at(turns[1].body.start + 5, turns).speaker, "john smith")

    def test_inline_timestamps_and_markdown(self):
        text = ("Interview notes, 3 March.\n\n"
                "[00:00:05] Interviewer: Thanks for coming. Shall we start?\n"
                "[00:00:09] P3: Sure: happy to.\n"
                "**Interviewer:** Great.\n"
                "P3: Okay.")
        self.assertEqual({c.speaker for c in TD.candidates(text)}, {"interviewer", "p3"})
        turns = TD.turns(text, {"interviewer", "p3"})
        self.assertEqual([t.speaker for t in turns], ["interviewer", "p3", "interviewer", "p3"])
        self.assertEqual(u16.sub(text, turns[1].body.start, turns[1].body.length), "Sure: happy to.")
        self.assertEqual(u16.sub(text, turns[2].body.start, turns[2].body.length), "Great.")

    def test_sentences_are_not_headers(self):
        self.assertIsNone(TD._header("Yes."))
        self.assertIsNone(TD._header("Well, I think so"))
        self.assertIsNone(TD._header("This is a long line that is certainly not a speaker label at all"))
        self.assertIsNone(TD._header("10:30"))
        self.assertIsNotNone(TD._header("Dr. Jane O'Neil:"))

    def test_six_speakers_however_their_headers_are_written(self):
        six = ["Alice Bob", "John Smith", "Priya Natarajan", "Mei Chen", "Tom Okafor", "Sofia Rossi"]

        def found(text):
            return [c.label for c in TD.candidates(text)]
        # The sixth speaks only once ("Name: text"), as others write theirs.
        text = "\n".join(f"{p}: Something said." for _ in range(3) for p in six[:5]) + "\nSofia Rossi: Just once."
        self.assertEqual(found(text), six)
        # A bracket, a suffix, a slash, a number before a number.
        for sixth in ("Participant 5 (nurse)", "Tom Jones Jr.", "Facilitator/Note-taker", "Speaker 6"):
            text = "\n".join(f"{p}: 2 things." for _ in range(2) for p in six[:5] + [sixth])
            self.assertEqual(found(text)[-1], sixth)
        # A time after the name (Otter, Zoom), the sixth speaking once.
        text = "\n\n".join(f"{p}  0:{i:02d}\nSomething said." for i, p in enumerate(six[:5] * 2 + six[5:]))
        self.assertEqual(found(text), six)
        turns = TD.turns(text, {TD.normalise(p) for p in six})
        self.assertEqual(len(turns), 11)
        self.assertEqual(u16.sub(text, turns[0].body.start, turns[0].body.length), "Something said.")

    def test_speakers_seen_once_must_look_like_people(self):
        text = ("Alice Bob: Shall we start?\nJohn Smith: Sure.\nAlice Bob: Great.\nJohn Smith: Okay then.\n"
                "Note: the recording was paused here.\nYes: absolutely.\nBackground noise: a door.\n"
                "Meeting at 10:30\nThank you.\nThank you.\nthe main thing: is this.\n"
                "Mei Chen: I only speak once.\nSofia de la Cruz: Me too.\n")
        self.assertEqual([c.label for c in TD.candidates(text)],
                         ["Alice Bob", "John Smith", "Mei Chen", "Sofia de la Cruz"])
        # Without two speakers written that way, someone seen once doesn't count.
        self.assertEqual([c.label for c in TD.candidates("Alice Bob: Hi.\nAlice Bob: Hello.\nMei Chen: Once.")],
                         ["Alice Bob"])
        self.assertIsNone(TD._header("Dr."))
        self.assertIsNone(TD._header("J."))
        self.assertIsNone(TD._header("Well (I think)."))
        self.assertIsNone(TD._header("at 10:30 we met"))

    def test_suggest(self):
        r = [Researcher("r-00000001", "Alice", "Bob")]
        i = [Interviewee("i-00000001", "John", "Smith")]
        self.assertEqual(TD.suggest("ALICE BOB:", r, i), "r-00000001")
        self.assertEqual(TD.suggest("Smith, John", r, i), "i-00000001")
        self.assertEqual(TD.suggest("john", r, i), "i-00000001")
        self.assertIsNone(TD.suggest("Interviewer", r, i))


def make_project():
    p = Project.new("Test")
    f = p.add_file("interviews/one.txt", FileKind.TEXT)
    return p, p.inductive_layers[0].key, f


class RuleTests(unittest.TestCase):
    def test_irrelevant_never_evidence(self):
        p, l, f = make_project()
        s = p.add_selection(l, f, [T(10, 20)], quote="x")
        c = p.add_code(l, CodeKind.OPEN, "Frustration")
        p.add_evidence(c, s)
        with self.assertRaises(RuleError):
            p.set_irrelevant(s, True)
        with self.assertRaises(RuleError):
            p.add_selection(l, f, [T(25, 10)], irrelevant=True)
        irr = p.add_selection(l, f, [T(100, 50)], irrelevant=True)
        with self.assertRaises(RuleError):
            p.add_selection(l, f, [T(140, 20)])
        p.add_selection(l, f, [T(150, 5)])
        l2 = p.add_layer("Second lens", LayerKind.INDUCTIVE)
        p.add_selection(l2, f, [T(140, 20)])
        self.assertIsNotNone(p.evidence_problem(c, irr))
        self.assertEqual(p.files[f].status, CodingStatus.IN_PROGRESS)

    def test_irrelevant_merges(self):
        p, l, f = make_project()
        a = p.add_selection(l, f, [T(0, 10)], irrelevant=True)
        b = p.add_selection(l, f, [T(10, 5)], irrelevant=True)
        self.assertEqual(a, b)
        self.assertEqual(len(p.layer(l).selections[f]), 1)
        self.assertEqual(p.layer(l).selections[f][0].spans, [T(0, 15)])

    def test_duplicate_selection_reused(self):
        p, l, f = make_project()
        a = p.add_selection(l, f, [T(5, 10)])
        self.assertEqual(a, p.add_selection(l, f, [T(5, 10)]))
        self.assertNotEqual(a, p.add_selection(l, f, [T(6, 10)]))

    def test_theorising_cycles(self):
        p, l, _ = make_project()
        o = p.add_code(l, CodeKind.OPEN, "Open")
        a = p.add_code(l, CodeKind.THEORISING, "A")
        b = p.add_code(l, CodeKind.THEORISING, "B")
        p.add_evidence(a, o)
        p.add_evidence(b, a)
        for args in ((a, b), (a, a), (o, a)):
            with self.assertRaises(RuleError):
                p.add_evidence(*args)
        self.assertEqual(ProjectIndex(p).parents[a], [b])

    def test_delete_selection_unlinks(self):
        p, l, f = make_project()
        s1 = p.add_selection(l, f, [T(0, 5)])
        s2 = p.add_selection(l, f, [T(10, 5)])
        c = p.add_code(l, CodeKind.OPEN, "C")
        p.add_evidence(c, s1, "why")
        p.add_evidence(c, s2)
        p.add_interrelation(c, "Compare", [s1, s2])
        p.delete_selection(s1)
        self.assertEqual([e.target for e in p.code(c).evidence], [s2])
        self.assertEqual(p.code(c).interrelations[0].members, [s2])

    def test_move_component(self):
        p, l, f = make_project()
        s1 = p.add_selection(l, f, [T(0, 5)])
        s2 = p.add_selection(l, f, [T(10, 5)])
        s3 = p.add_selection(l, f, [T(20, 5)])
        c1 = p.add_code(l, CodeKind.OPEN, "C1")
        c2 = p.add_code(l, CodeKind.OPEN, "C2")
        ax = p.add_code(l, CodeKind.THEORISING, "Theme")
        lone = p.add_code(l, CodeKind.OPEN, "Lone")
        p.add_evidence(c1, s1)
        p.add_evidence(c2, s2)
        p.add_evidence(c2, s1)
        p.add_evidence(ax, c2)
        p.add_evidence(lone, s3)
        comp = p.component(c1)
        self.assertEqual(comp.selections, {s1, s2})
        self.assertEqual(comp.codes, {c1, c2, ax})
        l2 = p.add_layer("Other", LayerKind.INDUCTIVE)
        p.move(c1, l2)
        self.assertEqual(p.layer_key_holding(s2), l2)
        self.assertEqual(p.layer_key_holding(ax), l2)
        self.assertEqual(p.layer_key_holding(s3), l)
        self.assertEqual(p.layer_key_holding(lone), l)

    def test_move_refused_on_irrelevant_clash(self):
        p, l, f = make_project()
        s = p.add_selection(l, f, [T(0, 10)])
        l2 = p.add_layer("Other", LayerKind.INDUCTIVE)
        p.add_selection(l2, f, [T(5, 10)], irrelevant=True)
        with self.assertRaises(RuleError):
            p.move(s, l2)
        self.assertEqual(p.layer_key_holding(s), l)

    def test_sheet_blocking(self):
        p, _, f = make_project()
        cb = AttributeSheet("ast-00000001", "Interview", applies_to={AT.FILES}, questions=[
            AttributeSheetQuestion("q-00000001", "Setting", type=QuestionType.CHOOSE_ONE, options=["Home", "Work"],
                                   strict=False, requirement=Requirement.BLOCKING),
            AttributeSheetQuestion("q-00000002", "Mood", type=QuestionType.TEXT, requirement=Requirement.FLAGGED),
            AttributeSheetQuestion("q-00000003", "Way too long a label for this")])
        self.assertEqual(len(cb.questions[2].label), 16)
        p.attribute_sheets[cb.key] = cb
        p.associate(cb.key, f)
        sheet = ResponseSheet(ResponseID(cb.key, f, "r-00000001"))
        with self.assertRaises(RuleError):
            p.save_sheet(sheet)
        sheet.answers["q-00000001"] = Answer.one("Café")
        p.save_sheet(sheet)
        saved = p.responses[sheet.id]
        self.assertFalse(SheetCompleteness.of(saved.answers, p.attribute_sheets[cb.key]).is_complete)
        self.assertEqual(p.attribute_sheets[cb.key].questions[0].options, ["Home", "Work", "Café"])
        p.attribute_sheets["ast-00000002"] = AttributeSheet("ast-00000002", "Codes only", applies_to={AT.OPEN_CODES})
        with self.assertRaises(RuleError):
            p.associate("ast-00000002", f)

    def test_attribute_sheets_for_interviewees(self):
        p = Project.new("People")
        p.interviewees = [Interviewee("i-00000001", "John", "Smith")]
        p.attribute_sheets["ast-00000001"] = AttributeSheet("ast-00000001", "Background", applies_to={AT.INTERVIEWEES})
        p.attribute_sheets["ast-00000002"] = AttributeSheet("ast-00000002", "Files only", applies_to={AT.FILES})
        p.associate("ast-00000001", "i-00000001")
        with self.assertRaises(RuleError):
            p.associate("ast-00000002", "i-00000001")
        self.assertEqual([a.key for a in p.attribute_sheets_for("i-00000001")], ["ast-00000001"])
        p.save_sheet(ResponseSheet(ResponseID("ast-00000001", "i-00000001")))
        report = AttributeSheetReport.make(p, "ast-00000001", lambda k: k, lambda k: k)
        self.assertEqual([r.target for r in report.rows], ["i-00000001"])
        dropped = p.clone()
        dropped.delete_attribute_sheet("ast-00000001")
        self.assertEqual(dropped.interviewees[0].attribute_sheets, [])
        p.delete_interviewee("i-00000001")
        self.assertEqual(p.responses, {})

    def test_answers_and_table_columns(self):
        p = Project.new("Columns")
        f = p.add_file("a.txt", FileKind.TEXT)
        p.researchers = [Researcher("r-00000002", "Zoe", "Ash"), Researcher("r-00000001", "Al", "Bo")]
        p.attribute_sheets["ast-00000001"] = AttributeSheet("ast-00000001", "Sheet", applies_to={AT.FILES}, questions=[
            AttributeSheetQuestion("q-00000001", "Setting"), AttributeSheetQuestion("q-00000002", "Mood")])
        p.save_sheet(ResponseSheet(ResponseID("ast-00000001", f, "r-00000001"), {"q-00000001": Answer.text("Home")}))
        p.save_sheet(ResponseSheet(ResponseID("ast-00000001", f, "r-00000002"),
                                   {"q-00000001": Answer.text("Work"), "q-00000002": Answer.text("Calm")}))
        setting = p.answers("ast-00000001", "q-00000001", f)
        self.assertEqual([r for r, _ in setting], ["r-00000002", "r-00000001"])
        self.assertEqual([a for _, a in setting], [Answer.text("Work"), Answer.text("Home")])
        self.assertEqual([r for r, _ in p.answers("ast-00000001", "q-00000002", f)], ["r-00000002"])
        p.settings.table_columns = {AT.FILES: ["q-00000001", "q-00000002"]}
        p.delete_question("q-00000002", "ast-00000001")
        self.assertEqual(p.settings.table_columns[AT.FILES], ["q-00000001"])
        p.delete_attribute_sheet("ast-00000001")
        self.assertNotIn(AT.FILES, p.settings.table_columns)


def rich_project():
    p = Project.new("Zoom fatigue: a study")
    p.settings.description = "Two lines\nof description"
    p.settings.interlocutor_layer = True
    f = p.add_file("interviews/SF-01.txt", FileKind.TEXT, title="Interview 1", fingerprint="sha256:00")
    p.files[f].custom_id = "SF-2026-KXV-01"
    p.files[f].date = "2026-03-14"
    pdf = p.add_file("papers/wang 2022.pdf", FileKind.PDF)
    l = p.inductive_layers[0].key
    s1 = p.add_selection(l, f, [T(3, 12)], quote="It's \"great\": really\n#not", by="r-00000001")
    s2 = p.add_selection(l, pdf, [T(5, 9, 0), T(0, 4, 1)], quote="multi page")
    p.add_selection(l, f, [T(40, 4)], irrelevant=True)
    c = p.add_code(l, CodeKind.OPEN, "Tired eyes")
    p.add_evidence(c, s1, "She names the screen.\nTwice.")
    p.add_evidence(c, s2)
    code = p.code(c)
    code.comments = ["A comment", "- starts with a dash"]
    code.questions = ["Is this about light, or attention?"]
    code.description = "Physical strain from screens."
    p.add_interrelation(c, "Contrast", [s1, s2], "Home vs office")
    ax = p.add_code(l, CodeKind.THEORISING, "Embodiment")
    p.add_evidence(ax, c, "")
    l2 = p.add_layer("Second coder", LayerKind.INDUCTIVE)
    p.layers[p.layer_index(l2)].description = "Blind recode"
    p.add_code(l2, CodeKind.OPEN, "Empty")
    p.attribute_sheets["ast-00000001"] = AttributeSheet(
        "ast-00000001", "Interview sheet", "About the interview", {AT.FILES, AT.OPEN_CODES}, [
            AttributeSheetQuestion("q-00000001", "Setting", "Where did it happen?", QuestionType.CHOOSE_ONE,
                                   ["Home", "Office"], True, Requirement.BLOCKING),
            AttributeSheetQuestion("q-00000002", "Notes", "Anything else?", QuestionType.TEXT),
            AttributeSheetQuestion("q-00000003", "Tools", type=QuestionType.CHOOSE_MANY, options=["Zoom", "Teams"])])
    p.associate("ast-00000001", f)
    p.associate("ast-00000001", c)
    p.save_sheet(ResponseSheet(ResponseID("ast-00000001", f, "r-00000001"), {
        "q-00000001": Answer.one("Home"), "q-00000002": Answer.text("Line one\nLine two"),
        "q-00000003": Answer.many(["Zoom", "Teams"])}))
    p.researchers = [Researcher("r-00000001", "Alice", "Bob")]
    p.interviewees = [Interviewee("i-00000001", "John", "Smith", "consent/js.pdf")]
    p.speaker_maps[f] = SpeakerMap(f, [SpeakerAssignment("Alice Bob", "r-00000001"),
                                       SpeakerAssignment("John Smith", "i-00000001")], ["okay"])
    p.attribute_sheets["ast-00000003"] = AttributeSheet("ast-00000003", "Interviewee background",
                                                        applies_to={AT.INTERVIEWEES},
                                                        questions=[AttributeSheetQuestion("q-00000004", "Role")])
    p.associate("ast-00000003", "i-00000001")
    p.save_sheet(ResponseSheet(ResponseID("ast-00000003", "i-00000001", "r-00000001"),
                               {"q-00000004": Answer.text("Nurse")}))
    p.settings.table_columns = {AT.FILES: ["q-00000001", "q-00000003"], AT.INTERVIEWEES: ["q-00000004"]}
    d = p.deductive_layers[0].key
    pr = p.add_protocol("Interview protocol")
    q1 = p.add_protocol_item(pr, "Q1", "How do you feel after a long call?")
    p.add_protocol_item(pr, "Q2")
    p.add_selection(d, f, [T(0, 3)], quote="It'", segment=ProtocolSegment(q1, ProtocolPart.PROMPT))
    p.add_selection(d, f, [T(3, 12)], quote="s \"great\": r", segment=ProtocolSegment(q1, ProtocolPart.RESPONSE))
    apc = p.add_apriori_code("Technostress")
    d_ = p.apriori_codes[apc].clone()
    d_.definition = "Strain from technology use."
    d_.included = "Fatigue, overload"
    d_.excluded = "General work stress"
    d_.example = "My eyes hurt after Zoom."
    d_.counter_example = "I was tired after the commute."
    d_.source = "Tarafdar et al. (2007)"
    p.update_apriori_code(d_)
    ds = p.add_selection(d, f, [T(20, 10)], quote="evidence!!")
    p.add_apriori_evidence(apc, ds, "Clear case.")
    p.add_link(c, apc, LinkType.REFINES, "Eyes, specifically.")
    p.set_framework_summary("Strain after calls.\nMostly eyes.", d, f, apc)
    p.set_framework_summary("Answered at length.", d, "i-00000001", q1)
    return p


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="empirics-")) / "ws"

    def tearDown(self):
        shutil.rmtree(self.dir.parent, ignore_errors=True)

    def test_round_trip(self):
        p = rich_project()
        W.create(self.dir, p)
        loaded = W.load(self.dir)
        self.assertEqual(loaded.notes, [])
        self.assertEqual(loaded.project, p)
        before = W.signature(self.dir)
        time.sleep(0.02)
        W.save(loaded.project, W.all_parts(loaded.project), self.dir)
        self.assertEqual(before, W.signature(self.dir))

    def test_changed_parts_and_deletion(self):
        p = rich_project()
        W.create(self.dir, p)
        old = p.clone()
        main = p.inductive_layers[0]
        s = next(x for lst in main.selections.values() for x in lst if not x.irrelevant and len(x.spans) == 1)
        p.delete_selection(s.key)
        parts = W.changed_parts(old, p)
        self.assertIn(("selections", main.key, s.file_key), parts)
        self.assertNotIn(("project",), parts)
        W.save(p, parts, self.dir)
        self.assertEqual(W.load(self.dir).project, p)
        old2 = p.clone()
        l2 = p.inductive_layers[1].key
        p.delete_layer(l2)
        W.save(p, W.changed_parts(old2, p), self.dir)
        self.assertFalse((self.dir / "layers" / l2).exists())
        self.assertEqual(W.load(self.dir).project, p)

    def test_move_between_layers_on_disk(self):
        p = rich_project()
        W.create(self.dir, p)
        old = p.clone()
        source = p.inductive_layers[0].key
        code = next(c for c in p.inductive_layers[0].codes.values() if c.kind is CodeKind.THEORISING)
        p.move(code.key, p.inductive_layers[1].key)
        W.save(p, W.changed_parts(old, p), self.dir)
        reloaded = W.load(self.dir).project
        self.assertEqual(reloaded, p)
        self.assertNotIn(code.key, reloaded.layer(source).codes)
        with self.assertRaises(RuleError):
            p.move(code.key, p.deductive_layers[0].key)

    def test_hand_written_yaml(self):
        (self.dir / "layers/l-0000000a/codes").mkdir(parents=True)
        (self.dir / "files").mkdir()
        (self.dir / "project.yml").write_text("title: Hand made\nkey: p-12345678\n")
        (self.dir / "files/f-0000000b.yml").write_text("path: a.md\n")
        (self.dir / "layers/l-0000000a/codes/c-0000000c.yml").write_text("name: Hope\nevidence:\n  - s-00000001\n")
        loaded = W.load(self.dir)
        self.assertEqual(loaded.project.files["f-0000000b"].kind, FileKind.MARKDOWN)
        layer = loaded.project.layer("l-0000000a")
        self.assertEqual(layer.kind, LayerKind.INDUCTIVE)
        self.assertEqual(layer.codes["c-0000000c"].name, "Hope")
        self.assertEqual(layer.codes["c-0000000c"].evidence, [])
        self.assertEqual(len(loaded.project.deductive_layers), 1)
        self.assertTrue(loaded.notes)

    def test_conflict_markers_reported(self):
        self.dir.mkdir(parents=True)
        (self.dir / "project.yml").write_text("<<<<<<< HEAD\ntitle: A\n=======\ntitle: B\n>>>>>>> x\n")
        with self.assertRaises(W.WorkspaceError) as cm:
            W.load(self.dir)
        self.assertIn("merge conflict", cm.exception.message)

    def test_no_quotes_when_switched_off(self):
        p = Project.new("Private")
        p.settings.store_quotes = False
        f = p.add_file("x.txt", FileKind.TEXT)
        s = p.add_selection(p.layers[0].key, f, [T(0, 3)], quote="abc")
        self.assertEqual(p.selection(s).quote, "")


class AnchoringTests(unittest.TestCase):
    def test_reanchor(self):
        p = Project.new("T")
        f = p.add_file("x.txt", FileKind.TEXT)
        l = p.layers[0].key
        original = "Hello there. The quick brown fox. Goodbye."
        r = find(original, "quick brown fox")
        s = p.add_selection(l, f, [r], quote="quick brown fox")
        gone = p.add_selection(l, f, [T(0, 5)], quote="Hello")
        edited = "Hi there, friend. The quick brown fox. Goodbye."
        moved, lost = FT.reanchor(p, f, [edited])
        self.assertEqual(moved, 1)
        self.assertEqual(lost, [gone])
        self.assertEqual(quote(p.selection(s).spans, [edited]), "quick brown fox")

    def test_check_new_version(self):
        p = Project.new("T")
        f = p.add_file("x.txt", FileKind.TEXT)
        l = p.layers[0].key
        old = "Intro line.\nThe quick brown fox jumps.\nA lazy dog sleeps here.\nGoodbye now."
        same = p.add_selection(l, f, [find(old, "Intro line.")], quote="Intro line.")
        moved = p.add_selection(l, f, [find(old, "quick brown fox")], quote="quick brown fox")
        wrapped = p.add_selection(l, f, [find(old, "A lazy dog sleeps")], quote="A lazy dog sleeps")
        gone = p.add_selection(l, f, [find(old, "Goodbye now.")], quote="Goodbye now.")
        irrelevant = p.add_selection(l, f, [find(old, "jumps.")], irrelevant=True)
        edited = "Intro line.\nA new sentence. The quick brown fox jumps.\nA lazy\ndog  sleeps here.\nFarewell."
        checks = FT.check(p, f, [edited], [old])

        def fate(k):
            return next(c.fate for c in checks if c.selection == k)
        self.assertEqual(fate(same), ("unchanged",))
        self.assertEqual(fate(gone), ("lost",))
        self.assertEqual(fate(moved)[0], "moved")
        self.assertEqual(quote(fate(moved)[1], [edited]), "quick brown fox")
        self.assertEqual(fate(wrapped)[0], "moved")
        self.assertEqual(quote(fate(wrapped)[1], [edited]), "A lazy\ndog  sleeps")
        self.assertEqual(fate(wrapped)[2], "A lazy\ndog  sleeps")
        self.assertEqual(quote(fate(irrelevant)[1], [edited]), "jumps.")
        blind = FT.check(p, f, [edited], None)
        self.assertEqual(next(c.fate for c in blind if c.selection == irrelevant), ("unverified",))
        kept = p.clone()
        FT.apply_checks(checks, kept, False)
        self.assertIsNotNone(kept.selection(gone))
        self.assertEqual(kept.selection(wrapped).quote, "A lazy\ndog  sleeps")
        self.assertEqual(kept.selection(irrelevant).quote, "")
        starts = [s.first.start for s in kept.layers[0].selections[f]]
        self.assertEqual(starts, sorted(starts))
        trimmed = p.clone()
        FT.apply_checks(checks, trimmed, True)
        self.assertIsNone(trimmed.selection(gone))
        self.assertIsNotNone(trimmed.selection(same))

    def test_pdf_refind_across_extractors(self):
        """A PDF selection made on macOS (PDFKit's page text) is found again
        in Poppler's text of the same page, which differs in white space."""
        p = Project.new("PDF")
        f = p.add_file("a.pdf", FileKind.PDF)
        l = p.inductive_layers[0].key
        pdfkit = ["Title\nQualitative coding is not the mechanical sorting of quotes."]
        poppler = ["Title\n Qualitative coding is not the\nmechanical sorting of quotes."]
        span = find(pdfkit[0], "coding is not the mechanical")
        s = p.add_selection(l, f, [T(span.start, span.length, 0)], quote="coding is not the mechanical")
        moved, lost = FT.reanchor(p, f, poppler)
        self.assertEqual((moved, lost), (1, []))
        self.assertEqual(p.selection(s).spans[0].page, 0)
        self.assertEqual(quote(p.selection(s).spans, poppler), "coding is not the\nmechanical")

    def test_normaliser(self):
        self.assertEqual(FT.normalised_text(b"\xef\xbb\xbfa\r\nb\rc"), "a\nb\nc")
        self.assertEqual(FT.normalised_text(bytes([0x63, 0x61, 0x66, 0xE9])), "café")

    def test_relative_path(self):
        ft = FT.FullTexts("/tmp/full texts")
        self.assertEqual(ft.relative_path("/tmp/full texts/a/b.txt"), "a/b.txt")
        self.assertIsNone(ft.relative_path("/tmp/other/b.txt"))
        self.assertEqual(str(ft.path("a/b.txt")), "/tmp/full texts/a/b.txt")

    def test_utf16_offsets(self):
        text = "a😀b c"
        t = u16.u16(text)
        self.assertEqual(t.length, 6)
        self.assertEqual(t.sub(3, 1), "b")
        self.assertEqual(t.to_u16(2), 3)
        self.assertEqual(t.to_index(3), 2)
        self.assertEqual(quote([T(1, 3)], [text]), "😀b")


class WorkingIDTests(unittest.TestCase):
    def test_alphabetical_and_renumbering(self):
        p = Project.new("IDs")
        b = p.add_file("b.txt", FileKind.TEXT, title="Beta")
        a = p.add_file("a.txt", FileKind.TEXT, title="alpha")
        l = p.inductive_layers[0].key
        o2 = p.add_code(l, CodeKind.OPEN, "Zebra")
        o1 = p.add_code(l, CodeKind.OPEN, "Apple 10")
        o3 = p.add_code(l, CodeKind.OPEN, "Apple 9")
        ax = p.add_code(l, CodeKind.THEORISING, "Theme")
        ids = WorkingIDs.compute(p)
        self.assertEqual((ids[a], ids[b]), ("EF 1", "EF 2"))
        self.assertEqual((ids[o3], ids[o1], ids[o2], ids[ax]), ("OC 1", "OC 2", "OC 3", "TC 1"))
        c = p.add_file("0.txt", FileKind.TEXT, title="Aardvark")
        ids = ProjectIndex(p).working_id
        self.assertEqual((ids[c], ids[a], ids[b]), ("EF 1", "EF 2", "EF 3"))


class ReportTests(unittest.TestCase):
    def test_coding_chart(self):
        p = Project.new("Chart")
        l = p.inductive_layers[0].key
        f1 = p.add_file("a.txt", FileKind.TEXT, title="A")
        f2 = p.add_file("b.txt", FileKind.TEXT, title="B")
        p.add_file("c.txt", FileKind.TEXT, title="C (not coded)")
        s1 = p.add_selection(l, f1, [T(0, 5)])
        s2 = p.add_selection(l, f2, [T(0, 5)])
        o1 = p.add_code(l, CodeKind.OPEN, "Fatigue")
        o2 = p.add_code(l, CodeKind.OPEN, "Breaks")
        lonely = p.add_code(l, CodeKind.OPEN, "Unused")
        p.add_evidence(o1, s1)
        p.add_evidence(o1, s2)
        p.add_evidence(o2, s2)
        a1 = p.add_code(l, CodeKind.THEORISING, "Work rhythm")
        a2 = p.add_code(l, CodeKind.THEORISING, "Wellbeing")
        p.add_evidence(a1, o1)
        p.add_evidence(a1, o2)
        p.add_evidence(a2, a1)
        p.add_evidence(a2, o1)
        chart = CodingChart.make(p, l)
        self.assertEqual(len(chart.columns), 4)
        self.assertEqual(set(chart.columns[0]), {f1, f2})
        self.assertEqual(set(chart.columns[1]), {o1, o2})
        self.assertEqual(chart.columns[2:], [[a1], [a2]])
        self.assertEqual(chart.unlinked, 2)
        self.assertEqual(len(chart.edges), 7)
        self.assertEqual(chart.connected(o2), {o2, f2, a1, a2})
        everything = CodingChart.make(p, l, include_unlinked=True)
        self.assertIn(lonely, everything.columns[1])
        self.assertEqual(len(everything.columns[0]), 3)

    def test_interactions_chart(self):
        p = Project.new("Interactions")
        f1 = p.add_file("a.txt", FileKind.TEXT, title="Interview A")
        f2 = p.add_file("b.txt", FileKind.TEXT, title="Interview B")
        quiet = p.add_file("c.txt", FileKind.TEXT, title="Field notes")
        p.researchers = [Researcher("r-00000001", "Alice", "Bob"), Researcher("r-00000002", "Zoe", "Ash")]
        p.interviewees = [Interviewee("i-00000001", "John", "Smith"), Interviewee("i-00000002", "Priya", "Natarajan"),
                          Interviewee("i-00000003", "Nobody", "Yet")]
        p.speaker_maps[f1] = SpeakerMap(f1, [SpeakerAssignment("AB", "r-00000001"),
                                             SpeakerAssignment("JS", "i-00000001")])
        p.speaker_maps[f2] = SpeakerMap(f2, [SpeakerAssignment("AB", "r-00000001"),
                                             SpeakerAssignment("PN", "i-00000002"),
                                             SpeakerAssignment("JS", "i-00000001"),
                                             SpeakerAssignment("Gone", "i-0000dead")])
        # A map for a file no longer in the project links nobody.
        p.speaker_maps["f-0000dead"] = SpeakerMap("f-0000dead", [SpeakerAssignment("ZA", "r-00000002")])
        chart = InteractionsChart.make(p)
        self.assertEqual(len(chart.columns), 3)
        self.assertEqual(chart.columns[0], ["r-00000001"])
        self.assertEqual(set(chart.columns[1]), {f1, f2})
        self.assertEqual(set(chart.columns[2]), {"i-00000001", "i-00000002"})
        self.assertEqual(len(chart.edges), 5)
        self.assertIn(("r-00000001", f2), chart.edges)
        self.assertIn((f2, "i-00000002"), chart.edges)
        self.assertEqual(chart.unlinked, 3)
        self.assertEqual(chart.connected("i-00000002"), {"i-00000002", f2, "r-00000001"})
        self.assertEqual(chart.connected(f1), {f1, "r-00000001", "i-00000001"})
        everything = InteractionsChart.make(p, include_unlinked=True)
        self.assertEqual(len(everything.columns[0]), 2)
        self.assertIn(quiet, everything.columns[1])
        self.assertEqual(len(everything.columns[2]), 3)
        self.assertEqual(everything.unlinked, 0)

    def test_interactions_chart_counts_speakers_matched_by_name(self):
        from qdvc import interlocutors as TD
        p = Project.new("Suggested")
        f1 = p.add_file("a.txt", FileKind.TEXT, title="Interview A")
        f2 = p.add_file("b.txt", FileKind.TEXT, title="Interview B")
        p.researchers = [Researcher("r-00000001", "Alice", "Bob")]
        p.interviewees = [Interviewee("i-00000001", "John", "Smith"), Interviewee("i-00000002", "Priya", "Natarajan")]
        p.speaker_maps[f2] = SpeakerMap(f2, [SpeakerAssignment("John Smith", "i-00000002")],
                                        ignored=[TD.normalise("Alice Bob")])

        def found(label):
            return TD.SpeakerCandidate(label, TD.normalise(label), 3, True)
        candidates = {f1: [found("Alice Bob"), found("John Smith"), found("Unknown Person")],
                      f2: [found("Alice Bob"), found("John Smith")]}
        speakers = InteractionsChart.speakers(p, candidates)
        self.assertEqual(speakers[f1], {"r-00000001", "i-00000001"})
        self.assertEqual(speakers[f2], {"i-00000002"})
        chart = InteractionsChart.make(p, speakers=speakers)
        self.assertEqual(chart.columns[0], ["r-00000001"])
        self.assertEqual(set(chart.columns[2]), {"i-00000001", "i-00000002"})
        self.assertIn(("r-00000001", f1), chart.edges)
        self.assertNotIn(("r-00000001", f2), chart.edges)
        self.assertIn((f2, "i-00000002"), chart.edges)
        self.assertEqual(InteractionsChart.make(p).edges, [(f2, "i-00000002")])

    def test_offscreen_codes_nearest_first_without_those_in_view(self):
        codes = {"s1": ["A"], "s2": ["B", "C"], "s3": ["C"], "s4": ["D"], "s5": ["A", "E"], "s6": ["F"],
                 "s7": ["G"]}.get
        marks = [("s1", 0, 10), ("s2", 20, 30), ("s3", 40, 50),        # above
                 ("s4", 95, 120),                                       # partly in view
                 ("s5", 210, 220), ("s6", 230, 240), ("s7", 250, 260)]  # below
        above, below = offscreen_codes(marks, 100, 200, codes)
        self.assertEqual(above, [("C", "s3"), ("B", "s2"), ("A", "s1")])   # nearest first; C once, at s3
        self.assertEqual(below, [("A", "s5"), ("E", "s5"), ("F", "s6"), ("G", "s7")])
        # A code on screen is no hint, above or below.
        above, below = offscreen_codes(marks + [("s8", 150, 160)], 100, 200, {"s8": ["A", "C"], **{
            k: codes(k) for k in ("s1", "s2", "s3", "s4", "s5", "s6", "s7")}}.get)
        self.assertEqual(above, [("B", "s2")])
        self.assertEqual(below, [("E", "s5"), ("F", "s6"), ("G", "s7")])
        self.assertEqual(offscreen_codes([], 0, 100, codes), ([], []))

    def test_attribute_sheet_report_and_csv(self):
        p = Project.new("Report")
        f1 = p.add_file("a.txt", FileKind.TEXT, title="Alpha")
        f2 = p.add_file("b.txt", FileKind.TEXT, title="Beta")
        cb = p.new_key(Keys.attribute_sheet)
        p.attribute_sheets[cb] = AttributeSheet(cb, "Context", applies_to={AT.FILES}, questions=[
            AttributeSheetQuestion("q-1", "Setting", type=QuestionType.CHOOSE_ONE, options=["Office", "Home"],
                                   requirement=Requirement.FLAGGED),
            AttributeSheetQuestion("q-2", "Notes")])
        p.associate(cb, f1)
        p.associate(cb, f2)
        p.save_sheet(ResponseSheet(ResponseID(cb, f2), {"q-1": Answer.one("Home"),
                                                         "q-2": Answer.text('Said "tired", twice')}))
        title = lambda k: p.files[k].display_title if k in p.files else ""  # noqa: E731
        report = AttributeSheetReport.make(p, cb, title, lambda k: k)
        self.assertEqual([r.target for r in report.rows], [f1, f2])
        self.assertEqual([r.status for r in report.rows], ["Not started", "Complete"])
        csv = report.csv(WorkingIDs.compute(p), title, lambda _: "Empirical File", lambda k: k)
        self.assertEqual(csv, 'No.,Item,Kind,Researcher,Status,Setting,Notes\n'
                              'EF 1,Alpha,Empirical File,,Not started,,\n'
                              'EF 2,Beta,Empirical File,,Complete,Home,"Said ""tired"", twice"\n')


class DeductiveTests(unittest.TestCase):
    def test_layer_kinds(self):
        p = Project.new("Kinds")
        self.assertEqual([l.kind for l in p.layers], [LayerKind.DEDUCTIVE, LayerKind.INDUCTIVE])
        self.assertEqual([l.name for l in p.layers], ["Main Deductive", "Main Inductive"])
        d, i = p.deductive_layers[0].key, p.inductive_layers[0].key
        with self.assertRaises(RuleError):
            p.delete_layer(d)
        with self.assertRaises(RuleError):
            p.set_layer_kind(i, LayerKind.DEDUCTIVE)
        extra = p.add_layer("Extra", LayerKind.INDUCTIVE)
        p.set_layer_kind(extra, LayerKind.DEDUCTIVE)
        self.assertEqual(p.layer(extra).kind, LayerKind.DEDUCTIVE)
        f = p.add_file("a.txt", FileKind.TEXT)
        p.add_selection(extra, f, [T(0, 4)])
        with self.assertRaises(RuleError):
            p.set_layer_kind(extra, LayerKind.INDUCTIVE)
        p.delete_layer(d)
        with self.assertRaises(RuleError):
            p.add_code(extra, CodeKind.OPEN, "Nope")
        p.add_code(i, CodeKind.OPEN, "Yes")

    def test_protocol_segments(self):
        p = Project.new("Protocols")
        f = p.add_file("a.txt", FileKind.TEXT)
        d, i = p.deductive_layers[0].key, p.inductive_layers[0].key
        pr1 = p.add_protocol("Interview")
        q1 = p.add_protocol_item(pr1, "Q1")
        pr2 = p.add_protocol("Article")
        intro = p.add_protocol_item(pr2, "Introduction")
        findings = p.add_protocol_item(pr2, "Findings")
        self.assertEqual(p.protocol_item_number(findings), 2)
        self.assertIsNone(p.protocol_item_number("pi-missing"))
        with self.assertRaises(RuleError):
            p.add_selection(i, f, [T(0, 5)], segment=ProtocolSegment(q1, ProtocolPart.PROMPT))
        prompt = p.add_selection(d, f, [T(0, 5)], segment=ProtocolSegment(q1, ProtocolPart.PROMPT))
        self.assertEqual(p.layer(d).protocols[f], pr1)
        with self.assertRaises(RuleError):
            p.add_selection(d, f, [T(10, 5)], segment=ProtocolSegment(intro, ProtocolPart.RESPONSE))
        with self.assertRaises(RuleError):
            p.set_protocol(pr2, d, f)
        apc = p.add_apriori_code("Trust")
        with self.assertRaises(RuleError):
            p.add_apriori_evidence(apc, prompt)
        with self.assertRaises(RuleError):
            p.set_irrelevant(prompt, True)
        plain = p.add_selection(d, f, [T(0, 5)])
        self.assertNotEqual(plain, prompt)
        p.delete_protocol_item(q1)
        self.assertIsNone(p.selection(prompt))
        self.assertIsNotNone(p.selection(plain))
        p.set_protocol(pr2, d, f)
        self.assertEqual(p.layer(d).protocols[f], pr2)
        p.delete_protocol(pr2)
        self.assertNotIn(f, p.layer(d).protocols)

    def test_apriori_evidence_links_and_framework(self):
        p = Project.new("A priori")
        f = p.add_file("a.txt", FileKind.TEXT)
        d, i = p.deductive_layers[0].key, p.inductive_layers[0].key
        apc = p.add_apriori_code("Trust")
        with self.assertRaises(RuleError):
            p.add_apriori_code("  ")
        s = p.add_selection(d, f, [T(0, 5)])
        p.add_apriori_evidence(apc, s, "why")
        with self.assertRaises(RuleError):
            p.add_apriori_evidence(apc, s)
        idx = ProjectIndex(p)
        self.assertEqual(idx.apriori_for_selection[s], [apc])
        self.assertEqual(idx.files_for_apriori[apc], {f})
        self.assertEqual(idx.apriori_evidence_count[apc], 1)
        self.assertEqual([e.memo for _, e in p.apriori_evidence_of(apc)], ["why"])
        with self.assertRaises(RuleError):
            p.set_irrelevant(s, True)
        si = p.add_selection(i, f, [T(0, 5)])
        self.assertIsNotNone(p.apriori_evidence_problem(apc, si))
        oc = p.add_code(i, CodeKind.OPEN, "Doubt")
        p.add_link(oc, apc, LinkType.CONTRADICTS)
        with self.assertRaises(RuleError):
            p.add_link(oc, apc, LinkType.CONFIRMS)
        changed = p.code(oc).links[0].clone()
        changed.type = LinkType.EXTENDS
        changed.memo = "Wider."
        p.update_link(changed, oc)
        self.assertEqual((p.code(oc).links[0].type, p.code(oc).links[0].memo), (LinkType.EXTENDS, "Wider."))
        p.set_framework_summary("Strong.", d, f, apc)
        self.assertEqual(p.layer(d).framework[f][apc], "Strong.")
        with self.assertRaises(RuleError):
            p.set_framework_summary("No.", i, f, apc)
        p.set_framework_summary("", d, f, apc)
        self.assertNotIn(f, p.layer(d).framework)
        p.set_framework_summary("Again.", d, f, apc)
        p.delete_apriori_code(apc)
        self.assertEqual(p.layer(d).apriori_evidence, {})
        self.assertEqual(p.code(oc).links, [])
        self.assertEqual(p.layer(d).framework, {})
        self.assertIsNotNone(p.selection(s))

    def test_deductive_move(self):
        p = Project.new("Move")
        f = p.add_file("a.txt", FileKind.TEXT)
        d = p.deductive_layers[0].key
        d2 = p.add_layer("Second coder", LayerKind.DEDUCTIVE)
        apc = p.add_apriori_code("Trust")
        s = p.add_selection(d, f, [T(0, 5)])
        p.add_apriori_evidence(apc, s, "m")
        p.move(s, d2)
        self.assertEqual(p.layer_key_holding(s), d2)
        self.assertNotIn(apc, p.layer(d).apriori_evidence)
        self.assertEqual(p.layer(d2).apriori_evidence[apc], [Evidence(s, "m")])

    def test_working_ids(self):
        p = Project.new("IDs")
        pr = p.add_protocol("Interview")
        apc = p.add_apriori_code("Trust")
        ids = WorkingIDs.compute(p)
        self.assertEqual((ids[pr], ids[apc]), ("PR 1", "APC 1"))


class RealNamesTests(unittest.TestCase):
    people = [("i-00000001", "John Smith"), ("r-00000001", "Alice Bob")]

    def test_csv(self):
        self.assertEqual(RN.parse_csv('a,"b, c","say ""hi"""\r\nx,,z\n'), [["a", "b, c", 'say "hi"'], ["x", "", "z"]])
        self.assertEqual(RN.csv_line(["a", "b,c", 'd"e']), 'a,"b,c","d""e"')

    def test_read_by_key_and_pseudonym(self):
        text = ("key,pseudonym,real_first_name,real_last_name\n"
                "i-00000001,John Smith,Jonathan,Realname\n"
                ",ALICE BOB,Alicia,Truename\n"
                "r-99999999,Nobody,,")
        self.assertEqual(RN.read(text, self.people), {"i-00000001": "Jonathan Realname",
                                                      "r-00000001": "Alicia Truename"})

    def test_template_round_trip(self):
        t = RN.template(self.people)
        self.assertTrue(t.startswith("key,pseudonym,real_first_name,real_last_name\n"))
        self.assertEqual(RN.read(t, self.people), {})
        with self.assertRaises(RN.MappingProblem):
            RN.read("a,b\n1,2\n", self.people)

    def test_settings_round_trip(self):
        p = Project.new("Names")
        p.settings.researcher_names_file = "private/researchers.csv"
        p.settings.interviewee_names_file = "private/interviewees.csv"
        d = Path(tempfile.mkdtemp()) / "ws"
        try:
            W.create(d, p)
            self.assertEqual(W.load(d).project, p)
        finally:
            shutil.rmtree(d.parent, ignore_errors=True)


def text_project():
    p = Project.new("Edits")
    f = p.add_file("interviews/a.txt", FileKind.TEXT)
    return p, p.inductive_layers[0].key, p.deductive_layers[0].key, f


def text_of(p, key, text):
    return quote(p.selection(key).spans, [text])


class TextEditTests(unittest.TestCase):
    def test_span_adjustment(self):
        span = T(10, 10)
        self.assertEqual(span.adjusted(25, 2, 5), span)
        self.assertEqual(span.adjusted(0, 4, 1), T(7, 10))
        self.assertEqual(span.adjusted(12, 3, 5), T(10, 12))
        self.assertEqual(span.adjusted(20, 0, 3), span)
        self.assertEqual(span.adjusted(10, 0, 3), T(13, 10))
        self.assertEqual(span.adjusted(15, 10, 2), T(10, 7))
        self.assertEqual(span.adjusted(15, 10, 2, False), T(10, 5))
        self.assertEqual(span.adjusted(5, 10, 2), T(5, 7))
        self.assertEqual(span.adjusted(5, 10, 2, False), T(7, 5))
        self.assertEqual(span.adjusted(10, 10, 4), T(10, 4))
        self.assertEqual(span.adjusted(8, 15, 0).length, 0)

    def test_typo_fix_adjusts_every_layer(self):
        p, l, d, f = text_project()
        old = "Teh interview began. I liked teh tool a lot. Then we stopped."
        before = p.add_selection(l, f, [find(old, "Teh interview began.")], quote="Teh interview began.")
        inside = p.add_selection(l, f, [find(old, "I liked teh tool a lot.")], quote="I liked teh tool a lot.")
        after = p.add_selection(d, f, [find(old, "Then we stopped.")], quote="Then we stopped.")
        typo = find(old, "teh tool")
        impact = p.text_edit_impact(f, typo.start, 3, "the")
        self.assertEqual((impact.resized, impact.moved), (1, 0))
        new = p.apply_text_edit(f, old, typo.start, 3, "the", "sha256:new")
        self.assertEqual(new, "Teh interview began. I liked the tool a lot. Then we stopped.")
        self.assertEqual(text_of(p, inside, new), "I liked the tool a lot.")
        self.assertEqual(p.selection(inside).quote, "I liked the tool a lot.")
        self.assertEqual(text_of(p, before, new), "Teh interview began.")
        self.assertEqual(text_of(p, after, new), "Then we stopped.")
        self.assertEqual(p.files[f].fingerprint, "sha256:new")
        first = find(new, "Teh")
        newer = p.apply_text_edit(f, new, first.start, 3, "The long", "sha256:newer")
        self.assertEqual(text_of(p, before, newer), "The long interview began.")
        self.assertEqual(text_of(p, inside, newer), "I liked the tool a lot.")
        self.assertEqual(text_of(p, after, newer), "Then we stopped.")
        self.assertEqual(p.selection(after).quote, "Then we stopped.")
        c = p.add_code(l, CodeKind.OPEN, "Liking")
        p.add_evidence(c, inside)
        liked = find(newer, " I liked the tool a lot.")
        self.assertEqual(p.text_edit_impact(f, liked.start, liked.length, "").emptied, [inside])
        last = p.apply_text_edit(f, newer, liked.start, liked.length, "", "sha256:last")
        self.assertIsNone(p.selection(inside))
        self.assertEqual(p.code(c).evidence, [])
        self.assertEqual(text_of(p, after, last), "Then we stopped.")
        with self.assertRaises(RuleError):
            p.apply_text_edit(f, last, 500, 1, "x", "")

    def test_irrelevant_stops_at_the_edit(self):
        p, l, _, f = text_project()
        old = "aaaaa bbbbb ccccc"
        irr = p.add_selection(l, f, [T(0, 6)], irrelevant=True)
        sel = p.add_selection(l, f, [T(6, 5)], quote="bbbbb")
        new = p.apply_text_edit(f, old, 4, 4, "X", "")
        self.assertEqual(new, "aaaaXbbb ccccc")
        self.assertEqual(text_of(p, irr, new), "aaaa")
        self.assertEqual(text_of(p, sel, new), "Xbbb")
        self.assertFalse(p.selection(irr).overlaps(p.selection(sel)))

    def test_writes_back_as_encoded(self):
        text = "Line one — “quoted”\nLine two\n"
        for original in (b"a\nb", b"\xef\xbb\xbfa\r\nb", b"a\rb"):
            data, changed = FT.data_like(text, original)
            self.assertFalse(changed)
            self.assertEqual(FT.normalised_text(data), text)
            self.assertEqual(data.startswith(b"\xef\xbb\xbf"), original.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(FT.data_like("a\nb", b"x\r\ny")[0], b"a\r\nb")
        for bom in (b"\xff\xfe", b"\xfe\xff"):
            original = bom + (b"a\x00" if bom[0] == 0xFF else b"\x00a")
            data, _ = FT.data_like(text, original)
            self.assertEqual(data[:2], bom)
            self.assertEqual(FT.normalised_text(data), text)
        cp1252 = bytes([0x63, 0x61, 0x66, 0xE9, 0x20, 0x93, 0x71, 0x94])
        self.assertEqual(FT.normalised_text(cp1252), "café “q”")
        same, changed = FT.data_like("café “q” €", cp1252)
        self.assertFalse(changed)
        self.assertEqual(same, bytes([0x63, 0x61, 0x66, 0xE9, 0x20, 0x93, 0x71, 0x94, 0x20, 0x80]))
        utf8, switched = FT.data_like("café ☕︎", cp1252)
        self.assertTrue(switched)
        self.assertEqual(FT.normalised_text(utf8), "café ☕︎")

    def test_full_texts_write(self):
        d = Path(tempfile.mkdtemp())
        try:
            (d / "interviews").mkdir()
            ft = FT.FullTexts(d)
            ft.write(b"old", "interviews/a.txt")
            ft.write(b"new", "interviews/a.txt")
            self.assertEqual(ft.text("interviews/a.txt"), "new")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_merge_adjacent(self):
        p, l, d, f = text_project()
        text = "One two. Three four.  Five six. Seven."
        a = p.add_selection(l, f, [find(text, "One two.")], quote="One two.")
        b = p.add_selection(l, f, [find(text, "Three four.")], quote="Three four.")
        c = p.add_selection(l, f, [find(text, "Five six.")], quote="Five six.")
        e = p.add_selection(l, f, [find(text, "Seven.")], quote="Seven.")
        code = p.add_code(l, CodeKind.OPEN, "Counting")
        other = p.add_code(l, CodeKind.OPEN, "Other")
        p.add_evidence(code, a, "First memo.")
        p.add_evidence(code, b, "Second memo.")
        p.add_evidence(code, c)
        p.add_evidence(other, c)
        x = p.add_interrelation(code, "Compare", [a, b])
        self.assertEqual(p.merge_candidates(a, [text]), [b])
        self.assertEqual(p.merge_candidates(b, [text]), [a])
        self.assertEqual(p.merge_candidates(c, [text]), [])
        self.assertEqual(p.merge_candidates(e, [text]), [])
        with self.assertRaises(RuleError):
            p.merge_selections(b, c, [text])
        kept = p.merge_selections(b, a, [text])
        self.assertEqual(kept, a)
        self.assertIsNone(p.selection(b))
        self.assertEqual(p.selection(a).spans, [T(0, find(text, "Three four.").end)])
        self.assertEqual(p.selection(a).quote, "One two. Three four.")
        self.assertEqual(p.code(code).memo(a), "First memo.\n\nSecond memo.")
        self.assertFalse(p.code(code).has_evidence(b))
        self.assertEqual(next(i for i in p.code(code).interrelations if i.key == x).members, [a])
        h1 = p.add_selection(d, f, [find(text, "One two.")])
        h2 = p.add_selection(d, f, [find(text, "Three four.")])
        self.assertEqual(p.merge_candidates(h1, [text]), [h2])
        apc = p.add_apriori_code("Order")
        p.add_apriori_evidence(apc, h1, "m1")
        self.assertEqual(p.merge_candidates(h1, [text]), [])
        p.add_apriori_evidence(apc, h2, "m2")
        p.merge_selections(h1, h2, [text])
        self.assertEqual(p.layer(d).apriori_evidence[apc], [Evidence(h1, "m1\n\nm2")])

    def test_merge_refused_over_irrelevant_gap(self):
        p, l, _, f = text_project()
        text = "Alpha.   Beta."
        a = p.add_selection(l, f, [T(0, 6)])
        b = p.add_selection(l, f, [T(9, 5)])
        p.add_selection(l, f, [T(7, 1)], irrelevant=True)
        self.assertEqual(p.merge_candidates(a, [text]), [b])
        with self.assertRaises(RuleError):
            p.merge_selections(a, b, [text])

    def test_rotations_layouts_and_protocol_responses_round_trip(self):
        p = Project.new("Round trip")
        pdf = p.add_file("articles/a.pdf", FileKind.PDF)
        txt = p.add_file("interviews/b.txt", FileKind.TEXT)
        p.rotate_page(pdf, 2, 90)
        p.rotate_page(pdf, 0, -90)
        p.rotate_page(pdf, 4, 90)
        p.rotate_page(pdf, 4, 270)
        p.rotate_page(txt, 0, 90)
        self.assertEqual(p.files[pdf].rotations, {2: 90, 0: 270})
        self.assertEqual(p.files[txt].rotations, {})
        p.settings.table_layouts[AT.FILES] = '{"columns":["q-1","q-2"],"note":"a: b, \\"c\\""}'
        d = p.deductive_layers[0].key
        pr = p.add_protocol("Interview")
        q1 = p.add_protocol_item(pr, "Background")
        q2 = p.add_protocol_item(pr, "Tools")
        prompt = p.add_selection(d, txt, [T(0, 5)], segment=ProtocolSegment(q1, ProtocolPart.PROMPT))
        response = p.add_selection(d, txt, [T(6, 9)], segment=ProtocolSegment(q1, ProtocolPart.RESPONSE))
        p.set_framework_summary("Ten years in the field, “mostly” fieldwork.", d, txt, q1)
        root = Path(tempfile.mkdtemp()) / "ws"
        try:
            W.create(root, p)
            self.assertEqual(W.load(root).project, p)
            yaml = (root / f"files/{pdf}.yml").read_text()
            self.assertIn("rotations:\n  1: 270\n  3: 90", yaml)
        finally:
            shutil.rmtree(root.parent, ignore_errors=True)
        report = ProtocolResponses.make(p, pr, d)
        self.assertEqual([r.file for r in report.rows], [txt])
        self.assertEqual(report.rows[0].cell(q1), ResponseCell("Ten years in the field, “mostly” fieldwork.",
                                                               [prompt], [response]))
        self.assertTrue(report.rows[0].cell(q2).is_empty)
        self.assertIsNone(ProtocolResponses.make(p, pr, p.inductive_layers[0].key))
        self.assertEqual(report.csv({txt: "EF 2"}, lambda _: "B"),
                         'No.,File,1 Background,2 Tools\nEF 2,B,"Ten years in the field, “mostly” fieldwork.",\n')


class ProgressTests(unittest.TestCase):
    def test_time_indicators(self):
        text = ("We started. [~5 min] Then [~20 min] more [5 mins] and [~1.5 h], [~2–3 min] but not [5] or [min] "
                "or [~5 apples].")
        found = [u16.sub(text, a, n) for a, n in PG.ranges(text)]
        self.assertEqual(found, ["[~5 min]", "[~20 min]", "[5 mins]", "[~1.5 h]", "[~2–3 min]"])
        start = find(text, "[~5 min]").start
        everything = T(start, find(text, " more").start - start)
        trimmed = PG.trim([everything], [text])
        self.assertEqual([u16.sub(text, s.start, s.length) for s in trimmed], ["Then"])
        middle = T(0, find(text, " Then").start + 5)
        self.assertEqual(PG.trim([middle], [text]), [middle])
        only = find(text, "[5 mins]")
        self.assertEqual(PG.trim([T(only.start - 1, only.length + 2)], [text]), [])

    def test_coding_progress(self):
        p = Project.new("Progress")
        f = p.add_file("a.txt", FileKind.TEXT)
        l = p.inductive_layers[0].key
        text = "aaaaaaaaaa [~5 min] bbbbbbbbbb cccccccccc"
        a = p.add_selection(l, f, [T(0, 10)])
        p.add_selection(l, f, [T(20, 10)], irrelevant=True)
        p.add_selection(l, f, [T(31, 5)])
        self.assertEqual(PG.CodingProgress.of(p, l, f, [text]), PG.CodingProgress(0, 10, 20))
        c = p.add_code(l, CodeKind.OPEN, "A")
        p.add_evidence(c, a)
        progress = PG.CodingProgress.of(p, l, f, [text])
        self.assertEqual(progress, PG.CodingProgress(10, 10, 10))
        self.assertAlmostEqual(progress.fraction(progress.coded), 1 / 3, places=4)
        self.assertEqual(PG.CodingProgress.of(p, l, f, [text], ignoring=[T(31, 10)]).pending, 0)
        self.assertEqual(PG.CodingProgress.of(p, p.deductive_layers[0].key, f, [text]).pending, 30)


class ProtocolOutcomesTests(unittest.TestCase):
    def test_counts_per_item_and_part(self):
        p = Project.new("Outcomes")
        f = p.add_file("a.txt", FileKind.TEXT)
        g = p.add_file("b.txt", FileKind.TEXT)
        d, i = p.deductive_layers[0].key, p.inductive_layers[0].key
        pr = p.add_protocol("Interview")
        q1 = p.add_protocol_item(pr, "Tools")
        q2 = p.add_protocol_item(pr, "Worries")
        P, R = ProtocolPart.PROMPT, ProtocolPart.RESPONSE
        p.add_selection(d, f, [T(0, 20)], segment=ProtocolSegment(q1, P))
        p.add_selection(d, f, [T(20, 80)], segment=ProtocolSegment(q1, R))
        p.add_selection(d, f, [T(100, 100)], segment=ProtocolSegment(q2, R))
        speed = p.add_code(i, CodeKind.OPEN, "Speed")
        s1 = p.add_selection(i, f, [T(30, 10)])
        s2 = p.add_selection(i, f, [T(90, 20)])
        s3 = p.add_selection(i, g, [T(0, 10)])
        for s in (s1, s2, s3):
            p.add_evidence(speed, s)
        other = p.add_code(i, CodeKind.OPEN, "Doubt")
        p.add_evidence(other, s2)
        theme = p.add_code(i, CodeKind.THEORISING, "Pace")
        p.add_evidence(theme, speed)
        p.add_evidence(theme, other)
        r = ProtocolOutcomes.make(p, pr, d, OutcomeCoding.OPEN, i)
        self.assertEqual(len(r.columns), 4)
        self.assertEqual([x.code for x in r.rows], [other, speed])
        row = next(x for x in r.rows if x.code == speed)
        self.assertEqual(row.count((q1, P)), 0)
        self.assertEqual(row.count((q1, R)), 2)
        self.assertEqual(row.count((q2, R)), 1)
        self.assertEqual(row.elsewhere, [s3])
        self.assertEqual(len(row.instances), 3)
        self.assertEqual(r.max_count, 2)
        t = ProtocolOutcomes.make(p, pr, d, OutcomeCoding.THEORISING, i)
        self.assertEqual(len(t.rows[0].instances), 3)
        self.assertEqual(t.rows[0].count((q2, R)), 1)
        apc = p.add_apriori_code("Ease")
        e = p.add_selection(d, f, [T(5, 5)])
        p.add_apriori_evidence(apc, e)
        a = ProtocolOutcomes.make(p, pr, d, OutcomeCoding.APRIORI, d)
        self.assertEqual(a.rows[0].count((q1, P)), 1)
        self.assertIsNone(ProtocolOutcomes.make(p, pr, d, OutcomeCoding.OPEN, d))
        self.assertTrue(r.csv({}, lambda k: p.code(k).name if p.code(k) else "").startswith(
            "No.,Code,1 Tools (Prompt),1 Tools (Response),2 Worries (Prompt),2 Worries (Response),Elsewhere,Total\n"
            ",Doubt,0,1,0,1,0,1\n"))


class ParityTests(unittest.TestCase):
    """The workspace is the contract: rendering the shared sample's files
    gives exactly the bytes the macOS edition wrote."""

    def test_sample_renders_byte_for_byte(self):
        loaded = W.load(SAMPLE)
        self.assertEqual(loaded.notes, [])
        p = loaded.project
        layers = {l.key: l for l in p.layers}
        parts = W.all_parts(p)
        self.assertGreater(len(parts), 30)
        on_disk = {str(x.relative_to(SAMPLE)) for x in SAMPLE.rglob("*.yml")}
        rendered = set()
        for part in parts:
            text = W.render(p, part, layers)
            if text is None:
                continue
            path = W.path_of(part)
            rendered.add(path)
            self.assertEqual(text.encode("utf-8"), (SAMPLE / path).read_bytes(), path)
        self.assertEqual(rendered, on_disk)

    def test_sample_fingerprints_match_full_texts(self):
        p = W.load(SAMPLE).project
        ft = FT.FullTexts(SAMPLE_TEXTS)
        for f in p.files.values():
            self.assertEqual(ft.fingerprint(f.path), f.fingerprint, f.path)

    def test_sample_quotes_match_text(self):
        p = W.load(SAMPLE).project
        ft = FT.FullTexts(SAMPLE_TEXTS)
        for L in p.layers:
            for file, lst in L.selections.items():
                if p.files[file].kind is FileKind.PDF:
                    continue
                text = ft.text(p.files[file].path)
                for s in lst:
                    if s.quote:
                        self.assertEqual(quote(s.spans, [text]), s.quote, s.key)

    def test_saving_unchanged_sample_writes_nothing(self):
        d = Path(tempfile.mkdtemp()) / "ws"
        try:
            shutil.copytree(SAMPLE, d)
            p = W.load(d).project
            before = W.signature(d)
            time.sleep(0.02)
            W.save(p, W.all_parts(p), d)
            self.assertEqual(W.signature(d), before)
        finally:
            shutil.rmtree(d.parent, ignore_errors=True)


class OfflineTests(unittest.TestCase):
    """Nothing in the app may touch the network (docs/MAINTENANCE.md §1.1)."""

    FORBIDDEN = ["import socket", "from socket", "urllib", "http.client", "import http", "requests", "webbrowser",
                 "WebKit", "Soup", "Gio.Socket", "SocketClient", "UriLauncher", "show_uri", "launch_default_for_uri",
                 "ftplib", "smtplib", "xmlrpc", "asyncio.open_connection", "getaddrinfo"]

    def test_no_networking_in_sources(self):
        offences = []
        for path in (GTK4 / "qdvc").rglob("*.py"):
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("#", 1)[0]
                for f in self.FORBIDDEN:
                    if re.search(r"(?<![A-Za-z0-9_])" + re.escape(f), code):
                        offences.append(f"{path.name}:{n}: {f}")
                if re.search(r"https?://", code):
                    offences.append(f"{path.name}:{n}: URL")
        self.assertEqual(offences, [])

    def test_flatpak_has_no_network_permission(self):
        manifest = (GTK4 / "flatpak" / "qdvc.empirics.gtk4app.yml").read_text()
        finish = manifest.split("finish-args:", 1)[1].split("modules:", 1)[0]
        self.assertNotIn("--share=network", finish)
        self.assertNotIn("--socket=network", finish)
        self.assertIn("--filesystem=home", finish)
        self.assertIn("app-id: qdvc.empirics.gtk4app", manifest)

    def test_only_one_write_to_full_texts(self):
        """FullTexts.write is the only write to the full-texts folder, and the
        session (saving a confirmed text edit and its undo) its only caller."""
        callers = []
        for path in (GTK4 / "qdvc").rglob("*.py"):
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"\bft\.write\(|fulltexts\.write\(|full_texts\.write\(", line):
                    callers.append(path.name)
        self.assertTrue(set(callers) <= {"session.py"}, callers)


if __name__ == "__main__":
    unittest.main()
