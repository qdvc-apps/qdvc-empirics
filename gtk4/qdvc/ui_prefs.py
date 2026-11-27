"""Toolkit-independent interface tables: the sidebar's pages and sections,
item icons, and every keyboard shortcut (registered as accelerators and
listed in Keyboard Shortcuts). GNOME conventions: Ctrl for ⌘; Alt+1…0 for
the pages (⌃⌘1…0 on macOS)."""

APP_ID = "qdvc.empirics.gtk4app"
APP_NAME = "QDVC Empirics"
PRGNAME = "qdvc-empirics"

#: (section, [(page, label, icon)])
SECTIONS = [
    ("Project", [("files", "Empirical Files", "x-office-document-symbolic"),
                 ("researchers", "Researchers", "avatar-default-symbolic"),
                 ("layers", "Layers", "view-continuous-symbolic"),
                 ("settings", "Project Settings", "document-properties-symbolic")]),
    ("Deductive", [("protocols", "Protocols", "view-list-ordered-symbolic"),
                   ("interviewees", "Interviewees", "x-office-address-book-symbolic"),
                   ("attributeSheets", "Attribute Sheets", "view-list-bullet-symbolic"),
                   ("aprioriCodes", "A Priori Codes", "user-bookmarks-symbolic")]),
    ("Inductive", [("openCodes", "Open Codes", "insert-text-symbolic"),
                   ("theorisingCodes", "Theorising Codes", "view-grid-symbolic")]),
    ("Reports", [("codingChart", "Inductive Coding Chart", "applications-science-symbolic"),
                 ("interactionsChart", "Interactions Chart", "emoji-people-symbolic"),
                 ("attributeSheetReport", "Attribute Sheet Report", "x-office-spreadsheet-symbolic"),
                 ("protocolResponses", "Protocol Responses", "view-list-symbolic"),
                 ("protocolOutcomes", "Protocol Outcomes", "x-office-presentation-symbolic")]),
]

PAGE_LABELS = {page: label for _, pages in SECTIONS for page, label, _ in pages}
PAGE_ICONS = {page: icon for _, pages in SECTIONS for page, _, icon in pages}

ITEM_ICONS = {
    "file": "x-office-document-symbolic", "code": "insert-text-symbolic", "theorising": "view-grid-symbolic",
    "protocol": "view-list-ordered-symbolic", "aprioriCode": "user-bookmarks-symbolic",
    "attributeSheet": "view-list-bullet-symbolic", "researcher": "avatar-default-symbolic",
    "interviewee": "x-office-address-book-symbolic", "pdf": "x-office-presentation-symbolic",
}

#: Alt+1 … Alt+0: the first ten pages, in sidebar order (as ⌃⌘1…0).
PAGE_SHORTCUTS = ["files", "researchers", "layers", "settings", "protocols", "interviewees", "attributeSheets",
                  "aprioriCodes", "openCodes", "theorisingCodes"]

#: (section, title, action or None (listed only), accelerators)
SHORTCUTS = [
    ("Project", "New project", "win.new-project", ["<Control><Shift>n"]),
    ("Project", "Open project", "win.open-project", ["<Control>o"]),
    ("Project", "New item on the current page", "win.new-item", ["<Control>n"]),
    ("Project", "Add files from the full-texts folder", "win.add-files", ["<Control><Shift>a"]),
    ("Project", "Reload from disk", "win.reload", ["<Control>r", "F5"]),
    ("Project", "Close project", "win.close-project", ["<Control><Shift>w"]),
    ("Coding (the document has the focus)", "Apply a code (code palette)", None, ["Return", "k"]),
    ("Coding (the document has the focus)", "Code palette from anywhere", "win.code-palette", ["<Control>k"]),
    ("Coding (the document has the focus)", "Quick codes 1 … 9", None, ["1", "9"]),
    ("Coding (the document has the focus)", "Mark as protocol prompt / response (deductive layers)", None,
     ["q", "a"]),
    ("Coding (the document has the focus)", "Mark irrelevant / relevant", None, ["0"]),
    ("Coding (the document has the focus)", "Highlight without a code", None, ["h"]),
    ("Coding (the document has the focus)", "Select turn / paragraph / sentence", None, ["t", "p", "s"]),
    ("Coding (the document has the focus)", "Next / previous selection", None, ["bracketright", "bracketleft"]),
    ("Coding (the document has the focus)", "Delete the focused selection", None, ["Delete"]),
    ("Coding (the document has the focus)", "Clear", None, ["Escape"]),
    ("Files", "Next file", "win.next-file", ["<Control><Alt>bracketright"]),
    ("Files", "Previous file", "win.previous-file", ["<Control><Alt>bracketleft"]),
    ("Files", "Next file not yet coded", "win.next-uncoded", ["<Control><Alt>n"]),
    ("Files", "Mark the file as coded", "win.mark-coded", ["<Control><Alt>c"]),
    ("View", "Find in the file", "win.find", ["<Control>f"]),
    ("View", "Next match", "win.find-next", ["<Control>g"]),
    ("View", "Previous match", "win.find-previous", ["<Control><Shift>g"]),
    ("View", "Back", "win.back", ["<Alt>Left"]),
    ("View", "Forward", "win.forward", ["<Alt>Right"]),
    ("View", "Show real names", "win.real-names", ["<Control><Shift>r"]),
    ("View", "Show or hide interlocutors", "win.interlocutors", ["<Control><Alt>i"]),
    ("View", "Larger text", "win.text-larger", ["<Control>plus", "<Control>equal"]),
    ("View", "Smaller text", "win.text-smaller", ["<Control>minus"]),
    ("View", "Default text size", "win.text-default", ["<Control>0"]),
    ("View", "Narrow margins", "win.margins-narrow", ["<Control><Alt>1"]),
    ("View", "Medium margins", "win.margins-medium", ["<Control><Alt>2"]),
    ("View", "Wide margins", "win.margins-wide", ["<Control><Alt>3"]),
    ("View", "Inspector", "win.inspector", ["F9"]),
    ("View", "Welcome page", "win.welcome", ["<Control><Shift>1"]),
    ("Edit", "Undo", "win.undo", ["<Control>z"]),
    ("Edit", "Redo", "win.redo", ["<Control><Shift>z", "<Control>y"]),
    ("Application", "Preferences", "app.preferences", ["<Control>comma"]),
    ("Application", "Keyboard shortcuts", "app.shortcuts", ["<Control>question"]),
    # Ctrl+W, as ⌘W on macOS: in a chart's own window, closes it (the chart
    # goes back to the main window); in the main window, takes the item on
    # show out of the Working Area, as if it were a tab bar; else nothing.
    ("Application", "Close a chart's window, or remove the page on show from the Working Area", "win.close",
     ["<Control>w"]),
    ("Application", "Quit", "app.quit", ["<Control>q"]),
] + [("Pages", label, f"win.page-{i}", [f"<Alt>{(i + 1) % 10}"])
     for i, label in enumerate(PAGE_SHORTCUTS)]

#: Colours (hex) for statuses and states, from the GNOME palette.
STATUS_COLOURS = {"not-started": "#9a9996", "in-progress": "#e66100", "coded": "#26a269"}
LINK_COLOURS = {"confirms": "#26a269", "refines": "#1c71d8", "extends": "#9141ac", "contradicts": "#c01c28",
                "not-covered": "#9a9996"}


def rgb(hexstr: str) -> tuple:
    h = (hexstr or "#8e8e93").lstrip("#")
    if len(h) != 6:
        h = "8e8e93"
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def readable(hexstr: str, dark: bool = False) -> tuple:
    """A code colour made dark (or light) enough to read as text."""
    r, g, b = rgb(hexstr)
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if dark:
        k = 0.85 / max(lum, 0.01) if lum < 0.6 else 1.0
        return (min(1, r * k), min(1, g * k), min(1, b * k))
    k = 0.42 / lum if lum > 0.42 else 1.0
    return (r * k, g * k, b * k)
