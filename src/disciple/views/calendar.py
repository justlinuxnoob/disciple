from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time, timedelta

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk

from disciple.dates import local_timezone
from disciple.db import CalendarEvent, Database, Project
from disciple.settings import configured_timezone_name
from disciple.views.confirmation import present_confirmation


class CalendarPage(Gtk.Box):
    def __init__(self, database: Database, on_changed: Callable[[], None]) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.database = database
        self.on_changed = on_changed

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.add_css_class("page-header")
        title_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True
        )
        title = Gtk.Label(label="Calendar", xalign=0)
        title.add_css_class("page-title")
        title_box.append(title)
        subtitle = Gtk.Label(
            label="A simple local view of what is ahead.",
            xalign=0,
        )
        subtitle.add_css_class("page-subtitle")
        title_box.append(subtitle)
        header.append(title_box)
        add = Gtk.Button(label="New event")
        add.add_css_class("suggested-action")
        add.set_valign(Gtk.Align.CENTER)
        add.connect("clicked", lambda _button: self._open_editor(None))
        header.append(add)
        self.append(header)

        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.list_box.set_margin_start(32)
        self.list_box.set_margin_end(32)
        self.list_box.set_margin_top(8)
        self.list_box.set_margin_bottom(32)
        scroll.set_child(self.list_box)
        self.append(scroll)
        self.refresh()

    def refresh(self) -> None:
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)
        zone = local_timezone(configured_timezone_name(self.database))
        now = datetime.now(zone)
        events = self.database.list_events(start=now, limit=100)
        if not events:
            self.list_box.append(self._empty_state())
            return
        current_day: date | None = None
        for event in events:
            event_day = event.start_datetime.astimezone(zone).date()
            if event_day != current_day:
                day = Gtk.Label(
                    label=event_day.strftime("%A, %B %-d"),
                    xalign=0,
                )
                day.add_css_class("section-title")
                if current_day is not None:
                    day.set_margin_top(12)
                self.list_box.append(day)
                current_day = event_day
            self.list_box.append(self._event_card(event))

    def _empty_state(self) -> Gtk.Widget:
        empty = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=10,
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
            vexpand=True,
        )
        icon = Gtk.Image.new_from_icon_name("x-office-calendar-symbolic")
        icon.set_pixel_size(42)
        icon.add_css_class("empty-icon")
        empty.append(icon)
        title = Gtk.Label(label="No upcoming events.")
        title.add_css_class("section-title")
        empty.append(title)
        copy = Gtk.Label(label="Add an event when something needs a time and place.")
        copy.add_css_class("empty-copy")
        empty.append(copy)
        return empty

    def _event_card(self, event: CalendarEvent) -> Gtk.Widget:
        zone = local_timezone(configured_timezone_name(self.database))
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
            spacing=4,
            hexpand=True,
        )
        title = Gtk.Label(label=event.title, xalign=0)
        title.add_css_class("item-title")
        copy.append(title)
        details: list[str] = []
        if event.description:
            details.append(event.description)
        if event.project_name:
            details.append(event.project_name)
        if details:
            subtitle = Gtk.Label(label=" · ".join(details), xalign=0, wrap=True)
            subtitle.add_css_class("muted")
            copy.append(subtitle)
        card.append(copy)

        edit = Gtk.Button(icon_name="document-edit-symbolic", tooltip_text="Edit event")
        edit.add_css_class("flat")
        edit.connect("clicked", lambda _button: self._open_editor(event))
        card.append(edit)
        delete = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete event")
        delete.add_css_class("flat")
        delete.add_css_class("danger")
        delete.connect("clicked", lambda _button: self._confirm_delete(event))
        card.append(delete)
        return card

    def _open_editor(self, event: CalendarEvent | None) -> None:
        EventEditor(
            parent=self.get_root(),
            database=self.database,
            event=event,
            on_save=lambda values: self._confirm_save(event, values),
        ).present()

    def _confirm_save(
        self, event: CalendarEvent | None, values: dict[str, object]
    ) -> None:
        start: datetime = values["start_datetime"]
        end: datetime = values["end_datetime"]
        timing = (
            f"{start.date().isoformat()} (all day)"
            if values["all_day"]
            else (
                f"{start.strftime('%Y-%m-%d %H:%M %Z')} – "
                f"{end.strftime('%Y-%m-%d %H:%M %Z')}"
            )
        )
        changes = (
            f'Event: “{values["title"]}”',
            f"When: {timing}",
            f'Description: {values["description"] or "(none)"}',
        )

        def commit() -> None:
            if event is None:
                self.database.create_event(**values)
            else:
                self.database.update_event(event.id, **values)
            self.on_changed()

        present_confirmation(
            self,
            heading="Create event?" if event is None else "Update event?",
            changes=changes,
            confirm_label="Create" if event is None else "Update",
            on_confirm=commit,
        )

    def _confirm_delete(self, event: CalendarEvent) -> None:
        present_confirmation(
            self,
            heading="Delete event?",
            changes=(
                f'Event: “{event.title}”',
                f"Starts: {event.start_datetime.strftime('%Y-%m-%d %H:%M %Z')}",
            ),
            confirm_label="Delete",
            on_confirm=lambda: self._delete(event.id),
            destructive=True,
        )

    def _delete(self, event_id: int) -> None:
        self.database.delete_event(event_id)
        self.on_changed()


class EventEditor(Adw.Dialog):
    def __init__(
        self,
        *,
        parent: Gtk.Widget,
        database: Database,
        event: CalendarEvent | None,
        on_save: Callable[[dict[str, object]], None],
    ) -> None:
        super().__init__()
        self.parent_window = parent
        self.on_save = on_save
        self.timezone_name = configured_timezone_name(database)
        self.projects: list[Project | None] = [
            None,
            *database.list_projects(include_archived=True),
        ]
        self.set_title("Edit event" if event else "New event")
        self.set_content_width(540)
        self.set_content_height(590)
        zone = local_timezone(configured_timezone_name(database))
        now = datetime.now(zone)
        default_start = (now + timedelta(hours=1)).replace(
            minute=0, second=0, microsecond=0
        )
        start = event.start_datetime.astimezone(zone) if event else default_start
        end = (
            event.end_datetime.astimezone(zone)
            if event
            else default_start + timedelta(hours=1)
        )

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _button: self.close())
        header.pack_start(cancel)
        save = Gtk.Button(label="Continue")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._save)
        header.pack_end(save)
        toolbar.add_top_bar(header)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=15)
        form.set_margin_start(24)
        form.set_margin_end(24)
        form.set_margin_top(20)
        form.set_margin_bottom(24)
        self.title_entry = Gtk.Entry(placeholder_text="Event title")
        self.title_entry.set_text(event.title if event else "")
        form.append(self._field("Title", self.title_entry))

        self.description = Gtk.Entry(placeholder_text="Description (optional)")
        self.description.set_text(event.description if event else "")
        form.append(self._field("Description", self.description))

        self.all_day = Gtk.Switch(active=event.all_day if event else False)
        all_day_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        all_day_row.append(Gtk.Label(label="All day", xalign=0, hexpand=True))
        all_day_row.append(self.all_day)
        form.append(all_day_row)

        displayed_end_date = (
            (end - timedelta(days=1)).date() if event and event.all_day else end.date()
        )
        self.start_date = Gtk.Entry(text=start.date().isoformat())
        self.start_time = Gtk.Entry(text=start.strftime("%H:%M"))
        self.end_date = Gtk.Entry(text=displayed_end_date.isoformat())
        self.end_time = Gtk.Entry(text=end.strftime("%H:%M"))
        self.time_entries = (self.start_time, self.end_time)
        form.append(
            self._date_time_row("Starts", self.start_date, self.start_time)
        )
        form.append(self._date_time_row("Ends", self.end_date, self.end_time))

        names = [
            "No project",
            *[
                project.name + (" (archived)" if project.archived else "")
                for project in self.projects[1:]
            ],
        ]
        self.project = Gtk.DropDown.new_from_strings(names)
        if event and event.project_id is not None:
            for index, project in enumerate(self.projects):
                if project is not None and project.id == event.project_id:
                    self.project.set_selected(index)
                    break
        form.append(self._field("Project (optional)", self.project))

        self.error = Gtk.Label(xalign=0, wrap=True)
        self.error.add_css_class("error-label")
        self.error.set_visible(False)
        form.append(self.error)
        scroll.set_child(form)
        toolbar.set_content(scroll)
        self.set_child(toolbar)
        self.all_day.connect("notify::active", self._toggle_times)
        self._toggle_times(self.all_day, None)

    def present(self) -> None:
        super().present(self.parent_window)

    @staticmethod
    def _field(label_text: str, child: Gtk.Widget) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        label = Gtk.Label(label=label_text, xalign=0)
        label.add_css_class("item-title")
        box.append(label)
        box.append(child)
        return box

    def _date_time_row(
        self, label: str, date_entry: Gtk.Entry, time_entry: Gtk.Entry
    ) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        date_entry.set_placeholder_text("YYYY-MM-DD")
        time_entry.set_placeholder_text("HH:MM")
        row.append(self._field(label + " date", date_entry))
        row.append(self._field(label + " time", time_entry))
        return row

    def _toggle_times(self, switch: Gtk.Switch, _param: object) -> None:
        for entry in self.time_entries:
            entry.set_sensitive(not switch.get_active())

    def _save(self, _button: Gtk.Button) -> None:
        try:
            title = self.title_entry.get_text().strip()
            if not title:
                raise ValueError("Event title is required.")
            zone = local_timezone(self.timezone_name)
            start_day = date.fromisoformat(self.start_date.get_text().strip())
            end_day = date.fromisoformat(self.end_date.get_text().strip())
            if self.all_day.get_active():
                start = datetime.combine(start_day, time.min, zone)
                end = datetime.combine(end_day, time.min, zone) + timedelta(days=1)
            else:
                start_clock = time.fromisoformat(self.start_time.get_text().strip())
                end_clock = time.fromisoformat(self.end_time.get_text().strip())
                start = datetime.combine(start_day, start_clock, zone)
                end = datetime.combine(end_day, end_clock, zone)
            if end <= start:
                raise ValueError("Event end must be after its start.")
            selected_project = self.projects[self.project.get_selected()]
            values: dict[str, object] = {
                "title": title,
                "description": self.description.get_text(),
                "start_datetime": start,
                "end_datetime": end,
                "all_day": self.all_day.get_active(),
                "project_id": (
                    selected_project.id if selected_project is not None else None
                ),
            }
        except (ValueError, IndexError):
            self.error.set_label(
                "Use valid dates (YYYY-MM-DD), times (HH:MM), and an end after start."
            )
            self.error.set_visible(True)
            return
        self.on_save(values)
        self.close()
