"""The full-texts folder, text normalisation and finding selections again
after a full-text changes (FullTexts.swift, TextEdits.swift).

Full-texts are read; ``FullTexts.write`` is the one write, used only for an
edit to a text file's text the researcher has confirmed (and its undo and
redo). PDFs and consent forms are never written.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import textfold, u16
from .records import FileKind, TextSpan, selection_order
from .textedits import quote
from .workspace import atomic_write


class FullTexts:
    def __init__(self, root):
        self.root = Path(root)

    def path(self, relative: str) -> Path:
        p = self.root
        for part in relative.split("/"):
            if part:
                p = p / part
        return p

    def exists(self, relative: str) -> bool:
        return self.path(relative).exists()

    def data(self, relative: str) -> bytes:
        return self.path(relative).read_bytes()

    def fingerprint(self, relative: str) -> str:
        return fingerprint(self.data(relative))

    def text(self, relative: str) -> str:
        return normalised_text(self.data(relative))

    def relative_path(self, path) -> Optional[str]:
        base = Path(os.path.realpath(self.root)).parts
        full = Path(os.path.realpath(path)).parts
        if len(full) > len(base) and full[:len(base)] == base:
            return "/".join(full[len(base):])
        return None

    def uncatalogued(self, known: set, excluding: set = frozenset()) -> list:
        """Supported files not catalogued yet (recursively, hidden ones
        skipped), in Finder order."""
        found = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for n in filenames:
                if n.startswith("."):
                    continue
                full = os.path.join(dirpath, n)
                if not os.path.isfile(full) or FileKind.for_path(n) is None:
                    continue
                rel = self.relative_path(full)
                if rel is None or rel in known or rel in excluding:
                    continue
                found.append(rel)
        return sorted(found, key=textfold.standard_key)

    def write(self, data: bytes, relative: str) -> None:
        """Writes a full-text (an edited text file), atomically. Only for an
        edit the researcher has confirmed."""
        atomic_write(self.path(relative), data)


def fingerprint(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


# Text normalisation ---------------------------------------------------------------

_HIGH = [0x20AC, 0xFFFD, 0x201A, 0x0192, 0x201E, 0x2026, 0x2020, 0x2021, 0x02C6, 0x2030, 0x0160, 0x2039, 0x0152,
         0xFFFD, 0x017D, 0xFFFD, 0xFFFD, 0x2018, 0x2019, 0x201C, 0x201D, 0x2022, 0x2013, 0x2014, 0x02DC, 0x2122,
         0x0161, 0x203A, 0x0153, 0xFFFD, 0x017E, 0x0178]


def windows1252(data: bytes) -> str:
    return "".join(chr(_HIGH[b - 0x80]) if 0x80 <= b <= 0x9F else chr(b) for b in data)


def _valid_utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8", errors="strict")
        return True
    except UnicodeDecodeError:
        return False


def _decode_utf16(data: bytes) -> str:
    # Foundation's .utf16 reads the byte-order mark and drops it.
    if data[:2] == b"\xff\xfe":
        return data[2:].decode("utf-16-le", errors="replace")
    if data[:2] == b"\xfe\xff":
        return data[2:].decode("utf-16-be", errors="replace")
    return data.decode("utf-16", errors="replace")


def normalised_text(data: bytes) -> str:
    """The text selections point into: UTF-8 (or UTF-16 with a byte-order
    mark, else Windows-1252), no byte-order mark, line endings as \\n."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        s = _decode_utf16(data)
    elif _valid_utf8(data):
        s = data.decode("utf-8")
    else:
        s = windows1252(data)
    if s.startswith("﻿"):
        s = s[1:]
    return s.replace("\r\n", "\n").replace("\r", "\n")


def _encoding_of(data: bytes):
    if data[:2] == b"\xff\xfe":
        return ("utf16le",)
    if data[:2] == b"\xfe\xff":
        return ("utf16be",)
    if _valid_utf8(data):
        return ("utf8", data[:3] == b"\xef\xbb\xbf")
    return ("windows1252",)


def _line_ending(data: bytes, enc) -> str:
    if enc[0] == "utf8":
        raw = data.decode("utf-8")
    elif enc[0] in ("utf16le", "utf16be"):
        raw = _decode_utf16(data)
    else:
        raw = windows1252(data)
    for i, ch in enumerate(raw):
        if ch == "\n":
            return "\n"
        if ch == "\r":
            return "\r\n" if i + 1 < len(raw) and raw[i + 1] == "\n" else "\r"
    return "\n"


def _windows1252_bytes(s: str) -> Optional[bytes]:
    high = {v: 0x80 + i for i, v in enumerate(_HIGH) if v != 0xFFFD}
    out = bytearray()
    for ch in s:
        v = ord(ch)
        if v < 0x80 or 0xA0 <= v <= 0xFF:
            out.append(v)
        elif v in high:
            out.append(high[v])
        else:
            return None
    return bytes(out)


def data_like(text: str, original: bytes) -> tuple:
    """(bytes, changed_encoding): ``text`` written the way ``original`` was
    (encoding, byte-order mark, line endings); a Windows-1252 file whose new
    text it can't hold becomes UTF-8."""
    enc = _encoding_of(original)
    ending = _line_ending(original, enc)
    body = text if ending == "\n" else text.replace("\n", ending)
    if enc[0] == "utf8":
        return ((b"\xef\xbb\xbf" if enc[1] else b"") + body.encode("utf-8"), False)
    if enc[0] == "utf16le":
        return (b"\xff\xfe" + body.encode("utf-16-le"), False)
    if enc[0] == "utf16be":
        return (b"\xfe\xff" + body.encode("utf-16-be"), False)
    d = _windows1252_bytes(body)
    if d is not None:
        return (d, False)
    return (body.encode("utf-8"), True)


# Anchoring -------------------------------------------------------------------------

class SqueezedPages:
    """Pages with white space squeezed, worked out once when needed."""

    def __init__(self, pages):
        self.pages = pages
        self._value = None

    @property
    def value(self):
        if self._value is None:
            self._value = [squeeze(p) for p in self.pages]
        return self._value


def squeeze(text: str):
    """``text`` (as UTF-16 units) with each run of white space as one space,
    and for each unit of the result its UTF-16 offset in ``text``."""
    out: list[str] = []
    origin: list[int] = []
    in_space = False
    pos = 0
    for ch in text:
        width = 2 if ord(ch) > 0xFFFF else 1
        if textfold.is_ws(ch):
            if not in_space:
                out.append(" ")
                origin.append(pos)
            in_space = True
        else:
            out.append(ch)
            origin.append(pos)
            if width == 2:
                origin.append(pos + 1)
            in_space = False
        pos += width
    return "".join(out), origin


def occurrences(needle: str, hay: str) -> list:
    """Every (start, length) of ``needle`` in ``hay``, in UTF-16."""
    if not needle:
        return []
    t = u16.u16(hay)
    nlen = u16.length(needle)
    out = []
    i = hay.find(needle)
    while i >= 0:
        start = t.to_u16(i)
        out.append((start, nlen))
        i = hay.find(needle, i + max(1, len(needle)))
    return out


def _nearest(page_count: int, near: Optional[TextSpan], matches) -> Optional[TextSpan]:
    best = None
    for p in range(page_count):
        for start, length in matches(p):
            page_value = None if page_count == 1 and (near is None or near.page is None) else p
            span = TextSpan(page_value, start, length)
            d = abs((p - (near.page if near and near.page is not None else 0)) * 1_000_000) + \
                abs(start - (near.start if near else 0))
            if best is None or d < best[1]:
                best = (span, d)
    return None if best is None else best[0]


def find(q: str, pages, near: Optional[TextSpan], squeezed: SqueezedPages) -> Optional[TextSpan]:
    """Where ``q`` is in ``pages`` (within one page), nearest ``near``:
    exactly if possible, else ignoring differences in white space."""
    exact = _nearest(len(pages), near, lambda p: occurrences(q, pages[p]))
    if exact is not None:
        return exact
    needle = textfold.trim(squeeze(q)[0])
    if not needle:
        return None
    hays = squeezed.value

    def matches(p):
        text, origin = hays[p]
        out = []
        for start, length in occurrences(needle, text):
            a = origin[start]
            b = origin[start + length - 1] + 1
            out.append((a, b - a))
        return out
    return _nearest(len(pages), near, matches)


@dataclass
class _Current:
    fits: bool
    text: str


def _current(spans, pages) -> _Current:
    ok = True
    for s in spans:
        p = s.page if s.page is not None else 0
        if p >= len(pages) or s.end > u16.length(pages[p]):
            ok = False
    return _Current(ok, quote(spans, pages) if ok else "")


def locate(selection, pages, squeezed: Optional[SqueezedPages] = None):
    """("unchanged",), ("moved", [spans]) or ("lost",)."""
    squeezed = squeezed or SqueezedPages(pages)
    cur = _current(selection.spans, pages)
    q = selection.quote
    if not q:
        return ("unchanged",) if cur.fits else ("lost",)
    if cur.fits and cur.text == q:
        return ("unchanged",)
    span = find(q, pages, selection.first, squeezed)
    if span is not None:
        return ("moved", [span])
    return ("lost",)


def reanchor(project, file: str, pages) -> tuple:
    """Checks every selection of ``file`` in every layer against the file's
    text, moving those that moved: (moved count, lost keys)."""
    moved = 0
    lost: list[str] = []
    squeezed = SqueezedPages(pages)
    for L in project.layers:
        lst = L.selections.get(file)
        if lst is None:
            continue
        for s in lst:
            r = locate(s, pages, squeezed)
            if r[0] == "moved":
                s.spans = r[1]
                if s.quote:
                    s.quote = quote(r[1], pages)
                moved += 1
            elif r[0] == "lost":
                lost.append(s.key)
        L.selections[file] = sorted(lst, key=selection_order)
    return moved, lost


# Checking a new version before using it ---------------------------------------------

@dataclass
class Check:
    selection: str
    layer: str
    file: str
    quote: str
    irrelevant: bool
    #: ("unchanged",), ("moved", spans, quote), ("unverified",) or ("lost",)
    fate: tuple


def fate(spans, q: str, pages, squeezed: Optional[SqueezedPages] = None) -> tuple:
    squeezed = squeezed or SqueezedPages(pages)
    cur = _current(spans, pages)
    if not q:
        return ("unverified",) if cur.fits else ("lost",)
    if cur.fits and cur.text == q:
        return ("unchanged",)
    span = find(q, pages, spans[0] if spans else None, squeezed)
    if span is not None:
        return ("moved", [span], quote([span], pages))
    return ("lost",)


def check(project, file: str, new_pages, old_pages) -> list:
    result = []
    squeezed = SqueezedPages(new_pages)
    for L in project.layers:
        for s in L.selections.get(file, []):
            q = s.quote
            if not q and old_pages is not None:
                old = _current(s.spans, old_pages)
                if old.fits:
                    q = old.text
            result.append(Check(s.key, L.key, file, q, s.irrelevant, fate(s.spans, q, new_pages, squeezed)))
    return result


def apply_checks(checks, project, delete_lost: bool) -> None:
    files = set()
    for c in checks:
        files.add(c.file)
        if c.fate[0] == "moved":
            loc = project.locate_selection(c.selection)
            if loc is None:
                continue
            li, file, si = loc
            s = project.layers[li].selections[file][si]
            s.spans = list(c.fate[1])
            if project.settings.store_quotes and not s.irrelevant:
                s.quote = c.fate[2]
        elif c.fate[0] == "lost" and delete_lost:
            project.delete_selection(c.selection)
    for L in project.layers:
        for file in files:
            if file in L.selections:
                L.selections[file].sort(key=selection_order)
