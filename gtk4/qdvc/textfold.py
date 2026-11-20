"""Comparing and trimming text the way Foundation does in the macOS edition.

- ``standard_key``: Finder-like order (``localizedStandardCompare``):
  ignoring case and accents, numbers compared by value.
- ``same_name``: equal ignoring case and accents (``compare(_:options:
  [.caseInsensitive, .diacriticInsensitive])``).
- ``is_ws``, ``trim``: ``CharacterSet.whitespacesAndNewlines`` (Unicode
  separators, tab, line feed to carriage return, next line), which is not
  quite ``str.isspace``.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

_NEWLINES = "\n\x0b\x0c\r\x85"


def is_ws(ch: str) -> bool:
    """White space or a newline (``CharacterSet.whitespacesAndNewlines``)."""
    if ch == " " or ch == "\t" or ch in _NEWLINES:
        return True
    return ord(ch) > 0x7F and unicodedata.category(ch) in ("Zs", "Zl", "Zp")


def is_space(ch: str) -> bool:
    """White space without newlines (``CharacterSet.whitespaces``)."""
    if ch == " " or ch == "\t":
        return True
    return ord(ch) > 0x7F and unicodedata.category(ch) == "Zs"


def trim(s: str) -> str:
    """``s`` without white space and newlines at either end."""
    a, b = 0, len(s)
    while a < b and is_ws(s[a]):
        a += 1
    while b > a and is_ws(s[b - 1]):
        b -= 1
    return s[a:b]


def trim_spaces(s: str) -> str:
    """``s`` without spaces and tabs at either end (``.whitespaces``)."""
    a, b = 0, len(s)
    while a < b and is_space(s[a]):
        a += 1
    while b > a and is_space(s[b - 1]):
        b -= 1
    return s[a:b]


def trim_chars(s: str, chars: str) -> str:
    a, b = 0, len(s)
    while a < b and s[a] in chars:
        a += 1
    while b > a and s[b - 1] in chars:
        b -= 1
    return s[a:b]


def ws_split(s: str) -> list[str]:
    """Words separated by white space (``split(whereSeparator: isWhitespace)``)."""
    out: list[str] = []
    cur: list[str] = []
    for ch in s:
        if is_ws(ch):
            if cur:
                out.append("".join(cur))
                cur = []
        else:
            cur.append(ch)
    if cur:
        out.append("".join(cur))
    return out


@lru_cache(maxsize=65536)
def fold_chars(s: str) -> str:
    """Lower case, without accents (spaces kept as they are)."""
    if s.isascii():
        return s.lower()
    decomposed = unicodedata.normalize("NFKD", s)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return unicodedata.normalize("NFC", stripped).casefold()


def fold(s: str) -> str:
    """Folded, with runs of white space as one space."""
    return fold_chars(" ".join(s.split()))


_NUM = re.compile(r"(\d+)")


@lru_cache(maxsize=65536)
def standard_key(s: str) -> tuple:
    """Sort key for Finder-like order (``localizedStandardCompare``)."""
    parts = []
    for p in _NUM.split(fold_chars(s)):
        if p == "":
            continue
        if p.isdigit():
            parts.append((0, int(p), ""))
        else:
            parts.append((1, 0, p))
    return tuple(parts)


def standard_less(a: str, b: str) -> bool:
    return standard_key(a) < standard_key(b)


def same_name(a: str, b: str) -> bool:
    """Equal ignoring case and accents."""
    return fold_chars(a) == fold_chars(b)


def contains_ci(haystack: str, needle: str) -> bool:
    """``localizedCaseInsensitiveContains``."""
    return fold_chars(needle) in fold_chars(haystack)


def by_title(items, title, key=lambda x: x):
    """Items sorted by title in Finder order, ties by key."""
    return sorted(items, key=lambda x: (standard_key(title(x)), key(x)))
