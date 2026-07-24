from __future__ import annotations

import sys
from importlib import resources

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gdk, Gio, Gtk

from disciple.db import Database
from disciple.appearance import css_palette
from disciple.settings import load_settings
from disciple.views.window import DiscipleWindow


class DiscipleApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id="io.github.disciple.Disciple",
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self.database: Database | None = None
        self._css_provider: Gtk.CssProvider | None = None
        self._style_manager: Adw.StyleManager | None = None

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        display = Gdk.Display.get_default()
        if display is not None:
            self._style_manager = Adw.StyleManager.get_for_display(display)
            self._style_manager.connect("notify::dark", self._on_dark_changed)
        self._load_styles()

    def do_activate(self) -> None:
        window = self.get_active_window()
        if window is None:
            self.database = Database()
            self.apply_appearance()
            window = DiscipleWindow(self, self.database)
        window.present()

    def apply_appearance(self) -> None:
        if self.database is None:
            return
        preference = load_settings(self.database).appearance
        scheme = {
            "light": Adw.ColorScheme.FORCE_LIGHT,
            "dark": Adw.ColorScheme.FORCE_DARK,
        }.get(preference, Adw.ColorScheme.DEFAULT)
        manager = self._style_manager or Adw.StyleManager.get_default()
        manager.set_color_scheme(scheme)
        self._load_styles()

    def do_shutdown(self) -> None:
        if self.database is not None:
            self.database.close()
            self.database = None
        Adw.Application.do_shutdown(self)

    def _load_styles(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        if self._css_provider is None:
            self._css_provider = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(
                display,
                self._css_provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
        manager = self._style_manager or Adw.StyleManager.get_for_display(display)
        base = resources.files("disciple").joinpath("style.css").read_text(
            encoding="utf-8"
        )
        css = css_palette(dark=manager.get_dark()) + "\n" + base
        self._css_provider.load_from_data(css.encode("utf-8"))

    def _on_dark_changed(
        self, _manager: Adw.StyleManager, _parameter: object
    ) -> None:
        self._load_styles()


def main(argv: list[str] | None = None) -> int:
    app = DiscipleApplication()
    return app.run(argv if argv is not None else sys.argv)
