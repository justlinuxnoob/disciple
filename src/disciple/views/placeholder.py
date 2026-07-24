from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk


class PlaceholderPage(Gtk.Box):
    def __init__(self, title: str, message: str) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)

        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        header.add_css_class("page-header")
        heading = Gtk.Label(label=title, xalign=0)
        heading.add_css_class("page-title")
        header.append(heading)
        self.append(header)

        center = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
            hexpand=True,
            vexpand=True,
        )
        icon = Gtk.Image.new_from_icon_name("document-new-symbolic")
        icon.set_pixel_size(40)
        icon.add_css_class("empty-icon")
        center.append(icon)

        label = Gtk.Label(label=message, justify=Gtk.Justification.CENTER)
        label.set_wrap(True)
        label.set_max_width_chars(48)
        label.add_css_class("empty-copy")
        center.append(label)
        self.append(center)

