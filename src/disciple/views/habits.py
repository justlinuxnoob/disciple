from __future__ import annotations

import sqlite3
from datetime import date
from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk

from disciple.db import Database, Habit
from disciple.undo import UndoAction
from disciple.views.confirmation import present_confirmation


WEEKDAY_LABELS = ("M", "T", "W", "T", "F", "S", "S")
WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
ACTIVE_HABIT_ACTIONS = ("Edit", "Archive")
ARCHIVED_HABIT_ACTIONS = ("Restore", "Delete permanently")


class HabitsPage(Gtk.Box):
    def __init__(
        self,
        database: Database,
        on_changed: Callable[[], None],
        on_undo: Callable[[str, UndoAction], None] | None = None,
        on_message: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.database = database
        self.on_changed = on_changed
        self.on_undo = on_undo or (lambda _message, _action: None)
        self.on_message = on_message or (lambda _message: None)
        self.archived_view = False

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.add_css_class("page-header")
        title_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True
        )
        title = Gtk.Label(label="Habits", xalign=0)
        title.add_css_class("page-title")
        title_box.append(title)
        subtitle = Gtk.Label(
            label="Small promises, kept locally.",
            xalign=0,
        )
        subtitle.add_css_class("page-subtitle")
        title_box.append(subtitle)
        header.append(title_box)
        add = Gtk.Button(label="New habit")
        add.add_css_class("suggested-action")
        add.set_valign(Gtk.Align.CENTER)
        add.connect("clicked", self._on_new)
        header.append(add)
        self.append(header)

        modes = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=3,
            halign=Gtk.Align.START,
        )
        modes.add_css_class("mode-switch")
        modes.set_margin_start(32)
        modes.set_margin_bottom(12)
        self.active_mode = Gtk.ToggleButton(label="Active", active=True)
        archived_mode = Gtk.ToggleButton(label="Archived")
        archived_mode.set_group(self.active_mode)
        archived_mode.connect("toggled", self._on_archive_view)
        modes.append(self.active_mode)
        modes.append(archived_mode)
        self.append(modes)

        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.list_box.set_margin_start(32)
        self.list_box.set_margin_end(32)
        self.list_box.set_margin_top(8)
        self.list_box.set_margin_bottom(32)
        clamp = Adw.Clamp(
            maximum_size=1_000,
            tightening_threshold=820,
            hexpand=True,
        )
        clamp.set_child(self.list_box)
        scroll.set_child(clamp)
        self.append(scroll)
        self.refresh()

    def refresh(self) -> None:
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        habits = self.database.list_habits(archived_only=self.archived_view)
        if not habits:
            empty = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=10,
                halign=Gtk.Align.CENTER,
                valign=Gtk.Align.CENTER,
                vexpand=True,
            )
            icon = Gtk.Image.new_from_icon_name("object-select-symbolic")
            icon.set_pixel_size(42)
            icon.add_css_class("empty-icon")
            empty.append(icon)
            title = Gtk.Label(
                label=(
                    "No archived habits."
                    if self.archived_view
                    else "No active habits yet."
                )
            )
            title.add_css_class("section-title")
            empty.append(title)
            copy = Gtk.Label(label=(
                "Archived habits will appear here."
                if self.archived_view
                else "Create a daily rhythm or choose particular weekdays."
            ))
            copy.add_css_class("empty-copy")
            empty.append(copy)
            self.list_box.append(empty)
            return

        today = date.today()
        for habit in habits:
            self.list_box.append(self._habit_row(habit, today))

    def _habit_row(self, habit: Habit, today: date) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.add_css_class("card")

        if not self.archived_view:
            check = Gtk.CheckButton(
                active=self.database.is_habit_complete(habit.id, today)
            )
            check.set_valign(Gtk.Align.CENTER)
            check.connect("toggled", self._on_complete, habit.id, today)
            row.append(check)

        text = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=4,
            hexpand=True,
            valign=Gtk.Align.CENTER,
        )
        text.set_size_request(0, -1)
        title_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title_line.set_size_request(0, -1)
        title = Gtk.Label(
            label=habit.name,
            xalign=0,
            ellipsize=3,
            hexpand=True,
        )
        title.set_size_request(0, -1)
        title.add_css_class("item-title")
        title_line.append(title)
        if habit.non_negotiable:
            badge = Gtk.Label(label="Non-negotiable")
            badge.add_css_class("accent-badge")
            title_line.append(badge)
        text.append(title_line)
        schedule = Gtk.Label(
            label=self._schedule_text(habit),
            xalign=0,
            ellipsize=3,
        )
        schedule.set_size_request(0, -1)
        schedule.add_css_class("muted")
        text.append(schedule)
        row.append(text)

        if self.archived_view:
            restore = Gtk.Button(label=ARCHIVED_HABIT_ACTIONS[0])
            restore.add_css_class("flat")
            restore.connect("clicked", lambda _button: self._restore(habit.id))
            row.append(restore)
            delete = Gtk.Button(
                label=ARCHIVED_HABIT_ACTIONS[1],
                tooltip_text=f'Permanently delete “{habit.name}”',
            )
            delete.add_css_class("destructive-action")
            delete.add_css_class("danger")
            delete.connect(
                "clicked", lambda _button: self._confirm_delete(habit)
            )
            row.append(delete)
        else:
            edit = Gtk.Button(
                label=ACTIVE_HABIT_ACTIONS[0],
                tooltip_text=f'Edit “{habit.name}”',
            )
            edit.add_css_class("flat")
            edit.connect("clicked", lambda _button: self._open_editor(habit))
            row.append(edit)

            archive = Gtk.Button(
                label=ACTIVE_HABIT_ACTIONS[1],
                tooltip_text=f'Archive “{habit.name}”',
            )
            archive.add_css_class("flat")
            archive.connect("clicked", self._on_archive, habit.id)
            row.append(archive)
        return row

    def _on_archive_view(self, button: Gtk.ToggleButton) -> None:
        self.archived_view = button.get_active()
        self.refresh()

    def _restore(self, habit_id: int) -> None:
        before = self.database.get_habit(habit_id)
        self.database.set_habit_archived(habit_id, False)
        self.on_undo(
            f'Restored “{before.name}”.',
            UndoAction(
                f'restoring “{before.name}”',
                lambda database, before=before: database.restore_habit(before),
            ),
        )
        self.on_changed()

    def _confirm_delete(self, habit: Habit) -> None:
        present_confirmation(
            self,
            heading=f'Permanently delete “{habit.name}”?',
            changes=(
                "The habit and its completion history will be permanently deleted.",
            ),
            confirm_label="Delete permanently",
            on_confirm=lambda: self._delete(habit),
            destructive=True,
        )

    def _delete(self, habit: Habit) -> None:
        try:
            self.database.delete_habit(habit.id)
        except (KeyError, sqlite3.Error):
            self.on_message(
                f'Could not permanently delete “{habit.name}”. Please try again.'
            )
            return
        self.on_changed()
        self.on_message(f'Permanently deleted “{habit.name}”.')

    def _schedule_text(self, habit: Habit) -> str:
        if habit.recurrence == "daily":
            schedule = "Every day"
        else:
            schedule = " · ".join(WEEKDAY_NAMES[day] for day in habit.weekdays)
        bounds: list[str] = []
        if habit.start_date:
            bounds.append(f"from {habit.start_date.isoformat()}")
        if habit.end_date:
            bounds.append(f"until {habit.end_date.isoformat()}")
        return f"{schedule}  {' '.join(bounds)}".rstrip()

    def _on_new(self, _button: Gtk.Button) -> None:
        self._open_editor(None)

    def _on_archive(self, _button: Gtk.Button, habit_id: int) -> None:
        self._archive(habit_id)

    def _archive(self, habit_id: int) -> None:
        before = self.database.get_habit(habit_id)
        self.database.set_habit_archived(habit_id)
        self.on_undo(
            f'Archived “{before.name}”.',
            UndoAction(
                f'archiving “{before.name}”',
                lambda database, before=before: database.restore_habit(before),
            ),
        )
        self.on_changed()

    def _on_complete(
        self,
        button: Gtk.CheckButton,
        habit_id: int,
        today: date,
    ) -> None:
        before = self.database.habit_completion_timestamp(habit_id, today)
        self.database.set_habit_complete(habit_id, today, button.get_active())
        habit = self.database.get_habit(habit_id)
        self.on_undo(
            (
                f'Marked “{habit.name}” done for today.'
                if button.get_active()
                else f'Marked “{habit.name}” not done for today.'
            ),
            UndoAction(
                f'changing today’s completion for “{habit.name}”',
                lambda database, habit_id=habit_id, today=today,
                before=before: database.restore_habit_completion(
                    habit_id, today, before
                ),
            ),
        )
        self.on_changed()

    def _open_editor(self, habit: Habit | None) -> None:
        HabitEditor(
            parent=self.get_root(),
            habit=habit,
            on_save=lambda values: self._save_habit(habit, values),
        ).present()

    def _save_habit(self, habit: Habit | None, values: dict[str, object]) -> None:
        if habit is None:
            saved = self.database.create_habit(**values)
            action = UndoAction(
                f'creating habit “{saved.name}”',
                lambda database, habit_id=saved.id: database.delete_habit(habit_id),
            )
            message = f'Created habit “{saved.name}”.'
        else:
            before = self.database.get_habit(habit.id)
            saved = self.database.update_habit(habit.id, **values)
            action = UndoAction(
                f'editing habit “{saved.name}”',
                lambda database, before=before: database.restore_habit(before),
            )
            message = f'Saved changes to “{saved.name}”.'
        self.on_undo(message, action)
        self.on_changed()


class HabitEditor(Adw.Dialog):
    def __init__(
        self,
        *,
        parent: Gtk.Widget,
        habit: Habit | None,
        on_save: Callable[[dict[str, object]], None],
    ) -> None:
        super().__init__()
        self.parent_window = parent
        self.habit = habit
        self.on_save = on_save
        self.set_title("Edit habit" if habit else "New habit")
        self.set_content_width(520)
        self.set_content_height(590)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _button: self.close())
        header.pack_start(cancel)
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._save)
        header.pack_end(save)
        toolbar.add_top_bar(header)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        form.set_margin_start(24)
        form.set_margin_end(24)
        form.set_margin_top(20)
        form.set_margin_bottom(24)

        self.name_entry = Gtk.Entry(placeholder_text="Habit name")
        self.name_entry.set_text(habit.name if habit else "")
        self.name_entry.add_css_class("editor-field")
        form.append(self._field("Name", self.name_entry))

        recurrence_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.daily_radio = Gtk.CheckButton(label="Every day")
        self.weekday_radio = Gtk.CheckButton(label="Selected weekdays")
        self.weekday_radio.set_group(self.daily_radio)
        recurrence_box.append(self.daily_radio)
        recurrence_box.append(self.weekday_radio)
        form.append(self._field("Recurrence", recurrence_box))

        self.weekday_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=6,
            homogeneous=True,
        )
        self.weekday_buttons: list[Gtk.ToggleButton] = []
        selected_days = set(habit.weekdays if habit else ())
        for day, label in enumerate(WEEKDAY_LABELS):
            button = Gtk.ToggleButton(label=label, active=day in selected_days)
            self.weekday_buttons.append(button)
            self.weekday_box.append(button)
        form.append(self.weekday_box)

        dates = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=12,
            homogeneous=True,
        )
        self.start_entry = Gtk.Entry(placeholder_text="YYYY-MM-DD")
        self.start_entry.set_text(
            habit.start_date.isoformat() if habit and habit.start_date else ""
        )
        self.end_entry = Gtk.Entry(placeholder_text="YYYY-MM-DD")
        self.end_entry.set_text(
            habit.end_date.isoformat() if habit and habit.end_date else ""
        )
        dates.append(self._field("Start date (optional)", self.start_entry))
        dates.append(self._field("End date (optional)", self.end_entry))
        form.append(dates)

        non_negotiable_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=12
        )
        copy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        label = Gtk.Label(label="Non-negotiable", xalign=0)
        label.add_css_class("item-title")
        copy.append(label)
        hint = Gtk.Label(
            label="Give this habit extra emphasis on Today.",
            xalign=0,
        )
        hint.add_css_class("muted")
        copy.append(hint)
        non_negotiable_row.append(copy)
        self.non_negotiable = Gtk.Switch(
            active=habit.non_negotiable if habit else False,
            valign=Gtk.Align.CENTER,
        )
        non_negotiable_row.append(self.non_negotiable)
        form.append(non_negotiable_row)

        self.error = Gtk.Label(xalign=0, wrap=True)
        self.error.add_css_class("error-label")
        self.error.set_visible(False)
        form.append(self.error)
        scroll.set_child(form)
        toolbar.set_content(scroll)
        self.set_child(toolbar)

        recurrence = habit.recurrence if habit else "daily"
        self.daily_radio.set_active(recurrence == "daily")
        self.weekday_radio.set_active(recurrence == "weekdays")
        self.weekday_box.set_sensitive(recurrence == "weekdays")
        self.weekday_radio.connect(
            "toggled",
            lambda button: self.weekday_box.set_sensitive(button.get_active()),
        )

    def present(self) -> None:
        super().present(self.parent_window)

    @staticmethod
    def _field(label_text: str, child: Gtk.Widget) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, hexpand=True)
        label = Gtk.Label(label=label_text, xalign=0)
        label.add_css_class("item-title")
        box.append(label)
        box.append(child)
        return box

    def _save(self, _button: Gtk.Button) -> None:
        try:
            start = self._optional_date(self.start_entry.get_text(), "start")
            end = self._optional_date(self.end_entry.get_text(), "end")
            values: dict[str, object] = {
                "name": self.name_entry.get_text(),
                "recurrence": (
                    "weekdays" if self.weekday_radio.get_active() else "daily"
                ),
                "weekdays": tuple(
                    day
                    for day, button in enumerate(self.weekday_buttons)
                    if button.get_active()
                ),
                "start_date": start,
                "end_date": end,
                "non_negotiable": self.non_negotiable.get_active(),
            }
            self.on_save(values)
        except ValueError as exc:
            self.error.set_label(str(exc))
            self.error.set_visible(True)
            return
        self.close()

    @staticmethod
    def _optional_date(value: str, label: str) -> date | None:
        value = value.strip()
        if not value:
            return None
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(
                f"The {label} date must use YYYY-MM-DD."
            ) from exc
