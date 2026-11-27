"""All state and operations behind the window: the port of the macOS
edition's AppModel (AppModel.swift, AppModel+Coding.swift,
AppModel+Deductive.swift, AppModel+Edits.swift). No GTK here.

The window never changes the project itself: it calls the session and
listens. Listeners get (kind, arg) with kind one of "changed" (the project
or the session state changed), "page" (the sidebar item changed),
"documents" (a document was loaded or reloaded), "notice" (a Notice),
"error" (a message for an alert), "reveal" (a RevealRequest), "sheet"
((name, args): a dialog the session asks for), "selection" (the focused
selection or text selection changed), "palette" (the code or protocol
palette opened or closed), "prefs" (reading preferences changed), "popout"
((chart page, True or False): a chart moved into a window of its own, or
back), "flash" (a ChartFlash for the chart on show to take), "find" (the
find bar, its query or its matches changed).

Pages are strings: list pages ("files", "openCodes", …) and item pages
("file:f-…", "code:c-…", "protocol:pr-…", "aprioriCode:apc-…",
"attributeSheet:ast-…", "researcher:r-…", "interviewee:i-…").
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import fulltexts as FT
from . import interlocutors as TD
from . import progress as PG
from . import realnames as RN
from . import textfold, u16
from . import workspace as W
from .config import Config, MARGIN_WIDTHS
from .model import Project, ProjectIndex
from .reports import InteractionsChart
from .records import (
    CodeKind, CodingStatus, FileKind, Keys, LayerComponent, LayerKind, ProtocolPart, ProtocolSegment,
    Researcher, ResponseID, RuleError, SpeakerMap, TextSpan,
)
from .textedits import quote

LIST_PAGES = ["files", "researchers", "layers", "settings", "protocols", "interviewees", "attributeSheets",
              "aprioriCodes", "openCodes", "theorisingCodes", "codingChart", "interactionsChart",
              "attributeSheetReport", "protocolResponses", "protocolOutcomes"]
#: The charts, which can also be shown in a window of their own.
CHART_PAGES = ("codingChart", "interactionsChart")
ITEM_KINDS = ["file", "code", "protocol", "aprioriCode", "attributeSheet", "researcher", "interviewee"]

PROTOCOL_SEGMENT_COLOUR = "#5e5ce6"   # one colour for all segments (indigo)


def item_kind(item: Optional[str]) -> Optional[str]:
    if not item or ":" not in item:
        return None
    return item.split(":", 1)[0]


def find_in(text: str, folded_query: str) -> list:
    """(start, end) code-point offsets of every match of an already folded
    query (textfold.fold_chars) in ``text``, ignoring case and accents:
    each character is folded on its own, so offsets map back exactly."""
    if not folded_query:
        return []
    folded = []
    owner = []
    for i, c in enumerate(text):
        fc = textfold.fold_chars(c)
        folded.append(fc)
        owner.extend([i] * len(fc))
    hay = "".join(folded)
    out = []
    at = hay.find(folded_query)
    while at >= 0:
        a = owner[at]
        z = owner[at + len(folded_query) - 1] + 1
        out.append((a, z))
        at = hay.find(folded_query, at + max(1, len(folded_query)))
    return out


def item_key(item: Optional[str]) -> Optional[str]:
    if not item or ":" not in item:
        return None
    return item.split(":", 1)[1] or None


def valid_item(item: str) -> bool:
    if item in LIST_PAGES:
        return True
    return item_kind(item) in ITEM_KINDS and bool(item_key(item))


@dataclass
class Notice:
    text: str
    warning: bool = False
    action_title: str = ""
    action: Optional[Callable] = None


@dataclass
class RevealRequest:
    file: str
    spans: list
    revision: int


@dataclass
class ChartFlash:
    """A request for a chart to scroll to some items and flash them."""
    chart: str
    keys: list
    revision: int


@dataclass
class Tag:
    """A code as the coding UI shows it: an open code (inductive layers) or
    an a priori code (deductive layers)."""
    key: str
    name: str
    detail: str
    colour: str
    is_apriori: bool


@dataclass
class _Undo:
    name: str
    project: Project
    # For an edit to a full-text: what to write back, and the text it gives.
    file: Optional[str] = None
    data: Optional[bytes] = None
    text: Optional[str] = None


class Documents:
    """Full-texts as read for the session (DocumentStore)."""

    def __init__(self):
        self.clear()

    def clear(self) -> None:
        self.pages: dict = {}
        self.pdfs: dict = {}
        self.page_rotations: dict = {}
        self.fingerprints: dict = {}
        self.errors: dict = {}
        self.turns: dict = {}
        self.candidates: dict = {}
        self.time_indicators: dict = {}
        self.progress: dict = {}

    def forget(self, file: str) -> None:
        for d in (self.pages, self.pdfs, self.page_rotations, self.fingerprints, self.errors, self.turns,
                  self.candidates, self.time_indicators):
            d.pop(file, None)
        self.progress = {k: v for k, v in self.progress.items() if not k.startswith(file + "|")}


def nesting_problem(workspace, full_texts) -> Optional[str]:
    w = Path(os.path.realpath(workspace)).parts
    f = Path(os.path.realpath(full_texts)).parts
    if w == f:
        return "The workspace and the full-texts folder must be different folders."
    if len(f) > len(w) and f[:len(w)] == w:
        return ("The full-texts folder is inside the workspace. The workspace is meant for Git, so full-texts (and "
                "consent forms) must be kept elsewhere.")
    if len(w) > len(f) and w[:len(f)] == f:
        return ("The workspace is inside the full-texts folder. Keep them apart: the workspace goes into Git, the "
                "full-texts never do.")
    return None


def _s(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


class Session:
    def __init__(self, config: Optional[Config] = None, scheduler=None, pdf_loader=None):
        self.config = config or Config()
        #: scheduler(delay_seconds, fn) -> handle with .cancel(); inert in tests.
        self.scheduler = scheduler or (lambda delay, fn: None)
        #: pdf_loader(bytes) -> (document, [page text], [page rotation]); the
        #: window passes one built on Poppler.
        self.pdf_loader = pdf_loader
        self.listeners: list = []
        self.workspace: Optional[Path] = None
        self.project = Project.new("")
        self.index = ProjectIndex()
        self.full_texts_path: Optional[Path] = None
        self.documents = Documents()
        self._reset_state()
        self.change_count = 0
        self.documents_revision = 0
        self._dirty: set = set()
        self._save_handle = None
        self._signature = ""
        self.undo_stack: list = []
        self.redo_stack: list = []
        self.show_real_names = False

    def _reset_state(self) -> None:
        self.page: Optional[str] = None
        self.inspector_tab = "file"           # "selection" | "file"
        self.active_layer_key = ""
        self.hidden_layers: set = set()
        self.show_speakers = True
        self.current_researcher: Optional[str] = None
        self.focused_selection: Optional[str] = None
        self.table_selection: Optional[str] = None
        self.report_attribute_sheet: Optional[str] = None
        self.report_protocol: Optional[str] = None
        self.report_protocol_layer: Optional[str] = None
        self.outcome_coding = "open"
        self.outcome_code_layer: Optional[str] = None
        self.working_area: list = []
        self.back_stack: list = []
        self.forward_stack: list = []
        self.real_names: dict = {}
        self.real_names_problem: Optional[str] = None
        self.text_selection: list = []
        self.text_selection_file: Optional[str] = None
        self.palette_visible = False
        self.protocol_palette: Optional[ProtocolPart] = None
        self.quick_codes: list = [""] * 9
        self.lost_selections: set = set()
        self.positions: dict = {}
        self.verified: set = set()
        self.reveal: Optional[RevealRequest] = None
        self._reveal_counter = 0
        self.file_filter = ""
        #: Charts (their pages) shown in a window of their own.
        self.popped_out: set = set()
        self.chart_flash: Optional[ChartFlash] = None
        self._flash_counter = 0
        #: A protocol whose page opens in its editor (Edit Items, a new one).
        self.protocol_to_edit: Optional[str] = None
        #: Find in the file on show (Ctrl+F): matches are UTF-16 TextSpans.
        self.find_visible = False
        self.find_query = ""
        self.find_matches: list = []
        self.find_current = 0

    # Listeners --------------------------------------------------------------------

    def subscribe(self, fn) -> None:
        self.listeners.append(fn)

    def emit(self, kind: str, arg=None) -> None:
        for fn in list(self.listeners):
            fn(kind, arg)

    def notify(self, text: str, warning: bool = False, action_title: str = "", action=None) -> None:
        self.emit("notice", Notice(text, warning, action_title, action))

    def error(self, text: str) -> None:
        self.emit("error", text)

    def show_problem(self, e: Exception) -> None:
        self.notify(e.message if isinstance(e, RuleError) else str(e), warning=True)

    # Open, close, create -------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self.workspace is not None

    @property
    def full_texts(self) -> Optional[FT.FullTexts]:
        return FT.FullTexts(self.full_texts_path) if self.full_texts_path else None

    @property
    def pkey(self) -> str:
        return self.project.settings.key

    def open(self, folder) -> bool:
        if self.is_open:
            self.close()
        folder = Path(folder)
        try:
            loaded = W.load(folder)
        except Exception as e:
            self.error(f"Couldn't open “{folder.name}”.\n\n{e}")
            return False
        self.workspace = folder
        self.project = loaded.project
        self.change_count += 1
        self.index = ProjectIndex(self.project)
        self._signature = W.signature(folder)
        self.config.add_recent(str(folder), self.project.settings.title)
        self._restore_device_state()
        notes = list(loaded.notes)
        if self.full_texts_path is None:
            notes.insert(0, "This computer doesn't know where this project's full-texts folder is yet.")
        if notes:
            self.notify(" ".join(notes), warning=True,
                        action_title="Choose Full-Texts Folder…" if self.full_texts_path is None else "",
                        action=(lambda: self.emit("sheet", ("full_texts", None))) if self.full_texts_path is None
                        else None)
        last = self.config.pget(self.pkey, "last_item")
        self.page = last if isinstance(last, str) and valid_item(last) and self.exists(last) else "files"
        self.back_stack, self.forward_stack = [], []
        self.undo_stack, self.redo_stack = [], []
        self._page_changed(None)
        self.emit("changed")
        return True

    def _restore_device_state(self) -> None:
        key = self.pkey
        path = self.config.full_texts(key)
        self.full_texts_path = Path(path) if path else None
        r = self.config.researcher(key)
        self.current_researcher = r if r and self.project.researcher(r) is not None else None
        active = self.config.pget(key, "active_layer")
        self.active_layer_key = active if isinstance(active, str) and self.project.layer(active) else \
            self.default_layer_key
        self.hidden_layers = set(self.config.pstrings(key, "hidden_layers"))
        self.show_speakers = self.config.pget(key, "show_speakers", "yes") != "no"
        self.positions = self.config.positions(key)
        self.working_area = [i for i in self.config.pstrings(key, "working_area") if valid_item(i) and self.exists(i)]
        self._load_quick_codes()
        self.load_real_names()

    def close(self) -> None:
        self.flush_saves()
        self.save_positions()
        for chart in sorted(self.popped_out):
            self.emit("popout", (chart, False))
        self.workspace = None
        self.project = Project.new("")
        self.index = ProjectIndex()
        self.full_texts_path = None
        self.documents.clear()
        self._reset_state()
        self.show_real_names = False
        self.undo_stack, self.redo_stack = [], []
        self.emit("page")
        self.emit("changed")

    def create_project(self, folder, title: str, full_texts, first: str, last: str) -> bool:
        problem = nesting_problem(folder, full_texts)
        if problem:
            self.error(problem)
            return False
        folder = Path(folder)
        p = Project.new(textfold.trim(title) or folder.name)
        me = None
        if textfold.trim(first + last):
            me = p.new_key(Keys.researcher)
            p.researchers.append(Researcher(me, textfold.trim(first), textfold.trim(last)))
            for l in p.layers:
                l.researcher = me
        try:
            W.create(folder, p)
        except Exception as e:
            self.error(f"Couldn't create the project.\n\n{e}")
            return False
        self.config.pset(p.settings.key, "full_texts", str(full_texts), title=p.settings.title)
        self.config.pset(p.settings.key, "researcher", me, title=p.settings.title)
        return self.open(folder)

    # Full-texts folder ----------------------------------------------------------------

    def set_full_texts(self, path) -> bool:
        if not self.is_open:
            return False
        problem = nesting_problem(self.workspace, path)
        if problem:
            self.error(problem)
            return False
        self.config.pset(self.pkey, "full_texts", str(path), title=self.project.settings.title)
        self.full_texts_path = Path(path)
        self.documents.clear()
        self.verified = set()
        self.documents_revision += 1
        ft = self.full_texts
        missing = sum(1 for f in self.project.files.values() if not ft.exists(f.path))
        if missing == 0:
            self.notify("Full-texts folder set for this computer.")
        else:
            self.notify(f"Full-texts folder set, but {missing} catalogued "
                        f"{_s(missing, 'file isn' + chr(39) + 't', 'files aren' + chr(39) + 't')} in it.",
                        warning=True)
        if self.open_file_key:
            self.prepare_document(self.open_file_key)
        self.load_real_names()
        self.emit("documents")
        self.emit("changed")
        return True

    def forget_full_texts(self) -> None:
        self.config.pset(self.pkey, "full_texts", None)
        self.full_texts_path = None
        self.documents.clear()
        self.verified = set()
        self.documents_revision += 1
        self.load_real_names()
        self.emit("documents")
        self.emit("changed")

    # Changes, undo, saving -------------------------------------------------------------

    def perform(self, name: str, change) -> bool:
        """Applies an undoable change to a copy; rule errors are shown."""
        p = self.project.clone()
        try:
            change(p)
        except RuleError as e:
            self.show_problem(e)
            return False
        self._commit(p, name)
        return True

    def edit(self, change) -> None:
        """For typing: saved, not on Edit › Undo."""
        p = self.project.clone()
        try:
            change(p)
        except RuleError as e:
            self.show_problem(e)
            return
        self._commit(p, None, quiet=True)

    def _commit(self, new: Project, undo_name: Optional[str], quiet: bool = False, record: bool = True) -> None:
        old = self.project
        if new == old:
            return
        self.project = new
        self.change_count += 1
        self.index = ProjectIndex(new)
        self._mark_dirty(W.changed_parts(old, new))
        self._forget_stale_documents(old, new)
        self._validate_state()
        if undo_name and record:
            self.undo_stack.append(_Undo(undo_name, old))
            del self.undo_stack[:-100]
            self.redo_stack = []
        self.emit("edited" if quiet else "changed")

    @property
    def undo_name(self) -> Optional[str]:
        return self.undo_stack[-1].name if self.undo_stack else None

    @property
    def redo_name(self) -> Optional[str]:
        return self.redo_stack[-1].name if self.redo_stack else None

    def undo(self) -> None:
        self._swap(self.undo_stack, self.redo_stack)

    def redo(self) -> None:
        self._swap(self.redo_stack, self.undo_stack)

    def _swap(self, source: list, target: list) -> None:
        if not source:
            return
        entry = source.pop()
        current = self.project
        if entry.file is not None:
            # An edit to a full-text: write the other version back first.
            f = self.project.files.get(entry.file) or entry.project.files.get(entry.file)
            ft = self.full_texts
            if f is None or ft is None:
                return
            try:
                before = ft.data(f.path)
                ft.write(entry.data, f.path)
            except OSError as e:
                self._report_write_problem(e, f.path)
                source.append(entry)
                return
            current_text = self.documents.pages.get(entry.file, [None])[0]
            self._use_full_text(entry.file, entry.text, entry.data)
            self._commit(entry.project, None, record=False)
            target.append(_Undo(entry.name, current, entry.file, before, current_text))
        else:
            self._commit(entry.project, None, record=False)
            target.append(_Undo(entry.name, current))
        self.emit("changed")

    def _validate_state(self) -> None:
        p = self.project
        if self.focused_selection and p.selection(self.focused_selection) is None:
            self.focused_selection = None
        if self.table_selection and not self.key_exists(self.table_selection):
            self.table_selection = None
        if self.report_attribute_sheet and self.report_attribute_sheet not in p.attribute_sheets:
            self.report_attribute_sheet = None
        if self.report_protocol and self.report_protocol not in p.protocols:
            self.report_protocol = None
        if self.report_protocol_layer:
            l = p.layer(self.report_protocol_layer)
            if l is None or not l.is_deductive:
                self.report_protocol_layer = None
        if p.layer(self.active_layer_key) is None:
            self.active_layer_key = self.default_layer_key
        if self.page and not self.exists(self.page):
            self.page = self.list_page_for(self.page)
            self.emit("page")
        if self.current_researcher and p.researcher(self.current_researcher) is None:
            self.current_researcher = None
        kept = [i for i in self.working_area if self.exists(i)]
        if kept != self.working_area:
            self.working_area = kept
            self._save_working_area()

    def _mark_dirty(self, parts: set) -> None:
        if not parts:
            return
        self._dirty |= parts
        if self._save_handle is not None:
            self._save_handle.cancel()
        self._save_handle = self.scheduler(0.6, self.flush_saves)

    def flush_saves(self) -> None:
        if self._save_handle is not None:
            self._save_handle.cancel()
            self._save_handle = None
        if self.workspace is None or not self._dirty:
            return
        parts, self._dirty = self._dirty, set()
        try:
            W.save(self.project, parts, self.workspace)
            self._signature = W.signature(self.workspace)
        except Exception as e:
            self._dirty |= parts
            self.error(f"Couldn't save changes to the workspace.\n\n{e}")

    def check_for_outside_changes(self, force: bool = False) -> None:
        if self.workspace is None:
            return
        self.flush_saves()
        now = W.signature(self.workspace)
        if not force and now == self._signature:
            return
        try:
            loaded = W.load(self.workspace)
        except Exception as e:
            self.error(f"The workspace was changed outside the app and can't be read now.\n\n{e}\n\nFix the file, "
                       "then choose Reload from Disk.")
            return
        changed = loaded.project != self.project
        old = self.project
        self.project = loaded.project
        self.change_count += 1
        self.index = ProjectIndex(self.project)
        self._signature = now
        self._forget_stale_documents(old, self.project)
        # PDF selections are found again in Poppler's page text in memory
        # only (realign_pdf_selections): do it again after a reload.
        self.verified = {k for k in self.verified if k in self.project.files
                         and self.project.files[k].kind is not FileKind.PDF}
        if changed:
            self.undo_stack, self.redo_stack = [], []
            self._validate_state()
            self._load_quick_codes()
            self.load_real_names()
            extra = (" " + " ".join(loaded.notes)) if loaded.notes else ""
            self.notify("Reloaded the workspace: its files were changed outside the app." + extra,
                        warning=bool(loaded.notes))
        if self.open_file_key:
            self.prepare_document(self.open_file_key)
        self.emit("changed")

    # Device state -------------------------------------------------------------------------

    def set_active_layer(self, key: str) -> None:
        if self.project.layer(key) is None:
            return
        self.active_layer_key = key
        self.hidden_layers.discard(key)
        self.config.pset(self.pkey, "active_layer", key)
        self.config.pset(self.pkey, "hidden_layers", sorted(self.hidden_layers))
        self.focused_selection = None
        self._load_quick_codes()
        self.emit("changed")

    def set_layer_visible(self, key: str, visible: bool) -> None:
        if visible:
            self.hidden_layers.discard(key)
        elif key != self.active_layer_key:
            self.hidden_layers.add(key)
        self.config.pset(self.pkey, "hidden_layers", sorted(self.hidden_layers))
        self.emit("changed")

    def is_layer_visible(self, key: str) -> bool:
        return key == self.active_layer_key or key not in self.hidden_layers

    def set_show_speakers(self, show: bool) -> None:
        self.show_speakers = show
        self.config.pset(self.pkey, "show_speakers", "yes" if show else "no")
        self.emit("changed")

    def set_current_researcher(self, key: Optional[str]) -> None:
        self.current_researcher = key
        self.config.pset(self.pkey, "researcher", key, title=self.project.settings.title)
        self.emit("changed")

    @property
    def active_layer(self):
        return self.project.layer(self.active_layer_key)

    @property
    def default_layer_key(self) -> str:
        ind = self.project.inductive_layers
        if ind:
            return ind[0].key
        return self.project.layers[0].key if self.project.layers else ""

    @property
    def inductive_layer(self):
        l = self.active_layer
        if l is not None and l.is_inductive:
            return l
        ind = self.project.inductive_layers
        return ind[0] if ind else None

    @property
    def active_is_deductive(self) -> bool:
        l = self.active_layer
        return l is not None and l.is_deductive

    @property
    def code_noun(self) -> str:
        return "a priori code" if self.active_is_deductive else "open code"

    @property
    def code_noun_title(self) -> str:
        return "A Priori Code" if self.active_is_deductive else "Open Code"

    # Reading preferences ----------------------------------------------------------------

    def pref(self, name: str):
        return self.config.get(name)

    def set_pref(self, name: str, value) -> None:
        self.config.set(name, value)
        self.emit("prefs", name)

    @property
    def reading_width(self) -> int:
        return MARGIN_WIDTHS.get(self.config.get("margins"), 700)

    # Quick codes ----------------------------------------------------------------------------

    def _load_quick_codes(self) -> None:
        slots = self.config.quick_codes(self.pkey, self.active_layer_key) if self.is_open else [""] * 9
        self.quick_codes = [s if self.is_code_of_active_layer(s) else "" for s in slots]

    def _save_quick_codes(self) -> None:
        self.config.set_quick_codes(self.pkey, self.active_layer_key, self.quick_codes)

    def is_code_of_active_layer(self, key: str) -> bool:
        l = self.active_layer
        if l is None or not key:
            return False
        return key in self.project.apriori_codes if l.is_deductive else key in l.codes

    def quick_slot(self, code: str) -> Optional[int]:
        return self.quick_codes.index(code) + 1 if code in self.quick_codes else None

    def assign_quick_code(self, code: Optional[str], slot: int) -> None:
        if not 1 <= slot <= 9:
            return
        if code and code in self.quick_codes:
            self.quick_codes[self.quick_codes.index(code)] = ""
        self.quick_codes[slot - 1] = code or ""
        self._save_quick_codes()
        self.emit("changed")

    def note_used(self, code: str) -> None:
        c = self.project.code(code)
        if not self.is_code_of_active_layer(code) or (c is not None and c.kind is CodeKind.THEORISING) \
                or code in self.quick_codes or "" not in self.quick_codes:
            return
        self.quick_codes[self.quick_codes.index("")] = code
        self._save_quick_codes()

    # Reading positions ------------------------------------------------------------------------

    def remember_position(self, file: str, value: int) -> None:
        self.positions[file] = value

    def save_positions(self) -> None:
        if self.is_open:
            self.config.pset(self.pkey, "positions", {k: v for k, v in self.positions.items()
                                                      if k in self.project.files})

    # Navigation ---------------------------------------------------------------------------------

    @property
    def open_file_key(self) -> Optional[str]:
        return item_key(self.page) if item_kind(self.page) == "file" else None

    def exists(self, item: str) -> bool:
        kind, key = item_kind(item), item_key(item)
        p = self.project
        if kind is None:
            return item in LIST_PAGES
        return {"file": key in p.files, "code": p.code(key) is not None, "protocol": key in p.protocols,
                "aprioriCode": key in p.apriori_codes, "attributeSheet": key in p.attribute_sheets,
                "researcher": p.researcher(key) is not None,
                "interviewee": p.interviewee(key) is not None}.get(kind, False)

    def wid(self, key: str) -> str:
        return self.index.working_id.get(key, "")

    def key_exists(self, key: str) -> bool:
        item = self.item_for_key(key)
        return item is not None and self.exists(item)

    def item_for_key(self, key: str) -> Optional[str]:
        p = self.project
        if key in p.files:
            return "file:" + key
        if p.code(key) is not None:
            return "code:" + key
        if key in p.protocols:
            return "protocol:" + key
        if key in p.apriori_codes:
            return "aprioriCode:" + key
        if key in p.attribute_sheets:
            return "attributeSheet:" + key
        if p.researcher(key) is not None:
            return "researcher:" + key
        if p.interviewee(key) is not None:
            return "interviewee:" + key
        return None

    def list_page_for(self, item: str) -> str:
        kind, key = item_kind(item), item_key(item)
        if kind is None:
            return item
        if kind == "code":
            c = self.project.code(key)
            return "theorisingCodes" if c is not None and c.kind is CodeKind.THEORISING else "openCodes"
        return {"file": "files", "protocol": "protocols", "aprioriCode": "aprioriCodes",
                "attributeSheet": "attributeSheets", "researcher": "researchers",
                "interviewee": "interviewees"}[kind]

    def set_page(self, item: Optional[str]) -> None:
        """The sidebar's selection changed (or code asks for a page)."""
        if item == self.page:
            return
        old = self.page
        self.page = item
        self._page_changed(old)

    def show(self, item: str) -> None:
        """Opens an item's page, putting it in the Working Area."""
        if not self.exists(item):
            return
        if item_key(item):
            self.add_to_working_area(item)
        self.set_page(item)

    def open_key(self, key: str) -> None:
        item = self.item_for_key(key)
        if item:
            self.show(item)

    def add_to_working_area(self, item: str) -> None:
        if not item_key(item) or item in self.working_area:
            return
        self.working_area.append(item)
        self._save_working_area()
        self.emit("changed")

    def remove_from_working_area(self, item: str) -> None:
        self.working_area = [i for i in self.working_area if i != item]
        self._save_working_area()
        if self.page == item:
            self.set_page(self.list_page_for(item))
        self.emit("changed")

    @property
    def working_area_tab(self) -> Optional[str]:
        """The item page on show, if it is in the Working Area: what Ctrl+W
        takes out of it."""
        return self.page if self.page and item_key(self.page) and self.page in self.working_area else None

    def close_working_area_tab(self) -> bool:
        """Ctrl+W in the main window: the Working Area as a tab bar. The item
        on show leaves it and the one after it (or, at the end, before it)
        shows instead; with none left, the item's list page. False (nothing
        done) when the page on show isn't in the Working Area."""
        item = self.working_area_tab
        if item is None:
            return False
        i = self.working_area.index(item)
        del self.working_area[i]
        self._save_working_area()
        rest = self.working_area
        self.set_page(rest[i] if i < len(rest) else (rest[-1] if rest else self.list_page_for(item)))
        self.emit("changed")
        return True

    def clear_working_area(self, keep: Optional[str] = None) -> None:
        self.working_area = [i for i in self.working_area if i == keep]
        self._save_working_area()
        if self.page and item_key(self.page) and self.page != keep:
            self.set_page(self.list_page_for(self.page))
        self.emit("changed")

    def move_in_working_area(self, item: str, step: int) -> None:
        if item not in self.working_area:
            return
        i = self.working_area.index(item)
        j = i + step
        if not 0 <= j < len(self.working_area):
            return
        self.working_area[i], self.working_area[j] = self.working_area[j], self.working_area[i]
        self._save_working_area()
        self.emit("changed")

    def _save_working_area(self) -> None:
        if self.is_open:
            self.config.pset(self.pkey, "working_area", list(self.working_area))

    def _page_changed(self, old: Optional[str], from_history: bool = False) -> None:
        self.text_selection = []
        self.text_selection_file = None
        self.palette_visible = False
        self.protocol_palette = None
        self.save_positions()
        if old is not None and old != self.page and not from_history:
            self.back_stack.append(old)
            del self.back_stack[:-50]
            self.forward_stack = []
        if self.page and item_key(self.page) is None:
            self.table_selection = None
        if self.page and self.is_open:
            self.config.pset(self.pkey, "last_item", self.page)
        f = self.open_file_key
        # Find stays open from file to file, searching the one on show.
        if self.find_visible:
            if f:
                self.run_find()
            else:
                self.find_visible = False
                self.find_matches = []
        if f:
            if self.focused_selection and self.index.file_of.get(self.focused_selection) != f:
                self.focused_selection = None
            if self.focused_selection is None and self.inspector_tab == "selection":
                self.inspector_tab = "file"
            self.prepare_document(f)
        self.emit("page")

    @property
    def can_go_back(self) -> bool:
        return bool(self.back_stack)

    @property
    def can_go_forward(self) -> bool:
        return bool(self.forward_stack)

    def go_back(self) -> None:
        self._history(self.back_stack, self.forward_stack)

    def go_forward(self) -> None:
        self._history(self.forward_stack, self.back_stack)

    def _history(self, source: list, target: list) -> None:
        while source:
            item = source.pop()
            if not self.exists(item) or item == self.page:
                continue
            if self.page:
                target.append(self.page)
            old = self.page
            self.page = item
            self._page_changed(old, from_history=True)
            break

    def show_selection(self, key: str) -> None:
        s = self.project.selection(key)
        if s is None:
            return
        layer = self.index.layer_of.get(key)
        if layer and layer != self.active_layer_key:
            self.set_active_layer(layer)
        if self.page != "file:" + s.file_key:
            self.show("file:" + s.file_key)
        self.focused_selection = key
        self.inspector_tab = "selection"
        self._reveal_counter += 1
        self.reveal = RevealRequest(s.file_key, list(s.spans), self._reveal_counter)
        self.emit("reveal", self.reveal)
        self.emit("selection")

    def focus_selection(self, key: Optional[str]) -> None:
        self.focused_selection = key
        if key:
            self.inspector_tab = "selection"
        self.emit("selection")

    # Find in a file -----------------------------------------------------------------------------

    FIND_LIMIT = 5000

    def show_find(self) -> None:
        """Ctrl+F: the find bar above the file (with the selected text, if a
        short one)."""
        if not self.open_file_key:
            return
        picked = self.text_selection_quote.strip() if self.has_text_selection else ""
        if picked and len(picked) <= 80 and "\n" not in picked:
            self.find_query = picked
        self.find_visible = True
        self.run_find()
        self.emit("find")

    def hide_find(self) -> None:
        self.find_visible = False
        self.find_matches = []
        self.emit("find")

    def set_find_query(self, query: str) -> None:
        """Typing in the find field: searches as you type, showing the first
        match."""
        if query == self.find_query:
            return
        self.find_query = query
        self.find_current = 0
        self.run_find()
        self._reveal_match()
        self.emit("find")

    def find_next(self, step: int) -> None:
        """Ctrl+G / Ctrl+Shift+G, Return / Shift+Return: next or previous,
        round the end."""
        if not self.find_matches:
            return
        self.find_current = (self.find_current + step) % len(self.find_matches)
        self._reveal_match()
        self.emit("find")

    @property
    def find_status(self) -> str:
        """"3 of 12", "Not found" or nothing."""
        if not self.find_query.strip():
            return ""
        if not self.find_matches:
            return "Not found"
        more = "+" if len(self.find_matches) >= self.FIND_LIMIT else ""
        return f"{self.find_current + 1} of {len(self.find_matches)}{more}"

    def run_find(self) -> None:
        """Finds the query in the file on show (each page of a PDF), ignoring
        case and accents."""
        q = textfold.fold_chars(self.find_query.strip())
        key = self.open_file_key
        f = self.project.files.get(key) if key else None
        pages = self.pages(key) if f is not None and q else None
        found = []
        for i, text in enumerate(pages or []):
            for a, z in find_in(text, q):
                t = u16.u16(text)
                start, length = t.span_of(a, z)
                found.append(TextSpan(i if f.kind is FileKind.PDF else None, start, length))
                if len(found) >= self.FIND_LIMIT:
                    break
            if len(found) >= self.FIND_LIMIT:
                break
        self.find_matches = found
        if self.find_current >= len(found):
            self.find_current = 0

    def _reveal_match(self) -> None:
        key = self.open_file_key
        if key and self.find_current < len(self.find_matches):
            self._reveal_counter += 1
            self.reveal = RevealRequest(key, [self.find_matches[self.find_current]], self._reveal_counter)
            self.emit("reveal", self.reveal)

    # Charts: flashing items, windows of their own ------------------------------------------

    def open_codes_at(self, file: str, page: Optional[int], offset: int) -> list:
        """The open codes of the coded selection at a point of a file: the
        smallest relevant selection there with any, in the active layer (its
        highlights) or else in another inductive layer shown beside it (its
        underlines). Only inductive layers have open codes."""
        active = self.active_layer
        layers = ([active] if active is not None else []) + [
            l for l in self.project.layers if l.key != self.active_layer_key and self.is_layer_visible(l.key)]
        for layer in layers:
            if layer.kind is not LayerKind.INDUCTIVE:
                continue
            hits = [x for x in layer.selections.get(file, [])
                    if not x.irrelevant and x.segment is None and x.contains(page, offset)
                    and self.index.codes_for_selection.get(x.key)]
            if hits:
                return self.open_codes_of(min(hits, key=lambda x: x.total_length).key)
        return []

    def open_codes_of(self, selection: str) -> list:
        """A selection's open codes (none for other selections)."""
        out = []
        for k in self.index.codes_for_selection.get(selection, []):
            if self.project.code(k) is not None and k not in out:
                out.append(k)
        return out

    def flash_open_codes_at(self, file: str, page: Optional[int], offset: int) -> bool:
        """A double-click on a highlight (or an underline): shows the Inductive
        Coding Chart and flashes the selection's open codes. False (nothing
        done) where there is no coded selection, so the click selects a word as
        usual."""
        return self.flash_codes(self.open_codes_at(file, page, offset))

    def flash_open_codes_of(self, selection: str) -> bool:
        """A double-click on a coding stripe or a code's name in the margin."""
        return self.flash_codes(self.open_codes_of(selection))

    def flash_codes(self, codes: list) -> bool:
        """Flashes open codes in the Inductive Coding Chart, which shows one
        inductive layer: theirs, made active if it isn't the chart's already."""
        if not codes:
            return False
        layer = self.index.layer_of.get(codes[0])
        current = self.inductive_layer
        if layer and (current is None or current.key != layer):
            self.set_active_layer(layer)
        self.flash_chart("codingChart", codes)
        return True

    def flash_person(self, key: Optional[str]) -> bool:
        """A double-click on a speaker's name: shows the Interactions Chart and
        flashes the researcher or interviewee."""
        p = self.project
        if not key or (p.researcher(key) is None and p.interviewee(key) is None):
            return False
        self.flash_chart("interactionsChart", [key])
        return True

    def flash_chart(self, chart: str, keys: list) -> None:
        """Shows a chart (its own window if it has one, else its page) and asks
        it to scroll to the items and flash them."""
        self._flash_counter += 1
        self.chart_flash = ChartFlash(chart, list(keys), self._flash_counter)
        if chart not in self.popped_out:
            self.set_page(chart)
        self.emit("flash", self.chart_flash)

    def take_flash(self, chart: str) -> Optional[ChartFlash]:
        """The flash request for a chart, if there is one (taken: once)."""
        f = self.chart_flash
        if f is None or f.chart != chart:
            return None
        self.chart_flash = None
        return f

    def pop_out(self, chart: str) -> None:
        """Shows a chart in a window of its own (the window makes it); its page
        in the main window says where it is."""
        if chart not in CHART_PAGES or chart in self.popped_out:
            return
        self.popped_out.add(chart)
        self.emit("popout", (chart, True))
        self.emit("page")

    def pop_in(self, chart: str) -> None:
        """A chart's own window closed: the chart is back in the main window."""
        if chart not in self.popped_out:
            return
        self.popped_out.discard(chart)
        self.emit("popout", (chart, False))
        self.emit("page")

    @property
    def row_lines(self) -> int:
        """How many lines tall the charts' items and the rows of some tables
        are (1 to 4; the header bar's Lines menu)."""
        try:
            return max(1, min(4, int(self.config.get("row_lines") or 1)))
        except (TypeError, ValueError):
            return 1

    def set_row_lines(self, n: int) -> None:
        self.set_pref("row_lines", max(1, min(4, int(n))))

    def edit_protocol_items(self, key: str) -> None:
        """Opens a protocol's page in its editor (Edit Items, a new protocol)."""
        if key not in self.project.protocols:
            return
        self.protocol_to_edit = key
        self.show("protocol:" + key)

    def take_protocol_edit(self, key: str) -> bool:
        """True (once) if the protocol's page should open in its editor."""
        if self.protocol_to_edit != key:
            return False
        self.protocol_to_edit = None
        return True

    def show_code(self, key: str) -> None:
        if self.project.code(key) is None:
            return
        layer = self.index.layer_of.get(key)
        if layer and layer != self.active_layer_key:
            self.set_active_layer(layer)
        self.show("code:" + key)

    def step_file(self, step: int) -> None:
        files = self.visible_files
        if not files:
            return
        keys = [f.key for f in files]
        current = keys.index(self.open_file_key) if self.open_file_key in keys else None
        nxt = 0 if current is None else max(0, min(len(files) - 1, current + step))
        self.move_on(keys[nxt])

    def move_on(self, file: str) -> None:
        """Opens ``file`` in place of the open file in the Working Area."""
        target = "file:" + file
        k = self.open_file_key
        if k and k != file and ("file:" + k) in self.working_area and target not in self.working_area:
            self.working_area[self.working_area.index("file:" + k)] = target
            self._save_working_area()
        self.show(target)

    @property
    def visible_files(self) -> list:
        q = textfold.trim_spaces(self.file_filter)
        files = self.project.sorted_files
        if not q:
            return files
        return [f for f in files if any(textfold.contains_ci(x, q) for x in (f.display_title, f.custom_id, f.path,
                                                                             f.date))]

    # Documents ----------------------------------------------------------------------------------

    def document_state(self, key: str) -> tuple:
        """("no_full_texts",), ("missing", path), ("failed", message),
        ("text", text) or ("pdf", document)."""
        f = self.project.files.get(key)
        if f is None:
            return ("failed", "This file is no longer in the project.")
        ft = self.full_texts
        if ft is None:
            return ("no_full_texts",)
        if key in self.documents.errors:
            return ("failed", self.documents.errors[key])
        if f.kind is FileKind.PDF and key in self.documents.pdfs:
            return ("pdf", self.documents.pdfs[key])
        if f.kind is not FileKind.PDF and key in self.documents.pages:
            return ("text", self.documents.pages[key][0])
        if not ft.exists(f.path):
            return ("missing", f.path)
        return ("failed", "Loading…")

    def pages(self, key: str) -> Optional[list]:
        """Text of each page (one for text files), loading the file if
        needed. Never changes the project."""
        if key in self.documents.pages:
            return self.documents.pages[key]
        f = self.project.files.get(key)
        ft = self.full_texts
        if f is None or ft is None or not ft.exists(f.path):
            return None
        try:
            data = ft.data(f.path)
        except OSError as e:
            self.documents.errors[key] = f"Couldn't read “{f.path}” from the full-texts folder: {e}"
            return None
        self.documents.fingerprints[key] = FT.fingerprint(data)
        if f.kind is FileKind.PDF:
            if self.pdf_loader is None:
                self.documents.errors[key] = "PDFs can't be shown: Poppler (for Python) isn't available."
                return None
            try:
                doc, pages, rotations = self.pdf_loader(data)
            except Exception:
                self.documents.errors[key] = f"“{f.file_name}” can't be read as a PDF."
                return None
            self.documents.pdfs[key] = doc
            self.documents.page_rotations[key] = rotations
            self.documents.pages[key] = pages
        else:
            self.documents.pages[key] = [FT.normalised_text(data)]
        return self.documents.pages[key]

    def prepare_document(self, key: str) -> None:
        """Loads a file for coding and checks it against its fingerprint:
        if it changed, selections are found again by their quotes."""
        f = self.project.files.get(key)
        if self.full_texts is None or f is None:
            return
        pages = self.pages(key)
        self.documents_revision += 1
        fp = self.documents.fingerprints.get(key)
        if pages is None or key in self.verified or fp is None:
            self.emit("documents")
            return
        self.verified.add(key)
        if not f.fingerprint:
            self.edit(lambda p: setattr(p.files[key], "fingerprint", fp))
            self.emit("documents")
            return
        if f.fingerprint == fp:
            if f.kind is FileKind.PDF:
                self.realign_pdf_selections(key, pages)
            self.emit("documents")
            return
        p = self.project.clone()
        moved, lost = FT.reanchor(p, key, pages)
        p.files[key].fingerprint = fp
        self._commit(p, None)
        self.lost_selections |= set(lost)
        text = f"“{f.display_title}” has changed since it was last coded."
        if moved:
            text += f" {moved} {_s(moved, 'selection was', 'selections were')} found again and moved with the text."
        if lost:
            n = len(lost)
            if self.project.settings.store_quotes:
                text += (f" {n} {_s(n, 'selection', 'selections')} could not be found; "
                         f"{_s(n, 'it is', 'they are')} marked with a warning in the inspector.")
            else:
                text += (f" Quotes aren't stored in this project, so {n} {_s(n, 'selection', 'selections')} may now "
                         "point at the wrong text.")
        if not moved and not lost:
            text += " All selections are still in place."
        self.notify(text, warning=bool(lost))
        self.emit("documents")

    def realign_pdf_selections(self, key: str, pages: list) -> None:
        """PDF page text differs a little between Poppler (here) and PDFKit
        (the macOS edition). A selection whose stored quote isn't at its
        offsets is found again by its quote near where it was, in memory
        only: written with the next change to that file's selections, so
        opening a PDF never changes the workspace by itself."""
        p = self.project.clone()
        moved, lost = FT.reanchor(p, key, pages)
        self.lost_selections |= set(lost)
        if moved and p != self.project:
            self.project = p
            self.change_count += 1
            self.index = ProjectIndex(p)

    def _forget_stale_documents(self, old: Project, new: Project) -> None:
        stale = []
        for k, f in new.files.items():
            o = old.files.get(k)
            if o is None:
                continue
            repointed = o.path != f.path or o.kind is not f.kind
            fp = self.documents.fingerprints.get(k)
            other_version = o.fingerprint != f.fingerprint and fp is not None and fp != f.fingerprint
            if repointed or other_version:
                stale.append(k)
        if not stale:
            return
        for k in stale:
            self.documents.forget(k)
            self.verified.discard(k)
        self.documents_revision += 1
        if self.open_file_key in stale:
            self.scheduler(0, lambda: self.prepare_document(self.open_file_key) if self.open_file_key else None)

    def is_lost(self, selection: str) -> bool:
        return selection in self.lost_selections

    def quote_text(self, s) -> Optional[str]:
        if s.quote:
            return s.quote
        pages = self.pages(s.file_key)
        if pages is None:
            return None
        q = quote(s.spans, pages)
        return q or None

    # Interlocutors -----------------------------------------------------------------------------

    def speaker_candidates(self, file: str) -> list:
        if file in self.documents.candidates:
            return self.documents.candidates[file]
        f = self.project.files.get(file)
        pages = self.pages(file) if f is not None and f.kind.is_text else None
        if not pages:
            return []
        c = TD.candidates(pages[0])
        self.documents.candidates[file] = c
        return c

    def turns(self, file: str) -> list:
        f = self.project.files.get(file)
        if not self.project.settings.interlocutor_layer or f is None or not f.kind.is_text:
            return []
        pages = self.pages(file)
        if not pages:
            return []
        m = self.project.speaker_maps.get(file) or SpeakerMap(file)
        speakers = m.speakers(self.speaker_candidates(file))
        cached = self.documents.turns.get(file)
        if cached is not None and cached[0] == speakers:
            return cached[1]
        t = TD.turns(pages[0], speakers)
        self.documents.turns[file] = (speakers, t)
        return t

    def person_for_speaker(self, label: str, file: str) -> Optional[str]:
        m = self.project.speaker_maps.get(file)
        if m is not None:
            p = m.person(label)
            if p:
                return p
        return TD.suggest(label, self.project.researchers, self.project.interviewees)

    def speakers_by_file(self) -> dict:
        """Who speaks in each file (file → set of people), as the margins and
        the file inspector show it: saved assignments, and speakers found in
        the text whose labels match a person's name. For the Interactions
        Chart and each person's transcripts. Reads the text files once (then
        cached)."""
        candidates = {}
        if self.project.settings.interlocutor_layer:
            for f in self.project.files.values():
                if f.kind.is_text:
                    candidates[f.key] = self.speaker_candidates(f.key)
        return InteractionsChart.speakers(self.project, candidates)

    def transcripts_of(self, person: str) -> list:
        """The files a person speaks in (``speakers_by_file``), by title."""
        p = self.project
        return sorted((f for f, people in self.speakers_by_file().items() if person in people and f in p.files),
                      key=lambda k: textfold.standard_key(p.files[k].display_title))

    def speaker_name(self, label: str, file: str) -> str:
        p = self.person_for_speaker(label, file)
        name = self.person_name(p) if p else None
        return name or label

    def speaker_shade(self, label: str, file: str) -> str:
        """"interviewee" (the text colour), "researcher" (lighter) or
        "unknown" (lighter again): greyscale, never competing with codes."""
        p = self.person_for_speaker(label, file)
        if p is None:
            return "unknown"
        return "researcher" if self.project.researcher(p) is not None else "interviewee"

    # Response sheets ------------------------------------------------------------------------------

    def response_id(self, sheet: str, target: str) -> Optional[ResponseID]:
        if not self.project.researchers:
            return ResponseID(sheet, target)
        if not self.current_researcher:
            return None
        return ResponseID(sheet, target, self.current_researcher)

    def open_response_sheet(self, sheet: str, target: str) -> None:
        rid = self.response_id(sheet, target)
        if rid is None:
            self.notify("Choose who you are on this computer first (Researchers › This Computer's Researcher), so "
                        "your answers are filed under your name.", warning=True, action_title="Go to Researchers",
                        action=lambda: self.set_page("researchers"))
            return
        self.emit("sheet", ("response", rid))

    def sheets_for(self, sheet: str, target: str) -> list:
        return sorted((r for r in self.project.responses.values()
                       if r.id.attribute_sheet == sheet and r.id.target == target), key=lambda r: r.id)

    # Names --------------------------------------------------------------------------------------------

    def person_name(self, key: Optional[str]) -> Optional[str]:
        if key is None:
            return None
        if self.show_real_names and key in self.real_names:
            return self.real_names[key]
        name = self.project.person_name(key)
        if name is None:
            return None
        return name or "Unnamed"

    @property
    def has_real_name_files(self) -> bool:
        s = self.project.settings
        return bool(s.researcher_names_file or s.interviewee_names_file)

    def load_real_names(self) -> None:
        self.real_names = {}
        self.real_names_problem = None
        if not self.has_real_name_files:
            return
        ft = self.full_texts
        if ft is None:
            self.real_names_problem = "The full-texts folder isn't set on this computer, so real names can't be read."
            return
        people = [(r.key, r.full_name) for r in self.project.researchers] + \
                 [(i.key, i.full_name) for i in self.project.interviewees]
        problems = []
        s = self.project.settings
        for path in (s.researcher_names_file, s.interviewee_names_file):
            if not path:
                continue
            try:
                names = RN.read(FT.normalised_text(ft.data(path)), people)
                for k, v in names.items():
                    self.real_names.setdefault(k, v)
            except RN.MappingProblem as e:
                problems.append(f"{path}: {e.message}")
            except OSError as e:
                problems.append(f"{path}: {e.strerror or e}")
        if problems:
            self.real_names_problem = "\n".join(problems)

    def set_show_real_names(self, show: bool) -> None:
        self.show_real_names = show
        self.emit("changed")

    def set_names_file(self, which: str, path: str) -> None:
        def change(p):
            if which == "researchers":
                p.settings.researcher_names_file = path
            else:
                p.settings.interviewee_names_file = path
        self.perform("Clear Mapping File" if not path else "Set Mapping File", change)
        self.load_real_names()
        self.emit("changed")

    def choose_names_file(self, which: str, path) -> None:
        ft = self.full_texts
        if ft is None:
            return
        rel = ft.relative_path(path)
        if rel is None:
            self.error("Mapping files must be inside the full-texts folder, so real names never reach the workspace "
                       "or Git.")
            return
        self.set_names_file(which, rel)

    def save_names_template(self, which: str, path) -> None:
        people = ([(r.key, r.full_name) for r in self.project.researchers] if which == "researchers"
                  else [(i.key, i.full_name) for i in self.project.interviewees])
        path = Path(path)
        if path.exists():
            self.error(f"“{path.name}” already exists. QDVC Empirics never overwrites files there; choose another "
                       "name.")
            return
        if self.workspace and str(path.resolve()).startswith(str(self.workspace.resolve()) + os.sep):
            self.error("Real names must not go into the workspace (it is tracked in Git). Save the template in the "
                       "full-texts folder.")
            return
        try:
            with open(path, "x", encoding="utf-8") as fh:
                fh.write(RN.template(people))
        except OSError as e:
            self.error(f"Couldn't save the template.\n\n{e}")
            return
        ft = self.full_texts
        rel = ft.relative_path(path) if ft else None
        if rel:
            self.set_names_file(which, rel)
            self.notify(f"Template saved as {rel}. Fill in the real names in a spreadsheet, then choose Reload Real "
                        "Names.")
        else:
            self.notify("Template saved. Move it into the full-texts folder, then choose it in Project Settings.",
                        warning=True)

    # Editing a full-text in place --------------------------------------------------------------------

    @property
    def can_edit_text_selection(self) -> bool:
        if not self.has_text_selection or len(self.text_selection) != 1:
            return False
        f = self.project.files.get(self.text_selection_file)
        return f is not None and f.kind.is_text and self.full_texts is not None

    def edit_selected_text(self) -> None:
        if not self.can_edit_text_selection:
            return
        span = self.text_selection[0]
        self.palette_visible = False
        self.protocol_palette = None
        self.emit("sheet", ("edit_text", (self.text_selection_file, span.start, span.length)))

    def save_text_edit(self, file: str, start: int, length: int, replacement: str) -> bool:
        """Writes the edit to the full-text (in its own encoding and line
        endings) and adjusts every layer's selections: one step of Undo,
        which writes the previous bytes back."""
        f = self.project.files.get(file)
        if f is None or not f.kind.is_text:
            return False
        ft = self.full_texts
        if ft is None:
            self.emit("sheet", ("full_texts", None))
            return False
        try:
            original = ft.data(f.path)
        except OSError as e:
            self.error(f"Couldn't read “{f.path}” from the full-texts folder.\n\n{e}")
            return False
        old_text = FT.normalised_text(original)
        shown = self.documents.pages.get(file)
        if shown is not None and shown[0] != old_text:
            self.error(f"“{f.file_name}” was changed on disk after it was opened here, so the edit wasn't made. "
                       "Choose Reload from Disk, then make the edit again.")
            return False
        if start < 0 or length < 0 or start + length > u16.length(old_text):
            self.show_problem(RuleError("That part of the text is no longer there. Select it again."))
            return False
        candidate = u16.replace(old_text, start, length, replacement)
        data, changed_encoding = FT.data_like(candidate, original)
        p = self.project.clone()
        try:
            new_text = p.apply_text_edit(file, old_text, start, length, replacement, FT.fingerprint(data))
        except RuleError as e:
            self.show_problem(e)
            return False
        try:
            ft.write(data, f.path)
        except OSError as e:
            self._report_write_problem(e, f.path)
            return False
        old = self.project
        self._use_full_text(file, new_text, data)
        self._commit(p, None, record=False)
        self.undo_stack.append(_Undo("Edit Text", old, file, original, old_text))
        self.redo_stack = []
        extra = (" Its new text has characters Windows-1252 can't hold, so it is now saved as UTF-8."
                 if changed_encoding else "")
        self.notify(f"Saved the edit to “{f.file_name}”." + extra, warning=changed_encoding)
        self.clear_text_selection()
        return True

    def _use_full_text(self, file: str, text: str, data: bytes) -> None:
        self.documents.pages[file] = [text]
        self.documents.fingerprints[file] = FT.fingerprint(data)
        for d in (self.documents.turns, self.documents.candidates, self.documents.time_indicators,
                  self.documents.errors):
            d.pop(file, None)
        self.documents_revision += 1
        self.emit("documents")

    def _report_write_problem(self, e: OSError, path: str) -> None:
        if getattr(e, "errno", None) in (1, 13, 30):
            self.notify(f"QDVC Empirics may not write to “{path}”. Check that the full-texts folder is writable (in "
                        "Flatseal, the app's file access).", warning=True,
                        action_title="Choose Full-Texts Folder…",
                        action=lambda: self.emit("sheet", ("full_texts", None)))
        else:
            self.error(f"Couldn't save the edit to “{path}”. Nothing was changed.\n\n{e}")

    # Text selection from the document --------------------------------------------------------------

    def document_selection_changed(self, file: str, spans: list) -> None:
        self.text_selection = [s for s in spans if s.length > 0]
        self.text_selection_file = file if self.text_selection else None
        if not self.text_selection:
            self.palette_visible = False
            self.protocol_palette = None
        self.emit("selection")

    def document_clicked(self, file: str, page: Optional[int], offset: int) -> None:
        layer = self.active_layer
        hits = [s for s in (layer.selections.get(file, []) if layer else []) if s.contains(page, offset)]
        hit = min(hits, key=lambda s: s.total_length) if hits else None
        self.focused_selection = hit.key if hit else None
        if hit is not None:
            self.inspector_tab = "selection"
        elif self.inspector_tab == "selection":
            self.inspector_tab = "file"
        self.emit("selection")

    @property
    def text_selection_quote(self) -> str:
        pages = self.pages(self.text_selection_file) if self.text_selection_file else None
        return quote(self.text_selection, pages) if pages else ""

    @property
    def has_text_selection(self) -> bool:
        return bool(self.text_selection) and self.text_selection_file is not None

    @property
    def can_code(self) -> bool:
        return self.has_text_selection or self.focused_selection is not None

    def clear_text_selection(self) -> None:
        self.text_selection = []
        self.text_selection_file = None
        self.emit("clear_text_selection")
        self.emit("selection")

    def coding_spans(self, spans: list, file: str) -> list:
        pages = self.pages(file)
        if pages is None:
            return spans
        trimmed = PG.trim(spans, pages)
        if not trimmed:
            raise RuleError("Time indicators such as “[~5 min]” are ignored for coding. Select some of the text "
                            "itself.")
        return trimmed

    def selection_from_text(self, p: Project, irrelevant: bool, segment=None) -> str:
        file = self.text_selection_file
        if file is None:
            raise RuleError("Select some text first.")
        spans = self.coding_spans(self.text_selection, file)
        pages = self.pages(file)
        q = "" if irrelevant else (quote(spans, pages) if pages else self.text_selection_quote)
        return p.add_selection(self.active_layer_key, file, spans, quote=q, irrelevant=irrelevant, segment=segment,
                               by=self.current_researcher or "")

    def _target(self, p: Project) -> str:
        if self.has_text_selection:
            return self.selection_from_text(p, False)
        if self.focused_selection:
            return self.focused_selection
        raise RuleError("Select some text first.")

    def _after_coding(self, code: str, target: str) -> None:
        self.note_used(code)
        self.focused_selection = target
        self.inspector_tab = "selection"
        self.palette_visible = False
        if self.has_text_selection:
            self.clear_text_selection()
        self.emit("palette")
        self.emit("selection")

    def apply_code(self, code_key: str) -> None:
        if code_key in self.project.apriori_codes:
            self.apply_apriori(code_key)
            return
        code = self.project.code(code_key)
        if code is None:
            return
        layer = self.active_layer
        if layer is not None and layer.is_deductive:
            self.show_problem(RuleError(f"{code.name} is an open code, and {layer.name} is a deductive layer: apply a "
                                        "priori codes here, or switch to an inductive layer."))
            return
        if code.kind is not CodeKind.OPEN:
            self.show_problem(RuleError(f"Selections are evidence for open codes. {code.name} is a theorising code: "
                                        "add open codes to it from the Code inspector."))
            return
        found = {}

        def change(p):
            s = self._target(p)
            found["s"] = s
            c = p.code(code_key)
            if c is not None and c.has_evidence(s):
                return
            p.add_evidence(code_key, s)
        if self.perform(f"Apply Open Code “{code.name}”", change) and "s" in found:
            self._after_coding(code_key, found["s"])

    def apply_new_code(self, name: str) -> None:
        trimmed = textfold.trim(name)
        if not trimmed:
            return
        if self.active_is_deductive:
            self.apply_new_apriori(trimmed)
            return
        existing = self.project.code_named(trimmed, self.active_layer_key)
        if existing is not None and existing.kind is CodeKind.OPEN:
            self.apply_code(existing.key)
            return
        made = {}

        def change(p):
            s = self._target(p)
            c = p.add_code(self.active_layer_key, CodeKind.OPEN, trimmed, by=self.current_researcher or "")
            p.add_evidence(c, s)
            made["c"], made["s"] = c, s
        if self.perform(f"New Open Code “{trimmed}”", change) and made:
            self._after_coding(made["c"], made["s"])

    def apply_quick_code(self, slot: int) -> None:
        if not 1 <= slot <= 9:
            return
        key = self.quick_codes[slot - 1]
        if not key:
            self.notify(f"Quick code {slot} isn't set yet in this layer. The first nine codes you use get 1–9; or "
                        "right-click a code and choose Quick Code.")
            return
        self.apply_code(key)

    def highlight_only(self) -> None:
        made = {}
        if self.perform("Highlight", lambda p: made.setdefault("s", self.selection_from_text(p, False))) and made:
            self.focused_selection = made["s"]
            self.inspector_tab = "selection"
            self.clear_text_selection()

    def toggle_irrelevant(self) -> None:
        if self.has_text_selection:
            made = {}
            if self.perform("Mark Irrelevant", lambda p: made.setdefault("s", self.selection_from_text(p, True))):
                self.focused_selection = made.get("s")
                self.clear_text_selection()
        elif self.focused_selection:
            key = self.focused_selection
            s = self.project.selection(key)
            if s is not None:
                self.perform("Mark Relevant" if s.irrelevant else "Mark Irrelevant",
                             lambda p: p.set_irrelevant(key, not s.irrelevant))

    def delete_selection(self, key: str) -> None:
        self.perform("Delete Selection", lambda p: p.delete_selection(key))
        if self.focused_selection == key:
            self.focused_selection = None
        self.lost_selections.discard(key)
        self.emit("selection")

    def delete_focused_selection(self) -> None:
        if self.focused_selection:
            self.delete_selection(self.focused_selection)

    def remove_code(self, code: str, selection: str) -> None:
        c = self.project.code(code)
        self.perform(f"Remove {c.name if c else 'Code'}", lambda p: p.remove_evidence(code, selection))

    def resize_focused_to_text_selection(self) -> None:
        key = self.focused_selection
        file = self.text_selection_file
        if not key or not self.has_text_selection or not file:
            return
        try:
            spans = self.coding_spans(self.text_selection, file)
        except RuleError as e:
            self.show_problem(e)
            return
        pages = self.pages(file)
        q = quote(spans, pages) if pages else self.text_selection_quote
        if self.perform("Change Selection", lambda p: p.resize_selection(key, spans, q)):
            self.lost_selections.discard(key)
            self.clear_text_selection()

    def step_selection(self, step: int) -> None:
        file = self.open_file_key
        layer = self.active_layer
        lst = layer.selections.get(file, []) if file and layer else []
        if not lst:
            return
        keys = [s.key for s in lst]
        if self.focused_selection in keys:
            nxt = (keys.index(self.focused_selection) + step) % len(keys)
        else:
            nxt = 0 if step > 0 else len(keys) - 1
        self.show_selection(keys[nxt])

    # Codes ------------------------------------------------------------------------------------------

    def new_code(self, kind: CodeKind, name: str, parent: Optional[str] = None,
                 child: Optional[str] = None) -> Optional[str]:
        on_code_pages = self.page in ("openCodes", "theorisingCodes")
        joined = (self.index.layer_of.get(parent) if parent else None) or \
                 (self.index.layer_of.get(child) if child else None)
        il = self.inductive_layer
        layer = joined or ((il.key if il else None) if (on_code_pages or self.active_is_deductive) else None) \
            or self.active_layer_key
        existing = self.project.code_named(name, layer)
        if existing is not None:
            what = "an open" if existing.kind is CodeKind.OPEN else "a theorising"
            self.show_problem(RuleError(f"This layer already has {what} code called “{existing.name}”."))
            return None
        made = {}

        def change(p):
            c = p.add_code(layer, kind, name, by=self.current_researcher or "")
            if parent:
                p.add_evidence(parent, c)
            if child:
                p.add_evidence(c, child)
            made["c"] = c
        self.perform("New Open Code" if kind is CodeKind.OPEN else "New Theorising Code", change)
        c = made.get("c")
        if c:
            if on_code_pages:
                self.set_page("openCodes" if kind is CodeKind.OPEN else "theorisingCodes")
                self.table_selection = c
                self.emit("changed")
            elif item_kind(self.page) == "code":
                self.notify(f"Created “{name}”.", action_title="Open", action=lambda: self.open_key(c))
            else:
                self.show("code:" + c)
        return c

    def edit_code(self, key: str, change) -> None:
        def apply(p):
            c = p.code(key)
            if c is not None:
                change(c)
        self.edit(apply)

    def edit_file(self, key: str, change) -> None:
        def apply(p):
            f = p.files.get(key)
            if f is not None:
                change(f)
        self.edit(apply)

    def delete_code(self, key: str) -> None:
        c = self.project.code(key)
        if c is None:
            return
        self.perform("Delete Open Code" if c.kind is CodeKind.OPEN else "Delete Theorising Code",
                     lambda p: p.delete_code(key))
        if key in self.quick_codes:
            self.assign_quick_code(None, self.quick_codes.index(key) + 1)

    def add_evidence(self, code: str, target: str) -> None:
        self.perform("Add Evidence", lambda p: p.add_evidence(code, target))

    # Layers --------------------------------------------------------------------------------------------

    def move_to_layer(self, item: str, layer: str) -> None:
        L = self.project.layer(layer)
        name = L.name if L else "layer"
        moved = {}
        if not self.perform(f"Move to {name}", lambda p: moved.setdefault("c", p.move(item, layer))):
            return
        comp = moved.get("c") or LayerComponent()
        n = len(comp.selections)
        self.notify(f"Moved {n} {_s(n, 'selection', 'selections')}, {self.code_counts(list(comp.codes))} to {name}.",
                    action_title=f"Switch to {name}", action=lambda: self.set_active_layer(layer))
        self.focused_selection = None

    def code_counts(self, keys: list) -> str:
        o = sum(1 for k in keys if (c := self.project.code(k)) is not None and c.kind is CodeKind.OPEN)
        t = len(keys) - o
        return f"{o} open {_s(o, 'code', 'codes')} and {t} theorising {_s(t, 'code', 'codes')}"

    def add_layer(self, name: str, kind: LayerKind) -> None:
        made = {}
        self.perform("New Layer", lambda p: made.setdefault(
            "l", p.add_layer(name, kind, researcher=self.current_researcher or "")))
        if made.get("l"):
            self.set_active_layer(made["l"])

    def delete_layer(self, key: str) -> None:
        self.perform("Delete Layer", lambda p: p.delete_layer(key))

    # Files ------------------------------------------------------------------------------------------------

    def add_file_paths(self, paths: list) -> list:
        """Adds files (absolute paths) from the full-texts folder; returns the
        names of those outside it."""
        ft = self.full_texts
        if ft is None:
            return []
        outside, rels = [], []
        for path in paths:
            rel = ft.relative_path(path)
            if rel is None:
                outside.append(os.path.basename(str(path)))
                continue
            if FileKind.for_path(rel) is None:
                continue
            if self.project.file_at(rel) is None:
                rels.append(rel)
        self.add_files(rels)
        if outside:
            self.error(f"These files aren't in the full-texts folder, so they weren't added: {', '.join(outside)}.\n\n"
                       "QDVC Empirics never copies files into the full-texts folder; move them there yourself, then "
                       "add them.")
        return outside

    def scan_for_new_files(self) -> list:
        ft = self.full_texts
        if ft is None:
            return []
        known = {f.path for f in self.project.files.values()}
        consent = {i.consent_form for i in self.project.interviewees if i.consent_form}
        names = {x for x in (self.project.settings.researcher_names_file,
                             self.project.settings.interviewee_names_file) if x}
        return ft.uncatalogued(known, consent | names)

    def add_files(self, paths: list) -> None:
        ft = self.full_texts
        if ft is None or not paths:
            return
        added = []

        def change(p):
            for path in paths:
                if p.file_at(path) is not None:
                    continue
                kind = FileKind.for_path(path)
                if kind is None:
                    continue
                try:
                    fp = ft.fingerprint(path)
                except OSError:
                    fp = ""
                added.append(p.add_file(path, kind, fingerprint=fp))
        self.perform("Add File" if len(paths) == 1 else "Add Files", change)
        if added:
            if self.page != "files":
                self.set_page("files")
            self.table_selection = added[0]
            self.emit("changed")

    def remove_file(self, key: str) -> None:
        self.perform("Remove File", lambda p: p.remove_file(key))
        self.documents.forget(key)

    def set_status(self, status: CodingStatus, file: str) -> None:
        self.perform("Set Status", lambda p: setattr(p.files[file], "status", status) if file in p.files else None)

    def next_uncoded_file(self) -> None:
        files = self.visible_files
        keys = [f.key for f in files]
        start = keys.index(self.open_file_key) if self.open_file_key in keys else -1
        rotated = files[start + 1:] + files[:start + 1]
        nxt = next((f for f in rotated if f.status is not CodingStatus.CODED and f.key != self.open_file_key), None)
        if nxt is not None:
            self.move_on(nxt.key)
        else:
            self.notify("Every file is marked Coded.")

    def set_consent_form(self, interviewee: str, path) -> None:
        ft = self.full_texts
        if ft is None:
            return
        rel = ft.relative_path(path)
        if rel is None:
            self.error("Consent forms must be inside the full-texts folder (never in the workspace). Move it there "
                       "first.")
            return

        def change(p):
            i = p.interviewee(interviewee)
            if i is not None:
                i.consent_form = rel
        self.perform("Set Consent Form", change)

    # Tags (deductive and inductive coding alike) ---------------------------------------------------------

    def tag(self, key: str) -> Optional[Tag]:
        c = self.project.code(key)
        if c is not None:
            return Tag(c.key, c.name, c.description, c.colour, False)
        a = self.project.apriori_codes.get(key)
        if a is not None:
            return Tag(a.key, a.name, a.definition, a.colour, True)
        return None

    def tags_of(self, selection: str, layer=None) -> list:
        if layer is None:
            lk = self.index.layer_of.get(selection)
            layer = self.project.layer(lk) if lk else None
            if layer is None:
                return []
        if layer.is_deductive:
            keys = self.index.apriori_for_selection.get(selection, [])
            tags = [self.tag(k) for k in keys if k in self.project.apriori_codes]
        else:
            keys = self.index.codes_for_selection.get(selection, [])
            tags = [self.tag(k) for k in keys if k in layer.codes]
        return sorted((t for t in tags if t), key=lambda t: textfold.standard_key(t.name))

    @property
    def active_tags(self) -> list:
        layer = self.active_layer
        if layer is None:
            return []
        if layer.is_deductive:
            return [self.tag(k) for k in self.project.apriori_codes]
        return [self.tag(c.key) for c in layer.codes.values() if c.kind is CodeKind.OPEN]

    def selection_colour(self, s, layer) -> str:
        if s.segment is not None:
            return PROTOCOL_SEGMENT_COLOUR
        if layer.is_deductive:
            named = [(self.project.apriori_codes[k].name, self.project.apriori_codes[k].colour)
                     for k in self.index.apriori_for_selection.get(s.key, []) if k in self.project.apriori_codes]
        else:
            named = [(layer.codes[k].name, layer.codes[k].colour)
                     for k in self.index.codes_for_selection.get(s.key, []) if k in layer.codes]
        if not named:
            return "#8e8e93"
        return min(named, key=lambda nc: textfold.fold_chars(nc[0]))[1] or "#8e8e93"

    def show_tag(self, key: str) -> None:
        if self.project.code(key) is not None:
            self.show_code(key)
        elif key in self.project.apriori_codes:
            self.show("aprioriCode:" + key)

    def evidence_memo(self, code: str, selection: str) -> str:
        if code in self.project.apriori_codes:
            lk = self.index.layer_of.get(selection)
            L = self.project.layer(lk) if lk else None
            for e in (L.apriori_evidence.get(code, []) if L else []):
                if e.target == selection:
                    return e.memo
            return ""
        c = self.project.code(code)
        return c.memo(selection) if c else ""

    def set_evidence_memo(self, code: str, selection: str, memo: str) -> None:
        if code in self.project.apriori_codes:
            self.edit(lambda p: p.set_apriori_memo(code, selection, memo))
        else:
            self.edit(lambda p: p.set_memo(code, selection, memo))

    def remove_tag(self, code: str, selection: str) -> None:
        apc = self.project.apriori_codes.get(code)
        if apc is not None:
            self.perform(f"Remove {apc.name}", lambda p: p.remove_apriori_evidence(code, selection))
        else:
            self.remove_code(code, selection)

    # A priori coding and protocol segments -------------------------------------------------------------

    def apply_apriori(self, key: str) -> None:
        apc = self.project.apriori_codes.get(key)
        if apc is None:
            return
        layer = self.active_layer
        if layer is None or not layer.is_deductive:
            name = layer.name if layer else "this layer"
            self.show_problem(RuleError(f"{apc.name} is an a priori code, and {name} is an inductive layer: switch to "
                                        "a deductive layer to apply it."))
            return
        found = {}

        def change(p):
            s = self._target(p)
            found["s"] = s
            L = p.layer(layer.key)
            if L is not None and any(e.target == s for e in L.apriori_evidence.get(key, [])):
                return
            p.add_apriori_evidence(key, s)
        if self.perform(f"Apply A Priori Code “{apc.name}”", change) and "s" in found:
            self._after_coding(key, found["s"])

    def apply_new_apriori(self, name: str) -> None:
        existing = self.project.apriori_code_named(name)
        if existing is not None:
            self.apply_apriori(existing.key)
            return
        made = {}

        def change(p):
            s = self._target(p)
            c = p.add_apriori_code(name, by=self.current_researcher or "")
            p.add_apriori_evidence(c, s)
            made["c"], made["s"] = c, s
        if self.perform(f"New A Priori Code “{name}”", change) and made:
            self._after_coding(made["c"], made["s"])
            c = made["c"]
            self.notify(f"Created the a priori code “{name}”. Add its definition on its page.", action_title="Open",
                        action=lambda: self.show("aprioriCode:" + c))

    def protocol_key_for_file(self, file: str) -> Optional[str]:
        l = self.active_layer
        return l.protocols.get(file) if l else None

    def segment_protocols(self, file: str) -> list:
        if not self.active_is_deductive:
            return []
        k = self.protocol_key_for_file(file)
        if k and k in self.project.protocols:
            return [self.project.protocols[k]]
        return self.project.sorted_protocols

    def protocol_item_title(self, item: str) -> str:
        found = self.project.protocol_item(item)
        if found is None:
            return "Deleted item"
        n = self.project.protocol_item_number(item)
        return (f"{n} " if n else "") + (found[1].label or "Untitled")

    def segment_title(self, segment) -> str:
        return self.protocol_item_title(segment.item) + " · " + segment.part.label

    def open_protocol_palette(self, part: ProtocolPart) -> bool:
        layer = self.active_layer
        if not self.can_code or layer is None:
            return False
        if not layer.is_deductive:
            self.notify("Protocol segments are marked on deductive layers. Switch layer in the header bar.")
            return True
        file = self.text_selection_file or (self.index.file_of.get(self.focused_selection)
                                            if self.focused_selection else None) or self.open_file_key or ""
        if not self.segment_protocols(file):
            self.notify("There are no protocols yet. Make one on the Protocols page.", action_title="Protocols",
                        action=lambda: self.set_page("protocols"))
            return True
        self.palette_visible = False
        self.protocol_palette = part
        self.emit("palette")
        return True

    def open_code_palette(self) -> bool:
        if not self.can_code:
            return False
        self.protocol_palette = None
        self.palette_visible = True
        self.emit("palette")
        return True

    def close_palettes(self) -> None:
        if self.palette_visible or self.protocol_palette is not None:
            self.palette_visible = False
            self.protocol_palette = None
            self.emit("palette")

    def mark_segment(self, item: str, part: ProtocolPart) -> None:
        segment = ProtocolSegment(item, part)
        found = {}

        def change(p):
            if self.has_text_selection:
                found["s"] = self.selection_from_text(p, False, segment)
            elif self.focused_selection:
                p.set_segment(self.focused_selection, segment)
                found["s"] = self.focused_selection
            else:
                raise RuleError("Select some text first.")
        ok = self.perform(f"Mark {part.label}", change)
        self.protocol_palette = None
        self.emit("palette")
        if ok and "s" in found:
            self.focused_selection = found["s"]
            self.inspector_tab = "selection"
            if self.has_text_selection:
                self.clear_text_selection()
            self.emit("selection")

    def clear_segment(self, selection: str) -> None:
        self.perform("Unmark Protocol Segment", lambda p: p.set_segment(selection, None))

    def set_file_protocol(self, protocol_key: Optional[str], layer: str, file: str) -> None:
        self.perform("Clear Protocol" if protocol_key is None else "Set Protocol",
                     lambda p: p.set_protocol(protocol_key, layer, file))

    def protocol_summary(self, layer: str, file: str, item: str) -> str:
        L = self.project.layer(layer)
        return (L.framework.get(file) or {}).get(item, "") if L else ""

    def set_protocol_summary(self, text: str, layer: str, file: str, item: str) -> None:
        if text == self.protocol_summary(layer, file, item):
            return
        self.edit(lambda p: p.set_framework_summary(text, layer, file, item))

    def new_protocol(self) -> None:
        made = {}
        self.perform("New Protocol", lambda p: made.setdefault("k", p.add_protocol("New Protocol")))
        if made.get("k"):
            # Made to be filled in: it opens in its editor.
            self.edit_protocol_items(made["k"])

    def add_protocol_item(self, protocol_key: str) -> None:
        self.perform("Add Protocol Item", lambda p: p.add_protocol_item(protocol_key, ""))

    def edit_protocol(self, key: str, change) -> None:
        def apply(p):
            pr = p.protocols.get(key)
            if pr is None:
                return
            pr2 = pr.clone()
            change(pr2)
            try:
                p.update_protocol(pr2)
            except RuleError:
                pass
        self.edit(apply)

    def move_protocol_item(self, protocol_key: str, item: str, step: int) -> None:
        def change(p):
            pr = p.protocols.get(protocol_key)
            keys = [i.key for i in pr.items] if pr else []
            if item not in keys:
                return
            i = keys.index(item)
            j = i + step
            if 0 <= j < len(keys):
                pr.items[i], pr.items[j] = pr.items[j], pr.items[i]
        self.perform("Move Protocol Item", change)

    def segment_count(self, item: str) -> int:
        return sum(1 for l in self.project.layers for s in l.all_selections
                   if s.segment is not None and s.segment.item == item)

    def files_following(self, protocol_key: str) -> list:
        out = []
        for f in self.project.sorted_files:
            layers = [l for l in self.project.deductive_layers if l.protocols.get(f.key) == protocol_key]
            if layers:
                out.append((f, layers))
        return out

    def delete_protocol_item(self, item: str) -> None:
        self.perform("Delete Protocol Item", lambda p: p.delete_protocol_item(item))

    def delete_protocol(self, key: str) -> None:
        self.perform("Delete Protocol", lambda p: p.delete_protocol(key))

    def new_apriori_code(self) -> None:
        made = {}

        def change(p):
            name, n = "New A Priori Code", 2
            while p.apriori_code_named(name) is not None:
                name = f"New A Priori Code {n}"
                n += 1
            made["k"] = p.add_apriori_code(name, by=self.current_researcher or "")
        self.perform("New A Priori Code", change)
        if made.get("k"):
            self.show("aprioriCode:" + made["k"])

    def edit_apriori_code(self, key: str, change) -> None:
        def apply(p):
            c = p.apriori_codes.get(key)
            if c is not None:
                change(c)
        self.edit(apply)

    def links_to(self, apc: str) -> list:
        out = [(c, l) for L in self.project.layers for c in L.codes.values() for l in c.links if l.apriori_code == apc]
        return sorted(out, key=lambda cl: textfold.standard_key(cl[0].name))

    def delete_apriori_code(self, key: str) -> None:
        self.perform("Delete A Priori Code", lambda p: p.delete_apriori_code(key))
        if key in self.quick_codes:
            self.assign_quick_code(None, self.quick_codes.index(key) + 1)

    # Pages, merging, time indicators, progress --------------------------------------------------------

    def rotate_page(self, file: str, page: int, degrees: int) -> None:
        self.perform("Rotate Page Left" if degrees < 0 else "Rotate Page Right",
                     lambda p: p.rotate_page(file, page, degrees))

    def reset_page_rotation(self, file: str, page: int) -> None:
        self.perform("Show Page Unrotated", lambda p: p.reset_page_rotation(file, page))

    def merge_candidates(self, key: str) -> list:
        file = self.index.file_of.get(key)
        pages = self.pages(file) if file else None
        return self.project.merge_candidates(key, pages) if pages is not None else []

    def merge_title(self, key: str, other: str) -> str:
        a, b = self.project.selection(key), self.project.selection(other)
        if a is None or b is None or not a.spans or not b.spans:
            return "Merge Selections"
        return "Merge with Previous Selection" if b.first.less(a.first) else "Merge with Next Selection"

    def merge_selections(self, key: str, other: str) -> None:
        file = self.index.file_of.get(key)
        pages = self.pages(file) if file else None
        if pages is None:
            return
        made = {}
        if self.perform("Merge Selections", lambda p: made.setdefault("k", p.merge_selections(key, other, pages))):
            merged = made.get("k")
            for k in (key, other):
                if k != merged:
                    self.lost_selections.discard(k)
            self.focused_selection = merged
            self.inspector_tab = "selection"
            self.emit("selection")

    def time_indicators(self, file: str) -> list:
        if file in self.documents.time_indicators:
            return self.documents.time_indicators[file]
        pages = self.pages(file)
        f = self.project.files.get(file)
        if pages is None or f is None:
            return []
        spans = PG.spans(pages, f.kind is FileKind.PDF)
        self.documents.time_indicators[file] = spans
        return spans

    def coding_progress(self, file: str) -> Optional[PG.CodingProgress]:
        key = file + "|" + self.active_layer_key
        cached = self.documents.progress.get(key)
        if cached is not None and cached[0] == self.change_count:
            return cached[1]
        pages = self.pages(file)
        if pages is None:
            return None
        headers = [t.header for t in self.turns(file)]
        value = PG.CodingProgress.of(self.project, self.active_layer_key, file, pages, ignoring=headers)
        self.documents.progress[key] = (self.change_count, value)
        return value

    # Projects-wide helpers for pages -------------------------------------------------------------------

    def file_title(self, key: str) -> str:
        f = self.project.files.get(key)
        return f.display_title if f else ""

    def item_title(self, key: str) -> str:
        p = self.project
        if key in p.files:
            return p.files[key].display_title
        c = p.code(key)
        if c is not None:
            return c.name
        if key in p.protocols:
            return p.protocols[key].title
        if key in p.apriori_codes:
            return p.apriori_codes[key].name
        if key in p.attribute_sheets:
            return p.attribute_sheets[key].title
        name = self.person_name(key)
        return name or key

    def item_kind_label(self, key: str) -> str:
        p = self.project
        if key in p.files:
            return "Empirical File"
        c = p.code(key)
        if c is not None:
            return c.kind.label
        if p.interviewee(key) is not None:
            return "Interviewee"
        if p.researcher(key) is not None:
            return "Researcher"
        return ""
