"""What this computer remembers (DeviceStore.swift in the macOS edition):
recent projects, and per project its full-texts folder, who the researcher
is here, the active and hidden layers, the Working Area, quick codes,
reading positions and the last page; plus reading preferences.

Never in the workspace: kept at $XDG_CONFIG_HOME/qdvc-empirics/config.yml
(in the Flatpak, ~/.var/app/qdvc.empirics.gtk4app/config/). Written with the
suite's YAML, so nothing outside the GNOME runtime is needed. Real names are
never written here.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from . import yamlio as Y
from .workspace import atomic_write

DEFAULTS: dict = {
    "recent": [],
    "show_welcome": True,
    "reading_size": 15,
    "reading_font": "serif",        # system | serif | mono
    "margins": "medium",            # narrow | medium | wide
    "line_spacing": 135,            # percent
    "highlight_strength": 28,       # percent
    "show_other_layers": True,
    "show_stripes": True,
    "show_code_names": True,
    "inspector_shown": True,
    "row_lines": 1,                 # 1 to 4: charts' items, some tables' rows
    "chart_widths": {},             # chart page → its columns' widths (0: usual)
    "window_width": 1360,
    "window_height": 860,
    "window_maximized": False,
}

MAX_RECENT = 12

#: Reading column widths for the margin presets (as on macOS, in points,
#: used here as pixels): narrow margins give the widest column.
MARGIN_WIDTHS = {"narrow": 860, "medium": 700, "wide": 580}
MARGIN_LABELS = {"narrow": "Narrow Margins", "medium": "Medium Margins", "wide": "Wide Margins"}
FONT_LABELS = {"system": "System (Cantarell / Adwaita Sans)", "serif": "Serif", "mono": "Monospaced"}


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "qdvc-empirics"


def _to_node(v) -> Y.Node:
    if isinstance(v, bool):
        return Y.flag(v)
    if isinstance(v, int):
        return Y.num(v)
    if isinstance(v, (list, tuple)):
        return Y.Sequence([_to_node(x) for x in v])
    if isinstance(v, dict):
        return Y.mapping([(str(k), _to_node(v[k])) for k in sorted(v, key=str)])
    return Y.s(str(v))


def _from_node(n: Y.Node, like=None):
    if isinstance(n, Y.Mapping):
        return {p.key: _from_node(p.value) for p in n.pairs}
    if isinstance(n, Y.Sequence):
        return [_from_node(x) for x in n.items]
    s = n.string
    if s is None:
        return None
    if isinstance(like, bool):
        return n.bool if n.bool is not None else like
    if isinstance(like, int):
        return n.int if n.int is not None else like
    return s


class Config:
    def __init__(self, path: Optional[Path] = None):
        self.path = path or (config_dir() / "config.yml")
        self._values: dict = {}
        self._dirty = False
        self.load()

    def load(self) -> None:
        self._values = {}
        try:
            doc = Y.parse(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, Y.YAMLError):
            return
        for p in doc.pairs:
            self._values[p.key] = _from_node(p.value, DEFAULTS.get(p.key))

    def get(self, key: str, default=None):
        if key in self._values and self._values[key] is not None:
            return self._values[key]
        return DEFAULTS.get(key) if default is None else default

    def set(self, key: str, value) -> None:
        if self._values.get(key) == value:
            return
        self._values[key] = value
        self.save()

    def save(self) -> None:
        node = Y.mapping([(k, _to_node(self._values[k])) for k in sorted(self._values) if self._values[k] is not None])
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(self.path, Y.emit(node).encode("utf-8"))
        except OSError:
            pass

    # Recent projects ---------------------------------------------------------------

    @property
    def recent(self) -> list:
        """[(path, title)], most recent first."""
        out = []
        for item in self.get("recent") or []:
            if isinstance(item, dict) and item.get("path"):
                out.append((item["path"], item.get("title", "")))
            elif isinstance(item, str) and item:
                out.append((item, ""))
        return out[:MAX_RECENT]

    def add_recent(self, path: str, title: str) -> None:
        rest = [{"path": p, "title": t} for p, t in self.recent if os.path.abspath(p) != os.path.abspath(path)]
        self.set("recent", ([{"path": path, "title": title}] + rest)[:MAX_RECENT])

    def remove_recent(self, path: str) -> None:
        self.set("recent", [{"path": p, "title": t} for p, t in self.recent if p != path])

    def clear_recent(self) -> None:
        self.set("recent", [])

    # Per project ---------------------------------------------------------------------

    def _projects(self) -> dict:
        v = self._values.get("projects")
        if not isinstance(v, dict):
            v = {}
            self._values["projects"] = v
        return v

    def project(self, key: str) -> dict:
        v = self._projects().get(key)
        return v if isinstance(v, dict) else {}

    def pget(self, project: str, name: str, default=None):
        v = self.project(project).get(name)
        return default if v is None else v

    def pset(self, project: str, name: str, value, title: Optional[str] = None) -> None:
        projects = self._projects()
        entry = dict(projects.get(project) or {})
        if title is not None:
            entry["title"] = title
        if value is None or value == [] or value == {} or value == "":
            if name not in entry and title is None:
                return
            entry.pop(name, None)
        else:
            if entry.get(name) == value and title is None:
                return
            entry[name] = value
        projects[project] = entry
        self.save()

    def pstrings(self, project: str, name: str) -> list:
        v = self.pget(project, name, [])
        return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []

    def full_texts(self, project: str) -> Optional[str]:
        v = self.pget(project, "full_texts")
        return v if isinstance(v, str) and v else None

    def researcher(self, project: str) -> Optional[str]:
        v = self.pget(project, "researcher")
        return v if isinstance(v, str) and v else None

    def positions(self, project: str) -> dict:
        v = self.pget(project, "positions", {})
        out = {}
        if isinstance(v, dict):
            for k, x in v.items():
                try:
                    out[k] = int(x)
                except (TypeError, ValueError):
                    pass
        return out

    def quick_codes(self, project: str, layer: str) -> list:
        v = self.pget(project, "quick", {})
        slots = v.get(layer, []) if isinstance(v, dict) else []
        slots = [s if isinstance(s, str) else "" for s in slots] if isinstance(slots, list) else []
        return (slots + [""] * 9)[:9]

    def set_quick_codes(self, project: str, layer: str, slots: list) -> None:
        v = dict(self.pget(project, "quick", {}) or {})
        if any(slots):
            v[layer] = list(slots)
        else:
            v.pop(layer, None)
        self.pset(project, "quick", v)

    def remembered(self) -> list:
        """[(project key, title, full-texts path, researcher)] for Preferences ›
        Privacy."""
        out = []
        for k, v in sorted(self._projects().items()):
            if isinstance(v, dict):
                out.append((k, v.get("title", ""), v.get("full_texts", ""), v.get("researcher", "")))
        return out

    def forget_project(self, project: str) -> None:
        if project in self._projects():
            del self._projects()[project]
            self.save()
