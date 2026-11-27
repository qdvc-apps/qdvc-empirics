# QDVC Empirics for GNOME — Design Notes

The behaviour is the macOS edition's ([../../macos/README.md](../../macos/README.md)
and [../../macos/docs/MAINTENANCE.md](../../macos/docs/MAINTENANCE.md)):
layers, selections, codes, protocols, attribute sheets, working
identifiers, progress, text edits and the reports all work as described
there, and write the same files. This note covers how the window is laid
out for GNOME, following the GNOME HIG, and the few places where the
platforms differ underneath.

## Window

- **Welcome**: an `Adw.StatusPage` in the main window (New, Open, recent
  projects), as GNOME Builder and Text Editor greet you, rather than a
  window of its own as on macOS. Preferences › Start can reopen the last
  project instead.
- **Main window**: an `Adw.NavigationSplitView`: the sidebar (the primary
  menu and New in its header bar, as in Files; the five sections; the
  project's progress at its foot) and the page, whose header bar holds
  Back and Forward, the page's title and working identifier, the active
  layer, a file's status, and toggles for interlocutors, real names and the
  inspector. On a narrow window the sidebar collapses, as in Settings.
- **Inspector**: an `Adw.OverlaySplitView` at the end of every page,
  toggled by F9 and a header button (the side panel of Files and Builder);
  it overlays the page on a narrow window. On a file it has two tabs,
  Selection and File, as on macOS.
- **Dialogs**: `Adw.Dialog` for sheets (new project, add files, update a
  file, edit text, a response sheet, a person, an interrelation, a link),
  with Cancel and the action in the header bar; `Adw.AlertDialog` for
  questions; `Gtk.FileDialog` (the file chooser portal in the Flatpak);
  Preferences as an `Adw.PreferencesDialog` (Reading, Privacy), applied as
  you change it. Messages are toasts.
- **Menus**: the primary menu holds what the macOS menu bar holds, in
  sections (project, files, edit, view, application). Right-click menus
  are `Gtk.PopoverMenu`s built from the same actions.

## The document

A text file is a `Gtk.TextView` in a reading column (`Adw.Clamp`, whose
width follows the margins setting), between two drawn margins, all in one
scrolled window so they scroll together. Highlights, other layers'
underlines, dimming (irrelevant text, time indicators) and Markdown
headings are text tags, recomputed from the project: coding never changes
the text. The left margin draws protocol segments (bracket, item label,
summary bubble) and speaker turns (a line, the name in capitals turned to
read upwards, centred on the part of the turn on screen); the right margin
draws the coding stripes in lanes and the codes' labels, which give way
first as the window narrows.

A PDF is rendered page by page with Poppler (`Gtk.DrawingArea`s, from the
file's bytes in memory), with the same margins beside each page; selecting
text uses Poppler's glyph boxes. Pages rotated in the workspace are drawn
turned; the PDF is never changed.

The **code palette** and the **protocol palette** float over the top of the
document (`Gtk.Overlay`), as the macOS palettes do, rather than as
popovers: they keep the text selection visible beneath and take the
keyboard until Return or Escape. The **coding bar** at the foot shows the
selection's codes, or the actions for a text selection; above it, a thin
strip shows the file's progress in the active layer.

## Lists and reports

List pages are `Gtk.ColumnView`s (sortable by their headings, resizable,
reorderable), filtered from a search entry at the foot, with the question
columns chosen from a Columns menu there (on macOS, by right-clicking the
headings). The order and widths of columns are not saved: the workspace's
`table_layouts` holds SwiftUI's own layout, which this edition keeps as it
is (see FILE_FORMAT.md). Everything else is a libadwaita boxed list or
preferences group. The two charts (inductive coding, interactions) are
drawn with cairo, one widget for the whole chart, which can also live in a
window of its own (Open in New Window; closing it brings the chart back);
the protocol reports are grids with a popover for each cell's full answer
or instances. A chart's columns are resized by dragging the edge of their
headings (a grip shows there; double-click for the usual width), and the
widths are kept per chart in the preferences. The header bar's Lines menu makes the charts' items and the
rows of the files, codes and protocol report tables 1 to 4 lines tall, as on
macOS, and the code palette's rows with them. A protocol's page opens for
reading, with Edit for its editor. Ctrl+F opens a find bar above a file
(a `Gtk.SearchEntry`, so Ctrl+G and Ctrl+Shift+G work in it as in other
GNOME apps), and on an inductive layer two small cards at the right-hand
corners name the open codes just out of view above and below.

## Colours and icons

Code colours are the same named colours as on macOS, from the GNOME
palette; a file's status is orange in progress and green when coded, as
the macOS badges are. Icons are standard Adwaita symbolic icons, none from
the legacy set. Dark style follows the system.

## Shortcuts

Ctrl for ⌘; Alt+1…0 for the first ten pages (the QDVC GTK convention for
switching views) where macOS uses ⌃⌘1…0; Alt+← and Alt+→ for Back and
Forward, as in Files and Web; Ctrl+Alt for the file commands and margins
(⌥⌘ and ⌃⌥⌘ on macOS); F9 for the inspector. The single-key coding
shortcuts (Return, K, 1…9, H, 0, Q, A, T, P, S, ], [, Delete) are the same
as on macOS, and act only while the document has the focus.

## Where the platforms differ underneath

- **PDF text.** Selections in a PDF are stored as character offsets on a
  page. Poppler and PDFKit extract a page's text slightly differently (line
  breaks, spaces between words, ligatures), so offsets written by one
  edition may be off in the other. Each edition checks a PDF selection's
  stored quote against the text at its offsets when the file is opened and,
  if they differ, finds the quote again nearby, in memory only; the
  corrected offsets are written with the next change to that file's
  selections. A quote that can't be found is reported as lost, as for an
  edited text file. See FILE_FORMAT.md.
- **Text offsets** in the workspace are UTF-16 code units (Swift's
  `String.utf16`); Python strings and `Gtk.TextIter` count code points, so
  `qdvc/u16.py` converts at the edges.
- **Per-computer settings** (full-texts folder, researcher, Working Area,
  quick codes, reading preferences) live in a YAML file in the user's config
  folder instead of the macOS preferences; the two editions don't share
  them.
