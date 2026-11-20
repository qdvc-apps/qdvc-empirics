"""Reading and writing each workspace file (Encoding.swift,
docs/FILE_FORMAT.md). Readers are forgiving (missing fields take defaults,
unknown fields are ignored); writers produce the same bytes as the macOS
edition, with keys in a fixed order and empty optional fields left out.
"""

from __future__ import annotations

from typing import Optional

from . import textfold
from . import yamlio as Y
from .model import DEFAULT_INTERRELATION_TYPES, ProjectSettings
from .records import (
    ALL_TARGETS, Answer, AprioriCode, AttributeSheet, AttributeSheetQuestion, AttributeSheetTarget, CodeKind,
    CodeLink, CodeSelection, CodingLayer, CodingStatus, EmpiricalFile, Evidence, FileKind, Interrelation,
    Interviewee, Keys, LinkType, ProtocolItem, ProtocolPart, ProtocolSegment, QDACode, QuestionType, Requirement,
    Researcher, ResponseID, ResponseSheet, SpeakerAssignment, SpeakerMap, StudyProtocol, TextSpan,
)

FORMAT_VERSION = 1
APP_NAME = "QDVC Empirics"


class Pairs:
    """Builds a mapping, leaving out empty optional values."""

    def __init__(self):
        self.pairs: list[Y.Pair] = []

    def add(self, key: str, value: Y.Node) -> None:
        self.pairs.append(Y.Pair(key, value))

    def text(self, key: str, s: str, keep: bool = False) -> None:
        if keep or s:
            self.pairs.append(Y.Pair(key, Y.Scalar(s)))

    def list(self, key: str, items) -> None:
        items = list(items)
        if items:
            self.pairs.append(Y.Pair(key, Y.str_list(items)))

    @property
    def node(self) -> Y.Mapping:
        return Y.Mapping(self.pairs)


def _str(n: Optional[Y.Node]) -> Optional[str]:
    return None if n is None else n.string


def _get(n: Optional[Y.Node], key: str) -> Optional[Y.Node]:
    return None if n is None else n.get(key)


def _s(n, key: str, default: str = "") -> str:
    v = _str(_get(n, key))
    return default if v is None else v


def _strings(n, key: str) -> list:
    v = _get(n, key)
    return [] if v is None else v.strings


def _bool(n, key: str, default: bool) -> bool:
    v = _get(n, key)
    b = None if v is None else v.bool
    return default if b is None else b


def _enum(cls, value: Optional[str], default):
    if value is None:
        return default
    try:
        return cls(value)
    except ValueError:
        return default


# project.yml ------------------------------------------------------------------

def encode_settings(p) -> Y.Node:
    s = p.settings
    m = Pairs()
    m.add("format", Y.num(FORMAT_VERSION))
    m.add("app", Y.s(APP_NAME))
    m.add("key", Y.s(s.key))
    m.text("title", s.title, keep=True)
    m.text("description", s.description)
    m.add("store_quotes", Y.flag(s.store_quotes))
    m.add("interlocutor_layer", Y.flag(s.interlocutor_layer))
    m.add("interrelation_types", Y.str_list(s.interrelation_types))
    if s.researcher_names_file or s.interviewee_names_file:
        names = Pairs()
        names.text("researchers", s.researcher_names_file)
        names.text("interviewees", s.interviewee_names_file)
        m.add("real_names", names.node)
    tables = [t for t in ALL_TARGETS if s.table_columns.get(t)]
    if tables:
        columns = Pairs()
        for t in tables:
            columns.list(t.value, s.table_columns.get(t, []))
        m.add("table_columns", columns.node)
    layouts = [t for t in ALL_TARGETS if s.table_layouts.get(t)]
    if layouts:
        arranged = Pairs()
        for t in layouts:
            arranged.text(t.value, s.table_layouts.get(t, ""))
        m.add("table_layouts", arranged.node)
    m.add("layers", Y.str_list([l.key for l in p.layers]))
    return m.node


def decode_settings(n: Y.Node) -> ProjectSettings:
    columns: dict = {}
    tc = n.get("table_columns")
    for pair in (tc.pairs if tc is not None else []):
        try:
            target = AttributeSheetTarget(pair.key)
        except ValueError:
            continue
        keys = pair.value.strings
        if keys:
            columns[target] = keys
    layouts: dict = {}
    tl = n.get("table_layouts")
    for pair in (tl.pairs if tl is not None else []):
        try:
            target = AttributeSheetTarget(pair.key)
        except ValueError:
            continue
        js = pair.value.string
        if js:
            layouts[target] = js
    it = n.get("interrelation_types")
    real = n.get("real_names")
    key = _str(n.get("key"))
    title = _str(n.get("title"))
    return ProjectSettings(
        key=key if key is not None else Keys.make(Keys.project),
        title=title if title is not None else "Untitled Project",
        description=_s(n, "description"),
        store_quotes=_bool(n, "store_quotes", True),
        interlocutor_layer=_bool(n, "interlocutor_layer", False),
        interrelation_types=it.strings if it is not None else list(DEFAULT_INTERRELATION_TYPES),
        researcher_names_file=_s(real, "researchers"),
        interviewee_names_file=_s(real, "interviewees"),
        table_columns=columns,
        table_layouts=layouts,
    )


# files/<key>.yml --------------------------------------------------------------

def encode_file(f: EmpiricalFile) -> Y.Node:
    m = Pairs()
    m.add("key", Y.s(f.key))
    m.add("path", Y.s(f.path))
    m.add("kind", Y.s(f.kind.value))
    m.text("title", f.title)
    m.text("date", f.date)
    m.text("id", f.custom_id)
    m.add("status", Y.s(f.status.value))
    m.text("fingerprint", f.fingerprint)
    m.list("attribute_sheets", f.attribute_sheets)
    m.text("added", f.added)
    if f.rotations:
        m.add("rotations", Y.Mapping([Y.Pair(str(k + 1), Y.num(f.rotations[k])) for k in sorted(f.rotations)]))
    return m.node


def decode_file(key: str, n: Y.Node) -> Optional[EmpiricalFile]:
    path = _str(n.get("path"))
    if not path:
        return None
    kind = _enum(FileKind, _str(n.get("kind")), None) or FileKind.for_path(path) or FileKind.TEXT
    return EmpiricalFile(
        key=key, path=path, kind=kind, title=_s(n, "title"), date=_s(n, "date"), custom_id=_s(n, "id"),
        status=_enum(CodingStatus, _str(n.get("status")), CodingStatus.NOT_STARTED),
        fingerprint=_s(n, "fingerprint"), attribute_sheets=_strings(n, "attribute_sheets"), added=_s(n, "added"),
        rotations=decode_rotations(n.get("rotations")),
    )


def _swift_int(s: Optional[str]) -> Optional[int]:
    """``Int(s.trimmingCharacters(in: .whitespaces))``."""
    if s is None:
        return None
    t = textfold.trim_spaces(s)
    if t[:1] in "+-":
        digits = t[1:]
    else:
        digits = t
    if not digits or not digits.isascii() or not digits.isdigit():
        return None
    return int(t)


def decode_rotations(n: Optional[Y.Node]) -> dict:
    result = {}
    for pair in (n.pairs if n is not None else []):
        page = _swift_int(pair.key)
        degrees = _swift_int(pair.value.string)
        if page is None or page < 1 or degrees is None:
            continue
        d = ((degrees % 360) + 360) % 360
        if d in (90, 180, 270):
            result[page - 1] = d
    return result


# attribute-sheets/<key>.yml ----------------------------------------------------

def encode_attribute_sheet(a: AttributeSheet) -> Y.Node:
    m = Pairs()
    m.add("key", Y.s(a.key))
    m.text("title", a.title, keep=True)
    m.text("description", a.description)
    m.add("applies_to", Y.str_list([t.value for t in ALL_TARGETS if t in a.applies_to]))
    qs = []
    for q in a.questions:
        qm = Pairs()
        qm.add("key", Y.s(q.key))
        qm.text("label", q.label, keep=True)
        qm.text("text", q.text)
        qm.add("type", Y.s(q.type.value))
        if q.type.uses_options:
            qm.add("options", Y.str_list(q.options))
            qm.add("strict", Y.flag(q.strict))
        qm.add("requirement", Y.s(q.requirement.value))
        qs.append(qm.node)
    m.add("questions", Y.Sequence(qs))
    return m.node


def decode_attribute_sheet(key: str, n: Y.Node) -> AttributeSheet:
    applies = n.get("applies_to")
    names = applies.strings if applies is not None else ["files"]
    targets = set()
    for v in names:
        try:
            targets.add(AttributeSheetTarget(v))
        except ValueError:
            pass
    seen: set = set()
    questions = []
    qnode = n.get("questions")
    for q in (qnode.items if qnode is not None else []):
        k = _s(q, "key")
        if not k or k in seen:
            k = Keys.make(Keys.question, seen)
        seen.add(k)
        questions.append(AttributeSheetQuestion(
            key=k, label=_s(q, "label"), text=_s(q, "text"),
            type=_enum(QuestionType, _str(q.get("type")), QuestionType.TEXT),
            options=_strings(q, "options"), strict=_bool(q, "strict", False),
            requirement=_enum(Requirement, _str(q.get("requirement")), Requirement.OPTIONAL)))
    title = _str(n.get("title"))
    return AttributeSheet(key=key, title="Untitled Attribute Sheet" if title is None else title,
                          description=_s(n, "description"), applies_to=targets, questions=questions)


# attribute-responses/<ast>/<target>[--<researcher>].yml -------------------------

def encode_response(r: ResponseSheet, sheet: Optional[AttributeSheet]) -> Y.Node:
    m = Pairs()
    m.add("attribute_sheet", Y.s(r.id.attribute_sheet))
    m.add("target", Y.s(r.id.target))
    m.text("researcher", r.id.researcher)
    m.text("updated", r.updated)
    order = ([q.key for q in sheet.questions] if sheet else []) + sorted(r.answers)
    done: set = set()
    items = []
    for k in order:
        if k in done:
            continue
        done.add(k)
        a = r.answers.get(k)
        if a is None:
            continue
        am = Pairs()
        am.add("question", Y.s(k))
        q = sheet.question(k) if sheet else None
        if q is not None and q.label:
            am.add("label", Y.s(q.label))
        if a.kind == "text":
            am.add("text", Y.s(a.value))
        elif a.kind == "one":
            am.add("answer", Y.s(a.value))
        else:
            am.add("answers", Y.str_list(list(a.value)))
        items.append(am.node)
    m.add("answers", Y.Sequence(items))
    return m.node


def decode_response(rid: ResponseID, n: Y.Node) -> ResponseSheet:
    answers = {}
    an = n.get("answers")
    for item in (an.items if an is not None else []):
        q = _str(item.get("question"))
        if q is None:
            continue
        t = _str(item.get("text"))
        v = _str(item.get("answer"))
        vs = item.get("answers")
        if t is not None:
            answers[q] = Answer.text(t)
        elif v is not None:
            answers[q] = Answer.one(v)
        elif vs is not None:
            answers[q] = Answer.many(vs.strings)
    return ResponseSheet(rid, answers, _s(n, "updated"))


# layers/<key>/layer.yml --------------------------------------------------------

def encode_layer(l: CodingLayer) -> Y.Node:
    m = Pairs()
    m.add("key", Y.s(l.key))
    m.add("kind", Y.s(l.kind.value))
    m.text("name", l.name, keep=True)
    m.text("description", l.description)
    m.text("researcher", l.researcher)
    return m.node


# layers/<key>/selections/<file>.yml ---------------------------------------------

def _encode_span(span: TextSpan, m: Pairs) -> None:
    if span.page is not None:
        m.add("page", Y.num(span.page + 1))
    m.add("start", Y.num(span.start))
    m.add("length", Y.num(span.length))


def encode_selections(file: str, lst, protocol_key: Optional[str]) -> Y.Node:
    m = Pairs()
    m.add("file", Y.s(file))
    m.text("protocol", protocol_key or "")
    items = []
    for s in lst:
        sm = Pairs()
        sm.add("key", Y.s(s.key))
        if s.irrelevant:
            sm.add("irrelevant", Y.flag(True))
        if s.segment is not None:
            sm.add("item", Y.s(s.segment.item))
            sm.add("part", Y.s(s.segment.part.value))
        if len(s.spans) == 1:
            _encode_span(s.spans[0], sm)
        else:
            spans = []
            for span in s.spans:
                r = Pairs()
                _encode_span(span, r)
                spans.append(r.node)
            sm.add("spans", Y.Sequence(spans))
        sm.text("quote", s.quote)
        sm.text("by", s.by)
        sm.text("created", s.created)
        items.append(sm.node)
    m.add("selections", Y.Sequence(items))
    return m.node


def _decode_span(n: Y.Node) -> Optional[TextSpan]:
    start = n.get("start")
    length = n.get("length")
    start = None if start is None else start.int
    length = None if length is None else length.int
    if start is None or length is None or start < 0 or length <= 0:
        return None
    pn = n.get("page")
    page = None if pn is None or pn.int is None else max(0, pn.int - 1)
    return TextSpan(page, start, length)


def decode_selections(file_key: str, n: Y.Node) -> list:
    out = []
    sn = n.get("selections")
    for item in (sn.items if sn is not None else []):
        key = _str(item.get("key"))
        if key is None:
            continue
        lst = item.get("spans")
        if lst is not None:
            spans = [sp for sp in (_decode_span(x) for x in lst.items) if sp is not None]
        else:
            one = _decode_span(item)
            spans = [one] if one is not None else []
        if not spans:
            continue
        segment = None
        pi = _str(item.get("item"))
        if pi:
            segment = ProtocolSegment(pi, _enum(ProtocolPart, _str(item.get("part")), ProtocolPart.RESPONSE))
        out.append(CodeSelection(key=key, file_key=file_key, spans=spans, quote=_s(item, "quote"),
                                 irrelevant=_bool(item, "irrelevant", False), segment=segment,
                                 by=_s(item, "by"), created=_s(item, "created")))
    return out


# layers/<key>/codes/<code>.yml ----------------------------------------------------

def encode_code(c: QDACode) -> Y.Node:
    m = Pairs()
    m.add("key", Y.s(c.key))
    m.add("kind", Y.s(c.kind.value))
    m.text("name", c.name, keep=True)
    m.text("colour", c.colour)
    m.text("description", c.description)
    ek = "selection" if c.kind is CodeKind.OPEN else "code"
    ev = []
    for e in c.evidence:
        em = Pairs()
        em.add(ek, Y.s(e.target))
        em.text("memo", e.memo)
        ev.append(em.node)
    m.add("evidence", Y.Sequence(ev))
    if c.comments:
        m.add("comments", Y.str_list(c.comments))
    if c.questions:
        m.add("questions", Y.str_list(c.questions))
    if c.interrelations:
        xs = []
        for x in c.interrelations:
            xm = Pairs()
            xm.add("key", Y.s(x.key))
            xm.add("type", Y.s(x.type))
            xm.add("members", Y.str_list(x.members))
            xm.text("description", x.description)
            xs.append(xm.node)
        m.add("interrelations", Y.Sequence(xs))
    if c.links:
        ls = []
        for l in c.links:
            lm = Pairs()
            lm.add("key", Y.s(l.key))
            lm.add("apriori_code", Y.s(l.apriori_code))
            lm.add("type", Y.s(l.type.value))
            lm.text("memo", l.memo)
            ls.append(lm.node)
        m.add("links", Y.Sequence(ls))
    m.list("attribute_sheets", c.attribute_sheets)
    m.text("by", c.by)
    m.text("created", c.created)
    return m.node


def _decode_evidence(n, keys) -> list:
    out = []
    en = n.get("evidence")
    for e in (en.items if en is not None else []):
        if isinstance(e, Y.Scalar):
            out.append(Evidence(e.value))
            continue
        t = None
        for k in keys:
            t = _str(e.get(k))
            if t is not None:
                break
        if t is None:
            continue
        out.append(Evidence(t, _s(e, "memo")))
    unique: set = set()
    result = []
    for e in out:
        if e.target not in unique:
            unique.add(e.target)
            result.append(e)
    return result


def decode_code(key: str, n: Y.Node) -> QDACode:
    kind = _enum(CodeKind, _str(n.get("kind")), CodeKind.OPEN)
    evidence = _decode_evidence(n, ("selection", "code"))
    seen: set = set()
    interrelations = []
    xn = n.get("interrelations")
    for x in (xn.items if xn is not None else []):
        k = _s(x, "key")
        if not k or k in seen:
            k = Keys.make(Keys.interrelation, seen)
        seen.add(k)
        interrelations.append(Interrelation(k, _s(x, "type"), _strings(x, "members"), _s(x, "description")))
    seen_links: set = set()
    links = []
    ln = n.get("links")
    for l in (ln.items if ln is not None else []):
        apc = _str(l.get("apriori_code"))
        if not apc:
            continue
        k = _s(l, "key")
        if not k or k in seen_links:
            k = Keys.make(Keys.link, seen_links)
        seen_links.add(k)
        links.append(CodeLink(k, apc, _enum(LinkType, _str(l.get("type")), LinkType.CONFIRMS), _s(l, "memo")))
    name = _str(n.get("name"))
    colour = _str(n.get("colour"))
    if colour is None:
        colour = _s(n, "color")
    return QDACode(key=key, kind=kind, name="Untitled Code" if name is None else name,
                   description=_s(n, "description"), colour=colour, evidence=evidence,
                   comments=_strings(n, "comments"), questions=_strings(n, "questions"),
                   interrelations=interrelations, links=links, attribute_sheets=_strings(n, "attribute_sheets"),
                   by=_s(n, "by"), created=_s(n, "created"))


# protocols/<key>.yml -------------------------------------------------------------

def encode_protocol(pr: StudyProtocol) -> Y.Node:
    m = Pairs()
    m.add("key", Y.s(pr.key))
    m.text("title", pr.title, keep=True)
    m.text("description", pr.description)
    items = []
    for i in pr.items:
        im = Pairs()
        im.add("key", Y.s(i.key))
        im.text("label", i.label, keep=True)
        im.text("text", i.text)
        items.append(im.node)
    m.add("items", Y.Sequence(items))
    return m.node


def decode_protocol(key: str, n: Y.Node) -> StudyProtocol:
    seen: set = set()
    items = []
    inode = n.get("items")
    for item in (inode.items if inode is not None else []):
        k = _s(item, "key")
        if not k or k in seen:
            k = Keys.make(Keys.protocol_item, seen)
        seen.add(k)
        items.append(ProtocolItem(k, _s(item, "label"), _s(item, "text")))
    title = _str(n.get("title"))
    return StudyProtocol(key, "Untitled Protocol" if title is None else title, _s(n, "description"), items)


# apriori-codes/<key>.yml ---------------------------------------------------------

def encode_apriori_code(c: AprioriCode) -> Y.Node:
    m = Pairs()
    m.add("key", Y.s(c.key))
    m.text("name", c.name, keep=True)
    m.text("colour", c.colour)
    m.text("definition", c.definition)
    m.text("included", c.included)
    m.text("excluded", c.excluded)
    m.text("example", c.example)
    m.text("counter_example", c.counter_example)
    m.text("source", c.source)
    m.text("by", c.by)
    m.text("created", c.created)
    return m.node


def decode_apriori_code(key: str, n: Y.Node) -> AprioriCode:
    name = _str(n.get("name"))
    colour = _str(n.get("colour"))
    if colour is None:
        colour = _s(n, "color")
    return AprioriCode(key=key, name="Untitled Code" if name is None else name, colour=colour,
                       definition=_s(n, "definition"), included=_s(n, "included"), excluded=_s(n, "excluded"),
                       example=_s(n, "example"), counter_example=_s(n, "counter_example"), source=_s(n, "source"),
                       by=_s(n, "by"), created=_s(n, "created"))


# layers/<key>/apriori/<apc>.yml ------------------------------------------------------

def encode_apriori_evidence(code: str, evidence) -> Y.Node:
    m = Pairs()
    m.add("apriori_code", Y.s(code))
    ev = []
    for e in evidence:
        em = Pairs()
        em.add("selection", Y.s(e.target))
        em.text("memo", e.memo)
        ev.append(em.node)
    m.add("evidence", Y.Sequence(ev))
    return m.node


def decode_apriori_evidence(n: Y.Node) -> list:
    return _decode_evidence(n, ("selection",))


# layers/<key>/framework/<row>.yml -------------------------------------------------------

def encode_framework_row(row: str, cells: dict) -> Y.Node:
    m = Pairs()
    m.add("row", Y.s(row))
    out = []
    for column in sorted(cells):
        cm = Pairs()
        cm.add("column", Y.s(column))
        cm.add("summary", Y.s(cells.get(column, "")))
        out.append(cm.node)
    m.add("cells", Y.Sequence(out))
    return m.node


def decode_framework_row(n: Y.Node) -> dict:
    cells = {}
    cn = n.get("cells")
    for c in (cn.items if cn is not None else []):
        column = _str(c.get("column"))
        summary = _str(c.get("summary"))
        if column is None or summary is None or not textfold.trim(summary):
            continue
        cells[column] = summary
    return cells


# people --------------------------------------------------------------------------------

def encode_researcher(r: Researcher) -> Y.Node:
    m = Pairs()
    m.add("key", Y.s(r.key))
    m.text("first", r.first_name, keep=True)
    m.text("last", r.last_name, keep=True)
    return m.node


def decode_researcher(n: Y.Node) -> Optional[Researcher]:
    key = _str(n.get("key"))
    if key is None:
        return None
    return Researcher(key, _s(n, "first"), _s(n, "last"))


def encode_interviewee(i: Interviewee) -> Y.Node:
    m = Pairs()
    m.add("key", Y.s(i.key))
    m.text("first", i.first_name, keep=True)
    m.text("last", i.last_name, keep=True)
    m.text("consent_form", i.consent_form)
    m.list("attribute_sheets", i.attribute_sheets)
    return m.node


def decode_interviewee(n: Y.Node) -> Optional[Interviewee]:
    key = _str(n.get("key"))
    if key is None:
        return None
    return Interviewee(key, _s(n, "first"), _s(n, "last"), _s(n, "consent_form"), _strings(n, "attribute_sheets"))


# interlocutors/<file>.yml ---------------------------------------------------------------

def encode_speakers(m_: SpeakerMap) -> Y.Node:
    m = Pairs()
    m.add("file", Y.s(m_.file_key))
    m.add("speakers", Y.Sequence([Y.mapping([("label", Y.s(a.label)), ("person", Y.s(a.person))])
                                  for a in m_.assignments]))
    m.list("not_speakers", m_.ignored)
    return m.node


def decode_speakers(file_key: str, n: Y.Node) -> SpeakerMap:
    assignments = []
    sn = n.get("speakers")
    for a in (sn.items if sn is not None else []):
        label, person = _str(a.get("label")), _str(a.get("person"))
        if label is None or person is None:
            continue
        assignments.append(SpeakerAssignment(label, person))
    return SpeakerMap(file_key, assignments, _strings(n, "not_speakers"))
