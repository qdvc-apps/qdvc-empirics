"""The project's records (macos/Sources/EmpiricsCore/Model.swift).

Every entity has a stable key: a prefix, a hyphen and eight hex digits,
never changed, so renaming touches one file and links survive
(docs/FILE_FORMAT.md). A project's layers are deductive or inductive;
protocols, a priori codes, attribute sheets and people belong to the
project.

The Swift model is made of value types, and the app undoes by keeping
whole snapshots. Here records are mutable dataclasses with ``clone``
methods that copy what can change; the immutable ones (``TextSpan``,
``ProtocolSegment``) are shared between snapshots.
"""

from __future__ import annotations

import os
import posixpath
import random
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from typing import Callable, NamedTuple, Optional

from . import textfold


# ---------------------------------------------------------------------------
# Keys and stamps

class Keys:
    project = "p"
    file = "f"
    layer = "l"
    selection = "s"
    code = "c"
    attribute_sheet = "ast"
    question = "q"
    study_protocol = "pr"
    protocol_item = "pi"
    apriori_code = "apc"
    link = "ln"
    interrelation = "x"
    researcher = "r"
    interviewee = "i"

    #: Where key digits come from; the sample generator and tests replace
    #: it with a repeatable sequence.
    source: Callable[[], int] = staticmethod(lambda: random.getrandbits(32))

    @classmethod
    def make(cls, prefix: str, avoiding=frozenset()) -> str:
        """A new key such as "s-1a2b3c4d", not in ``avoiding``."""
        while True:
            key = f"{prefix}-{cls.source() & 0xFFFFFFFF:08x}"
            if key not in avoiding:
                return key

    @staticmethod
    def has(key: str, prefix: str) -> bool:
        return key.startswith(prefix + "-") and len(key) == len(prefix) + 9


class Stamp:
    """Today as YYYY-MM-DD (local), timestamps as ISO 8601 in UTC."""

    @staticmethod
    def now(when: Optional[datetime] = None) -> str:
        t = when or datetime.now(timezone.utc)
        return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def day(when: Optional[datetime] = None) -> str:
        return (when or datetime.now()).strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# Empirical files

class FileKind(str, Enum):
    TEXT = "text"
    MARKDOWN = "markdown"
    PDF = "pdf"

    @staticmethod
    def for_path(path: str) -> Optional["FileKind"]:
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        if ext in ("txt", "text"):
            return FileKind.TEXT
        if ext in ("md", "markdown", "mdown", "mkd"):
            return FileKind.MARKDOWN
        if ext == "pdf":
            return FileKind.PDF
        return None

    @property
    def label(self) -> str:
        return {"text": "Plain text", "markdown": "Markdown", "pdf": "PDF"}[self.value]

    @property
    def is_text(self) -> bool:
        return self is not FileKind.PDF


class CodingStatus(str, Enum):
    NOT_STARTED = "not-started"
    IN_PROGRESS = "in-progress"
    CODED = "coded"

    @property
    def label(self) -> str:
        return {"not-started": "Not Started", "in-progress": "In Progress", "coded": "Coded"}[self.value]


@dataclass
class EmpiricalFile:
    key: str
    path: str
    kind: FileKind
    title: str = ""
    date: str = ""
    custom_id: str = ""
    status: CodingStatus = CodingStatus.NOT_STARTED
    fingerprint: str = ""
    attribute_sheets: list = field(default_factory=list)
    added: str = ""
    #: PDFs: zero-based page -> 90, 180 or 270 (clockwise), for reading only.
    rotations: dict = field(default_factory=dict)

    @property
    def display_title(self) -> str:
        t = textfold.trim(self.title)
        if t:
            return t
        return os.path.splitext(posixpath.basename(self.path))[0]

    @property
    def file_name(self) -> str:
        return posixpath.basename(self.path)

    def clone(self) -> "EmpiricalFile":
        return replace(self, attribute_sheets=list(self.attribute_sheets), rotations=dict(self.rotations))


# ---------------------------------------------------------------------------
# Selections

class TextSpan(NamedTuple):
    """UTF-16 offsets into a text file's normalised text, or into one PDF
    page's text (``page``, zero-based here, one-based in YAML).

    Ordered by page (None first), start, then length, as in Swift.
    """
    page: Optional[int]
    start: int
    length: int

    @staticmethod
    def make(start: int, length: int, page: Optional[int] = None) -> "TextSpan":
        return TextSpan(page, start, length)

    @property
    def end(self) -> int:
        return self.start + self.length

    def overlaps(self, other: "TextSpan") -> bool:
        return self.page == other.page and self.start < other.end and other.start < self.end

    def touches(self, other: "TextSpan") -> bool:
        return self.page == other.page and self.start <= other.end and other.start <= self.end

    def contains(self, page: Optional[int], offset: int) -> bool:
        return self.page == page and self.start <= offset < self.end

    def sort_key(self) -> tuple:
        return (-1 if self.page is None else self.page, self.start, self.length)

    def less(self, other: "TextSpan") -> bool:
        return self.sort_key() < other.sort_key()

    @staticmethod
    def normalised(spans) -> list["TextSpan"]:
        """Sorted, with overlapping and touching spans joined."""
        result: list[TextSpan] = []
        for s in sorted((s for s in spans if s.length > 0), key=TextSpan.sort_key):
            if result and result[-1].touches(s):
                last = result[-1]
                end = max(last.end, s.end)
                result[-1] = TextSpan(last.page, last.start, end - last.start)
            else:
                result.append(s)
        return result

    # Adjusting to an edit of the text (TextEdits.swift).

    def adjusted(self, a: int, length: int, n: int, inclusive: bool = True) -> "TextSpan":
        """Where the span goes when ``a ..< a + length`` is replaced by ``n``
        units. Overlapping spans take in the replacement (``inclusive``) or
        stop at its edge; an edit at the very start or end stays outside."""
        b = a + length
        delta = n - length
        if self.start < a:
            s = self.start
        elif self.start >= b:
            s = self.start + delta
        else:
            s = a if inclusive else a + n
        if self.end <= a:
            e = self.end
        elif self.end >= b:
            e = self.end + delta
        else:
            e = a + n if inclusive else a
        return TextSpan(self.page, s, max(0, e - s))

    def is_touched(self, a: int, length: int) -> bool:
        if length > 0:
            return self.start < a + length and a < self.end
        return self.start < a < self.end


def spans_sorted(spans) -> list[TextSpan]:
    return sorted(spans, key=TextSpan.sort_key)


class ProtocolPart(str, Enum):
    PROMPT = "prompt"
    RESPONSE = "response"

    @property
    def label(self) -> str:
        return "Prompt" if self is ProtocolPart.PROMPT else "Response"


class ProtocolSegment(NamedTuple):
    item: str
    part: ProtocolPart


@dataclass
class CodeSelection:
    key: str
    file_key: str
    spans: list
    quote: str = ""
    irrelevant: bool = False
    segment: Optional[ProtocolSegment] = None
    by: str = ""
    created: str = ""

    def __post_init__(self):
        self.spans = spans_sorted(self.spans)

    @property
    def first(self) -> Optional[TextSpan]:
        return self.spans[0] if self.spans else None

    def overlaps(self, other: "CodeSelection") -> bool:
        return any(a.overlaps(b) for a in self.spans for b in other.spans)

    def overlaps_spans(self, others) -> bool:
        return any(a.overlaps(b) for a in self.spans for b in others)

    def contains(self, page: Optional[int], offset: int) -> bool:
        return any(s.contains(page, offset) for s in self.spans)

    @property
    def total_length(self) -> int:
        return sum(s.length for s in self.spans)

    def clone(self) -> "CodeSelection":
        c = object.__new__(CodeSelection)
        c.__dict__.update(self.__dict__)
        c.spans = list(self.spans)
        return c


def selection_order(s: CodeSelection) -> tuple:
    """Sort key: by first span, then key (``Project.selectionOrder``)."""
    f = s.first
    if f is None:
        return ((), s.key)
    return (f.sort_key(), s.key)


# ---------------------------------------------------------------------------
# Codes

class CodeKind(str, Enum):
    OPEN = "open"
    THEORISING = "theorising"

    @property
    def label(self) -> str:
        return "Open Code" if self is CodeKind.OPEN else "Theorising Code"


@dataclass
class Evidence:
    """A selection (open codes) or a code (theorising codes), with the
    interpretation memo: why it is evidence for the code."""
    target: str
    memo: str = ""

    def clone(self) -> "Evidence":
        return Evidence(self.target, self.memo)


@dataclass
class Interrelation:
    key: str
    type: str
    members: list
    description: str = ""

    def clone(self) -> "Interrelation":
        return Interrelation(self.key, self.type, list(self.members), self.description)


class LinkType(str, Enum):
    CONFIRMS = "confirms"
    REFINES = "refines"
    EXTENDS = "extends"
    CONTRADICTS = "contradicts"
    NOT_COVERED = "not-covered"

    @property
    def label(self) -> str:
        return {"confirms": "Confirms", "refines": "Refines", "extends": "Extends",
                "contradicts": "Contradicts", "not-covered": "Not Covered"}[self.value]


@dataclass
class CodeLink:
    key: str
    apriori_code: str
    type: LinkType
    memo: str = ""

    def clone(self) -> "CodeLink":
        return CodeLink(self.key, self.apriori_code, self.type, self.memo)


@dataclass
class QDACode:
    key: str
    kind: CodeKind
    name: str
    description: str = ""
    colour: str = ""
    evidence: list = field(default_factory=list)
    comments: list = field(default_factory=list)
    questions: list = field(default_factory=list)
    interrelations: list = field(default_factory=list)
    links: list = field(default_factory=list)
    attribute_sheets: list = field(default_factory=list)
    by: str = ""
    created: str = ""

    def has_evidence(self, target: str) -> bool:
        return any(e.target == target for e in self.evidence)

    def memo(self, target: str) -> str:
        for e in self.evidence:
            if e.target == target:
                return e.memo
        return ""

    def clone(self) -> "QDACode":
        return replace(self, evidence=[e.clone() for e in self.evidence], comments=list(self.comments),
                       questions=list(self.questions), interrelations=[x.clone() for x in self.interrelations],
                       links=[l.clone() for l in self.links], attribute_sheets=list(self.attribute_sheets))


class CodePalette:
    colours = ["#F2C14E", "#5BC0EB", "#9BC53D", "#E55934", "#B07CC6", "#FA7921",
               "#4ECDC4", "#F78FB3", "#7E9CD8", "#C3A46C", "#58B368", "#D96C6C"]

    @classmethod
    def next(cls, used) -> str:
        """The least used colour, in palette order."""
        counts: dict[str, int] = {}
        for c in used:
            counts[c.upper()] = counts.get(c.upper(), 0) + 1
        return min(cls.colours, key=lambda c: counts.get(c, 0))


# ---------------------------------------------------------------------------
# Layers

class LayerKind(str, Enum):
    DEDUCTIVE = "deductive"
    INDUCTIVE = "inductive"

    @property
    def label(self) -> str:
        return "Deductive" if self is LayerKind.DEDUCTIVE else "Inductive"


@dataclass
class CodingLayer:
    key: str
    kind: LayerKind
    name: str
    description: str = ""
    researcher: str = ""
    #: file key -> selections, each list sorted by position.
    selections: dict = field(default_factory=dict)
    #: Inductive: code key -> QDACode.
    codes: dict = field(default_factory=dict)
    #: Deductive: a priori code key -> [Evidence].
    apriori_evidence: dict = field(default_factory=dict)
    #: Deductive: file key -> protocol key.
    protocols: dict = field(default_factory=dict)
    #: Deductive: row (file or interviewee) -> column (a priori code or
    #: protocol item) -> summary.
    framework: dict = field(default_factory=dict)

    @property
    def is_deductive(self) -> bool:
        return self.kind is LayerKind.DEDUCTIVE

    @property
    def is_inductive(self) -> bool:
        return self.kind is LayerKind.INDUCTIVE

    @property
    def meta(self) -> tuple:
        return (self.key, self.kind, self.name, self.description, self.researcher)

    @property
    def is_empty(self) -> bool:
        return not (self.selections or self.codes or self.apriori_evidence or self.protocols or self.framework)

    @property
    def all_selections(self) -> list:
        return [s for f in sorted(self.selections) for s in self.selections[f]]

    def selection(self, key: str) -> Optional[CodeSelection]:
        for lst in self.selections.values():
            for s in lst:
                if s.key == key:
                    return s
        return None

    @property
    def selection_count(self) -> int:
        return sum(len(v) for v in self.selections.values())

    def apriori_codes_for(self, selection: str) -> list:
        return sorted(k for k, ev in self.apriori_evidence.items() if any(e.target == selection for e in ev))

    def clone(self) -> "CodingLayer":
        return CodingLayer(
            self.key, self.kind, self.name, self.description, self.researcher,
            {f: [s.clone() for s in lst] for f, lst in self.selections.items()},
            {k: c.clone() for k, c in self.codes.items()},
            {k: [e.clone() for e in ev] for k, ev in self.apriori_evidence.items()},
            dict(self.protocols),
            {r: dict(cells) for r, cells in self.framework.items()},
        )


# ---------------------------------------------------------------------------
# Protocols and a priori codes

@dataclass
class ProtocolItem:
    key: str
    label: str
    text: str = ""

    def clone(self) -> "ProtocolItem":
        return ProtocolItem(self.key, self.label, self.text)


@dataclass
class StudyProtocol:
    key: str
    title: str
    description: str = ""
    items: list = field(default_factory=list)

    def item(self, key: str) -> Optional[ProtocolItem]:
        for i in self.items:
            if i.key == key:
                return i
        return None

    def clone(self) -> "StudyProtocol":
        return StudyProtocol(self.key, self.title, self.description, [i.clone() for i in self.items])


@dataclass
class AprioriCode:
    key: str
    name: str
    colour: str = ""
    definition: str = ""
    included: str = ""
    excluded: str = ""
    example: str = ""
    counter_example: str = ""
    source: str = ""
    by: str = ""
    created: str = ""

    def clone(self) -> "AprioriCode":
        return replace(self)


# ---------------------------------------------------------------------------
# Attribute sheets

class QuestionType(str, Enum):
    TEXT = "text"
    CHOOSE_ONE = "choose-one"
    CHOOSE_MANY = "choose-many"

    @property
    def label(self) -> str:
        return {"text": "Free Text", "choose-one": "Choose One", "choose-many": "Choose Any"}[self.value]

    @property
    def uses_options(self) -> bool:
        return self is not QuestionType.TEXT


class Requirement(str, Enum):
    BLOCKING = "mandatory-blocking"
    FLAGGED = "mandatory-non-blocking"
    OPTIONAL = "optional"

    @property
    def label(self) -> str:
        return {"mandatory-blocking": "Mandatory, Blocking", "mandatory-non-blocking": "Mandatory, Non-blocking",
                "optional": "Optional"}[self.value]


MAX_LABEL_LENGTH = 16


@dataclass
class AttributeSheetQuestion:
    key: str
    label: str
    text: str = ""
    type: QuestionType = QuestionType.TEXT
    options: list = field(default_factory=list)
    strict: bool = False
    requirement: Requirement = Requirement.OPTIONAL

    def __post_init__(self):
        self.label = self.label[:MAX_LABEL_LENGTH]

    def clone(self) -> "AttributeSheetQuestion":
        return replace(self, options=list(self.options))


class AttributeSheetTarget(str, Enum):
    FILES = "files"
    INTERVIEWEES = "interviewees"
    OPEN_CODES = "open-codes"
    THEORISING_CODES = "theorising-codes"

    @property
    def label(self) -> str:
        return {"files": "Empirical Files", "interviewees": "Interviewees", "open-codes": "Open Codes",
                "theorising-codes": "Theorising Codes"}[self.value]


ALL_TARGETS = list(AttributeSheetTarget)


@dataclass
class AttributeSheet:
    key: str
    title: str
    description: str = ""
    applies_to: set = field(default_factory=lambda: {AttributeSheetTarget.FILES})
    questions: list = field(default_factory=list)

    def question(self, key: str) -> Optional[AttributeSheetQuestion]:
        for q in self.questions:
            if q.key == key:
                return q
        return None

    def clone(self) -> "AttributeSheet":
        return AttributeSheet(self.key, self.title, self.description, set(self.applies_to),
                              [q.clone() for q in self.questions])


class Answer(NamedTuple):
    """A text answer, one choice, or several (``kind`` "text", "one" or "many")."""
    kind: str
    value: object

    @staticmethod
    def text(s: str) -> "Answer":
        return Answer("text", s)

    @staticmethod
    def one(s: str) -> "Answer":
        return Answer("one", s)

    @staticmethod
    def many(values) -> "Answer":
        return Answer("many", tuple(values))

    @property
    def is_empty(self) -> bool:
        if self.kind == "many":
            return len(self.value) == 0
        return textfold.trim(self.value) == ""

    @property
    def values(self) -> list:
        if self.kind == "many":
            return list(self.value)
        return [] if self.value == "" else [self.value]

    @property
    def summary(self) -> str:
        return ", ".join(self.values)


class ResponseID(NamedTuple):
    attribute_sheet: str
    target: str
    researcher: str = ""

    @property
    def path(self) -> str:
        suffix = "" if not self.researcher else f"--{self.researcher}"
        return f"attribute-responses/{self.attribute_sheet}/{self.target}{suffix}.yml"


@dataclass
class ResponseSheet:
    id: ResponseID
    answers: dict = field(default_factory=dict)
    updated: str = ""

    def clone(self) -> "ResponseSheet":
        return ResponseSheet(self.id, dict(self.answers), self.updated)


@dataclass
class SheetCompleteness:
    missing_blocking: list
    missing_flagged: list
    answered: int
    total: int

    @property
    def can_save(self) -> bool:
        return not self.missing_blocking

    @property
    def is_complete(self) -> bool:
        return not self.missing_blocking and not self.missing_flagged

    @staticmethod
    def of(answers: dict, sheet: AttributeSheet) -> "SheetCompleteness":
        blocking, flagged, answered = [], [], 0
        for q in sheet.questions:
            a = answers.get(q.key)
            empty = a is None or a.is_empty
            if not empty:
                answered += 1
                continue
            if q.requirement is Requirement.BLOCKING:
                blocking.append(q)
            elif q.requirement is Requirement.FLAGGED:
                flagged.append(q)
        return SheetCompleteness(blocking, flagged, answered, len(sheet.questions))


# ---------------------------------------------------------------------------
# People

@dataclass
class Researcher:
    key: str
    first_name: str
    last_name: str

    @property
    def full_name(self) -> str:
        return " ".join(x for x in (self.first_name, self.last_name) if x)

    def clone(self) -> "Researcher":
        return replace(self)


@dataclass
class Interviewee:
    key: str
    first_name: str
    last_name: str
    consent_form: str = ""
    attribute_sheets: list = field(default_factory=list)

    @property
    def full_name(self) -> str:
        return " ".join(x for x in (self.first_name, self.last_name) if x)

    def clone(self) -> "Interviewee":
        return replace(self, attribute_sheets=list(self.attribute_sheets))


# ---------------------------------------------------------------------------
# Interlocutors

@dataclass
class SpeakerAssignment:
    label: str
    person: str

    def clone(self) -> "SpeakerAssignment":
        return SpeakerAssignment(self.label, self.person)


@dataclass
class SpeakerMap:
    file_key: str
    assignments: list = field(default_factory=list)
    ignored: list = field(default_factory=list)

    def person(self, label: str) -> Optional[str]:
        from .interlocutors import normalise
        n = normalise(label)
        for a in self.assignments:
            if normalise(a.label) == n:
                return a.person
        return None

    @property
    def is_empty(self) -> bool:
        return not self.assignments and not self.ignored

    def speakers(self, candidates) -> set:
        """Normalised labels that are speakers: assigned, or candidates not
        marked as no speaker."""
        from .interlocutors import normalise
        result = {normalise(a.label) for a in self.assignments}
        ignore = {normalise(x) for x in self.ignored}
        for c in candidates:
            if c.speaker not in ignore:
                result.add(c.speaker)
        return result

    def clone(self) -> "SpeakerMap":
        return SpeakerMap(self.file_key, [a.clone() for a in self.assignments], list(self.ignored))


# ---------------------------------------------------------------------------
# Rules

class RuleError(Exception):
    """A change the rules don't allow, with a message for the researcher."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class LayerComponent:
    selections: set = field(default_factory=set)
    codes: set = field(default_factory=set)

    @property
    def is_empty(self) -> bool:
        return not self.selections and not self.codes
