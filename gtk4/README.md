# QDVC Empirics for GNOME

Qualitative data analysis of interview transcripts, field notes and
articles: highlight selections, code them to open codes, build theorising
codes from those, write down why each piece of evidence counts, answer
attribute sheets about files and codes, and keep it all in a folder of plain
YAML files that diffs cleanly in Git.

A GNOME app built with GTK 4 and libadwaita, packaged as a Flatpak for local
use, and the companion of [QDVC Empirics for macOS](../macos/README.md): the
two editions read and write the same workspace, byte for byte, so co-authors
on a Mac and on Linux can share one through Git.

![A transcript on the Main Inductive layer, with a selection focused in the inspector](docs/screenshots/transcript-light.png)

## Two folders, kept apart

Every project has two folders:

- The **workspace**: the analysis, as small YAML files (one per code, one
  per file's selections in each layer, one per attribute sheet response
  sheet…), meant to be tracked in Git and shared with co-authors. The format
  is documented in [../docs/FILE_FORMAT.md](../docs/FILE_FORMAT.md).
- The **full-texts folder**: the transcripts, PDFs and signed consent forms.
  It never goes into the workspace or Git. The app reads it, and writes to
  it only when you confirm an edit to a text file's text (a typo in a
  transcript, say). Its location is remembered per project on each computer,
  never in the workspace; Preferences › Privacy forgets it.

**Offline.** The app never connects to the network. The Flatpak has no
network permission at all (no `--share=network`), which you can check in
Flatseal; links in PDFs are not followed; it needs nothing beyond the GNOME
runtime and Poppler (its YAML reader and writer are its own); and a unit
test fails if a networking API appears in the sources or the manifest grants
network access.

## What it does

Everything the macOS edition does, laid out for GNOME (see
[docs/DESIGN.md](docs/DESIGN.md)); the macOS README describes the workflow
in full. In short:

- A **welcome page** to create or open a project, with recent projects; or
  the last project reopens at launch (Preferences).
- A **sidebar** with five sections: Project (Empirical Files, Researchers,
  Layers, Project Settings), Deductive (Protocols, Interviewees, Attribute
  Sheets, A Priori Codes), Inductive (Open Codes, Theorising Codes), Reports
  (Inductive Coding Chart, Interactions Chart, Attribute Sheet Report,
  Protocol Responses, Protocol Outcomes) and the **Working Area** (the items
  you are working on; right-click to reorder or remove, or Ctrl+W to take the
  page on show out of it, as with a tab), with the project's coding progress
  at its foot.
- An **inspector** on the right (F9) that follows the page.
- **Working identifiers** (`EF 3`, `OC 12`, `AST 2`…) everywhere, as on
  macOS: in the No. columns, the Working Area, the inspector, the code
  palette (type `oc 12`) and the reports.
- **List pages** as sortable tables with a filter; double-click a row to
  open its page. Tables of items that attribute sheets apply to can show
  any question as a column (Columns menu at the foot); which questions show
  is saved in the workspace for everyone.
- **Coding a file**: text and Markdown in a calm reading column (serif,
  adjustable size, line spacing and margins), PDFs rendered with Poppler on
  their own pages. Coding stripes and code labels in the right margin,
  protocol segments with labels and summary bubbles in the left margin, the
  speakers of each turn on the Interlocutor layer, other layers'
  selections as underlines. Select text, then press Return or K for the
  **code palette**, 1…9 for quick codes, H to highlight, 0 for irrelevant,
  Q / A to mark a protocol prompt or response on a deductive layer; T, P, S
  select a turn, paragraph or sentence. A thin bar shows how much of the
  file is coded. Right-click for more: edit the text in place (written to
  the full-texts file after you confirm, with every selection adjusted),
  merge adjacent selections, rotate a PDF page (saved in the workspace).
  Double-click a coded highlight (or an open-code underline, stripe or code
  name) for the Inductive Coding Chart with its open codes flashing, or a
  speaker's name for the Interactions Chart with that person flashing.
  Ctrl+F finds text in the file (as you type, ignoring case and accents;
  Return or Ctrl+G for the next match, Shift+Return or Ctrl+Shift+G for the
  previous). On an inductive layer, the top-right and bottom-right corners
  name up to three open codes above and below what is on screen, then "and
  N more"; click one to go there.
- **Code pages** with their evidence and interpretations; protocol pages
  (for reading, with Edit to change the items), a priori code, attribute
  sheet, researcher and interviewee pages; attribute sheet response sheets
  for each researcher.
- **Reports**: the inductive coding chart from files to open codes to
  theorising codes, the interactions chart (researchers, the files they
  share with interviewees, and the interviewees, linked by who speaks in each
  file: assigned speakers, or speakers whose labels are a person's name), the attribute sheet report, protocol responses (each
  file's summary per item, with the full answer a click away) and protocol
  outcomes (which codes answer which item); the tables copy or save as CSV.
  Either chart opens in a window of its own (Open in New Window); closing
  that window brings it back. Drag the edge of a column's heading to resize
  it (double-click the edge for the usual width).
- **Lines** (the header bar): 1 to 4 lines for the charts' items and the rows
  of Empirical Files, Open Codes, Theorising Codes, Protocol Responses,
  Protocol Outcomes and the code palette, so long titles show in full.
- **Real names** stay in mapping files in the full-texts folder; the eye
  button in the header bar (Ctrl+Shift+R) shows them.
- **Undo and redo** (Ctrl+Z, Ctrl+Shift+Z) of every change to the project,
  including text edits.

![A PDF with its catalogue in the inspector](docs/screenshots/pdf-light.png)

## Requirements

- Flatpak and flatpak-builder (`sudo apt install flatpak flatpak-builder`,
  `sudo dnf install flatpak flatpak-builder`).
- The GNOME 50 runtime and SDK from Flathub, installed once:

```sh
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user flathub org.gnome.Platform//50 org.gnome.Sdk//50
```

The runtime brings Python, PyGObject, pycairo, GTK 4 and libadwaita. The
GNOME runtime has no PDF library, so the manifest builds **Poppler** (and
its encoding data) from the release archives, pinned by checksum: the first
build downloads those two archives, and flatpak-builder keeps them for
later builds. That is the build's only download; the app itself has no
network access.

## Build and install

From the `gtk4/` folder:

```sh
scripts/build-app.sh --install   # check, test, build the Flatpak and install it for your user
scripts/build-app.sh --run       # build and start it
scripts/build-app.sh --bundle    # also write build/qdvc-empirics.flatpak
scripts/build-app.sh --uninstall # remove it (your workspaces and full texts are untouched)
scripts/build-app.sh --no-tests  # skip the unit tests
```

The app then appears in Activities and can be pinned to the Dock;
`flatpak run qdvc.empirics.gtk4app` starts it from a terminal (a workspace
folder may follow). Run the install again after pulling or editing the code:
a running copy is asked to quit (it saves first) and is restarted.

**Permissions** (Flatseal, or `flatpak info --show-permissions
qdvc.empirics.gtk4app`): no network; the home folder, for workspaces and
full-texts folders (`--filesystem=home`; with less, folders chosen in the
file chooser are granted one at a time, but the full-texts folder is
remembered by path, so it must stay reachable); Wayland or X11 and the GPU,
as any GTK app.

To try it, open a copy of the shared `../sample-workspace/` (main menu ›
Open Project…), then choose a copy of `../sample-full-texts/` as its
full-texts folder (offered when you open a file, or main menu › Choose
Full-Texts Folder…): two transcripts, field notes and a PDF, coded on an
inductive and a deductive layer.

**Developing** without the Flatpak, with the distribution's GTK 4,
libadwaita 1.5 or later and Poppler's GObject bindings (`python3-gi
python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-poppler-0.18` on Debian
and Ubuntu):

```sh
python3 qdvc_empirics.py [workspace]       # run from the checkout
python3 -m unittest discover -s tests      # the tests (add xvfb-run -a for the window test)
```

## Where things are stored

- Each workspace: only in its folder. Changes are written a moment after
  they are made, when the window loses the focus, and on quit. Files changed
  by Git or another editor are picked up when you come back to the window;
  Reload from Disk (Ctrl+R) re-reads them.
- The full texts: only in the full-texts folder, written only by a confirmed
  text edit.
- What belongs to this computer (where each project's full texts are, which
  researcher you are, the active layer, scroll positions, the Working Area,
  quick codes, reading preferences, recent projects, window size): in the
  Flatpak, `~/.var/app/qdvc.empirics.gtk4app/config/qdvc-empirics/config.yml`
  (`~/.config/qdvc-empirics/` when run from a checkout). It is not shared
  with the macOS edition, which keeps the same things in its own
  preferences.

## Keyboard shortcuts

All are listed in the app: main menu › Keyboard Shortcuts (Ctrl+?).

| Shortcut | Action |
| --- | --- |
| Ctrl+N | New item on the current page (file, researcher, protocol, interviewee, attribute sheet, a priori code, open or theorising code) |
| Ctrl+Shift+N / Ctrl+O | New / open project |
| Ctrl+Shift+A | Add files from the full-texts folder |
| Return, K (Ctrl+K from anywhere) | Code the selection (code palette) |
| 1 … 9 | Quick codes |
| Q / A | Mark as a protocol prompt / response (deductive layers) |
| 0 | Mark irrelevant / relevant |
| H | Highlight without a code |
| T / P / S | Select turn / paragraph / sentence |
| ] / [ | Next / previous selection |
| Delete | Delete the focused selection |
| Ctrl+Alt+] / Ctrl+Alt+[ | Next / previous file |
| Ctrl+Alt+N | Next file not yet coded |
| Ctrl+Alt+C | Mark the file as coded |
| Alt+1 … Alt+9, Alt+0 | Empirical Files, Researchers, Layers, Project Settings, Protocols, Interviewees, Attribute Sheets, A Priori Codes, Open Codes, Theorising Codes |
| Alt+← / Alt+→ | Back / forward |
| Ctrl+Shift+R | Show real names |
| Ctrl+Alt+I | Show or hide interlocutors |
| Ctrl++ / Ctrl+− / Ctrl+0 | Larger / smaller / default text |
| Ctrl+Alt+1 / 2 / 3 | Narrow / medium / wide margins |
| F9 | Inspector |
| Ctrl+Shift+1 | Welcome page |
| Ctrl+R, F5 | Reload from disk |
| Ctrl+Z / Ctrl+Shift+Z | Undo / redo |
| Ctrl+Shift+W | Close project |
| Ctrl+, / Ctrl+? | Preferences / keyboard shortcuts |
| Ctrl+F | Find in the file |
| Ctrl+G / Ctrl+Shift+G | Next / previous match |
| Ctrl+W | Close a chart's own window; in the main window, remove the page on show from the Working Area (else nothing), as ⌘W on macOS |
| Ctrl+Q | Quit |

The single-key shortcuts work when the document has the focus.

![The inductive coding chart](docs/screenshots/coding-chart-light.png)
