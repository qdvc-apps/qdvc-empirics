"""The project, its index and working identifiers (Model.swift,
Editing.swift: ``ProjectIndex``, ``WorkingIDs``)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from . import textfold
from .deductive import DeductiveMixin
from .editing import EditingMixin
from .records import (
    CodeKind, CodingLayer, Keys, LayerKind, QDACode,
)
from .textedits import TextEditsMixin

DEFAULT_INTERRELATION_TYPES = ["Compare", "Contrast"]
MAIN_DEDUCTIVE = "Main Deductive"
MAIN_INDUCTIVE = "Main Inductive"


@dataclass
class ProjectSettings:
    key: str
    title: str
    description: str = ""
    store_quotes: bool = True
    interlocutor_layer: bool = False
    interrelation_types: list = field(default_factory=lambda: list(DEFAULT_INTERRELATION_TYPES))
    researcher_names_file: str = ""
    interviewee_names_file: str = ""
    #: AttributeSheetTarget -> question keys shown as columns.
    table_columns: dict = field(default_factory=dict)
    #: AttributeSheetTarget -> the arrangement of those columns, as written
    #: (the macOS edition writes SwiftUI's column customization as JSON;
    #: this edition reads it back as it is, and writes its own only when
    #: columns are moved or resized here).
    table_layouts: dict = field(default_factory=dict)

    def clone(self) -> "ProjectSettings":
        return ProjectSettings(self.key, self.title, self.description, self.store_quotes, self.interlocutor_layer,
                               list(self.interrelation_types), self.researcher_names_file,
                               self.interviewee_names_file, {k: list(v) for k, v in self.table_columns.items()},
                               dict(self.table_layouts))


@dataclass
class Project(EditingMixin, DeductiveMixin, TextEditsMixin):
    settings: ProjectSettings
    files: dict = field(default_factory=dict)
    layers: list = field(default_factory=list)
    protocols: dict = field(default_factory=dict)
    apriori_codes: dict = field(default_factory=dict)
    attribute_sheets: dict = field(default_factory=dict)
    responses: dict = field(default_factory=dict)
    researchers: list = field(default_factory=list)
    interviewees: list = field(default_factory=list)
    speaker_maps: dict = field(default_factory=dict)

    @staticmethod
    def new(title: str) -> "Project":
        settings = ProjectSettings(key=Keys.make(Keys.project), title=title)
        d = Keys.make(Keys.layer)
        i = Keys.make(Keys.layer, avoiding={d})
        return Project(settings=settings, layers=[CodingLayer(d, LayerKind.DEDUCTIVE, MAIN_DEDUCTIVE),
                                                  CodingLayer(i, LayerKind.INDUCTIVE, MAIN_INDUCTIVE)])

    def clone(self) -> "Project":
        return Project(
            self.settings.clone(),
            {k: f.clone() for k, f in self.files.items()},
            [l.clone() for l in self.layers],
            {k: p.clone() for k, p in self.protocols.items()},
            {k: c.clone() for k, c in self.apriori_codes.items()},
            {k: a.clone() for k, a in self.attribute_sheets.items()},
            {k: r.clone() for k, r in self.responses.items()},
            [r.clone() for r in self.researchers],
            [i.clone() for i in self.interviewees],
            {k: m.clone() for k, m in self.speaker_maps.items()},
        )

    # Lookups ----------------------------------------------------------------

    def layer_index(self, key: str) -> Optional[int]:
        for i, l in enumerate(self.layers):
            if l.key == key:
                return i
        return None

    def layer(self, key: Optional[str]) -> Optional[CodingLayer]:
        for l in self.layers:
            if l.key == key:
                return l
        return None

    @property
    def deductive_layers(self) -> list:
        return [l for l in self.layers if l.is_deductive]

    @property
    def inductive_layers(self) -> list:
        return [l for l in self.layers if l.is_inductive]

    def protocol_item(self, key: str):
        """(protocol key, ProtocolItem) for an item key, or None."""
        for pr in self.protocols.values():
            item = pr.item(key)
            if item is not None:
                return pr.key, item
        return None

    @property
    def sorted_protocols(self) -> list:
        return sorted(self.protocols.values(), key=lambda p: textfold.standard_key(p.title))

    @property
    def sorted_apriori_codes(self) -> list:
        return sorted(self.apriori_codes.values(), key=lambda c: textfold.standard_key(c.name))

    def layer_key_holding(self, key: str) -> Optional[str]:
        for l in self.layers:
            if key in l.codes or l.selection(key) is not None:
                return l.key
        return None

    def code(self, key: str) -> Optional[QDACode]:
        for l in self.layers:
            c = l.codes.get(key)
            if c is not None:
                return c
        return None

    def selection(self, key: str):
        for l in self.layers:
            s = l.selection(key)
            if s is not None:
                return s
        return None

    @property
    def sorted_files(self) -> list:
        return sorted(self.files.values(),
                      key=lambda f: textfold.standard_key(f.custom_id if f.custom_id else f.display_title))

    @property
    def sorted_attribute_sheets(self) -> list:
        return sorted(self.attribute_sheets.values(), key=lambda a: textfold.standard_key(a.title))

    def researcher(self, key: Optional[str]):
        for r in self.researchers:
            if r.key == key:
                return r
        return None

    def interviewee(self, key: Optional[str]):
        for i in self.interviewees:
            if i.key == key:
                return i
        return None

    def person_name(self, key: str) -> Optional[str]:
        r = self.researcher(key)
        if r is not None:
            return r.full_name
        i = self.interviewee(key)
        return i.full_name if i is not None else None

    @property
    def all_keys(self) -> set:
        keys = {self.settings.key}
        keys.update(self.files)
        for l in self.layers:
            keys.add(l.key)
            keys.update(l.codes)
            for c in l.codes.values():
                keys.update(x.key for x in c.interrelations)
                keys.update(x.key for x in c.links)
            for lst in l.selections.values():
                keys.update(s.key for s in lst)
        keys.update(self.protocols)
        for pr in self.protocols.values():
            keys.update(i.key for i in pr.items)
        keys.update(self.apriori_codes)
        keys.update(self.attribute_sheets)
        for a in self.attribute_sheets.values():
            keys.update(q.key for q in a.questions)
        keys.update(r.key for r in self.researchers)
        keys.update(i.key for i in self.interviewees)
        return keys

    def new_key(self, prefix: str) -> str:
        return Keys.make(prefix, self.all_keys)


# ---------------------------------------------------------------------------
# Index

class ProjectIndex:
    """Lookups derived from a project, rebuilt after every change."""

    def __init__(self, project: Optional[Project] = None):
        self.codes_for_selection: dict[str, list[str]] = {}
        self.apriori_for_selection: dict[str, list[str]] = {}
        self.parents: dict[str, list[str]] = {}
        self.layer_of: dict[str, str] = {}
        self.file_of: dict[str, str] = {}
        self.files_for_code: dict[str, set] = {}
        self.files_for_apriori: dict[str, set] = {}
        self.apriori_evidence_count: dict[str, int] = {}
        self.selection_count: dict[str, int] = {}
        self.working_id: dict[str, str] = {}
        if project is not None:
            self._build(project)

    def _build(self, p: Project) -> None:
        self.working_id = WorkingIDs.compute(p)
        for layer in p.layers:
            for file, lst in layer.selections.items():
                self.selection_count[file] = self.selection_count.get(file, 0) + len(lst)
                for s in lst:
                    self.layer_of[s.key] = layer.key
                    self.file_of[s.key] = file
            for apc, evidence in layer.apriori_evidence.items():
                for e in evidence:
                    self.apriori_for_selection.setdefault(e.target, []).append(apc)
                    f = self.file_of.get(e.target)
                    if f is not None:
                        self.files_for_apriori.setdefault(apc, set()).add(f)
                self.apriori_evidence_count[apc] = self.apriori_evidence_count.get(apc, 0) + len(evidence)
            for c in layer.codes.values():
                self.layer_of[c.key] = layer.key
                for e in c.evidence:
                    if c.kind is CodeKind.OPEN:
                        self.codes_for_selection.setdefault(e.target, []).append(c.key)
                    else:
                        self.parents.setdefault(e.target, []).append(c.key)
            memo: dict[str, set] = {}

            def files(key: str, depth: int) -> set:
                if key in memo:
                    return memo[key]
                c = layer.codes.get(key)
                if depth >= 64 or c is None:
                    return set()
                result = set()
                for e in c.evidence:
                    if c.kind is CodeKind.OPEN:
                        f = self.file_of.get(e.target)
                        if f is not None:
                            result.add(f)
                    else:
                        result |= files(e.target, depth + 1)
                memo[key] = result
                return result
            for k in layer.codes:
                self.files_for_code[k] = files(k, 0)
        for d in (self.codes_for_selection, self.apriori_for_selection, self.parents):
            for k in d:
                d[k].sort()


class WorkingIDs:
    """Short identifiers for talking about items while working ("EF 31",
    "OC 23"…): alphabetical per kind, so NOT stable, and never stored."""
    file = "EF"
    attribute_sheet = "AST"
    study_protocol = "PR"
    apriori_code = "APC"
    open_code = "OC"
    theorising_code = "TC"
    researcher = "R"
    interviewee = "I"

    @classmethod
    def compute(cls, p: Project) -> dict:
        result: dict[str, str] = {}

        def assign(items, prefix):
            for i, (key, _) in enumerate(sorted(items, key=lambda kv: (textfold.standard_key(kv[1]), kv[0]))):
                result[key] = f"{prefix} {i + 1}"
        assign([(f.key, f.display_title) for f in p.files.values()], cls.file)
        assign([(a.key, a.title) for a in p.attribute_sheets.values()], cls.attribute_sheet)
        assign([(pr.key, pr.title) for pr in p.protocols.values()], cls.study_protocol)
        assign([(c.key, c.name) for c in p.apriori_codes.values()], cls.apriori_code)
        codes = [c for l in p.layers for c in l.codes.values()]
        assign([(c.key, c.name) for c in codes if c.kind is CodeKind.OPEN], cls.open_code)
        assign([(c.key, c.name) for c in codes if c.kind is CodeKind.THEORISING], cls.theorising_code)
        assign([(r.key, r.full_name) for r in p.researchers], cls.researcher)
        assign([(i.key, i.full_name) for i in p.interviewees], cls.interviewee)
        return result
