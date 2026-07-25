from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time, timedelta, tzinfo

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk

from disciple.calendar_model import WEEKDAY_HEADERS, month_cells, month_title
from disciple.dates import local_timezone
from disciple.db import CalendarEvent, Database, Project
from disciple.settings import configured_timezone_name
from disciple.undo import UndoAction
from disciple.views.confirmation import present_confirmation


class CalendarPage(Gtk.Box):
    def __init__(
        self,
        database: Database,
        on_changed: Callable[[], None],
        on_undo: Callable[[str, UndoAction], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.database = database
        self.on_changed = on_changed
        self.on_undo = on_undo or (lambda _message, _action: None)
        zone = local_timezone(configured_timezone_name(database))
        today = datetime.now(zone).date()
        self.selected_day = today
        self.display_month = today.replace(day=1)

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
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        content.set_margin_start(32)
        content.set_margin_end(32)
        content.set_margin_top(4)
        content.set_margin_bottom(32)

        navigation = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
        )
        previous = Gtk.Button(
            icon_name="go-previous-symbolic", tooltip_text="Previous month"
        )
        previous.connect("clicked", lambda _button: self._change_month(-1))
        navigation.append(previous)
        self.month_label = Gtk.Label(xalign=0, hexpand=True)
        self.month_label.add_css_class("section-title")
        navigation.append(self.month_label)
        today_button = Gtk.Button(label="Today")
        today_button.connect("clicked", self._go_today)
        navigation.append(today_button)
        following = Gtk.Button(
            icon_name="go-next-symbolic", tooltip_text="Next month"
        )
        following.connect("clicked", lambda _button: self._change_month(1))
        navigation.append(following)
        content.append(navigation)

        self.month_grid = Gtk.Grid(
            column_homogeneous=True,
            row_homogeneous=True,
            column_spacing=4,
            row_spacing=4,
        )
        self.month_grid.add_css_class("month-grid")
        content.append(self.month_grid)

        self.agenda_heading = Gtk.Label(xalign=0)
        self.agenda_heading.add_css_class("section-title")
        content.append(self.agenda_heading)
        self.agenda_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=10,
        )
        content.append(self.agenda_box)
        clamp = Adw.Clamp(
            maximum_size=1_100,
            tightening_threshold=900,
            hexpand=True,
        )
        clamp.set_child(content)
        scroll.set_child(clamp)
        self.append(scroll)
        self.refresh()

    def refresh(self) -> None:
        zone = local_timezone(configured_timezone_name(self.database))
        self.month_label.set_label(month_title(self.display_month))
        cells = month_cells(
            self.display_month.year,
            self.display_month.month,
            selected=self.selected_day,
        )
        grid_start = datetime.combine(cells[0].day, time.min, zone)
        grid_end = datetime.combine(
            cells[-1].day + timedelta(days=1), time.min, zone
        )
        events = self.database.list_events(start=grid_start, end=grid_end)
        event_dates: set[date] = set()
        for event in events:
            start_day = event.start_datetime.astimezone(zone).date()
            final_instant = event.end_datetime.astimezone(zone) - timedelta(
                microseconds=1
            )
            end_day = final_instant.date()
            cursor = start_day
            while cursor <= end_day:
                event_dates.add(cursor)
                cursor += timedelta(days=1)
        cells = month_cells(
            self.display_month.year,
            self.display_month.month,
            event_dates,
            selected=self.selected_day,
        )
        while child := self.month_grid.get_first_child():
            self.month_grid.remove(child)
        for column, name in enumerate(WEEKDAY_HEADERS):
            heading = Gtk.Label(label=name)
            heading.add_css_class("calendar-weekday")
            self.month_grid.attach(heading, column, 0, 1, 1)
        for index, cell in enumerate(cells):
            label = str(cell.day.day) + ("\n•" if cell.has_events else "\n ")
            button = Gtk.Button(label=label)
            button.add_css_class("calendar-day")
            if not cell.in_month:
                button.add_css_class("calendar-day-outside")
            if cell.has_events:
                button.add_css_class("calendar-day-has-events")
            if cell.selected:
                button.add_css_class("calendar-day-selected")
            button.connect(
                "clicked",
                lambda _button, day=cell.day: self._select_day(day),
            )
            self.month_grid.attach(
                button,
                index % 7,
                1 + index // 7,
                1,
                1,
            )
        self._refresh_agenda(zone)

    def _refresh_agenda(self, zone: tzinfo) -> None:
        self.agenda_heading.set_label(
            self.selected_day.strftime("%A, %B %-d")
        )
        while child := self.agenda_box.get_first_child():
            self.agenda_box.remove(child)
        events = self.database.events_for_date(self.selected_day, zone)
        if not events:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            empty.add_css_class("card")
            title = Gtk.Label(label="Nothing scheduled.", xalign=0)
            title.add_css_class("empty-copy")
            empty.append(title)
            hint = Gtk.Label(
                label="Select New event when this day needs a time.",
                xalign=0,
                wrap=True,
            )
            hint.add_css_class("muted")
            empty.append(hint)
            self.agenda_box.append(empty)
            return
        for event in events:
            self.agenda_box.append(self._event_card(event))

    def _select_day(self, day: date) -> None:
        self.selected_day = day
        if (day.year, day.month) != (
            self.display_month.year,
            self.display_month.month,
        ):
            self.display_month = day.replace(day=1)
        self.refresh()

    def _change_month(self, delta: int) -> None:
        index = self.display_month.year * 12 + self.display_month.month - 1 + delta
        year, month_index = divmod(index, 12)
        self.display_month = date(year, month_index + 1, 1)
        self.refresh()

    def _go_today(self, _button: Gtk.Button) -> None:
        zone = local_timezone(configured_timezone_name(self.database))
        self.selected_day = datetime.now(zone).date()
        self.display_month = self.selected_day.replace(day=1)
        self.refresh()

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
        title = Gtk.Button(label=event.title, halign=Gtk.Align.START)
        title.add_css_class("flat")
        title.add_css_class("item-title")
        title.connect("clicked", lambda _button: self._open_editor(event))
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
            default_date=self.selected_day,
            on_save=lambda values: self._save_event(event, values),
        ).present()

    def _save_event(
        self, event: CalendarEvent | None, values: dict[str, object]
    ) -> None:
        if event is None:
            saved = self.database.create_event(**values)
            action = UndoAction(
                f'adding event “{saved.title}”',
                lambda database, event_id=saved.id: database.delete_event(event_id),
            )
            verb = "Added"
        else:
            before = self.database.get_event(event.id)
            saved = self.database.update_event(event.id, **values)
            action = UndoAction(
                f'editing event “{saved.title}”',
                lambda database, before=before: database.restore_event(before),
            )
            verb = "Updated"
        self.selected_day = saved.start_datetime.date()
        self.display_month = self.selected_day.replace(day=1)
        timing = (
            f"on {saved.start_datetime.strftime('%A, %B %-d')} (all day)"
            if saved.all_day
            else (
                f"on {saved.start_datetime.strftime('%A, %B %-d')} at "
                f"{saved.start_datetime.strftime('%-I:%M %p')}–"
                f"{saved.end_datetime.strftime('%-I:%M %p')}"
            )
        )
        self.on_undo(f'{verb} “{saved.title}” {timing}.', action)
        self.on_changed()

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
        default_date: date | None,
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
        if default_date is not None:
            default_start = datetime.combine(
                default_date, default_start.time(), zone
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
        save = Gtk.Button(label="Save")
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
