"""A small CSV reader and writer, and real names from mapping files kept in
the full-texts folder (RealNames.swift). The workspace only ever holds
pseudonyms; real names are read into memory and never written anywhere.

    key,pseudonym,real_first_name,real_last_name
    i-05a17400,John Smith,Jonathan,Realname
"""

from __future__ import annotations

from . import textfold
from .interlocutors import normalise


class MappingProblem(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def parse_csv(text: str) -> list:
    rows: list[list[str]] = []
    row: list[str] = []
    field: list[str] = []
    quoted = False
    if text.startswith("﻿"):
        text = text[1:]
    # Swift iterates Characters, so "\r\n" is one: treat it as one break.
    chars = text.replace("\r\n", "\n") + "\n"
    i = 0
    n = len(chars)
    while i < n:
        c = chars[i]
        if quoted:
            if c == '"':
                if i + 1 < n and chars[i + 1] == '"':
                    field.append('"')
                    i += 1
                else:
                    quoted = False
            else:
                field.append(c)
        elif c == '"' and not field:
            quoted = True
        elif c == ",":
            row.append("".join(field))
            field = []
        elif c in "\n\r":
            row.append("".join(field))
            field = []
            if not (len(row) == 1 and row[0] == ""):
                rows.append(row)
            row = []
        else:
            field.append(c)
        i += 1
    return rows


def csv_field(s: str) -> str:
    if any(c in s for c in ',"\n\r'):
        return '"' + s.replace('"', '""') + '"'
    return s


def csv_line(fields) -> str:
    return ",".join(csv_field(f) for f in fields)


def read(text: str, people) -> dict:
    """Real names by person key; ``people`` is [(key, pseudonym)]."""
    rows = parse_csv(text)
    if not rows:
        return {}
    header = rows[0]

    def column(names):
        for i, h in enumerate(header):
            n = textfold.trim_spaces(h).lower().replace(" ", "_")
            if n in names:
                return i
        return None
    key_col = column(["key"])
    pseudo_col = column(["pseudonym", "pseudonym_name", "name"])
    first_col = column(["real_first_name", "real_first", "first_name", "first"])
    last_col = column(["real_last_name", "real_last", "last_name", "last"])
    full_col = column(["real_name", "real"])
    if key_col is None and pseudo_col is None:
        raise MappingProblem("The mapping file needs a “key” or a “pseudonym” column.")
    if full_col is None and first_col is None and last_col is None:
        raise MappingProblem("The mapping file needs “real_first_name” and “real_last_name” columns (or a "
                             "“real_name” column).")
    by_pseudonym: dict = {}
    for k, pseudonym in people:
        by_pseudonym.setdefault(normalise(pseudonym), k)
    result: dict = {}
    for row in rows[1:]:
        def value(c):
            if c is None or c >= len(row):
                return ""
            return textfold.trim(row[c])
        key = value(key_col)
        if not key:
            key = by_pseudonym.get(normalise(value(pseudo_col)), "")
        if not key:
            continue
        name = value(full_col)
        if not name:
            name = " ".join(x for x in (value(first_col), value(last_col)) if x)
        if name:
            result[key] = name
    return result


def template(people) -> str:
    lines = [csv_line(["key", "pseudonym", "real_first_name", "real_last_name"])]
    for k, pseudonym in people:
        lines.append(csv_line([k, pseudonym, "", ""]))
    return "\n".join(lines) + "\n"
