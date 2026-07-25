from __future__ import annotations

from datetime import date, datetime
from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk

from disciple.dates import local_timezone
from disciple.db import Database, DueHabit
from disciple.settings import configured_timezone_name
from disciple.undo import UndoAction


class TodayPage(Gtk.Box):
    def __init__(
        self,
        database: Database,
        on_habits_changed: Callable[[], None],
        on_undo: Callable[[str, UndoAction], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.database = database
        self.on_habits_changed = on_habits_changed
        self.on_undo = on_undo or (lambda _message, _action: None)

        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        header.add_css_class("page-header")
        title = Gtk.Label(label="Today", xalign=0)
        title.add_css_class("page-title")
        header.append(title)
        self.date_label = Gtk.Label(xalign=0)
        self.date_label.add_css_class("page-subtitle")
        header.append(self.date_label)
        self.append(header)

        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        self.content.set_margin_start(32)
        self.content.set_margin_end(32)
        self.content.set_margin_top(8)
        self.content.set_margin_bottom(32)
        clamp = Adw.Clamp(
            maximum_size=1_000,
            tightening_threshold=820,
            hexpand=True,
        )
        clamp.set_child(self.content)
        scroll.set_child(clamp)
        self.append(scroll)
        self.refresh()

    def refresh(self) -> None:
        while child := self.content.get_first_child():
            self.content.remove(child)

        zone = local_timezone(configured_timezone_name(self.database))
        today = datetime.now(zone).date()
        self.date_label.set_label(today.strftime("%A, %B %-d"))
        due = self.database.due_habits(today)
        self.content.append(self._habit_section(due, today))
        self.content.append(self._events_section(today))
        projects_line = self._projects_line()
        if projects_line is not None:
            self.content.append(projects_line)

    def _habit_section(self, due: list[DueHabit], today: date) -> Gtk.Widget:
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        heading = Gtk.Label(label="Habits", xalign=0)
        heading.add_css_class("section-title")
        section.append(heading)

        if not due:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            empty.add_css_class("card")
            empty.set_margin_bottom(4)
            label = Gtk.Label(label="Nothing is due today.", xalign=0)
            label.add_css_class("empty-copy")
            empty.append(label)
            hint = Gtk.Label(
                label="Enjoy the space, or add a habit from the Habits page.",
                xalign=0,
            )
            hint.set_wrap(True)
            hint.add_css_class("muted")
            empty.append(hint)
            section.append(empty)
            return section

        for due_habit in due:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.add_css_class("card")
            check = Gtk.CheckButton(active=due_habit.completed)
            check.set_valign(Gtk.Align.CENTER)
            row.append(check)

            text = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=3,
                hexpand=True,
                valign=Gtk.Align.CENTER,
            )
            name = Gtk.Label(
                label=due_habit.habit.name,
                xalign=0,
                wrap=True,
                wrap_mode=Gtk.WrapMode.WORD_CHAR,
            )
            name.set_width_chars(1)
            name.set_size_request(0, -1)
            name.add_css_class("item-title")
            if due_habit.completed:
                name.add_css_class("completed")
            text.append(name)
            if due_habit.habit.non_negotiable:
                badge = Gtk.Label(
                    label="Non-negotiable",
                    xalign=0,
                    halign=Gtk.Align.START,
                )
                badge.add_css_class("accent-badge")
                text.append(badge)
            row.append(text)
            check.connect(
                "toggled",
                self._on_toggled,
                due_habit.habit.id,
                today,
            )
            section.append(row)
        return section

    def _projects_line(self) -> Gtk.Widget | None:
        """One quiet line of active priorities, not a dashboard."""
        projects = self.database.list_projects(status="active")
        if not projects:
            return None
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        heading = Gtk.Label(label="Active projects", xalign=0)
        heading.add_css_class("section-title")
        section.append(heading)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.add_css_class("card")
        names = Gtk.Label(
            label="  ·  ".join(project.name for project in projects[:6]),
            xalign=0,
            wrap=True,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
        )
        names.set_width_chars(1)
        names.set_size_request(0, -1)
        card.append(names)
        section.append(card)
        return section

    def _events_section(self, today: date) -> Gtk.Widget:
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        heading = Gtk.Label(label="Today’s events", xalign=0)
        heading.add_css_class("section-title")
        section.append(heading)

        zone = local_timezone(configured_timezone_name(self.database))
        events = self.database.events_for_date(today, zone)
        if not events:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.add_css_class("card")
            label = Gtk.Label(label="No events today.", xalign=0)
            label.add_css_class("empty-copy")
            card.append(label)
            hint = Gtk.Label(
                label="The day is open.",
                xalign=0,
            )
            hint.add_css_class("muted")
            card.append(hint)
            section.append(card)
            return section
        for event in events:
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
            card.add_css_class("card")
            timing = (
                "All day"
                if event.all_day
                else event.start_datetime.astimezone(zone).strftime("%H:%M")
            )
            time_label = Gtk.Label(label=timing, xalign=0)
            time_label.add_css_class("event-time")
            time_label.set_size_request(72, -1)
            card.append(time_label)
            copy = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=3,
                hexpand=True,
            )
            title = Gtk.Label(
                label=event.title,
                xalign=0,
                wrap=True,
                wrap_mode=Gtk.WrapMode.WORD_CHAR,
            )
            title.set_width_chars(1)
            title.set_size_request(0, -1)
            title.add_css_class("item-title")
            copy.append(title)
            if event.project_name:
                project = Gtk.Label(label=event.project_name, xalign=0)
                project.add_css_class("muted")
                copy.append(project)
            card.append(copy)
            section.append(card)
        return section

    def _on_toggled(
        self,
        button: Gtk.CheckButton,
        habit_id: int,
        on_date: date,
    ) -> None:
        previous = self.database.habit_completion_timestamp(habit_id, on_date)
        self.database.set_habit_complete(habit_id, on_date, button.get_active())
        habit = self.database.get_habit(habit_id)
        action = UndoAction(
            f'changing today’s completion for “{habit.name}”',
            lambda database, habit_id=habit_id, on_date=on_date,
            previous=previous: database.restore_habit_completion(
                habit_id, on_date, previous
            ),
        )
        self.on_undo(
            (
                f'Marked “{habit.name}” done for today.'
                if button.get_active()
                else f'Marked “{habit.name}” not done for today.'
            ),
            action,
        )
        self.on_habits_changed()
