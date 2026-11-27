"""Conversational turns from speaker header lines (Interlocutors.swift).

A header is a line of one to five words that starts with a letter, has no
sentence punctuation at the end and is at most 48 characters, forgiving the
inconsistencies of real transcripts: "Alice Bob", "John Smith:", "ALICE BOB:",
"JS: Well, I think…", "[00:01:23] Alice Bob:", "**John Smith:**",
"Alice Bob  0:12" (a time after the name, as Otter and Zoom write them),
"Participant 5 (nurse):", "Tom Jones Jr.:", "Facilitator/Note-taker:".
Labels compare without case, extra spaces or the colon. Offsets are UTF-16.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from . import textfold, u16
from .records import TextSpan

MAX_WORDS = 5
MAX_LENGTH = 48

_TIMESTAMP = re.compile(r"[\[\(]?\d{1,2}:\d{2}(:\d{2})?(\.\d+)?[\]\)]?\s*[-–]?")
#: A time after the name, at the end of the line: "Alice Bob  0:12".
_TRAILING_TIME = re.compile(r"\s+[\[\(]?\d{1,2}:\d{2}(:\d{2})?(\.\d+)?[\]\)]?\s*$")
#: Name suffixes that end in a full stop: "Tom Jones Jr."
SUFFIXES = frozenset({"jr.", "sr.", "jnr.", "snr.", "phd.", "md.", "esq."})
#: Lowercase words that can sit inside a name ("Ana de la Cruz").
PARTICLES = frozenset({"de", "del", "della", "der", "den", "di", "da", "dos", "das", "du", "la", "le", "van", "von",
                       "ter", "bin", "binti", "al", "el", "y", "e"})
#: Labels with a colon that aren't people: a label seen only once is never
#: taken for a speaker if it is one of these (one seen twice still is).
NOT_SPEAKERS = frozenset({
    "note", "notes", "nb", "n.b.", "ps", "p.s.", "question", "questions", "answer", "q", "a", "summary", "comment",
    "comments", "topic", "time", "date", "location", "place", "re", "subject", "example", "update", "tip", "warning",
    "important", "edit", "source", "transcript", "recording", "interview", "duration", "participants", "attendees",
    "present", "absent", "agenda", "action", "actions", "title", "author", "project", "context", "background",
    "reminder", "todo", "quote", "definition", "observation", "observations", "memo", "setting", "purpose", "aim",
    "aims", "goal", "goals", "outcome", "outcomes", "result", "results", "conclusion", "conclusions", "total",
    "translation", "original", "link", "url", "email", "phone", "address", "age", "gender", "occupation", "role",
    "yes", "no", "ok", "okay", "well", "so", "and", "but", "right", "sure", "thanks", "um", "uh", "hmm", "oh",
    "yeah", "also", "then", "now", "first", "second", "third", "finally", "however", "anyway", "basically",
    "actually", "like", "please", "hello", "hi", "bye", "sorry"})


@dataclass
class Turn:
    label: str
    speaker: str
    header: TextSpan
    body: TextSpan


@dataclass
class SpeakerCandidate:
    label: str
    speaker: str
    count: int
    with_colon: bool


def normalise(label: str) -> str:
    s = textfold.trim_spaces(label)
    s = textfold.trim_chars(s, "*_:")
    return " ".join(textfold.ws_split(s.lower()))


@dataclass
class _Header:
    label: str
    colon: bool
    inline_start: Optional[int]   # index within the line (code points)
    timed: bool = False           # a time after the name: "Alice Bob  0:12"


def _header(line: str) -> Optional[_Header]:
    # "Alice Bob  0:12" (Otter, Zoom): the name, a time, and the turn below.
    m = _TRAILING_TIME.search(line)
    if m is not None:
        h = _header_at(line[:m.start()])
        if h is not None and h.inline_start is None:
            return _Header(h.label, h.colon, None, True)
    return _header_at(line)


def _header_at(line: str) -> Optional[_Header]:
    n = len(line)
    i = 0
    while i < n and textfold.is_space(line[i]):
        i += 1
    if i < n:
        m = _TIMESTAMP.match(line, i)
        if m is not None:
            i = m.end()
            while i < n and textfold.is_space(line[i]):
                i += 1
    while i < n and line[i] in "*_":
        i += 1
    name_start = i
    colon_at = line.find(":", i)
    if colon_at < 0:
        colon_at = None
    name_end = n if colon_at is None else colon_at
    name = line[name_start:name_end]
    name = _trim_ws_and(name, "*_")
    if not is_name(name):
        return None
    inline = None
    if colon_at is not None:
        # "at 10:30" is a time, not a header ("Speaker 6: 2 things" is one).
        if colon_at + 1 < n and line[colon_at + 1].isdecimal() and name[-1:].isnumeric():
            return None
        k = colon_at + 1
        while k < n and line[k] in "*_":
            k += 1
        while k < n and textfold.is_space(line[k]):
            k += 1
        if k < n:
            inline = k
    return _Header(name, colon_at is not None, inline)


def _trim_ws_and(s: str, chars: str) -> str:
    a, b = 0, len(s)
    while a < b and (textfold.is_space(s[a]) or s[a] in chars):
        a += 1
    while b > a and (textfold.is_space(s[b - 1]) or s[b - 1] in chars):
        b -= 1
    return s[a:b]


def is_name(name: str) -> bool:
    if not name or len(name) > MAX_LENGTH or not name[0].isalpha():
        return False
    words = textfold.ws_split(name)
    if not 1 <= len(words) <= MAX_WORDS:
        return False
    if name[-1] in ".?!,;…\"”'’)":
        # Except a closing bracket ("Participant 5 (nurse)") or a suffix or
        # initial after a name ("Tom Jones Jr.", "John F."): "Dr." or "J."
        # alone is not a name, nor is a sentence.
        bracket = name[-1] == ")" and "(" in name
        stop = name[-1] == "." and len(words) >= 2 and (
            words[-1].lower() in SUFFIXES or (len(words[-1]) == 2 and words[-1][0].isupper()))
        if not (bracket or stop):
            return False
    for w in words:
        if not all(c.isalpha() or c.isnumeric() or c in "'’-.()#/" for c in w):
            return False
    return True


def looks_like_a_person(label: str) -> bool:
    """A label's words are capitalised (or numbers, or name particles after
    the first) and it isn't one of NOT_SPEAKERS: for a label seen only once."""
    words = textfold.ws_split(label)
    if not words or normalise(label) in NOT_SPEAKERS:
        return False
    for i, w in enumerate(words):
        c = w.lstrip("(")[:1]
        if not c:
            return False
        if c.isupper() or c.isdecimal() or (i > 0 and w.lower() in PARTICLES):
            continue
        return False
    return True


def lines(text: str) -> list:
    """(line, start index) for every line, without the newline."""
    out = []
    start = 0
    n = len(text)
    while start <= n:
        end = text.find("\n", start)
        if end < 0:
            end = n
        out.append((text[start:end], start))
        if end >= n:
            break
        start = end + 1
    return out


def candidates(text: str) -> list:
    """Labels that look like speaker headers: seen as a header at least
    twice, or once alone on its line with a colon. A label seen once in a
    header written the way at least two of those are written ("Name: text",
    or "Name  0:12") counts too, if it looks like a person's
    (looks_like_a_person): someone who speaks only once."""
    order: list[str] = []
    found: dict[str, SpeakerCandidate] = {}
    standalone: set = set()
    forms: dict[str, set] = {}
    for line, _ in lines(text):
        h = _header(line)
        if h is None:
            continue
        if not h.colon and h.inline_start is not None:
            continue
        key = normalise(h.label)
        if not key:
            continue
        if key not in found:
            order.append(key)
            found[key] = SpeakerCandidate(h.label, key, 0, False)
            forms[key] = set()
        found[key].count += 1
        if h.colon:
            found[key].with_colon = True
        if h.colon and h.inline_start is None:
            standalone.add(key)
        if h.timed:
            forms[key].add("timed")
        elif h.inline_start is not None:
            forms[key].add("inline")
    confirmed = {k for k in order if found[k].count >= 2 or k in standalone}
    established = {f for f in ("inline", "timed") if sum(1 for k in confirmed if f in forms[k]) >= 2}
    once = {k for k in order if k not in confirmed and forms[k] & established and looks_like_a_person(found[k].label)}
    return [found[k] for k in order if k in confirmed or k in once]


def turns(text: str, speakers: set) -> list:
    """The turns in ``text`` for the given (normalised) speakers, with
    UTF-16 spans."""
    if not speakers:
        return []
    t = u16.u16(text)
    n = len(text)
    heads = []
    for line, start in lines(text):
        h = _header(line)
        if h is None:
            continue
        key = normalise(h.label)
        if key not in speakers:
            continue
        if h.inline_start is not None:
            heads.append((h.label, key, start, start + h.inline_start, start + h.inline_start))
        else:
            heads.append((h.label, key, start, start + len(line), min(n, start + len(line) + 1)))
    result = []
    for i, (label, key, hs, he, body_start) in enumerate(heads):
        end = heads[i + 1][2] if i + 1 < len(heads) else n
        a, b = body_start, end
        while a < b and textfold.is_ws(text[a]):
            a += 1
        while b > a and textfold.is_ws(text[b - 1]):
            b -= 1
        hs16, hl16 = t.span_of(hs, he)
        bs16, bl16 = t.span_of(a, b)
        result.append(Turn(label, key, TextSpan(None, hs16, hl16), TextSpan(None, bs16, bl16)))
    return result


def suggest(label: str, researchers, interviewees) -> Optional[str]:
    """The person a label most likely stands for (full name either way
    round, or a unique first name)."""
    n = normalise(label)
    people = [(r.key, r.first_name, r.last_name) for r in researchers]
    people += [(i.key, i.first_name, i.last_name) for i in interviewees]
    for key, first, last in people:
        if n in (normalise(f"{first} {last}"), normalise(f"{last} {first}"), normalise(f"{last}, {first}")):
            return key
    by_first = [k for k, first, _ in people if first and normalise(first) == n]
    return by_first[0] if len(by_first) == 1 else None


def turn_at(offset: int, ts: list) -> Optional[Turn]:
    lo, hi, found = 0, len(ts) - 1, None
    while lo <= hi:
        mid = (lo + hi) // 2
        if ts[mid].header.start <= offset:
            found = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return None if found is None else ts[found]
