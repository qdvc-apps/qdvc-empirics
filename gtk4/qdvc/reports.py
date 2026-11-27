"""The data behind the Reports pages (Reports.swift): the Inductive Coding
Chart, the Interactions Chart, the Attribute Sheet Report, Protocol
Responses and Protocol Outcomes. Worked out without any interface, so they
can be tested."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from . import interlocutors as TD
from . import textfold
from .realnames import csv_line
from .records import CodeKind, LayerKind, ProtocolPart, SheetCompleteness


# Inductive Coding Chart ------------------------------------------------------------

@dataclass
class CodingChart:
    """Columns of a layer's coding, left to right: files, open codes, then
    theorising codes by level. Edges link files to the open codes with
    evidence in them, and codes to the theorising codes they are evidence
    for (M:N, possibly skipping columns)."""
    columns: list = field(default_factory=list)
    edges: list = field(default_factory=list)   # (from, to)
    unlinked: int = 0

    @property
    def column_of(self) -> dict:
        return {k: i for i, c in enumerate(self.columns) for k in c}

    def connected(self, key: str) -> set:
        left: dict = {}
        right: dict = {}
        for a, b in self.edges:
            left.setdefault(b, []).append(a)
            right.setdefault(a, []).append(b)
        seen = {key}
        for links in (left, right):
            stack = [key]
            while stack:
                k = stack.pop()
                for n in links.get(k, []):
                    if n not in seen:
                        seen.add(n)
                        stack.append(n)
        return seen

    @staticmethod
    def make(p, layer_key: str, include_unlinked: bool = False) -> "CodingChart":
        layer = p.layer(layer_key)
        if layer is None:
            return CodingChart()
        file_of = {s.key: f for f, lst in layer.selections.items() for s in lst}
        open_ = [c for c in layer.codes.values() if c.kind is CodeKind.OPEN]
        theorising = [c for c in layer.codes.values() if c.kind is CodeKind.THEORISING]
        edges = set()
        for c in open_:
            for e in c.evidence:
                f = file_of.get(e.target)
                if f is not None and f in p.files:
                    edges.add((f, c.key))
        for a in theorising:
            for e in a.evidence:
                if e.target in layer.codes:
                    edges.add((e.target, a.key))
        level: dict = {}

        def level_of(key, visiting):
            if key in level:
                return level[key]
            c = layer.codes.get(key)
            if c is None or c.kind is not CodeKind.THEORISING or key in visiting:
                return 0
            visiting.add(key)
            l = 1
            for e in c.evidence:
                child = layer.codes.get(e.target)
                if child is not None and child.kind is CodeKind.THEORISING:
                    l = max(l, level_of(child.key, visiting) + 1)
            visiting.discard(key)
            level[key] = l
            return l
        for a in theorising:
            level_of(a.key, set())
        linked = {x for e in edges for x in e}
        files = [f for f in p.files.values() if include_unlinked or f.key in linked]
        unlinked = 0 if include_unlinked else (sum(1 for k in layer.codes if k not in linked)
                                               + sum(1 for k in p.files if k not in linked))

        def keep(k):
            return include_unlinked or k in linked

        columns = [by_title([(f.key, f.display_title) for f in files]),
                   by_title([(c.key, c.name) for c in open_ if keep(c.key)])]
        max_level = max(level.values(), default=0)
        for l in range(1, max_level + 1):
            columns.append(by_title([(c.key, c.name) for c in theorising if level.get(c.key) == l and keep(c.key)]))
        while len(columns) > 2 and not columns[-1]:
            columns.pop()
        sorted_edges = sorted(edges)
        return CodingChart(reduce_crossings(columns, sorted_edges), sorted_edges, unlinked)


def by_title(items) -> list:
    """Keys of (key, title) pairs in natural order of their titles (ties by
    key), as the working identifiers are numbered."""
    return [k for k, _ in sorted(items, key=lambda kt: (textfold.standard_key(kt[1]), kt[0]))]


class InteractionsChart:
    """How researchers and interviewees have crossed paths through the
    empirical files: researchers on the left, files in the middle,
    interviewees on the right. A person is linked to a file when they speak
    in it (the Interlocutor layer), nothing else: as the app shows the
    speakers, from ``speakers``. It has the Inductive Coding Chart's shape,
    so it is drawn, lit up and ordered the same way."""

    @staticmethod
    def speakers(p, candidates=None) -> dict:
        """Who speaks in each file (file → set of people), as the app shows
        it: each speaker assigned to a person, and each speaker found in the
        text (``candidates``, file → interlocutors.candidates) that isn't
        assigned or marked not a speaker but whose label matches a person's
        name (interlocutors.suggest). Saved assignments count whether or not
        the speaker is found. Deleted people and files are left out."""
        out: dict = {}

        def add(person, file):
            if p.researcher(person) is not None or p.interviewee(person) is not None:
                out.setdefault(file, set()).add(person)
        for m in p.speaker_maps.values():
            if m.file_key in p.files:
                for a in m.assignments:
                    add(a.person, m.file_key)
        for file, found in (candidates or {}).items():
            if file not in p.files:
                continue
            m = p.speaker_maps.get(file)
            for c in found:
                n = TD.normalise(c.label)
                if m is not None and (any(TD.normalise(x) == n for x in m.ignored) or m.person(c.label)):
                    continue
                person = TD.suggest(c.label, p.researchers, p.interviewees)
                if person:
                    add(person, file)
        return out

    @staticmethod
    def make(p, include_unlinked: bool = False, speakers=None) -> CodingChart:
        """The chart. ``speakers`` is who speaks in each file (``speakers``);
        without it, the saved assignments only."""
        edges = set()
        for file, people in (speakers if speakers is not None else InteractionsChart.speakers(p)).items():
            if file not in p.files:
                continue
            for person in people:
                if p.researcher(person) is not None:
                    edges.add((person, file))
                elif p.interviewee(person) is not None:
                    edges.add((file, person))
        linked = {x for e in edges for x in e}

        def keep(k):
            return include_unlinked or k in linked
        everyone = [r.key for r in p.researchers] + list(p.files) + [i.key for i in p.interviewees]
        unlinked = 0 if include_unlinked else sum(1 for k in everyone if k not in linked)
        columns = [by_title([(r.key, r.full_name) for r in p.researchers if keep(r.key)]),
                   by_title([(f.key, f.display_title) for f in p.files.values() if keep(f.key)]),
                   by_title([(i.key, i.full_name) for i in p.interviewees if keep(i.key)])]
        sorted_edges = sorted(edges)
        return CodingChart(reduce_crossings(columns, sorted_edges), sorted_edges, unlinked)


def offscreen_codes(marks, top: float, bottom: float, codes) -> tuple:
    """The hints at the top and bottom corners of a file's page
    (OffscreenCodes in Reports.swift): the open codes of the selections
    above and below what is on screen that aren't also on screen, nearest
    first, each as (code, its nearest selection). ``marks`` are (selection,
    top, bottom), a selection or a piece of it across PDF pages; ``codes``
    gives a selection's open codes. A selection partly on screen is on
    screen."""
    in_view = set()
    for sel, a, z in marks:
        if z > top and a < bottom:
            in_view.update(codes(sel))

    def collect(items):
        seen, out = set(), []
        for sel, _a, _z in items:
            for c in codes(sel):
                if c not in in_view and c not in seen:
                    seen.add(c)
                    out.append((c, sel))
        return out
    above = sorted((m for m in marks if m[2] <= top), key=lambda m: (-m[2], m[0]))
    below = sorted((m for m in marks if m[1] >= bottom), key=lambda m: (m[1], m[0]))
    return collect(above), collect(below)


def reduce_crossings(start, edges) -> list:
    """Barycentre ordering, sweeping right then left four times."""
    columns = [list(c) for c in start]
    neighbours: dict = {}
    for a, b in edges:
        neighbours.setdefault(a, []).append(b)
        neighbours.setdefault(b, []).append(a)
    column_of = {k: i for i, c in enumerate(columns) for k in c}

    def positions():
        r = {}
        for c in columns:
            for i, k in enumerate(c):
                r[k] = (i + 0.5) / max(1, len(c))
        return r

    def sweep(c, toward_left):
        pos = positions()
        items = []
        for i, key in enumerate(columns[c]):
            ns = [n for n in neighbours.get(key, []) if n in column_of
                  and (column_of[n] < c if toward_left else column_of[n] > c)]
            value = pos.get(key, 0) if not ns else sum(pos.get(n, 0) for n in ns) / len(ns)
            items.append((value, i, key))
        columns[c] = [k for _, _, k in sorted(items)]
    if len(columns) <= 1:
        return columns
    for _ in range(4):
        for c in range(1, len(columns)):
            sweep(c, True)
        for c in range(len(columns) - 2, -1, -1):
            sweep(c, False)
    return columns


# Attribute Sheet Report --------------------------------------------------------------

@dataclass
class SheetRow:
    target: str
    researcher: str
    sheet: object
    completeness: SheetCompleteness

    @property
    def id(self) -> str:
        return self.target + "--" + self.researcher

    @property
    def status(self) -> str:
        if self.sheet is None:
            return "Not started"
        return "Complete" if self.completeness.is_complete else "Flagged"

    def answer(self, question: str):
        return None if self.sheet is None else self.sheet.answers.get(question)


@dataclass
class AttributeSheetReport:
    attribute_sheet: object
    rows: list

    @staticmethod
    def make(p, key: str, title, person) -> Optional["AttributeSheetReport"]:
        sheet = p.attribute_sheets.get(key)
        if sheet is None:
            return None
        rows = []
        answered = set()
        for r in p.responses.values():
            if r.id.attribute_sheet == key:
                answered.add(r.id.target)
                rows.append(SheetRow(r.id.target, r.id.researcher, r, SheetCompleteness.of(r.answers, sheet)))
        targets = [f.key for f in p.files.values() if key in f.attribute_sheets]
        targets += [i.key for i in p.interviewees if key in i.attribute_sheets]
        for L in p.layers:
            targets += [c.key for c in L.codes.values() if key in c.attribute_sheets]
        for t in targets:
            if t not in answered:
                rows.append(SheetRow(t, "", None, SheetCompleteness.of({}, sheet)))

        def group(k):
            if k in p.files:
                return 0
            if p.interviewee(k) is not None:
                return 1
            c = p.code(k)
            return 3 if c is not None and c.kind is CodeKind.THEORISING else 2
        rows.sort(key=lambda r: (group(r.target), textfold.standard_key(title(r.target)), r.target,
                                 textfold.standard_key(person(r.researcher))))
        return AttributeSheetReport(sheet, rows)

    def csv(self, working_ids: dict, title, kind, person) -> str:
        lines = [csv_line(["No.", "Item", "Kind", "Researcher", "Status"] +
                          [q.label for q in self.attribute_sheet.questions])]
        for r in self.rows:
            fields = [working_ids.get(r.target, ""), title(r.target), kind(r.target),
                      "" if not r.researcher else person(r.researcher), r.status]
            for q in self.attribute_sheet.questions:
                a = r.answer(q.key)
                fields.append("; ".join(a.values) if a is not None else "")
            lines.append(csv_line(fields))
        return "\n".join(lines) + "\n"


# Protocol Responses ----------------------------------------------------------------------

@dataclass
class ResponseCell:
    summary: str = ""
    prompts: list = field(default_factory=list)
    responses: list = field(default_factory=list)

    @property
    def is_marked(self) -> bool:
        return bool(self.prompts or self.responses)

    @property
    def is_empty(self) -> bool:
        return not self.summary and not self.is_marked


@dataclass
class ResponseRow:
    file: str
    cells: dict

    def cell(self, item: str) -> ResponseCell:
        return self.cells.get(item) or ResponseCell()


@dataclass
class ProtocolResponses:
    study_protocol: object
    layer: str
    rows: list

    @staticmethod
    def make(p, key: str, layer_key: str) -> Optional["ProtocolResponses"]:
        pr = p.protocols.get(key)
        layer = p.layer(layer_key)
        if pr is None or layer is None or not layer.is_deductive:
            return None
        items = {i.key for i in pr.items}
        rows = []
        for f in p.sorted_files:
            if layer.protocols.get(f.key) != key:
                continue
            cells: dict = {}
            for item, summary in layer.framework.get(f.key, {}).items():
                if item in items:
                    cells.setdefault(item, ResponseCell()).summary = summary
            for s in layer.selections.get(f.key, []):
                if s.segment is None or s.segment.item not in items:
                    continue
                c = cells.setdefault(s.segment.item, ResponseCell())
                (c.prompts if s.segment.part is ProtocolPart.PROMPT else c.responses).append(s.key)
            rows.append(ResponseRow(f.key, cells))
        return ProtocolResponses(pr, layer_key, rows)

    def csv(self, working_ids: dict, title) -> str:
        headings = [f"{i + 1} {item.label}" for i, item in enumerate(self.study_protocol.items)]
        lines = [csv_line(["No.", "File"] + headings)]
        for r in self.rows:
            lines.append(csv_line([working_ids.get(r.file, ""), title(r.file)] +
                                  [r.cell(i.key).summary for i in self.study_protocol.items]))
        return "\n".join(lines) + "\n"


# Protocol Outcomes --------------------------------------------------------------------------

class OutcomeCoding(str, Enum):
    APRIORI = "apriori"
    OPEN = "open"
    THEORISING = "theorising"

    @property
    def label(self) -> str:
        return {"apriori": "A Priori Codes", "open": "Open Codes", "theorising": "Theorising Codes"}[self.value]

    @property
    def layer_kind(self) -> LayerKind:
        return LayerKind.DEDUCTIVE if self is OutcomeCoding.APRIORI else LayerKind.INDUCTIVE


@dataclass
class OutcomeRow:
    code: str
    cells: dict          # (item, part) -> [selection keys]
    elsewhere: list
    instances: list

    def count(self, column) -> int:
        return len(self.cells.get(column, []))


@dataclass
class ProtocolOutcomes:
    study_protocol: object
    segment_layer: str
    code_layer: str
    coding: OutcomeCoding
    columns: list        # (item key, ProtocolPart)
    rows: list

    @property
    def max_count(self) -> int:
        return max((n for r in self.rows for n in [r.count(c) for c in self.columns] + [len(r.elsewhere)]),
                   default=0)

    @staticmethod
    def make(p, key: str, segment_layer: str, coding: OutcomeCoding, code_layer: str):
        pr = p.protocols.get(key)
        seg = p.layer(segment_layer)
        codes = p.layer(code_layer)
        if pr is None or seg is None or not seg.is_deductive or codes is None or codes.kind is not coding.layer_kind:
            return None
        columns = [c for i in pr.items for c in ((i.key, ProtocolPart.PROMPT), (i.key, ProtocolPart.RESPONSE))]
        items = {i.key for i in pr.items}
        segments: dict = {}
        for file, lst in seg.selections.items():
            for s in lst:
                g = s.segment
                if g is None or g.item not in items:
                    continue
                segments.setdefault(file, []).append(((g.item, g.part), s))
        instances = []
        if coding is OutcomeCoding.APRIORI:
            for apc in p.sorted_apriori_codes:
                instances.append((apc.key, apc.name, [e.target for e in codes.apriori_evidence.get(apc.key, [])]))
        else:
            kind = CodeKind.OPEN if coding is OutcomeCoding.OPEN else CodeKind.THEORISING
            for c in codes.codes.values():
                if c.kind is kind:
                    instances.append((c.key, c.name, selections_of(c.key, codes)))
            instances.sort(key=lambda t: textfold.standard_key(t[1]))
        rows = []
        for code, _, sels in instances:
            row = OutcomeRow(code, {}, [], [])
            seen = set()
            for k in sels:
                if k in seen:
                    continue
                seen.add(k)
                s = codes.selection(k)
                if s is None:
                    continue
                row.instances.append(k)
                hit = False
                counted = set()
                for column, g in segments.get(s.file_key, []):
                    if g.overlaps(s) and column not in counted:
                        counted.add(column)
                        row.cells.setdefault(column, []).append(k)
                        hit = True
                if not hit:
                    row.elsewhere.append(k)
            rows.append(row)
        return ProtocolOutcomes(pr, segment_layer, code_layer, coding, columns, rows)

    def csv(self, working_ids: dict, title) -> str:
        number = {it.key: i + 1 for i, it in enumerate(self.study_protocol.items)}
        headings = []
        for item, part in self.columns:
            it = self.study_protocol.item(item)
            headings.append(f"{number.get(item, 0)} {it.label if it else ''} ({part.label})")
        lines = [csv_line(["No.", "Code"] + headings + ["Elsewhere", "Total"])]
        for r in self.rows:
            lines.append(csv_line([working_ids.get(r.code, ""), title(r.code)] +
                                  [str(r.count(c)) for c in self.columns] +
                                  [str(len(r.elsewhere)), str(len(r.instances))]))
        return "\n".join(lines) + "\n"


def selections_of(code: str, layer) -> list:
    """The selections a code stands on (through theorising codes, all the
    way down), in evidence order, each once."""
    result: list = []
    seen: set = set()
    visited: set = set()

    def walk(key):
        if key in visited:
            return
        visited.add(key)
        c = layer.codes.get(key)
        if c is None:
            return
        for e in c.evidence:
            if e.target in layer.codes:
                walk(e.target)
            elif e.target not in seen:
                seen.add(e.target)
                result.append(e.target)
    walk(code)
    return result
