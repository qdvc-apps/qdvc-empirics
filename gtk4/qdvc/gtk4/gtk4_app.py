"""The Adw.Application: accelerators from ui_prefs.SHORTCUTS, CSS, icon,
and the app.* actions (quit, preferences, shortcuts, about)."""

from __future__ import annotations

import sys

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .. import ui_prefs as U
from .gtk4_dialogs import preferences, shortcuts
from .gtk4_widgets import install_css
from .gtk4_window import MainWindow

GLib.set_prgname(U.PRGNAME)
GLib.set_application_name(U.APP_NAME)
FALLBACK_ICON = "x-office-document"


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=U.APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.window = None
        self.icon_name = U.APP_ID

    def do_startup(self):
        Adw.Application.do_startup(self)
        install_css()
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        if not theme.has_icon(U.APP_ID):
            self.icon_name = FALLBACK_ICON
        Gtk.Window.set_default_icon_name(self.icon_name)
        for name, fn in (("quit", self._quit), ("preferences", lambda: preferences(self._win())),
                         ("shortcuts", lambda: shortcuts(self._win())), ("about", self._about)):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, fn=fn: fn())
            self.add_action(a)
        for _section, _title, action, accels in U.SHORTCUTS:
            if action:
                self.set_accels_for_action(action, accels)

    def _win(self) -> MainWindow:
        if self.window is None:
            self.window = MainWindow(self)
        return self.window

    def do_activate(self):
        first = self.window is None
        win = self._win()
        win.present()
        if first:
            win.present_start()

    def do_open(self, files, n, hint):
        win = self._win()
        win.present()
        win._fill_recent()
        for f in files[:1]:
            if f.get_path():
                win.open_path(f.get_path())

    def _quit(self):
        if self.window is not None:
            self.window.close()
        self.quit()

    def _about(self):
        d = Adw.AboutDialog(application_name=U.APP_NAME, application_icon=self.icon_name, developer_name="QDVC",
                            version="1.0.0",
                            comments="Qualitative data analysis of transcripts, field notes and articles, kept in "
                                     "plain YAML files that diff cleanly in Git, with the full-texts kept apart. "
                                     "Loosely based on Wang (2022), Programming for Qualitative Data Analysis: "
                                     "Towards a YAML Workflow, ACIS 2022. Works entirely offline.")
        d.present(self._win())


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    argv = [a for a in argv if a != "--gtk4"]
    return App().run(argv)
