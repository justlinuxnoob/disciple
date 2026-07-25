from __future__ import annotations

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gdk, Gtk

from disciple.db import Database
from disciple.credentials import CredentialStore
from disciple.interaction import page_shortcut
from disciple.undo import UndoAction, UndoManager, UndoUnavailable
from disciple.views.calendar import CalendarPage
from disciple.views.chat import ChatPage
from disciple.views.habits import HabitsPage
from disciple.views.notes import NotesPage
from disciple.views.projects import ProjectsPage
from disciple.views.settings import SettingsPage
from disciple.views.today import TodayPage


class DiscipleWindow(Adw.ApplicationWindow):
    PAGE_DEFINITIONS = (
        ("today", "Today", "view-calendar-day-symbolic"),
        ("calendar", "Calendar", "x-office-calendar-symbolic"),
        ("habits", "Habits", "object-select-symbolic"),
        ("projects", "Projects", "folder-symbolic"),
        ("notes", "Notes", "document-edit-symbolic"),
        ("chat", "Chat", "user-available-symbolic"),
        ("settings", "Settings", "emblem-system-symbolic"),
    )

    def __init__(self, application: Adw.Application, database: Database) -> None:
        super().__init__(application=application)
        self.database = database
        self.credentials = CredentialStore()
        self.undo_manager = UndoManager(database)
        self.set_title("Disciple")
        self.set_default_size(1080, 720)
        self.set_size_request(760, 540)

        self.toast_overlay = Adw.ToastOverlay()
        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.toast_overlay.set_child(root)
        self.set_content(self.toast_overlay)
        root.append(self._build_sidebar())

        self.stack = Gtk.Stack(
            hexpand=True,
            vexpand=True,
            hhomogeneous=False,
            vhomogeneous=False,
            transition_type=Gtk.StackTransitionType.CROSSFADE,
            transition_duration=180,
        )
        self.today_page = TodayPage(
            database, self.refresh_habit_views, self.show_undo
        )
        self.habits_page = HabitsPage(
            database,
            self.refresh_habit_views,
            self.show_undo,
            self.show_message,
        )
        self.calendar_page = CalendarPage(
            database, self.refresh_calendar_views, self.show_undo
        )
        self.projects_page = ProjectsPage(
            database, self.refresh_project_views, self.show_undo
        )
        self.notes_page = NotesPage(
            database, self.refresh_note_views, self.show_undo
        )
        self.chat_page = ChatPage(
            database,
            self.refresh_all,
            on_open_settings=self.open_settings,
            credentials=self.credentials,
            undo_manager=self.undo_manager,
            on_undo_latest=self.undo_latest,
        )
        self.settings_page = SettingsPage(
            database,
            self.refresh_all,
            can_restore=lambda: not self.chat_page.busy,
            on_settings_changed=self.refresh_settings,
            credentials=self.credentials,
        )
        self.stack.add_named(self.today_page, "today")
        self.stack.add_named(self.calendar_page, "calendar")
        self.stack.add_named(self.habits_page, "habits")
        self.stack.add_named(self.projects_page, "projects")
        self.stack.add_named(self.notes_page, "notes")
        self.stack.add_named(self.chat_page, "chat")
        self.stack.add_named(self.settings_page, "settings")
        self.stack.set_visible_child_name("today")
        root.append(self.stack)

        first_row = self.navigation.get_row_at_index(0)
        if first_row is not None:
            self.navigation.select_row(first_row)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_window_key_pressed)
        self.add_controller(keys)

    def _on_window_key_pressed(
        self,
        _controller: Gtk.EventControllerKey,
        keyval: int,
        _keycode: int,
        state: Gdk.ModifierType,
    ) -> bool:
        key = Gdk.keyval_name(keyval) or ""
        action = page_shortcut(
            key,
            control=bool(state & Gdk.ModifierType.CONTROL_MASK),
            shift=bool(state & Gdk.ModifierType.SHIFT_MASK),
        )
        page = self.stack.get_visible_child_name()
        if action == "new":
            callbacks = {
                "calendar": lambda: self.calendar_page._open_editor(None),
                "habits": lambda: self.habits_page._on_new(None),
                "projects": lambda: self.projects_page._open_editor(None),
                "notes": lambda: self.notes_page._on_new(None),
                "chat": lambda: self.chat_page._new_chat(None),
            }
            callback = callbacks.get(page)
            if callback is not None:
                callback()
                return True
        if action == "find" and page == "notes":
            self.notes_page.search.grab_focus()
            return True
        return False

    def _build_sidebar(self) -> Gtk.Widget:
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        sidebar.add_css_class("sidebar")
        sidebar.set_size_request(214, -1)

        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        brand.set_margin_start(18)
        brand.set_margin_end(18)
        brand.set_margin_top(20)
        icon = Gtk.Image.new_from_icon_name("weather-clear-symbolic")
        icon.set_pixel_size(22)
        icon.add_css_class("brand-icon")
        brand.append(icon)
        name = Gtk.Label(label="Disciple", xalign=0)
        name.add_css_class("brand")
        brand.append(name)
        sidebar.append(brand)

        self.navigation = Gtk.ListBox(
            selection_mode=Gtk.SelectionMode.SINGLE,
            activate_on_single_click=True,
        )
        self.navigation.add_css_class("navigation")
        self.navigation.set_margin_start(10)
        self.navigation.set_margin_end(10)
        self.navigation.connect("row-selected", self._on_page_selected)
        for page_name, label, icon_name in self.PAGE_DEFINITIONS:
            row = Gtk.ListBoxRow()
            row.page_name = page_name
            content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            content.set_margin_start(10)
            content.set_margin_end(10)
            content.set_margin_top(9)
            content.set_margin_bottom(9)
            content.append(Gtk.Image.new_from_icon_name(icon_name))
            text = Gtk.Label(label=label, xalign=0, hexpand=True)
            content.append(text)
            row.set_child(content)
            self.navigation.append(row)
        sidebar.append(self.navigation)

        spacer = Gtk.Box(vexpand=True)
        sidebar.append(spacer)
        local = Gtk.Label(
            label="Local data · No account",
            xalign=0,
        )
        local.set_margin_start(20)
        local.set_margin_end(20)
        local.set_margin_bottom(18)
        local.add_css_class("sidebar-footnote")
        sidebar.append(local)
        return sidebar

    def _on_page_selected(
        self, _list_box: Gtk.ListBox, row: Gtk.ListBoxRow | None
    ) -> None:
        if row is None or not hasattr(self, "stack"):
            return
        self.stack.set_visible_child_name(row.page_name)
        if row.page_name == "today":
            self.today_page.refresh()
        elif row.page_name == "calendar":
            self.calendar_page.refresh()
        elif row.page_name == "habits":
            self.habits_page.refresh()
        elif row.page_name == "projects":
            self.projects_page.refresh()
        elif row.page_name == "notes":
            self.notes_page.refresh_projects(
                self._current_note_project()
            )
        elif row.page_name == "settings":
            self.settings_page.refresh()

    def refresh_habit_views(self) -> None:
        self.today_page.refresh()
        self.habits_page.refresh()

    def refresh_calendar_views(self) -> None:
        self.today_page.refresh()
        self.calendar_page.refresh()

    def refresh_project_views(self) -> None:
        self.projects_page.refresh()
        self.notes_page.refresh_projects(self._current_note_project())
        self.calendar_page.refresh()

    def refresh_note_views(self) -> None:
        self.projects_page.refresh()

    def refresh_all(self) -> None:
        self.today_page.refresh()
        self.calendar_page.refresh()
        self.habits_page.refresh()
        self.projects_page.refresh()
        self.notes_page.clear_missing_selection()
        self.notes_page.refresh_list()
        self.notes_page.refresh_projects(self._current_note_project())
        self.chat_page.refresh_data()

    def refresh_settings(self) -> None:
        apply_appearance = getattr(self.get_application(), "apply_appearance", None)
        if callable(apply_appearance):
            apply_appearance()
        self.today_page.refresh()
        self.calendar_page.refresh()
        self.chat_page.refresh_configuration()

    def show_undo(self, message: str, action: UndoAction) -> None:
        self.undo_manager.publish(action)
        toast = Adw.Toast(title=message, button_label="Undo", timeout=8)
        toast.connect(
            "button-clicked",
            lambda _toast: self._undo_action(action),
        )
        self.toast_overlay.add_toast(toast)

    def show_message(self, message: str) -> None:
        self.toast_overlay.dismiss_all()
        self.toast_overlay.add_toast(Adw.Toast(title=message, timeout=4))

    def _undo_action(self, action: UndoAction) -> None:
        try:
            message = self.undo_manager.undo(action)
        except (UndoUnavailable, ValueError, KeyError) as exc:
            message = str(exc)
        else:
            self.refresh_all()
        self.toast_overlay.add_toast(Adw.Toast(title=message, timeout=4))

    def undo_latest(self) -> str:
        message = self.undo_manager.undo_latest()
        self.refresh_all()
        return message

    def open_settings(self) -> None:
        row = self.navigation.get_row_at_index(
            next(
                index
                for index, definition in enumerate(self.PAGE_DEFINITIONS)
                if definition[0] == "settings"
            )
        )
        if row is not None:
            self.navigation.select_row(row)

    def _current_note_project(self) -> int | None:
        if self.notes_page.current_note_id is None:
            return None
        try:
            return self.database.get_note(
                self.notes_page.current_note_id
            ).project_id
        except KeyError:
            self.notes_page.current_note_id = None
            return None
