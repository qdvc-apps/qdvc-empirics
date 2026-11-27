"""The main window: the welcome page, the sidebar (five sections and the
Working Area, with the coded-files progress at its foot), the page with its
header bar (back and forward, the Lines menu, the layer menu, a file's
status, interlocutors, real names, the inspector), the inspector, toasts for
notices, the charts' own windows, and every win.* action (ContentView.swift,
EmpiricsApp.swift, AppModel+Charts.swift)."""

from __future__ import annotations

import os

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .. import ui_prefs as U
from ..config import MARGIN_LABELS
from ..records import CodeKind, CodingStatus, FileKind, LayerKind, ProtocolPart
from ..session import Session, item_key, item_kind
from . import gtk4_widgets as w
from .gtk4_widgets import GLibScheduler, load_pdf, poppler


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=U.APP_NAME)
        from ..config import Config
        self.app = app
        self.session = Session(Config(), GLibScheduler(), load_pdf if poppler() else None)
        self.session.subscribe(self._on_event)
        cfg = self.session.config
        self.set_default_size(cfg.get("window_width"), cfg.get("window_height"))
        if cfg.get("window_maximized"):
            self.maximize()
        self.page_view = None
        self._refresh_handle = 0
        self._pending: set = set()
        self._sidebar_rows: dict = {}
        self._building_sidebar = False
        #: Charts in a window of their own (chart page → ChartWindow).
        self.chart_windows: dict = {}

        self.toasts = Adw.ToastOverlay()
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.toasts.set_child(self.stack)
        self.set_content(self.toasts)
        self._build_welcome()
        self._build_main()
        self._install_actions()
        self.stack.set_visible_child_name("welcome")
        self.connect("close-request", self._closing)
        self.connect("notify::is-active", self._activity)

    # Welcome ---------------------------------------------------------------------------------

    def _build_welcome(self) -> None:
        header = Adw.HeaderBar()
        header.pack_end(self._main_menu_button())
        self.recent_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.recent_box.add_css_class("boxed-list")
        self.recent_box.connect("row-activated", lambda _l, row: self.open_path(row.path))
        buttons = w.hbox(w.button("New Project…", self.new_project, "suggested-action", "pill"),
                         w.button("Open Project…", self.open_project, "pill"), spacing=12,
                         halign=Gtk.Align.CENTER)
        self.recent_group = w.vbox(w.label("Recent Projects", "heading"), self.recent_box, spacing=8,
                                   margin_top=18)
        page = Adw.StatusPage(title=U.APP_NAME, icon_name=self.app.icon_name if hasattr(self.app, "icon_name")
                              else U.APP_ID,
                              description="Qualitative data analysis in plain YAML files: code transcripts, field "
                                          "notes and articles; keep the analysis in Git and the full-texts apart.")
        page.set_child(Adw.Clamp(child=w.vbox(buttons, self.recent_group, spacing=12), maximum_size=520))
        tv = Adw.ToolbarView(content=w.scrolled(page))
        tv.add_top_bar(header)
        self.stack.add_named(tv, "welcome")

    def _fill_recent(self) -> None:
        w.clear(self.recent_box)
        recent = self.session.config.recent
        self.recent_group.set_visible(bool(recent))
        for path, title in recent:
            row = Adw.ActionRow(title=w.esc(title or os.path.basename(path)), subtitle=w.esc(path),
                                activatable=True)
            row.path = path
            row.add_suffix(w.icon("go-next-symbolic"))
            forget = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.CENTER,
                                tooltip_text="Remove from this list")
            forget.add_css_class("flat")
            forget.connect("clicked", lambda _b, p=path: (self.session.config.remove_recent(p), self._fill_recent()))
            row.add_suffix(forget)
            self.recent_box.append(row)

    # Main ------------------------------------------------------------------------------------

    def _build_main(self) -> None:
        from .gtk4_inspector import Inspector
        # Sidebar.
        self.sidebar_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.sidebar_list.add_css_class("navigation-sidebar")
        self.sidebar_list.connect("row-selected", self._sidebar_selected)
        self.sidebar_list.set_header_func(self._sidebar_header)
        menu_click = Gtk.GestureClick(button=3)
        menu_click.connect("pressed", self._sidebar_menu)
        self.sidebar_list.add_controller(menu_click)
        self.sidebar_progress = Gtk.ProgressBar(show_text=True)
        self.sidebar_progress.add_css_class("osd")
        progress_box = w.vbox(self.sidebar_progress, spacing=0)
        progress_box.add_css_class("sidebar-progress")
        side_header = Adw.HeaderBar()
        self.side_title = Adw.WindowTitle(title=U.APP_NAME)
        side_header.set_title_widget(self.side_title)
        side_header.pack_end(self._main_menu_button())
        add = Gtk.MenuButton(icon_name="list-add-symbolic", tooltip_text="Add")
        add_menu = Gio.Menu()
        add_menu.append("Add Files from the Full-Texts Folder…", "win.add-files")
        add_menu.append("Find New Files in the Full-Texts Folder…", "win.scan-files")
        add_menu.append("New Open Code…", "win.new-open-code")
        add_menu.append("New Theorising Code…", "win.new-theorising-code")
        add_menu.append("New Protocol", "win.new-protocol")
        add_menu.append("New A Priori Code", "win.new-apriori-code")
        add.set_menu_model(add_menu)
        side_header.pack_start(add)
        side_tv = Adw.ToolbarView(content=w.scrolled(self.sidebar_list))
        side_tv.add_top_bar(side_header)
        side_tv.add_bottom_bar(progress_box)
        sidebar_page = Adw.NavigationPage(title=U.APP_NAME, child=side_tv)

        # Content: header bar, the page with the inspector beside it.
        self.header = Adw.HeaderBar()
        self.page_title = Adw.WindowTitle()
        self.header.set_title_widget(self.page_title)
        nav = w.hbox(spacing=0)
        nav.add_css_class("linked")
        self.back_button = w.button("", self.session.go_back, icon_name="go-previous-symbolic", tooltip="Back (Alt+←)")
        self.fwd_button = w.button("", self.session.go_forward, icon_name="go-next-symbolic",
                                   tooltip="Forward (Alt+→)")
        nav.append(self.back_button)
        nav.append(self.fwd_button)
        self.header.pack_start(nav)
        self.inspector_toggle = Gtk.ToggleButton(icon_name="sidebar-show-right-symbolic",
                                                 tooltip_text="Show or hide the inspector (F9)")
        self.header.pack_end(self.inspector_toggle)
        self.real_names_toggle = Gtk.ToggleButton(icon_name="view-conceal-symbolic")
        self.real_names_toggle.connect("toggled", lambda b: self.session.set_show_real_names(b.get_active())
                                       if b.get_active() != self.session.show_real_names else None)
        self.header.pack_end(self.real_names_toggle)
        self.speakers_toggle = Gtk.ToggleButton(icon_name="avatar-default-symbolic",
                                                tooltip_text="Show the Interlocutor layer: who is speaking in each "
                                                             "turn")
        self.speakers_toggle.connect("toggled", lambda b: self.session.set_show_speakers(b.get_active())
                                     if b.get_active() != self.session.show_speakers else None)
        self.header.pack_end(self.speakers_toggle)
        self.status_button = Gtk.MenuButton(tooltip_text="This file's coding status")
        self.header.pack_end(self.status_button)
        self.layer_button = Gtk.MenuButton(tooltip_text="The layer you are coding in")
        self.header.pack_end(self.layer_button)
        lines_menu = Gio.Menu()
        for n in range(1, 5):
            lines_menu.append("1 Line" if n == 1 else f"{n} Lines", f"win.row-lines::{n}")
        self.lines_button = Gtk.MenuButton(menu_model=lines_menu,
                                           tooltip_text="How many lines tall the items in the charts and the rows of "
                                                        "the files, codes and protocol report tables are")
        self.header.pack_end(self.lines_button)
        self.header_extra = w.hbox(spacing=6)
        self.header.pack_end(self.header_extra)

        self.page_holder = Adw.Bin(hexpand=True, vexpand=True)
        self.inspector = Inspector(self)
        self.split = Adw.OverlaySplitView(content=self.page_holder, sidebar=self.inspector.widget,
                                          sidebar_position=Gtk.PackType.END, max_sidebar_width=380,
                                          min_sidebar_width=300, sidebar_width_fraction=0.28)
        self.split.set_show_sidebar(self.session.config.get("inspector_shown"))
        self.inspector_toggle.set_active(self.split.get_show_sidebar())
        self.inspector_toggle.connect("toggled", self._toggle_inspector)
        content_tv = Adw.ToolbarView(content=self.split)
        content_tv.add_top_bar(self.header)
        self.content_page = Adw.NavigationPage(title=U.APP_NAME, child=content_tv)
        self.nsv = Adw.NavigationSplitView(sidebar=sidebar_page, content=self.content_page,
                                           min_sidebar_width=220, max_sidebar_width=300)
        self.stack.add_named(self.nsv, "main")

    def _main_menu_button(self) -> Gtk.MenuButton:
        menu = Gio.Menu()
        project = Gio.Menu()
        project.append("New Project…", "win.new-project")
        project.append("Open Project…", "win.open-project")
        project.append("Close Project", "win.close-project")
        menu.append_section(None, project)
        files = Gio.Menu()
        files.append("Choose Full-Texts Folder…", "win.choose-full-texts")
        files.append("Show Workspace in Files", "win.reveal-workspace")
        files.append("Reload from Disk", "win.reload")
        files.append("Reload Real Names", "win.reload-names")
        menu.append_section(None, files)
        edit = Gio.Menu()
        edit.append("Undo", "win.undo")
        edit.append("Redo", "win.redo")
        menu.append_section(None, edit)
        view = Gio.Menu()
        margins = Gio.Menu()
        for key, label in MARGIN_LABELS.items():
            margins.append(label, f"win.margins-{key}")
        view.append_submenu("Margins", margins)
        view.append("Larger Text", "win.text-larger")
        view.append("Smaller Text", "win.text-smaller")
        view.append("Default Text Size", "win.text-default")
        menu.append_section(None, view)
        app = Gio.Menu()
        app.append("Preferences", "app.preferences")
        app.append("Keyboard Shortcuts", "app.shortcuts")
        app.append(f"About {U.APP_NAME}", "app.about")
        menu.append_section(None, app)
        b = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Main Menu",
                           primary=True)
        return b

    # Opening and closing ------------------------------------------------------------------------

    def present_start(self) -> None:
        """At launch: the welcome page, or the last project if the welcome
        page is turned off."""
        self._fill_recent()
        recent = self.session.config.recent
        if not self.session.config.get("show_welcome") and recent:
            self.open_path(recent[0][0])

    def open_path(self, path) -> None:
        from .. import workspace as W
        if W.is_workspace(path):
            if self.session.open(path):
                self.stack.set_visible_child_name("main")
                self._rebuild_page()
                self._refresh_all()
        elif W.is_empty_folder(path):
            from .gtk4_dialogs import new_project_dialog
            new_project_dialog(self, path)
        else:
            w.alert(self, "Not a Project", f"“{os.path.basename(path)}” isn't a QDVC Empirics project (it has no "
                    "project.yml), and it isn't empty. Choose a project folder, or an empty folder for a new project.")

    def open_project(self) -> None:
        w.choose_folder(self, "Open Project", "Open", self.open_path)

    def new_project(self) -> None:
        from .gtk4_dialogs import new_project_dialog
        new_project_dialog(self, None)

    def close_project(self) -> None:
        self.session.close()
        self._fill_recent()
        self.stack.set_visible_child_name("welcome")

    def choose_full_texts(self) -> None:
        current = self.session.full_texts_path
        w.choose_folder(self, f"Full-Texts Folder for “{self.session.project.settings.title}”", "Use This Folder",
                        self.session.set_full_texts, folder=current)

    def _closing(self, *_a) -> bool:
        # The charts' own windows close with the main window.
        for cw in list(self.chart_windows.values()):
            cw.destroy()
        self.chart_windows = {}
        cfg = self.session.config
        if not self.is_maximized():
            cfg.set("window_width", self.get_width())
            cfg.set("window_height", self.get_height())
        cfg.set("window_maximized", self.is_maximized())
        self.session.flush_saves()
        self.session.save_positions()
        return False

    def _activity(self, *_a) -> None:
        if not self.session.is_open:
            return
        if self.is_active():
            self.session.check_for_outside_changes()
        else:
            self.session.flush_saves()
            self.session.save_positions()

    # Events -------------------------------------------------------------------------------------

    def _on_event(self, kind: str, arg) -> None:
        if kind == "notice":
            self._toast(arg)
        elif kind == "error":
            w.alert(self, "QDVC Empirics", arg)
        elif kind == "sheet":
            self._sheet(*arg)
        elif kind == "reveal":
            if self.page_view is not None and hasattr(self.page_view, "reveal"):
                GLib.idle_add(lambda: (self.page_view.reveal(arg) if hasattr(self.page_view, "reveal") else None,
                                       False)[1])
        elif kind == "popout":
            chart, out = arg
            if out:
                self._open_chart_window(chart)
            else:
                cw = self.chart_windows.pop(chart, None)
                if cw is not None:
                    cw.destroy()
        elif kind == "flash":
            cw = self.chart_windows.get(arg.chart)
            if cw is not None:
                cw.present()
                cw.page.take_flash()
            elif self.page_view is not None and getattr(self.page_view, "chart", None) == arg.chart \
                    and hasattr(self.page_view, "take_flash"):
                self.page_view.take_flash()
            # Otherwise the chart's page is about to be built, and takes it then.
        elif kind == "clear_text_selection":
            if self.page_view is not None and hasattr(self.page_view, "clear_text_selection"):
                self.page_view.clear_text_selection()
        elif kind == "edited":
            self._schedule({"edited"})
        else:
            self._schedule({kind})

    def _schedule(self, kinds: set) -> None:
        self._pending |= kinds
        if not self._refresh_handle:
            self._refresh_handle = GLib.idle_add(self._flush_refresh)

    def _flush_refresh(self) -> bool:
        self._refresh_handle = 0
        kinds, self._pending = self._pending, set()
        if not self.session.is_open:
            return False
        if "page" in kinds:
            self._rebuild_page()
        if kinds & {"changed", "page", "documents", "prefs"}:
            self._refresh_all()
            for cw in self.chart_windows.values():
                cw.refresh()
        elif kinds & {"selection", "palette", "find"}:
            if self.page_view is not None:
                self.page_view.refresh()
            self.inspector.refresh()
            self._refresh_header()
        elif "edited" in kinds:
            self.inspector.refresh(soft=True)
            if self.page_view is not None and hasattr(self.page_view, "soft_refresh"):
                self.page_view.soft_refresh()
        return False

    def _refresh_all(self) -> None:
        self._refresh_sidebar()
        self._refresh_header()
        if self.page_view is not None:
            if hasattr(self.page_view, "apply_prefs"):
                self.page_view.apply_prefs()
            self.page_view.refresh()
        self.inspector.refresh()
        self._update_actions()

    def _toast(self, notice) -> None:
        toast = Adw.Toast(title=w.esc(notice.text), timeout=8 if notice.warning else 4)
        if notice.action is not None and notice.action_title:
            toast.set_button_label(notice.action_title)
            toast.connect("button-clicked", lambda *_: notice.action())
        if notice.warning:
            self.error_bell() if hasattr(self, "error_bell") else None
        self.toasts.add_toast(toast)

    # Pages ---------------------------------------------------------------------------------------

    def _rebuild_page(self) -> None:
        from . import gtk4_items, gtk4_lists, gtk4_pages, gtk4_reports
        from .gtk4_document import DocumentPage
        s = self.session
        page = s.page or "files"
        kind, key = item_kind(page), item_key(page)
        if kind == "file":
            view = DocumentPage(self, key)
        elif kind == "code":
            view = gtk4_items.CodePage(self, key)
        elif kind == "protocol":
            view = gtk4_items.ProtocolPage(self, key)
        elif kind == "aprioriCode":
            view = gtk4_items.AprioriCodePage(self, key)
        elif kind == "attributeSheet":
            view = gtk4_items.AttributeSheetPage(self, key)
        elif kind in ("researcher", "interviewee"):
            view = gtk4_items.PersonPage(self, kind, key)
        elif page == "layers":
            view = gtk4_pages.LayersPage(self)
        elif page == "settings":
            view = gtk4_pages.SettingsPage(self)
        elif page in s.popped_out:
            view = gtk4_reports.ChartPlaceholder(self, page)
        elif page in ("codingChart", "interactionsChart"):
            view = gtk4_reports.ChartPage(self, page)
        elif page == "attributeSheetReport":
            view = gtk4_reports.AttributeSheetReportPage(self)
        elif page == "protocolResponses":
            view = gtk4_reports.ProtocolResponsesPage(self)
        elif page == "protocolOutcomes":
            view = gtk4_reports.ProtocolOutcomesPage(self)
        else:
            view = gtk4_lists.ListPage(self, page)
        self.page_view = view
        self.page_holder.set_child(view.widget)
        w.clear(self.header_extra)
        for extra in getattr(view, "header_widgets", lambda: [])():
            self.header_extra.append(extra)
        if hasattr(view, "focus"):
            GLib.idle_add(lambda: (view.focus() if self.page_view is view else None, False)[1])
        else:
            # Do not land in the first field of an item page, where typing would replace the title.
            GLib.idle_add(lambda: (self.set_focus(None) if self.page_view is view else None, False)[1])

    # Charts in windows of their own, and Ctrl+W ------------------------------------------------

    def _open_chart_window(self, chart: str) -> None:
        from .gtk4_reports import ChartWindow
        cw = self.chart_windows.get(chart)
        if cw is None:
            cw = ChartWindow(self, chart)
            self.chart_windows[chart] = cw
        cw.present()

    def present_chart_window(self, chart: str) -> None:
        cw = self.chart_windows.get(chart)
        if cw is not None:
            cw.present()

    def chart_window_closed(self, chart: str) -> None:
        """A chart's own window is closing (its close button, or Ctrl+W): the
        chart goes back to the main window."""
        self.chart_windows.pop(chart, None)
        self.session.pop_in(chart)

    def find_command(self) -> None:
        """Ctrl+F: the find bar above the file on show (focused again if it is
        already open)."""
        self.session.show_find()
        find = getattr(self.page_view, "find", None)
        if find is not None and hasattr(find, "focus"):
            find.focus()

    def close_command(self) -> None:
        """Ctrl+W in the main window: the item on show leaves the Working Area
        (as a tab would); anywhere else, nothing. (A chart's own window has a
        close action of its own, which Ctrl+W reaches there.)"""
        self.session.close_working_area_tab()

    def refocus_document(self) -> None:
        if self.page_view is not None and hasattr(self.page_view, "focus"):
            self.page_view.focus()

    # Sidebar ------------------------------------------------------------------------------------

    def _sidebar_header(self, row, before) -> None:
        section = getattr(row, "section", None)
        if before is None or getattr(before, "section", None) != section:
            lab = w.label(section, "heading", "dim", margin_top=12 if before is not None else 4, margin_start=8,
                          margin_bottom=2)
            row.set_header(lab)
        else:
            row.set_header(None)

    def _refresh_sidebar(self) -> None:
        s = self.session
        self._building_sidebar = True
        w.clear(self.sidebar_list)
        self._sidebar_rows = {}
        for section, pages in U.SECTIONS:
            for page, label, icon in pages:
                row = self._sidebar_row(section, page, w.icon(icon), label, None)
                self.sidebar_list.append(row)
        for item in s.working_area:
            kind, key = item_kind(item), item_key(item)
            title = s.item_title(key)
            icon = U.ITEM_ICONS.get(kind, "x-office-document-symbolic")
            colour = None
            if kind == "code":
                c = s.project.code(key)
                if c is not None:
                    icon = U.ITEM_ICONS["theorising"] if c.kind is CodeKind.THEORISING else icon
                    colour = c.colour
            elif kind == "aprioriCode":
                colour = s.project.apriori_codes[key].colour if key in s.project.apriori_codes else None
            elif kind == "file":
                f = s.project.files.get(key)
                if f is not None and f.status is not CodingStatus.NOT_STARTED:
                    colour = U.STATUS_COLOURS[f.status.value]
            wid = s.wid(key)
            badge = w.code_badge(wid, colour) if colour and wid else (w.badge(wid) if wid else None)
            row = self._sidebar_row("Working Area", item, w.icon(icon), title, badge)
            self.sidebar_list.append(row)
        sel = self._sidebar_rows.get(s.page)
        if sel is not None:
            self.sidebar_list.select_row(sel)
        self._building_sidebar = False
        files = list(s.project.files.values())
        coded = sum(1 for f in files if f.status is CodingStatus.CODED)
        self.sidebar_progress.set_fraction(coded / len(files) if files else 0)
        self.sidebar_progress.set_text(f"{coded} of {len(files)} files coded")
        self.side_title.set_title(s.project.settings.title or U.APP_NAME)
        r = s.project.researcher(s.current_researcher) if s.current_researcher else None
        self.side_title.set_subtitle(s.person_name(r.key) if r else "")

    def _sidebar_row(self, section, page, icon, title, badge) -> Gtk.ListBoxRow:
        box = w.hbox(icon, w.label(title, ellipsize=True, hexpand=True), badge, spacing=10)
        row = Gtk.ListBoxRow(child=box)
        row.section = section
        row.page = page
        self._sidebar_rows[page] = row
        return row

    def _sidebar_selected(self, lst, row) -> None:
        if self._building_sidebar or row is None:
            return
        if row.page != self.session.page:
            self.session.set_page(row.page)
        if self.nsv.get_collapsed():
            self.nsv.set_show_content(True)

    def _sidebar_menu(self, gesture, n, x, y) -> None:
        row = self.sidebar_list.get_row_at_y(int(y))
        if row is None or getattr(row, "section", "") != "Working Area":
            return
        item = row.page
        s = self.session
        menu = Gio.Menu()
        self._menu_actions = {}

        def add(section, label, fn):
            name = f"wa{len(self._menu_actions)}"
            self._menu_actions[name] = fn
            section.append(label, f"win.menu-run::{name}")
        first = Gio.Menu()
        add(first, "Open", lambda: s.show(item))
        if item_kind(item) == "file":
            for st in CodingStatus:
                add(first, f"Mark as {st.label}", lambda st=st: s.set_status(st, item_key(item)))
            add(first, "Update from New Version…", lambda: self.update_file(item_key(item)))
        menu.append_section(None, first)
        second = Gio.Menu()
        add(second, "Move Up", lambda: s.move_in_working_area(item, -1))
        add(second, "Move Down", lambda: s.move_in_working_area(item, 1))
        menu.append_section(None, second)
        third = Gio.Menu()
        add(third, "Remove from Working Area", lambda: s.remove_from_working_area(item))
        add(third, "Remove Others from Working Area", lambda: s.clear_working_area(item))
        add(third, "Clear Working Area", lambda: s.clear_working_area())
        menu.append_section(None, third)
        self._popup(menu, self.sidebar_list, x, y)

    def _popup(self, menu: Gio.Menu, parent: Gtk.Widget, x, y) -> None:
        pop = Gtk.PopoverMenu.new_from_model(menu)
        pop.set_parent(parent)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        pop.set_has_arrow(False)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()

    def popup_menu(self, items: list, parent: Gtk.Widget, x, y) -> None:
        """items: [(label, fn) or None (a separator)]."""
        menu = Gio.Menu()
        section = Gio.Menu()
        self._menu_actions = {}
        for it in items:
            if it is None:
                if section.get_n_items():
                    menu.append_section(None, section)
                section = Gio.Menu()
                continue
            name = f"m{len(self._menu_actions)}"
            self._menu_actions[name] = it[1]
            section.append(it[0], f"win.menu-run::{name}")
        if section.get_n_items():
            menu.append_section(None, section)
        self._popup(menu, parent, x, y)

    # Header ---------------------------------------------------------------------------------------

    def _refresh_header(self) -> None:
        s = self.session
        page = s.page or "files"
        kind, key = item_kind(page), item_key(page)
        if kind is None:
            title, subtitle = U.PAGE_LABELS.get(page, ""), ""
        else:
            title = s.item_title(key)
            subtitle = s.wid(key)
            if kind == "file":
                f = s.project.files.get(key)
                subtitle = " · ".join(x for x in (s.wid(key), f.custom_id if f else "", f.path if f else "") if x)
        self.page_title.set_title(title)
        self.page_title.set_subtitle(subtitle)
        self.content_page.set_title(title or U.APP_NAME)
        self.back_button.set_sensitive(s.can_go_back)
        self.fwd_button.set_sensitive(s.can_go_forward)
        n = s.row_lines
        self.lines_button.set_label("1 Line" if n == 1 else f"{n} Lines")
        lines_action = self._actions.get("row-lines")
        if lines_action is not None:
            lines_action.set_state(GLib.Variant("s", str(n)))
        # Layer menu.
        layer = s.active_layer
        self.layer_button.set_label(f"{layer.name} ({layer.kind.label.lower()})" if layer else "Layer")
        self.layer_button.set_menu_model(self._layer_menu())
        # Status of the open file.
        f = s.project.files.get(key) if kind == "file" else None
        self.status_button.set_visible(f is not None)
        if f is not None:
            self.status_button.set_label(f.status.label)
            m = Gio.Menu()
            for st in CodingStatus:
                m.append(st.label, f"win.set-status::{st.value}")
            sec = Gio.Menu()
            sec.append("Next File Not Yet Coded", "win.next-uncoded")
            m.append_section(None, sec)
            self.status_button.set_menu_model(m)
        self.speakers_toggle.set_visible(s.project.settings.interlocutor_layer and kind == "file")
        self.speakers_toggle.set_active(s.show_speakers)
        self.real_names_toggle.set_visible(s.has_real_name_files)
        self.real_names_toggle.set_active(s.show_real_names)
        self.real_names_toggle.set_icon_name("view-reveal-symbolic" if s.show_real_names else "view-conceal-symbolic")
        self.real_names_toggle.set_tooltip_text(
            "Showing real names (from the mapping files). Click to show pseudonyms (Ctrl+Shift+R)."
            if s.show_real_names else "Showing pseudonyms. Click to show real names (Ctrl+Shift+R).")

    def _layer_menu(self) -> Gio.Menu:
        s = self.session
        menu = Gio.Menu()
        for kind in (LayerKind.INDUCTIVE, LayerKind.DEDUCTIVE):
            sec = Gio.Menu()
            for l in s.project.layers:
                if l.kind is kind:
                    sec.append(l.name, f"win.active-layer::{l.key}")
            menu.append_section(f"Code in ({kind.label.lower()})", sec)
        also = Gio.Menu()
        for l in s.project.layers:
            if l.key != s.active_layer_key:
                item = Gio.MenuItem.new(l.name, f"win.layer-visible::{l.key}")
                also.append_item(item)
        if also.get_n_items():
            menu.append_section("Also show (✓ shown)", also)
        last = Gio.Menu()
        last.append("Manage Layers…", "win.page-2")
        menu.append_section(None, last)
        return menu

    def _toggle_inspector(self, b) -> None:
        self.split.set_show_sidebar(b.get_active())
        self.session.config.set("inspector_shown", b.get_active())

    # Document menu ---------------------------------------------------------------------------------

    def document_menu(self, page_index):
        """The document's context menu (text and PDF alike); ``page_index``
        is the PDF page under the pointer."""
        s = self.session
        menu = Gio.Menu()
        first = Gio.Menu()
        noun = s.code_noun_title
        if s.has_text_selection:
            first.append(f"Apply {noun}…", "win.code-palette")
            if s.active_is_deductive:
                first.append("Mark as Protocol Prompt…", "win.mark-prompt")
                first.append("Mark as Protocol Response…", "win.mark-response")
            first.append(f"Highlight Without {noun}", "win.highlight")
            first.append("Mark as Irrelevant", "win.irrelevant")
            if s.can_edit_text_selection:
                first.append("Edit Text…", "win.edit-text")
        elif s.focused_selection and s.project.selection(s.focused_selection):
            sel = s.project.selection(s.focused_selection)
            if sel.segment is not None:
                part = "prompt" if sel.segment.part is ProtocolPart.PROMPT else "response"
                first.append("Change Protocol Item…", f"win.mark-{part}")
                first.append("Unmark Protocol Segment", "win.unmark-segment")
            elif not sel.irrelevant:
                first.append(f"Add {noun}…", "win.code-palette")
            for other in s.merge_candidates(sel.key):
                first.append(s.merge_title(sel.key, other), f"win.merge::{other}")
            first.append("Delete Selection", "win.delete-selection")
        menu.append_section(None, first)
        f = s.project.files.get(s.open_file_key) if s.open_file_key else None
        if page_index is not None and f is not None and f.kind is FileKind.PDF:
            sec = Gio.Menu()
            sec.append(f"Rotate Page {page_index + 1} Left", f"win.rotate::{page_index}:-90")
            sec.append(f"Rotate Page {page_index + 1} Right", f"win.rotate::{page_index}:90")
            if page_index in f.rotations:
                sec.append(f"Show Page {page_index + 1} Unrotated", f"win.rotate::{page_index}:0")
            menu.append_section(None, sec)
        return menu

    def quick_code_menu(self, slot: int, key: str) -> None:
        s = self.session
        t = s.tag(key)
        items = [("Remove from Quick Codes", lambda: s.assign_quick_code(None, slot)),
                 ("Show A Priori Code" if t and t.is_apriori else "Show Open Code", lambda: s.show_tag(key))]
        if self.page_view is not None and hasattr(self.page_view, "bar"):
            bar = self.page_view.bar
            self.popup_menu(items, bar, bar.get_width() - 120, 0)

    # Actions -----------------------------------------------------------------------------------------

    def _install_actions(self) -> None:
        s = self.session

        def act(name, fn, param: bool = False):
            a = Gio.SimpleAction.new(name, GLib.VariantType.new("s") if param else None)
            a.connect("activate", lambda _a, p: fn(p.get_string()) if param else fn())
            self.add_action(a)
            return a
        self._actions = {}
        simple = {
            "new-project": self.new_project, "open-project": self.open_project, "close-project": self.close_project,
            "choose-full-texts": self.choose_full_texts,
            "reveal-workspace": lambda: w.reveal(self, s.workspace) if s.workspace else None,
            "reload": lambda: s.check_for_outside_changes(force=True),
            "reload-names": lambda: (s.load_real_names(), s.emit("changed")),
            "add-files": self.add_files, "scan-files": self.scan_files, "new-item": self.new_item,
            "new-open-code": lambda: self.new_code(CodeKind.OPEN),
            "new-theorising-code": lambda: self.new_code(CodeKind.THEORISING),
            "new-protocol": s.new_protocol, "new-apriori-code": s.new_apriori_code,
            "code-palette": lambda: s.open_code_palette() or s.notify("Select some text first."),
            "mark-prompt": lambda: s.open_protocol_palette(ProtocolPart.PROMPT),
            "mark-response": lambda: s.open_protocol_palette(ProtocolPart.RESPONSE),
            "highlight": s.highlight_only, "irrelevant": s.toggle_irrelevant, "edit-text": s.edit_selected_text,
            "unmark-segment": lambda: s.clear_segment(s.focused_selection) if s.focused_selection else None,
            "delete-selection": lambda: self.delete_selection(s.focused_selection) if s.focused_selection else None,
            "next-file": lambda: s.step_file(1), "previous-file": lambda: s.step_file(-1),
            "next-uncoded": s.next_uncoded_file,
            "mark-coded": lambda: s.set_status(CodingStatus.CODED, s.open_file_key) if s.open_file_key else None,
            "back": s.go_back, "forward": s.go_forward,
            "real-names": lambda: s.set_show_real_names(not s.show_real_names),
            "interlocutors": lambda: s.set_show_speakers(not s.show_speakers),
            "text-larger": lambda: self._text_size(1), "text-smaller": lambda: self._text_size(-1),
            "text-default": lambda: s.set_pref("reading_size", 15),
            "margins-narrow": lambda: s.set_pref("margins", "narrow"),
            "margins-medium": lambda: s.set_pref("margins", "medium"),
            "margins-wide": lambda: s.set_pref("margins", "wide"),
            "inspector": lambda: self.inspector_toggle.set_active(not self.inspector_toggle.get_active()),
            "welcome": self.close_project, "undo": s.undo, "redo": s.redo, "close": self.close_command,
            "find": self.find_command,
            "find-next": lambda: s.find_next(1) if s.find_visible else self.find_command(),
            "find-previous": lambda: s.find_next(-1) if s.find_visible else self.find_command(),
        }
        for name, fn in simple.items():
            self._actions[name] = act(name, fn)
        for i, page in enumerate(U.PAGE_SHORTCUTS):
            self._actions[f"page-{i}"] = act(f"page-{i}", lambda p=page: s.set_page(p))
        act("menu-run", lambda name: self._menu_actions.get(name, lambda: None)(), param=True)
        # The Lines menu: radio items, 1 to 4.
        lines = Gio.SimpleAction.new_stateful("row-lines", GLib.VariantType.new("s"),
                                              GLib.Variant("s", str(s.row_lines)))
        lines.connect("activate", lambda a, v: (a.set_state(v), s.set_row_lines(int(v.get_string()))))
        self.add_action(lines)
        self._actions["row-lines"] = lines
        act("active-layer", s.set_active_layer, param=True)
        act("layer-visible", lambda k: s.set_layer_visible(k, not s.is_layer_visible(k)), param=True)
        act("set-status", lambda v: s.set_status(CodingStatus(v), s.open_file_key) if s.open_file_key else None,
            param=True)
        act("merge", lambda other: s.merge_selections(s.focused_selection, other) if s.focused_selection else None,
            param=True)

        def rotate(arg):
            page, deg = arg.split(":")
            if s.open_file_key:
                if int(deg) == 0:
                    s.reset_page_rotation(s.open_file_key, int(page))
                else:
                    s.rotate_page(s.open_file_key, int(page), int(deg))
        act("rotate", rotate, param=True)
        self._menu_actions = {}

    def _update_actions(self) -> None:
        s = self.session
        is_open = s.is_open
        for name, a in self._actions.items():
            if name in ("new-project", "open-project", "close"):
                continue
            a.set_enabled(is_open)
        if is_open:
            self._actions["undo"].set_enabled(bool(s.undo_stack))
            self._actions["redo"].set_enabled(bool(s.redo_stack))
            self._actions["back"].set_enabled(s.can_go_back)
            self._actions["forward"].set_enabled(s.can_go_forward)

    def _text_size(self, step: int) -> None:
        s = self.session
        size = int(s.config.get("reading_size") or 15)
        s.set_pref("reading_size", max(10, min(28, size + step)))

    # Workflows with dialogs -----------------------------------------------------------------------

    def _sheet(self, name: str, arg) -> None:
        from . import gtk4_dialogs as D
        if name == "full_texts":
            self.choose_full_texts()
        elif name == "response":
            D.response_sheet_dialog(self, arg)
        elif name == "edit_text":
            D.edit_text_dialog(self, *arg)

    def add_files(self) -> None:
        s = self.session
        if s.full_texts is None:
            self.choose_full_texts()
            return
        w.choose_files(self, "Add Files from the Full-Texts Folder", s.full_texts_path, s.add_file_paths)

    def scan_files(self) -> None:
        from .gtk4_dialogs import add_files_dialog
        s = self.session
        if s.full_texts is None:
            self.choose_full_texts()
            return
        found = s.scan_for_new_files()
        if not found:
            s.notify("Every supported file in the full-texts folder is already in the project.")
            return
        add_files_dialog(self, found)

    def new_item(self) -> None:
        s = self.session
        page = s.page
        if page == "files":
            self.add_files()
        elif page in ("openCodes", "theorisingCodes"):
            self.new_code(CodeKind.OPEN if page == "openCodes" else CodeKind.THEORISING)
        elif page == "protocols":
            s.new_protocol()
        elif page == "aprioriCodes":
            s.new_apriori_code()
        elif page in ("researchers", "interviewees", "attributeSheets") and self.page_view is not None:
            self.page_view.add()

    def new_code(self, kind: CodeKind, parent=None, child=None) -> None:
        noun = "Open Code" if kind is CodeKind.OPEN else "Theorising Code"
        w.ask_text(self, f"New {noun}", "Its name (you can change it later).", "", "Create",
                   lambda name: self.session.new_code(kind, name.strip(), parent, child) if name.strip() else None)

    def delete_selection(self, key: str) -> None:
        self.session.delete_selection(key)

    def edit_protocol_summary(self, layer: str, file: str, item: str) -> None:
        s = self.session
        w.ask_text(self, s.protocol_item_title(item),
                   "What this file says for the item, in a sentence or two (its Protocol Responses cell).",
                   s.protocol_summary(layer, file, item), "Save",
                   lambda text: (s.set_protocol_summary(text, layer, file, item), s.emit("changed")),
                   multiline=True)

    def update_file(self, key: str) -> None:
        from .gtk4_dialogs import update_file_dialog
        if self.session.full_texts is None:
            self.choose_full_texts()
            return
        update_file_dialog(self, key)

    # Removing things, with the macOS edition's confirmations ------------------------------------------

    def remove_item(self, key: str) -> None:
        s = self.session
        p = s.project
        if key in p.files:
            f = p.files[key]
            n = s.index.selection_count.get(key, 0)
            sel = f", its {n} selection{'' if n == 1 else 's'} in every layer" if n else ""
            w.confirm(self, f"Remove “{f.display_title}” from the project?",
                      f"Its catalogue entry{sel}, speakers and response sheets are removed from the workspace. The "
                      "file itself stays in the full-texts folder, untouched. You can undo this.", "Remove",
                      lambda: s.remove_file(key))
            return
        c = p.code(key)
        if c is not None:
            kind = "open" if c.kind is CodeKind.OPEN else "theorising"
            n = len(c.evidence)
            body = ("It will be removed from any theorising codes it is evidence for." if n == 0 else
                    f"Its {n} evidence link{'' if n == 1 else 's'} and memos go with it; the selections, open codes "
                    "and theorising codes themselves stay. You can undo this.")
            w.confirm(self, f"Delete the {kind} code “{c.name}”?", body, "Delete", lambda: s.delete_code(key))
            return
        if key in p.protocols:
            pr = p.protocols[key]
            segments = sum(s.segment_count(i.key) for i in pr.items)
            files = len(s.files_following(key))
            body = ("No file follows it yet. You can undo this." if not segments and not files else
                    f"{files} file{'' if files == 1 else 's'} follow{'s' if files == 1 else ''} it; its {segments} "
                    f"segment{'' if segments == 1 else 's'} are deleted too. You can undo this.")
            w.confirm(self, f"Delete the protocol “{pr.title}”?", body, "Delete", lambda: s.delete_protocol(key))
            return
        if key in p.apriori_codes:
            a = p.apriori_codes[key]
            ev = s.index.apriori_evidence_count.get(key, 0)
            links = len(s.links_to(key))
            body = ("It isn't applied anywhere yet. You can undo this." if not ev and not links else
                    f"Its {ev} piece{'' if ev == 1 else 's'} of evidence (the selections stay) and {links} "
                    f"link{'' if links == 1 else 's'} from open and theorising codes go with it. You can undo this.")
            w.confirm(self, f"Delete the a priori code “{a.name}”?", body, "Delete",
                      lambda: s.delete_apriori_code(key))
            return
        if key in p.attribute_sheets:
            a = p.attribute_sheets[key]
            n = sum(1 for r in p.responses if r.attribute_sheet == key)
            w.confirm(self, f"Delete the attribute sheet “{a.title}”?",
                      f"Its associations and {n} response sheet{'' if n == 1 else 's'} go with it. You can undo this.",
                      "Delete", lambda: s.perform("Delete Attribute Sheet", lambda pr: pr.delete_attribute_sheet(key)))
            return
        if p.researcher(key) is not None:
            w.confirm(self, f"Delete the researcher “{s.person_name(key)}”?",
                      "Their place in speaker maps and layers is cleared. You can undo this.", "Delete",
                      lambda: s.perform("Delete Researcher", lambda pr: pr.delete_researcher(key)))
            return
        if p.interviewee(key) is not None:
            w.confirm(self, f"Delete the interviewee “{s.person_name(key)}”?",
                      "Their place in speaker maps, the response sheets about them and their Framework Matrix rows "
                      "go with them. Their consent form stays in the full-texts folder. You can undo this.", "Delete",
                      lambda: s.perform("Delete Interviewee", lambda pr: pr.delete_interviewee(key)))

    def delete_layer(self, key: str) -> None:
        s = self.session
        L = s.project.layer(key)
        if L is None:
            return
        n = L.selection_count
        w.confirm(self, f"Delete the layer “{L.name}”?",
                  f"Its {n} selection{'' if n == 1 else 's'}, {s.code_counts(list(L.codes))} are deleted with it. You "
                  "can undo this while the project is open.", "Delete Layer", lambda: s.delete_layer(key))

    def delete_protocol_item(self, item: str) -> None:
        s = self.session
        n = s.segment_count(item)
        if n == 0:
            s.delete_protocol_item(item)
            return
        w.confirm(self, f"Delete the protocol item “{s.protocol_item_title(item)}”?",
                  f"Its {n} segment{'' if n == 1 else 's'} in the files are deleted too, with its Framework Matrix "
                  "column. You can undo this.", "Delete", lambda: s.delete_protocol_item(item))
