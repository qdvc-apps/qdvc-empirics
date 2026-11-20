"""Time indicators in transcripts ("[~5 min]") and how far a file's coding
has come in a layer (Progress.swift). Offsets are UTF-16."""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import textfold, u16
from .records import CodeKind, TextSpan

_NUMBER = r"\d+(?:[.,]\d+)?"
_UNIT = r"(?:s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?)\.?"
EXPRESSION = re.compile(r"\[\s*~?\s*" + _NUMBER + r"(?:\s*[-–]\s*~?\s*" + _NUMBER + r")?\s*" + _UNIT + r"\s*\]",
                        re.IGNORECASE)


def ranges(text: str) -> list:
    """(start, length) of each time indicator, in UTF-16."""
    t = u16.u16(text)
    return [t.span_of(m.start(), m.end()) for m in EXPRESSION.finditer(text)]


def spans(pages, pdf: bool) -> list:
    return [TextSpan(i if pdf else None, a, n) for i, text in enumerate(pages) for a, n in ranges(text)]


def trim(spans_, pages) -> list:
    """Spans without time indicators or white space at their ends; spans
    left with nothing are dropped."""
    out = []
    for span in spans_:
        page = span.page if span.page is not None else 0
        if page >= len(pages):
            out.append(span)
            continue
        t = u16.u16(pages[page])
        if span.start < 0 or span.end > t.length:
            out.append(span)
            continue
        marks = ranges(pages[page])
        a, b = span.start, span.end
        changed = True
        while changed and a < b:
            changed = False
            while a < b and textfold.is_ws(t.char(a)):
                a += 1
                changed = True
            while b > a and textfold.is_ws(t.char(b - 1)):
                b -= 1
                changed = True
            m = next((m for m in marks if m[0] <= a < m[0] + m[1]), None)
            if m is not None:
                a = min(b, m[0] + m[1])
                changed = True
            m = next((m for m in marks if m[0] < b <= m[0] + m[1]), None)
            if m is not None:
                b = max(a, m[0])
                changed = True
        if b > a:
            out.append(TextSpan(span.page, a, b - a))
    return out


@dataclass
class CodingProgress:
    coded: int = 0
    irrelevant: int = 0
    pending: int = 0

    @property
    def total(self) -> int:
        return self.coded + self.irrelevant + self.pending

    def fraction(self, part: int) -> float:
        return 0.0 if self.total == 0 else part / self.total

    @staticmethod
    def of(project, layer: str, file: str, pages, ignoring=()) -> "CodingProgress":
        """Characters that aren't white space, coded (evidence or protocol
        segment), irrelevant or still to do, in one layer; time indicators
        and ``ignoring`` (speaker headers) left out."""
        from .records import FileKind
        L = project.layer(layer)
        f = project.files.get(file)
        if L is None or f is None:
            return CodingProgress()
        pdf = f.kind is FileKind.PDF
        state = []
        for text in pages:
            row = bytearray()
            for ch in text:
                v = 0 if textfold.is_ws(ch) else 1
                row.append(v)
                if ord(ch) > 0xFFFF:
                    row.append(v)
            state.append(row)

        def page_of(span):
            return (span.page if span.page is not None else -1) if pdf else 0

        def clear(span):
            p = page_of(span)
            if 0 <= p < len(state):
                lo, hi = max(0, span.start), min(len(state[p]), span.end)
                if lo < hi:
                    state[p][lo:hi] = bytes(hi - lo)

        def mark(span, value):
            p = page_of(span)
            if not 0 <= p < len(state):
                return
            row = state[p]
            for i in range(max(0, span.start), min(len(row), span.end)):
                if row[i] != 0 and row[i] < value:
                    row[i] = value
        for span in spans(pages, pdf) + list(ignoring):
            clear(span)
        if L.is_deductive:
            evidence = {e.target for ev in L.apriori_evidence.values() for e in ev}
        else:
            evidence = {e.target for c in L.codes.values() if c.kind is CodeKind.OPEN for e in c.evidence}
        for s in L.selections.get(file, []):
            if s.irrelevant:
                for span in s.spans:
                    mark(span, 2)
            elif s.segment is not None or s.key in evidence:
                for span in s.spans:
                    mark(span, 3)
        result = CodingProgress()
        for row in state:
            result.pending += row.count(1)
            result.irrelevant += row.count(2)
            result.coded += row.count(3)
        return result
