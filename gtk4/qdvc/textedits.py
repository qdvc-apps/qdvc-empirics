"""Changes that follow the full-text itself (TextEdits.swift): correcting a
text file in place, with every layer's selections adjusted; turning PDF
pages for reading; and merging two selections next to each other that are
coded the same way.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import textfold, u16
from .records import RuleError, TextSpan, selection_order


@dataclass
class TextEditImpact:
    moved: int = 0
    resized: int = 0
    emptied: list = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return self.moved == 0 and self.resized == 0 and not self.emptied


def quote(spans, pages) -> str:
    """The text a set of spans covers (pages joined with a blank line)."""
    out = []
    for span in spans:
        page = span.page if span.page is not None else 0
        if page >= len(pages):
            continue
        t = u16.u16(pages[page])
        if span.start < 0 or span.end > t.length:
            continue
        out.append(t.sub(span.start, span.length))
    return "\n\n".join(out)


def joined_memos(a: str, b: str) -> str:
    x, y = textfold.trim(a), textfold.trim(b)
    if not x:
        return b
    if not y or x == y:
        return a
    return a + "\n\n" + b


def trim_outside(span: TextSpan, others) -> TextSpan:
    """``span`` without the parts overlapping ``others`` (where it would be
    split, only its first part is kept)."""
    s = span
    for o in sorted(others, key=TextSpan.sort_key):
        if not o.overlaps(s):
            continue
        if o.start <= s.start:
            s = TextSpan(s.page, o.end, max(0, s.end - o.end))
        else:
            s = TextSpan(s.page, s.start, o.start - s.start)
        if s.length == 0:
            break
    return s


class TextEditsMixin:
    # Editing a full-text in place --------------------------------------------

    def text_edit_impact(self, file: str, start: int, length: int, replacement: str) -> TextEditImpact:
        impact = TextEditImpact()
        n = u16.length(replacement)
        for L in self.layers:
            for s in L.selections.get(file, []):
                spans = [sp.adjusted(start, length, n, not s.irrelevant) for sp in s.spans]
                touched = any(sp.is_touched(start, length) for sp in s.spans)
                if not touched and spans == s.spans:
                    continue
                if all(sp.length == 0 for sp in spans):
                    impact.emptied.append(s.key)
                elif touched:
                    impact.resized += 1
                else:
                    impact.moved += 1
        return impact

    def apply_text_edit(self, file: str, old_text: str, start: int, length: int, replacement: str,
                        fingerprint: str) -> str:
        """Replaces ``start ..< start + length`` (UTF-16) of a text file's text
        and adjusts every layer's selections of the file; returns the new
        text (the caller writes it to the full-text)."""
        f = self.files.get(file)
        if f is None:
            raise RuleError("That file is no longer in the project.")
        if not f.kind.is_text:
            raise RuleError("Only text and Markdown files can be edited.")
        old = u16.u16(old_text)
        if start < 0 or length < 0 or start + length > old.length:
            raise RuleError("That part of the text is no longer there. Select it again.")
        new_text = u16.replace(old_text, start, length, replacement)
        n = u16.length(replacement)
        emptied: list[str] = []
        for L in self.layers:
            lst = L.selections.get(file)
            if lst is None:
                continue
            for s in lst:
                spans = [sp.adjusted(start, length, n, not s.irrelevant) for sp in s.spans]
                if spans == s.spans and not any(sp.is_touched(start, length) for sp in s.spans):
                    continue
                kept = [sp for sp in spans if sp.length > 0]
                if not kept:
                    emptied.append(s.key)
                    continue
                s.spans = TextSpan.normalised(kept)
                if s.quote:
                    s.quote = quote(s.spans, [new_text])
            relevant = [sp for s in lst if not s.irrelevant and s.key not in emptied for sp in s.spans]
            for s in lst:
                if s.irrelevant and s.key not in emptied:
                    trimmed = [t for t in (trim_outside(sp, relevant) for sp in s.spans) if t.length > 0]
                    if not trimmed:
                        emptied.append(s.key)
                    else:
                        s.spans = trimmed
            L.selections[file] = sorted(lst, key=selection_order)
        for key in emptied:
            self.delete_selection(key)
        f.fingerprint = fingerprint
        return new_text

    # Turning PDF pages ------------------------------------------------------

    def rotate_page(self, file: str, page: int, degrees: int) -> None:
        from .records import FileKind
        f = self.files.get(file)
        if f is None or f.kind is not FileKind.PDF or page < 0 or degrees % 90 != 0:
            return
        turned = ((f.rotations.get(page, 0) + degrees) % 360 + 360) % 360
        if turned == 0:
            f.rotations.pop(page, None)
        else:
            f.rotations[page] = turned

    def reset_page_rotation(self, file: str, page: int) -> None:
        f = self.files.get(file)
        if f is not None:
            f.rotations.pop(page, None)

    # Merging selections next to each other ----------------------------------

    def codes_of_selection(self, key: str, li: int) -> set:
        L = self.layers[li]
        if L.is_deductive:
            return set(L.apriori_codes_for(key))
        return {c.key for c in L.codes.values() if c.has_evidence(key)}

    def merge_candidates(self, key: str, pages) -> list:
        loc = self.locate_selection(key)
        if loc is None:
            return []
        li, file, si = loc
        lst = self.layers[li].selections.get(file, [])
        s = lst[si]
        codes = self.codes_of_selection(key, li)
        return [o.key for o in lst
                if o.key != key and o.irrelevant == s.irrelevant and o.segment == s.segment
                and self.codes_of_selection(o.key, li) == codes
                and (self.adjacent(s, o, pages) or self.adjacent(o, s, pages))]

    @staticmethod
    def adjacent(a, b, pages) -> bool:
        if not a.spans or not b.spans:
            return False
        end, start = a.spans[-1], b.spans[0]
        if end.page != start.page or start.start < end.end or a.overlaps(b):
            return False
        page = end.page if end.page is not None else 0
        if page >= len(pages):
            return start.start == end.end
        t = u16.u16(pages[page])
        if start.start > t.length:
            return False
        return textfold.trim(t.sub(end.end, start.start - end.end)) == ""

    def merge_selections(self, first: str, second: str, pages) -> str:
        la, lb = self.locate_selection(first), self.locate_selection(second)
        if la is None or lb is None:
            raise RuleError("That selection no longer exists.")
        li, file, ai = la
        lj, file_b, bi = lb
        if li != lj or file != file_b:
            raise RuleError("Only selections in the same layer and file can be merged.")
        if second not in self.merge_candidates(first, pages):
            raise RuleError("Only selections next to each other (with nothing but white space between them) and "
                            "coded the same way can be merged.")
        L = self.layers[li]
        a, b = L.selections[file][ai], L.selections[file][bi]
        if selection_order(b) < selection_order(a):
            a, b = b, a
        keep, gone = a.key, b.key
        end, start = a.spans[-1], b.spans[0]
        bridge = TextSpan(end.page, end.end, start.start - end.end)
        spans = TextSpan.normalised(list(a.spans) + [bridge] + list(b.spans))
        clashes = [c for c in self.conflicts(L.key, file, spans, a.irrelevant, excluding=keep) if c.key != gone]
        if clashes:
            raise RuleError("The text between them is selected, so they can't be merged into one irrelevant "
                            "selection." if a.irrelevant else
                            "The text between them is marked irrelevant, so they can't be merged.")
        for c in L.codes.values():
            if not (c.has_evidence(gone) or any(gone in x.members for x in c.interrelations)):
                continue
            memo = c.memo(gone)
            for e in c.evidence:
                if e.target == keep:
                    e.memo = joined_memos(e.memo, memo)
                    break
            c.evidence = [e for e in c.evidence if e.target != gone]
            for x in c.interrelations:
                if gone in x.members:
                    members: list[str] = []
                    for m in (keep if m == gone else m for m in x.members):
                        if m not in members:
                            members.append(m)
                    x.members = members
        for apc in L.apriori_codes_for(gone):
            ev = L.apriori_evidence[apc]
            memo = next((e.memo for e in ev if e.target == gone), "")
            for e in ev:
                if e.target == keep:
                    e.memo = joined_memos(e.memo, memo)
                    break
            L.apriori_evidence[apc] = [e for e in ev if e.target != gone]
            if not L.apriori_evidence[apc]:
                del L.apriori_evidence[apc]
        lst = [s for s in L.selections[file] if s.key != gone]
        for s in lst:
            if s.key == keep:
                s.spans = spans
                if not a.irrelevant and (a.quote or b.quote):
                    q = quote(spans, pages)
                    s.quote = q if q else a.quote + b.quote
                break
        L.selections[file] = sorted(lst, key=selection_order)
        return keep
