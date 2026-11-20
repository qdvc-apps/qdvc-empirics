"""UTF-16 offsets into Python strings.

Selections in the workspace count UTF-16 code units (the units of
NSString in the macOS edition), while Python strings count code points.
They differ only for characters outside the Basic Multilingual Plane
(most emoji, some rare scripts), so for almost every text the two are the
same and nothing is built; otherwise a table maps one to the other.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from functools import lru_cache

_ASTRAL = re.compile("[\U00010000-\U0010FFFF]")


class U16:
    """A string with conversions between UTF-16 offsets and indices."""

    __slots__ = ("text", "length", "_starts")

    def __init__(self, text: str):
        self.text = text
        astral = [m.start() for m in _ASTRAL.finditer(text)]
        if not astral:
            self._starts = None
            self.length = len(text)
        else:
            # Index i of each astral character; it takes two units.
            self._starts = astral
            self.length = len(text) + len(astral)

    @property
    def simple(self) -> bool:
        return self._starts is None

    def to_index(self, u: int) -> int:
        """The string index at UTF-16 offset ``u`` (inside a surrogate pair,
        the character it belongs to)."""
        if self._starts is None:
            return u
        # Each astral character before index i adds one unit; find i such
        # that i + (astral chars before i) == u.
        lo, hi = 0, len(self.text)
        while lo < hi:
            mid = (lo + hi) // 2
            if mid + bisect_right(self._starts, mid - 1) < u:
                lo = mid + 1
            else:
                hi = mid
        if lo > 0 and lo + bisect_right(self._starts, lo - 1) > u:
            return lo - 1
        return lo

    def to_u16(self, i: int) -> int:
        """The UTF-16 offset of string index ``i``."""
        if self._starts is None:
            return i
        return i + bisect_right(self._starts, i - 1)

    def sub(self, start: int, length: int) -> str:
        """The text at UTF-16 ``start ..< start + length``."""
        if self._starts is None:
            return self.text[start:start + length]
        return self.text[self.to_index(start):self.to_index(start + length)]

    def char(self, u: int) -> str:
        """The character at UTF-16 offset ``u``."""
        return self.text[self.to_index(u)]

    def find(self, needle: str, start_u: int = 0) -> int:
        """UTF-16 offset of the first ``needle`` at or after ``start_u``, or -1."""
        i = self.text.find(needle, self.to_index(start_u))
        return -1 if i < 0 else self.to_u16(i)

    def span_of(self, i: int, j: int) -> tuple[int, int]:
        """(start, length) in UTF-16 for string indices ``i ..< j``."""
        a = self.to_u16(i)
        return a, self.to_u16(j) - a


@lru_cache(maxsize=64)
def u16(text: str) -> U16:
    return U16(text)


def length(text: str) -> int:
    """Length in UTF-16 units."""
    return u16(text).length if len(text) > 64 else len(text) + len(_ASTRAL.findall(text))


def sub(text: str, start: int, count: int) -> str:
    return u16(text).sub(start, count)


def replace(text: str, start: int, count: int, replacement: str) -> str:
    t = u16(text)
    return text[:t.to_index(start)] + replacement + text[t.to_index(start + count):]
