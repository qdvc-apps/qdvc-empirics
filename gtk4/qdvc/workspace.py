"""A project's workspace folder (Workspace.swift, docs/FILE_FORMAT.md):
loading (with repairs and notes), saving only the parts that changed, and
noticing changes made outside the app.

Parts are tuples: ("project",), ("file", k), ("protocol", k),
("apriori_code", k), ("attribute_sheet", k), ("response", ResponseID),
("layer", k), ("selections", layer, file), ("code", layer, code),
("apriori_evidence", layer, code), ("framework", layer, row),
("researchers",), ("interviewees",), ("speakers", file).
"""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import encoding as E
from . import yamlio as Y
from .model import MAIN_DEDUCTIVE, MAIN_INDUCTIVE, Project
from .records import CodeKind, CodingLayer, Keys, LayerKind, ResponseID, selection_order

FORMAT_VERSION = E.FORMAT_VERSION
APP_NAME = E.APP_NAME
PROJECT_FILE = "project.yml"
FILES = "files"
PROTOCOLS = "protocols"
APRIORI_CODES = "apriori-codes"
ATTRIBUTE_SHEETS = "attribute-sheets"
RESPONSES = "attribute-responses"
LAYERS = "layers"
PEOPLE = "people"
RESEARCHERS_FILE = "people/researchers.yml"
INTERVIEWEES_FILE = "people/interviewees.yml"
INTERLOCUTORS = "interlocutors"

RESEARCHERS_COMMENT = "# First and last names are pseudonyms. Real names, if mapped, stay in the full-texts folder.\n"
INTERVIEWEES_COMMENT = ("# First and last names are pseudonyms. Real names (if mapped) and consent forms stay in "
                        "the full-texts folder.\n")


class WorkspaceError(Exception):
    def __init__(self, file: str, message: str):
        super().__init__(f"{file}: {message}")
        self.file = file
        self.message = message


@dataclass
class LoadedWorkspace:
    project: Project
    notes: list


def is_workspace(folder) -> bool:
    return (Path(folder) / PROJECT_FILE).is_file()


def summary(folder):
    """(title, key) of a workspace, read cheaply, or None."""
    try:
        node = Y.parse((Path(folder) / PROJECT_FILE).read_text(encoding="utf-8"))
    except Exception:
        return None
    return (E._s(node, "title"), E._s(node, "key"))


def is_empty_folder(folder) -> bool:
    try:
        return all(n.startswith(".") for n in os.listdir(folder))
    except OSError:
        return False


# Paths ---------------------------------------------------------------------------------

def path_of(part: tuple) -> str:
    kind = part[0]
    if kind == "project":
        return PROJECT_FILE
    if kind == "file":
        return f"{FILES}/{part[1]}.yml"
    if kind == "protocol":
        return f"{PROTOCOLS}/{part[1]}.yml"
    if kind == "apriori_code":
        return f"{APRIORI_CODES}/{part[1]}.yml"
    if kind == "attribute_sheet":
        return f"{ATTRIBUTE_SHEETS}/{part[1]}.yml"
    if kind == "response":
        return part[1].path
    if kind == "layer":
        return f"{LAYERS}/{part[1]}/layer.yml"
    if kind == "selections":
        return f"{LAYERS}/{part[1]}/selections/{part[2]}.yml"
    if kind == "code":
        return f"{LAYERS}/{part[1]}/codes/{part[2]}.yml"
    if kind == "apriori_evidence":
        return f"{LAYERS}/{part[1]}/apriori/{part[2]}.yml"
    if kind == "framework":
        return f"{LAYERS}/{part[1]}/framework/{part[2]}.yml"
    if kind == "researchers":
        return RESEARCHERS_FILE
    if kind == "interviewees":
        return INTERVIEWEES_FILE
    if kind == "speakers":
        return f"{INTERLOCUTORS}/{part[1]}.yml"
    raise ValueError(part)


# Creating ------------------------------------------------------------------------------

def create(folder, project: Project) -> None:
    Path(folder).mkdir(parents=True, exist_ok=True)
    save(project, all_parts(project), folder)


def all_parts(p: Project) -> set:
    parts = {("project",), ("researchers",), ("interviewees",)}
    parts.update(("file", k) for k in p.files)
    parts.update(("protocol", k) for k in p.protocols)
    parts.update(("apriori_code", k) for k in p.apriori_codes)
    parts.update(("attribute_sheet", k) for k in p.attribute_sheets)
    parts.update(("response", k) for k in p.responses)
    parts.update(("speakers", k) for k in p.speaker_maps)
    for l in p.layers:
        parts.add(("layer", l.key))
        for f in set(l.selections) | set(l.protocols):
            parts.add(("selections", l.key, f))
        parts.update(("code", l.key, c) for c in l.codes)
        parts.update(("apriori_evidence", l.key, c) for c in l.apriori_evidence)
        parts.update(("framework", l.key, r) for r in l.framework)
    return parts


def changed_parts(old: Project, new: Project) -> set:
    """The parts that differ between two versions: what to write."""
    parts: set = set()
    if old.settings != new.settings or [l.key for l in old.layers] != [l.key for l in new.layers]:
        parts.add(("project",))
    if old.researchers != new.researchers:
        parts.add(("researchers",))
    if old.interviewees != new.interviewees:
        parts.add(("interviewees",))

    def diff(a: dict, b: dict, make):
        if a is b:
            return
        for k in set(a) | set(b):
            x, y = a.get(k), b.get(k)
            if x is y:
                continue
            if x != y:
                parts.add(make(k))
    diff(old.files, new.files, lambda k: ("file", k))
    diff(old.protocols, new.protocols, lambda k: ("protocol", k))
    diff(old.apriori_codes, new.apriori_codes, lambda k: ("apriori_code", k))
    diff(old.attribute_sheets, new.attribute_sheets, lambda k: ("attribute_sheet", k))
    diff(old.responses, new.responses, lambda k: ("response", k))
    diff(old.speaker_maps, new.speaker_maps, lambda k: ("speakers", k))
    old_layers = {}
    for l in old.layers:
        old_layers.setdefault(l.key, l)
    new_layers = {}
    for l in new.layers:
        new_layers.setdefault(l.key, l)
    for k in set(old_layers) | set(new_layers):
        a, b = old_layers.get(k), new_layers.get(k)
        if a is b or a == b:
            continue
        if (a.meta if a else None) != (b.meta if b else None):
            parts.add(("layer", k))
        empty: dict = {}
        diff(a.selections if a else empty, b.selections if b else empty, lambda f, k=k: ("selections", k, f))
        diff(a.protocols if a else empty, b.protocols if b else empty, lambda f, k=k: ("selections", k, f))
        diff(a.codes if a else empty, b.codes if b else empty, lambda c, k=k: ("code", k, c))
        diff(a.apriori_evidence if a else empty, b.apriori_evidence if b else empty,
             lambda c, k=k: ("apriori_evidence", k, c))
        diff(a.framework if a else empty, b.framework if b else empty, lambda r, k=k: ("framework", k, r))
    return parts


# Loading -------------------------------------------------------------------------------

def _yaml_files(folder: Path) -> list:
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted(n for n in names if n.endswith(".yml") and not n.startswith("."))


def read_yaml(root: Path, relative: str, required: bool) -> Y.Node:
    path = root / relative
    if not path.exists():
        if required:
            raise WorkspaceError(relative, "missing")
        return Y.Mapping([])
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise WorkspaceError(relative, "can't be read as UTF-8 text")
    if "\n<<<<<<< " in text or text.startswith("<<<<<<< "):
        raise WorkspaceError(relative, "has unresolved Git merge conflict markers (<<<<<<<); resolve them, "
                                       "then reopen")
    try:
        node = Y.parse(text)
    except Y.YAMLError as e:
        raise WorkspaceError(relative, str(e))
    if node.is_null:
        return Y.Mapping([])
    return node


def load(folder) -> LoadedWorkspace:
    root = Path(folder)
    notes: list[str] = []
    project_node = read_yaml(root, PROJECT_FILE, True)
    fmt = project_node.get("format")
    fmt = fmt.int if fmt is not None else None
    if fmt is not None and fmt > FORMAT_VERSION:
        raise WorkspaceError(PROJECT_FILE, f"written by a newer version of the app (format {fmt}); update the app "
                                           "to open it")
    project = Project(settings=E.decode_settings(project_node))

    for name in _yaml_files(root / FILES):
        node = read_yaml(root, f"{FILES}/{name}", True)
        f = E.decode_file(name[:-4], node)
        if f is not None:
            project.files[f.key] = f
        else:
            notes.append(f"{FILES}/{name} has no path; it was skipped.")
    for name in _yaml_files(root / PROTOCOLS):
        pr = E.decode_protocol(name[:-4], read_yaml(root, f"{PROTOCOLS}/{name}", True))
        project.protocols[pr.key] = pr
    for name in _yaml_files(root / APRIORI_CODES):
        c = E.decode_apriori_code(name[:-4], read_yaml(root, f"{APRIORI_CODES}/{name}", True))
        project.apriori_codes[c.key] = c
    for name in _yaml_files(root / ATTRIBUTE_SHEETS):
        a = E.decode_attribute_sheet(name[:-4], read_yaml(root, f"{ATTRIBUTE_SHEETS}/{name}", True))
        project.attribute_sheets[a.key] = a

    responses = root / RESPONSES
    try:
        folders = sorted(n for n in os.listdir(responses) if not n.startswith("."))
    except OSError:
        folders = []
    for folder_name in folders:
        for name in _yaml_files(responses / folder_name):
            rel = f"{RESPONSES}/{folder_name}/{name}"
            node = read_yaml(root, rel, True)
            parts = name[:-4].split("--")
            rid = ResponseID(folder_name, parts[0], parts[1] if len(parts) > 1 else "")
            project.responses[rid] = E.decode_response(rid, node)

    layers_dir = root / LAYERS
    listed = project_node.get("layers")
    layer_keys = list(listed.strings) if listed is not None else []
    try:
        on_disk = sorted(n for n in os.listdir(layers_dir) if not n.startswith("."))
    except OSError:
        on_disk = []
    for k in on_disk:
        if k not in layer_keys:
            layer_keys.append(k)
            notes.append(f"Layer folder {k} wasn't listed in {PROJECT_FILE}; it was added at the end.")
    seen: set = set()
    for lk in layer_keys:
        if lk in seen:
            continue
        seen.add(lk)
        if not (layers_dir / lk).is_dir():
            notes.append(f"{PROJECT_FILE} lists layer {lk}, which has no folder; it was dropped.")
            continue
        meta = read_yaml(root, f"{LAYERS}/{lk}/layer.yml", False)
        layer = CodingLayer(key=lk, kind=E._enum(LayerKind, E._str(meta.get("kind")), LayerKind.INDUCTIVE),
                            name=E._s(meta, "name", "Layer") if E._str(meta.get("name")) is not None else "Layer",
                            description=E._s(meta, "description"), researcher=E._s(meta, "researcher"))
        for name in _yaml_files(layers_dir / lk / "selections"):
            fk = name[:-4]
            node = read_yaml(root, f"{LAYERS}/{lk}/selections/{name}", True)
            lst = E.decode_selections(fk, node)
            if lst:
                layer.selections[fk] = sorted(lst, key=selection_order)
            pr = E._str(node.get("protocol"))
            if pr:
                layer.protocols[fk] = pr
        for name in _yaml_files(layers_dir / lk / "codes"):
            code = E.decode_code(name[:-4], read_yaml(root, f"{LAYERS}/{lk}/codes/{name}", True))
            layer.codes[code.key] = code
        for name in _yaml_files(layers_dir / lk / "apriori"):
            ev = E.decode_apriori_evidence(read_yaml(root, f"{LAYERS}/{lk}/apriori/{name}", True))
            if ev:
                layer.apriori_evidence[name[:-4]] = ev
        for name in _yaml_files(layers_dir / lk / "framework"):
            cells = E.decode_framework_row(read_yaml(root, f"{LAYERS}/{lk}/framework/{name}", True))
            if cells:
                layer.framework[name[:-4]] = cells
        project.layers.append(layer)

    rn = read_yaml(root, RESEARCHERS_FILE, False).get("researchers")
    project.researchers = [r for r in (E.decode_researcher(x) for x in (rn.items if rn is not None else []))
                           if r is not None]
    inn = read_yaml(root, INTERVIEWEES_FILE, False).get("interviewees")
    project.interviewees = [i for i in (E.decode_interviewee(x) for x in (inn.items if inn is not None else []))
                            if i is not None]
    for name in _yaml_files(root / INTERLOCUTORS):
        fk = name[:-4]
        project.speaker_maps[fk] = E.decode_speakers(fk, read_yaml(root, f"{INTERLOCUTORS}/{name}", True))

    notes.extend(repair(project))
    return LoadedWorkspace(project, notes)


def repair(p: Project) -> list:
    """Fixes what a merge or hand edit can break, in memory, saying what."""
    notes: list[str] = []
    seen: set = set()
    for L in p.layers:
        for fk in list(L.selections):
            lst = L.selections[fk]
            kept = []
            for s in lst:
                if s.key not in seen:
                    seen.add(s.key)
                    kept.append(s)
            if len(kept) != len(lst):
                notes.append(f"Some selections in {L.name} also exist in another layer; only the first copy is shown.")
                L.selections[fk] = kept
        for ck in sorted(L.codes):
            if ck in seen:
                notes.append(f"Code {L.codes[ck].name} exists in more than one layer; only the first copy is shown.")
                del L.codes[ck]
            else:
                seen.add(ck)
    for L in p.layers:
        for c in L.codes.values():
            def valid(e, c=c, L=L):
                if c.kind is CodeKind.OPEN:
                    s = L.selection(e.target)
                    return s is not None and not s.irrelevant
                return e.target in L.codes
            kept = [e for e in c.evidence if valid(e)]
            if len(kept) != len(c.evidence):
                notes.append(f"{c.name} listed evidence that isn't in its layer (or is irrelevant); it is ignored.")
                c.evidence = kept
    notes.extend(repair_kinds(p))
    return notes


def repair_kinds(p: Project) -> list:
    notes: list[str] = []
    for L in p.layers:
        name = L.name
        if L.is_deductive:
            if L.codes:
                notes.append(f"{name} is deductive but had open or theorising codes; they are ignored.")
                L.codes = {}
            for file in [f for f, pr in L.protocols.items() if pr not in p.protocols]:
                notes.append(f"{name} gave a file a protocol that doesn't exist; it is ignored.")
                del L.protocols[file]
            for file in list(L.selections):
                lst = L.selections[file]
                fixed = [s.clone() for s in lst]
                for s in fixed:
                    if s.segment is None:
                        continue
                    found = p.protocol_item(s.segment.item)
                    owner = found[0] if found else None
                    if s.irrelevant or owner is None:
                        s.segment = None
                    elif file in L.protocols:
                        if L.protocols[file] != owner:
                            s.segment = None
                    else:
                        L.protocols[file] = owner
                if fixed != lst:
                    notes.append(f"Some protocol segments in {name} don't belong to their file's protocol; they are "
                                 "plain selections now.")
                    L.selections[file] = fixed
            for apc in list(L.apriori_evidence):
                evidence = L.apriori_evidence[apc]
                if apc not in p.apriori_codes:
                    notes.append(f"{name} has evidence for an a priori code that doesn't exist; it is ignored.")
                    del L.apriori_evidence[apc]
                    continue

                def ok(e):
                    s = L.selection(e.target)
                    return s is not None and not s.irrelevant and s.segment is None
                kept = [e for e in evidence if ok(e)]
                if len(kept) != len(evidence):
                    notes.append(f"{p.apriori_codes[apc].name} listed evidence in {name} that isn't there (or is "
                                 "irrelevant, or a protocol segment); it is ignored.")
                    if kept:
                        L.apriori_evidence[apc] = kept
                    else:
                        del L.apriori_evidence[apc]
        else:
            if L.apriori_evidence or L.protocols or L.framework:
                notes.append(f"{name} is inductive but had a priori code evidence, protocols or Framework Matrix "
                             "summaries; they are ignored.")
                L.apriori_evidence, L.protocols, L.framework = {}, {}, {}
            for file, lst in L.selections.items():
                if any(s.segment is not None for s in lst):
                    notes.append(f"{name} is inductive but had protocol segments; they are plain selections now.")
                    for s in lst:
                        s.segment = None
            for c in L.codes.values():
                kept = [l for l in c.links if l.apriori_code in p.apriori_codes]
                if len(kept) != len(c.links):
                    notes.append(f"{c.name} linked to a priori codes that don't exist; those links are ignored.")
                    c.links = kept
    if not any(l.is_deductive for l in p.layers):
        key = p.new_key(Keys.layer)
        p.layers.insert(0, CodingLayer(key, LayerKind.DEDUCTIVE, MAIN_DEDUCTIVE))
        notes.append(f"The project had no deductive layer, so {MAIN_DEDUCTIVE} was added.")
    if not any(l.is_inductive for l in p.layers):
        key = p.new_key(Keys.layer)
        p.layers.append(CodingLayer(key, LayerKind.INDUCTIVE, MAIN_INDUCTIVE))
        notes.append(f"The project had no inductive layer, so {MAIN_INDUCTIVE} was added.")
    return notes


# Saving --------------------------------------------------------------------------------

def render(p: Project, part: tuple, layers: dict):
    """The text of a part, or None if it shouldn't exist (or "skip" if its
    layer is gone)."""
    kind = part[0]
    if kind == "project":
        return Y.emit(E.encode_settings(p))
    if kind == "file":
        f = p.files.get(part[1])
        return None if f is None else Y.emit(E.encode_file(f))
    if kind == "protocol":
        pr = p.protocols.get(part[1])
        return None if pr is None else Y.emit(E.encode_protocol(pr))
    if kind == "apriori_code":
        c = p.apriori_codes.get(part[1])
        return None if c is None else Y.emit(E.encode_apriori_code(c))
    if kind == "attribute_sheet":
        a = p.attribute_sheets.get(part[1])
        return None if a is None else Y.emit(E.encode_attribute_sheet(a))
    if kind == "response":
        r = p.responses.get(part[1])
        return None if r is None else Y.emit(E.encode_response(r, p.attribute_sheets.get(part[1].attribute_sheet)))
    if kind == "researchers":
        if not p.researchers:
            return None
        return RESEARCHERS_COMMENT + Y.emit(Y.mapping([("researchers", Y.Sequence(
            [E.encode_researcher(r) for r in p.researchers]))]))
    if kind == "interviewees":
        if not p.interviewees:
            return None
        return INTERVIEWEES_COMMENT + Y.emit(Y.mapping([("interviewees", Y.Sequence(
            [E.encode_interviewee(i) for i in p.interviewees]))]))
    if kind == "speakers":
        m = p.speaker_maps.get(part[1])
        return None if m is None or m.is_empty else Y.emit(E.encode_speakers(m))
    layer = layers.get(part[1])
    if layer is None:
        return "skip"
    if kind == "layer":
        return Y.emit(E.encode_layer(layer))
    if kind == "selections":
        lst = layer.selections.get(part[2], [])
        pr = layer.protocols.get(part[2])
        return None if not lst and pr is None else Y.emit(E.encode_selections(part[2], lst, pr))
    if kind == "code":
        c = layer.codes.get(part[2])
        return None if c is None else Y.emit(E.encode_code(c))
    if kind == "apriori_evidence":
        ev = layer.apriori_evidence.get(part[2])
        return None if not ev else Y.emit(E.encode_apriori_evidence(part[2], ev))
    if kind == "framework":
        cells = layer.framework.get(part[2])
        return None if not cells else Y.emit(E.encode_framework_row(part[2], cells))
    raise ValueError(part)


def save(p: Project, parts, folder) -> None:
    """Writes the given parts, deleting the files of parts that no longer
    exist; files whose content is unchanged are not rewritten."""
    root = Path(folder)
    layers: dict = {}
    for l in p.layers:
        layers.setdefault(l.key, l)
    for part in parts:
        if part[0] == "layer" and part[1] not in layers:
            d = root / LAYERS / part[1]
            if d.exists():
                shutil.rmtree(d)
    for part in sorted(parts, key=repr):
        text = render(p, part, layers)
        if text == "skip":
            continue
        path = root / path_of(part)
        if text is not None:
            write_if_changed(text, path)
        elif path.exists():
            path.unlink()
            remove_empty_folders(path.parent, root)


def write_if_changed(text: str, path: Path) -> None:
    data = text.encode("utf-8")
    try:
        if path.read_bytes() == data:
            return
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, data)


def atomic_write(path: Path, data: bytes) -> None:
    """Writes via a temporary file and os.replace, keeping the mode of the
    file it replaces (mkstemp's private 0600 would otherwise stick)."""
    try:
        mode = os.stat(path).st_mode & 0o7777
    except OSError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def remove_empty_folders(folder: Path, root: Path) -> None:
    f = folder.resolve()
    r = root.resolve()
    while str(f).startswith(str(r)) and f != r:
        try:
            items = os.listdir(f)
        except OSError:
            return
        if not all(i == ".DS_Store" for i in items):
            return
        shutil.rmtree(f, ignore_errors=True)
        f = f.parent


def signature(folder) -> str:
    """Paths, sizes and modification times of every YAML file (hidden files
    skipped), to notice changes made by Git or an editor."""
    root = Path(folder)
    parts = []
    base = str(root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for n in filenames:
            if n.startswith(".") or not n.endswith(".yml"):
                continue
            full = os.path.join(dirpath, n)
            try:
                st = os.stat(full)
            except OSError:
                continue
            parts.append(f"{full[len(base):]}|{st.st_size}|{st.st_mtime_ns}")
    return "\n".join(sorted(parts))
