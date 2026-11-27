# QDVC Empirics for GNOME — Maintenance Guide

The shared conventions of the QDVC GTK apps are in the **QDVC Python desktop
applications specification**,
<https://github.com/qdvc-apps/qdvc-python-gtk-app-specification/>. This guide
covers only what is specific to this app, and every place it departs from
the specification (§4).

The one rule that matters most: **the workspace is the contract.** The files
the app writes are documented in [../../docs/FILE_FORMAT.md](../../docs/FILE_FORMAT.md),
shared with the macOS edition in `../macos`, and checked by the parity tests
against the shared `../sample-workspace/`. Any change to a file name or to
the bytes of a file is a format change: update FILE_FORMAT.md, both
editions and their tests together.

## 1. Layout

```
qdvc_empirics.py          entry point (checks Python, GTK 4, libadwaita ≥ 1.5, Poppler)
qdvc/                     pure core: no GTK imports
qdvc/gtk4/                the GTK 4 / libadwaita front-end (every module gtk4_*)
tests/                    test_core.py (core, parity, offline), test_session.py,
                          test_gtk4_smoke.py (stub-gi imports; the window with a display)
tests/stubs/gi/           the permissive fake gi used by the smoke test
data/                     desktop file, metainfo, launcher, icons (generated)
flatpak/                  the manifest, qdvc.empirics.gtk4app.yml
scripts/build-app.sh      checks, tests, builds and installs the Flatpak
tools/make_icon.py        regenerates data/icons/
tools/snapshot.py         renders every page and dialog to PNGs (xvfb-run)
docs/                     DESIGN, this guide, screenshots
```

The app is a port of the macOS edition and shares no code with it; each
module names the Swift files it was ported from.

### 1.1 Offline

The app must never access the network.

- **The Flatpak has no network permission**: the manifest has no
  `--share=network` (Flatpak's default is no network), and
  `scripts/build-app.sh` and `OfflineTests` refuse a manifest that grants
  it.
- **No networking in the sources**: no `socket`, `urllib`, `http`,
  `requests`, `webbrowser`, WebKit, Soup, `Gio.Socket*`, `Gtk.UriLauncher`
  or `show_uri` in `qdvc/` (`OfflineTests.FORBIDDEN`). Folders are shown in
  the file manager with `Gtk.FileLauncher`, a local D-Bus call (the OpenURI
  portal in the Flatpak). Links in PDFs are never followed: the PDF view
  has no link handling at all.
- **The full-texts folder is written in one place only**:
  `Session.save_text_edit`, after the user confirms an edit
  (`OfflineTests.test_only_one_write_to_full_texts`).
- **Building downloads only Poppler**: the GNOME runtime has no PDF
  library, so the manifest builds `poppler-data` and `poppler` from their
  release archives, pinned by SHA-256 (the versions and options Flathub's
  Evince uses, plus GObject introspection). Everything else is in the
  runtime; the YAML reader and writer (`qdvc/yamlio.py`) is a port of the
  suite's own, not PyYAML.

### 1.2 Poppler

`gtk4_widgets.poppler()` imports `Poppler 0.18` through GObject
introspection; `load_pdf` opens a document from bytes (the full texts are
read into memory, as on macOS) and returns each page's text, which the core
uses for offsets, quotes, fingerprints and progress. Without the typelib
(when run from a checkout) `qdvc_empirics.py` warns and a PDF's page says
what is missing; `build-app.sh` checks that the built Flatpak has it. To update Poppler, take the `url` and `sha256` of
both modules from Flathub's `org.gnome.Evince` manifest.

## 2. Modules

Pure core (`qdvc/`), with the macOS file each was ported from:

| Module | Responsibility | macOS origin |
| --- | --- | --- |
| `yamlio.py` | the suite's YAML subset: nodes, parser, emitter (shared with QDVC Case Manager) | `YAML.swift` |
| `records.py` | the records: files, layers, selections and spans, codes, protocols, segments, a priori codes, attribute sheets and response sheets, people, keys | `Model.swift` |
| `model.py` | `Project` (with the editing mixins), `ProjectSettings`, `ProjectIndex`, `WorkingIDs` | `Model.swift`, `Editing.swift` |
| `editing.py`, `deductive.py`, `textedits.py` | every change to a project and its rules; deductive changes; text edits, page rotation and merging | `Editing.swift`, `Deductive.swift`, `TextEdits.swift` |
| `encoding.py`, `workspace.py` | each workspace file; loading with repairs, saving by part, the signature for outside changes, atomic writes | `Encoding.swift`, `Workspace.swift` |
| `fulltexts.py` | the full-texts folder, normalisation, fingerprints, finding selections again | `FullTexts.swift`, `TextEdits.swift` |
| `interlocutors.py`, `progress.py`, `realnames.py` | speaker turns; time indicators and coding progress; real-name mapping files | `Interlocutors.swift`, `Progress.swift`, `RealNames.swift` |
| `reports.py` | the data behind the five reports | `Reports.swift` |
| `textfold.py`, `u16.py` | Foundation's whitespace, trimming and natural sort; UTF-16 offsets | — |
| `session.py` | all state and operations behind the window, undo and redo, debounced saves | `AppModel*.swift` |
| `config.py`, `ui_prefs.py` | what this computer remembers; pages, icons, `SHORTCUTS`, colours | `DeviceStore.swift`, `Style.swift` |

Front-end (`qdvc/gtk4/`):

| Module | Responsibility |
| --- | --- |
| `gtk4_app.py` | `Adw.Application`: accelerators from `ui_prefs.SHORTCUTS`, CSS, icon, app actions, About |
| `gtk4_window.py` | the main window: welcome, sidebar and Working Area, header bar (with the Lines menu), page routing, inspector, the charts' own windows, every `win.*` action (Ctrl+W: `close_command`), workflows with dialogs |
| `gtk4_document.py` | a file's page: `TextDocView`, `PdfDocView` (with `PdfPageArea`, `PdfMargin`), the code and protocol palettes, `ProgressStrip`, `CodingBar` |
| `gtk4_lists.py` | the list pages (`Gtk.ColumnView`) with question columns |
| `gtk4_inspector.py` | the inspector for every page |
| `gtk4_items.py` | the pages of single items |
| `gtk4_pages.py` | Layers and Project Settings |
| `gtk4_reports.py` | the five reports: `ChartPage` (both charts, drawn by `ChartArea`), `ChartWindow` (a chart in a window of its own, with its own `win.close`), `ChartPlaceholder`, and the three tables |
| `gtk4_dialogs.py` | sheets, Preferences, Keyboard Shortcuts |
| `gtk4_widgets.py` | CSS, small widgets, file and alert dialogs, the GLib scheduler, the Poppler loader |

### 2.1 Changes, saving and undo

As on macOS: `Session.perform(name, change)` snapshots the project
(`Project.clone()`; records are copied explicitly, never shared between
snapshots), applies the change, pushes the snapshot on the undo stack and
saves the parts that changed (`workspace.changed_parts`) 0.6 s later (via `Session.scheduler`, GLib timeouts
in the window, inert in the tests), when the window loses the focus, and on
quit. Typing in a field (names, memos, descriptions) uses `Session.edit`:
saved, but not an undo step, as on macOS. Text edits also keep the old text, so undoing one
writes the file back.

The window never changes the project itself: it calls the session and
listens. Listeners get `(event, arg)` with event one of `changed`, `page`,
`documents`, `notice`, `error`, `reveal`, `sheet`, `selection`, `palette`,
`prefs`, `edited`, `clear_text_selection`, `popout`, `flash`; the window
coalesces them into one idle refresh of the visible page, the inspector and
the charts' own windows. Pages that hold text fields rebuild only when their
structure changes, never under a field being typed in.

### 2.1.1 Charts, Ctrl+W and Lines

As on macOS (macos/docs/MAINTENANCE.md §2.0), with the logic in the session
so it is tested without GTK (`ChartAndTabTests`):

- `Session.pop_out(chart)` and `pop_in(chart)` keep `popped_out` and emit
  `popout`; the window opens or destroys a `ChartWindow` (an
  `Adw.ApplicationWindow` of the app). Closing that window (its close button,
  or Ctrl+W, which reaches the window's own `close` action) calls
  `MainWindow.chart_window_closed`, which pops the chart back in. Closing the
  main window or the project closes the charts' windows (`destroy()`, which
  doesn't emit `close-request`).
- `Session.speakers_by_file` (`InteractionsChart.speakers` in the core):
  who speaks in each file as the files show it, saved or matched by name.
  The Interactions Chart, a person's Transcripts and the Interviewees
  table's Transcripts column use it.
- `Session.flash_open_codes_at` (double-click on a character of a coded
  selection, highlighted or underlined: a capture-phase click gesture on the
  text view, claimed only then, so other double-clicks still select a word;
  a click gesture on a PDF page), `flash_open_codes_of` (double-click on a
  stripe or code name, from `_stripe_hits` and `_label_hits`) and
  `flash_person` (double-click on a speaker's name, from the hit boxes
  `_draw_left` records) call `flash_chart` (through `flash_codes`, which
  makes the codes' layer the chart's), which shows the chart's page (or
  presents its window) and emits `flash`; the chart takes the request with
  `take_flash` when it is built or told.
- Double-clicks on the text view and PDF pages are counted by
  `gtk4_document.DoubleClick` (GTK's double-click time and distance), not
  from the gesture's `n_press`: GtkTextView's own click gesture claims every
  press, which cancels the other gestures on the view and resets their
  count, so `n_press` never reached 2 there.
- Ctrl+W (`win.close`) in the main window calls
  `Session.close_working_area_tab`: the item on show leaves the Working
  Area and its neighbour shows. It no longer closes the main window (the
  window's close button and Ctrl+Q still do).
- `row_lines` (config, 1 to 4; the header bar's Lines menu, a stateful
  `win.row-lines` action) sets the charts' item height and, through
  `gtk4_lists.fit_lines`, the cells of the Files and Codes tables and the
  rows of Protocol Responses and Outcomes.
- A protocol's page (`gtk4_items.ProtocolPage`) builds a reader unless
  `Session.take_protocol_edit` says the editor was asked for
  (`edit_protocol_items`: a new protocol).

### 2.1.2 Speakers, find, off-screen codes and column widths

- Speaker detection (`interlocutors.candidates`) is the macOS rule
  (macos/docs/MAINTENANCE.md §2.0.1): labels heading two turns, or one turn
  in a form other speakers use when `looks_like_a_person`; a time after the
  name ("Name 0:12") is a header of its own.
- Find lives in the session (`show_find`, `set_find_query`, `find_next`,
  `find_status`, `run_find`; `FindTests`): `find_in` folds each character on
  its own (`textfold`), so a match's offsets map back to the text. The text
  view applies `found` tags with a raised priority; the PDF page draws the
  matches over the highlights and the selection. `FindBar` is a
  `Gtk.SearchEntry` (its `next-match` and `previous-match` signals give
  Ctrl+G and Ctrl+Shift+G).
- Off-screen codes (`reports.offscreen_codes`, `gtk4_document.CodeHints`):
  two cards on the document page's overlay. `hint_marks()` on the text and
  PDF views gives the active layer's selections in the scrolled content's
  coordinates and the visible range from the vertical adjustment; the
  adjustment's `value-changed` and `changed` queue one idle update, and the
  cards are rebuilt only when the hints change. The PDF view caches its
  marks until it is refreshed or its layout changes.
- Chart columns: `ChartArea.col_w` (config `chart_widths`, per chart, 0 for
  the usual width; `gtk4_reports.chart_widths` reads it back, since the
  config returns numbers inside mappings as strings). A drag gesture claims
  the press only on a heading's edge (`_handle_at`), so clicks on items
  still select.
- The code palette's rows use `fit_lines` with `row_lines`.

### 2.2 Offsets

Selections store UTF-16 offsets (`TextSpan(page, start, length)`, `page`
`None` for a text file). `u16.U16` wraps a page's text with conversions
both ways; `TextDocView._iter` and `_u` convert at the text view, and the
PDF view converts Poppler's character indices the same way. PDF selections
are checked against their quotes when a file's pages are first read
(`Session.realign_pdf_selections`): see DESIGN.md.

## 3. Behaviour to preserve

- Rendering the shared sample's files gives the same bytes as the macOS
  edition wrote (`ParityTests`), and saving an unchanged workspace writes
  nothing. `yamlio` chooses plain, quoted, flow and block styles exactly as
  the Swift emitter does.
- Working identifiers number each kind by Foundation's natural,
  case-insensitive order (`textfold.standard_key`), as on macOS.
- A file that failed to load is never overwritten.
- Atomic writes keep the file's mode.
- The core tests are ports of the macOS `CoreTests`: keep them in step.
- Row titles in libadwaita are markup: escape text from the workspace
  (`w.esc`) before using it as a row title or subtitle.
- Icons must exist outside Adwaita's `legacy/` set, which newer runtimes
  drop.

## 4. Deviations from the specification

| Spec | This app | Why |
| --- | --- | --- |
| §1, §2, §3, §8: GTK 3 primary front-end, `--gtk3`/`--gtk4` dispatcher, `ui_backend` | **GTK 4 / libadwaita only**; `--gtk4` is accepted and ignored. No `docs/MAINTENANCE_GTK3_GTK4.md`. | A GNOME-native port, as QDVC Case Manager for GNOME. `qdvc/` is pure, so a GTK 3 front-end could be added without touching the core. |
| §4: PyYAML required | Not used: `qdvc/yamlio.py`, the suite's own YAML (also for the config). | Byte parity with the macOS edition, and nothing to add to the Flatpak. |
| §4: no dependencies beyond PyGObject | Poppler (GObject introspection), built in the Flatpak. | Coding PDFs needs a PDF renderer with text positions; the GNOME runtime has none. |
| §7.1: application ID `qdvc.<App>` | `qdvc.empirics.gtk4app` | Chosen for the Flatpak; the GApplication ID, desktop file, icon and metainfo all use it. |
| §7.3: a stock themed icon, no bundled image | A bundled icon, installed in the Flatpak; `x-office-document` when run from a checkout. | The app should be recognisable in the Dock; Flatpak apps export their own icon. |
| §7.4, README: a `.desktop` launcher installed in `~/.local` | Installed by Flatpak, named after the application ID. | Requested: Flatpak only. |
| §9: `Adw.PreferencesWindow`, `Adw.MessageDialog`, `Adw.AboutWindow` | `Adw.PreferencesDialog`, `Adw.AlertDialog`, `Adw.AboutDialog` (libadwaita 1.5). | The window forms are deprecated from libadwaita 1.6. |
| §9: `Adw.ViewStack` for a multi-view app | `Adw.NavigationSplitView` with a sidebar and an inspector. | Fifteen pages, item pages and a Working Area: a sidebar, as in Settings and Files. |
| §6: optional index; `validate()` report | `ProjectIndex`, rebuilt after every change; what loading repaired is reported in a toast. | As on macOS. |

## 5. Tasks

**Add a command.** Add the `win.*` action in `MainWindow._install_actions`,
its enabled state in `update_actions`, the menu item, and, with a shortcut,
an entry in `ui_prefs.SHORTCUTS` (which registers the accelerator and lists
it in Keyboard Shortcuts). A single-key coding shortcut goes in
`gtk4_document.handle_coding_key` and in `SHORTCUTS` with no action.

**Change the model or the format.** Put the logic in `session.py` or a pure
module, with a test in `tests/test_core.py` or `tests/test_session.py`, and
port it to the macOS edition (or from it). A format change also updates
`../docs/FILE_FORMAT.md` and, if the sample changes, both editions' parity
tests (`MAKE_SAMPLE` in the macOS tests writes the sample).

**Change the runtime.** Change `runtime-version` in the manifest; the build
script reads it from there. libadwaita 1.5 is the minimum the code uses.

**Change the icon.** Edit `tools/make_icon.py` and run it.

**Check the UI without a desktop.**
`xvfb-run -a python3 tools/snapshot.py /tmp/shots` (add `--dark`) opens a
copy of the sample, codes a little, renders every page and the dialogs, and
fails if any step raises.

## 6. Tests

```sh
python3 -m unittest discover -s tests               # also run by scripts/build-app.sh
xvfb-run -a python3 -m unittest discover -s tests   # with the window test
```

## 7. Roadmap

- Saving the order and widths of question columns in a form both editions
  read (today `table_layouts` is SwiftUI's own JSON, kept as it is).
- Reading a PDF's text the way PDFKit does, so that re-finding quotes is
  rarely needed.
- Drag and drop in the Working Area.
