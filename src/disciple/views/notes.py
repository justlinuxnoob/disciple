from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk

from disciple.action_policy import replaces_substantial_content
from disciple.chat_format import readable_markdown
from disciple.db import Database, Note
from disciple.interaction import ADAPTIVE_SIDEBAR_WIDTH
from disciple.undo import UndoAction
from disciple.views.confirmation import present_confirmation


class NotesPage(Gtk.Box):
    def __init__(
        self,
        database: Database,
        on_changed: Callable[[], None] | None = None,
        on_undo: Callable[[str, UndoAction], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.database = database
        self.on_changed = on_changed or (lambda: None)
        self.on_undo = on_undo or (lambda _message, _action: None)
        self.current_note_id: int | None = None
        self.context_view = False
        self.projects = []

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.add_css_class("page-header")
        self.list_button = Gtk.Button(
            icon_name="sidebar-show-symbolic",
            tooltip_text="Show note list",
            valign=Gtk.Align.CENTER,
        )
        self.list_button.add_css_class("flat")
        self.list_button.set_visible(False)
        self.list_button.connect("clicked", self._toggle_note_list)
        header.append(self.list_button)
        title_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True
        )
        self.page_title = Gtk.Label(label="Notes", xalign=0, ellipsize=3)
        self.page_title.set_size_request(0, -1)
        self.page_title.add_css_class("page-title")
        title_box.append(self.page_title)
        self.page_subtitle = Gtk.Label(
            label="Write it down. Find it later.",
            xalign=0,
            ellipsize=3,
        )
        self.page_subtitle.set_size_request(0, -1)
        self.page_subtitle.add_css_class("page-subtitle")
        title_box.append(self.page_subtitle)
        header.append(title_box)
        self.new_button = Gtk.Button(label="New note")
        self.new_button.add_css_class("suggested-action")
        self.new_button.set_valign(Gtk.Align.CENTER)
        self.new_button.connect("clicked", self._on_new)
        header.append(self.new_button)
        self.append(header)

        modes = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=3,
            halign=Gtk.Align.START,
        )
        modes.add_css_class("mode-switch")
        modes.set_margin_start(32)
        modes.set_margin_bottom(12)
        self.notes_mode = Gtk.ToggleButton(label="Notes", active=True)
        context_mode = Gtk.ToggleButton(label="Assistant Context")
        context_mode.set_group(self.notes_mode)
        context_mode.connect("toggled", self._on_context_view)
        modes.append(self.notes_mode)
        modes.append(context_mode)
        self.append(modes)

        self.split_view = Adw.OverlaySplitView(
            sidebar=self._build_note_list(),
            content=self._build_editor(),
            hexpand=True,
            vexpand=True,
        )
        self.split_view.set_min_sidebar_width(220)
        self.split_view.set_max_sidebar_width(330)
        self.split_view.set_sidebar_width_fraction(0.34)
        self.split_view.set_collapsed(False)
        self.split_view.set_pin_sidebar(True)
        self.split_view.set_show_sidebar(True)
        adaptive = Adw.BreakpointBin(child=self.split_view)
        adaptive.set_size_request(300, 280)
        narrow = Adw.Breakpoint.new(
            Adw.BreakpointCondition.parse(
                f"max-width: {ADAPTIVE_SIDEBAR_WIDTH}px"
            )
        )
        narrow.add_setter(self.split_view, "collapsed", True)
        narrow.add_setter(self.split_view, "pin-sidebar", False)
        narrow.add_setter(self.split_view, "show-sidebar", False)
        narrow.add_setter(self.list_button, "visible", True)
        adaptive.add_breakpoint(narrow)
        self.append(adaptive)
        self.refresh_list()

    def _build_note_list(self) -> Gtk.Widget:
        pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        pane.add_css_class("note-list")
        pane.set_size_request(220, -1)

        self.search = Gtk.SearchEntry(placeholder_text="Search notes")
        self.search.set_margin_start(12)
        self.search.set_margin_end(12)
        self.search.set_margin_bottom(4)
        self.search.connect("search-changed", lambda _entry: self.refresh_list())
        pane.append(self.search)

        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        self.note_list = Gtk.ListBox(
            selection_mode=Gtk.SelectionMode.SINGLE,
            activate_on_single_click=True,
        )
        self.note_list.connect("row-selected", self._on_note_selected)
        scroll.set_child(self.note_list)
        pane.append(scroll)
        return pane

    def _build_editor(self) -> Gtk.Widget:
        self.editor_stack = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.CROSSFADE,
            hexpand=True,
            vexpand=True,
        )

        empty = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=10,
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
        )
        icon = Gtk.Image.new_from_icon_name("document-edit-symbolic")
        icon.set_pixel_size(42)
        icon.add_css_class("empty-icon")
        empty.append(icon)
        copy = Gtk.Label(
            label="Select a note, or create a new one.",
            justify=Gtk.Justification.CENTER,
        )
        copy.add_css_class("empty-copy")
        empty.append(copy)
        self.editor_stack.add_named(empty, "empty")

        reader = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        reader.set_margin_start(24)
        reader.set_margin_end(24)
        reader.set_margin_bottom(24)
        reader_actions = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8
        )
        self.reader_delete_button = Gtk.Button(label="Delete")
        self.reader_delete_button.add_css_class("danger")
        self.reader_delete_button.connect("clicked", self._on_delete)
        reader_actions.append(self.reader_delete_button)
        reader_actions.append(Gtk.Box(hexpand=True))
        edit = Gtk.Button(label="Edit")
        edit.add_css_class("suggested-action")
        edit.connect("clicked", self._on_edit)
        reader_actions.append(edit)
        reader.append(reader_actions)
        self.reader_title = Gtk.Label(
            xalign=0, wrap=True, selectable=True
        )
        self.reader_title.add_css_class("note-read-title")
        reader.append(self.reader_title)
        self.reader_details = Gtk.Label(
            xalign=0, wrap=True, selectable=True
        )
        self.reader_details.add_css_class("muted")
        reader.append(self.reader_details)
        reader_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        reader_scroll.set_policy(
            Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC
        )
        reader_scroll.set_propagate_natural_width(False)
        self.reader_body = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            editable=False,
            cursor_visible=False,
            top_margin=8,
            bottom_margin=20,
        )
        self.reader_body.add_css_class("note-read-body")
        reader_scroll.set_child(self.reader_body)
        reader_scroll.connect("notify::width", self._adapt_reader_margins)
        reader.append(reader_scroll)
        self.editor_stack.add_named(reader, "reader")

        editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        editor.set_margin_start(24)
        editor.set_margin_end(24)
        editor.set_margin_bottom(24)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.delete_button = Gtk.Button(label="Delete")
        self.delete_button.add_css_class("danger")
        self.delete_button.connect("clicked", self._on_delete)
        actions.append(self.delete_button)
        actions.append(Gtk.Box(hexpand=True))
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._on_save)
        actions.append(save)
        editor.append(actions)

        self.title_entry = Gtk.Entry(placeholder_text="Note title")
        self.title_entry.add_css_class("title-2")
        self.title_entry.add_css_class("editor-field")
        editor.append(self.title_entry)

        body_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        body_scroll.set_min_content_height(180)
        body_scroll.set_policy(
            Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC
        )
        body_scroll.add_css_class("editor-field")
        self.body_view = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            top_margin=14,
            bottom_margin=14,
            left_margin=14,
            right_margin=14,
        )
        self.body_view.set_vexpand(True)
        body_scroll.set_child(self.body_view)
        editor.append(body_scroll)

        properties = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        properties.set_margin_top(8)
        self.tags_entry = Gtk.Entry(
            placeholder_text="Tags, separated by commas"
        )
        self.tags_entry.add_css_class("editor-field")
        properties.append(self.tags_entry)

        project_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        project_label = Gtk.Label(label="Project", xalign=0, hexpand=True)
        project_label.add_css_class("item-title")
        project_row.append(project_label)
        self.project_dropdown = Gtk.DropDown()
        self.project_dropdown.set_size_request(160, -1)
        project_row.append(self.project_dropdown)
        properties.append(project_row)
        self.refresh_projects()

        context_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        context_card.add_css_class("context-options")
        context_card.append(
            self._switch_row(
                "Assistant Context",
                "Let Disciple use this note in helpful conversations.",
                "context_note_switch",
            )
        )
        context_card.append(
            self._switch_row(
                "Available to the assistant",
                "Use this note when it is relevant.",
                "context_switch",
            )
        )
        context_card.append(
            self._switch_row(
                "Use in every conversation",
                "Include this note even when the topic is different.",
                "always_switch",
            )
        )
        self.context_note_switch.connect(
            "notify::active", self._on_context_note_toggled
        )
        self.context_switch.connect("notify::active", self._on_context_toggled)
        properties.append(context_card)
        self.properties = Gtk.Expander(label="Note details")
        self.properties.set_child(properties)
        editor.append(self.properties)

        self.editor_stack.add_named(editor, "editor")
        self.editor_stack.set_visible_child_name("empty")
        return self.editor_stack

    def _switch_row(
        self,
        title_text: str,
        subtitle_text: str,
        attribute: str,
    ) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        copy = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True
        )
        title = Gtk.Label(label=title_text, xalign=0)
        title.add_css_class("item-title")
        copy.append(title)
        subtitle = Gtk.Label(label=subtitle_text, xalign=0, wrap=True)
        subtitle.add_css_class("muted")
        copy.append(subtitle)
        row.append(copy)
        switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        setattr(self, attribute, switch)
        row.append(switch)
        return row

    def refresh_projects(self, selected_id: int | None = None) -> None:
        self.projects = [
            None,
            *self.database.list_projects(include_archived=True),
        ]
        model = Gtk.StringList.new(
            [
                "No project",
                *[
                    project.name + (" (archived)" if project.archived else "")
                    for project in self.projects[1:]
                ],
            ]
        )
        self.project_dropdown.set_model(model)
        selected = 0
        if selected_id is not None:
            for index, project in enumerate(self.projects):
                if project is not None and project.id == selected_id:
                    selected = index
                    break
        self.project_dropdown.set_selected(selected)

    def clear_missing_selection(self) -> None:
        if self.current_note_id is None:
            return
        try:
            self.database.get_note(self.current_note_id)
        except KeyError:
            self.current_note_id = None
            self.delete_button.set_visible(False)
            self.reader_delete_button.set_visible(False)
            self.editor_stack.set_visible_child_name("empty")

    def _toggle_note_list(self, _button: Gtk.Button) -> None:
        self.split_view.set_show_sidebar(not self.split_view.get_show_sidebar())

    def _adapt_reader_margins(
        self, scroller: Gtk.ScrolledWindow, _parameter: object
    ) -> None:
        margin = max(12, (scroller.get_width() - 820) // 2)
        self.reader_body.set_left_margin(margin)
        self.reader_body.set_right_margin(margin)

    def refresh_list(self, select_id: int | None = None) -> None:
        selected = select_id if select_id is not None else self.current_note_id
        while child := self.note_list.get_first_child():
            self.note_list.remove(child)

        notes = self.database.list_notes(
            self.search.get_text(),
            context_only=self.context_view,
            normal_only=not self.context_view,
        )
        for note in notes:
            row = self._note_row(note)
            self.note_list.append(row)
            if note.id == selected:
                self.note_list.select_row(row)

        if not notes:
            row = Gtk.ListBoxRow(selectable=False, activatable=False)
            label = Gtk.Label(
                label=(
                    "No matching notes."
                    if self.search.get_text().strip()
                    else (
                        "No Assistant Context yet."
                        if self.context_view
                        else "No notes yet."
                    )
                ),
                xalign=0,
            )
            label.set_margin_start(14)
            label.set_margin_end(14)
            label.set_margin_top(18)
            label.add_css_class("empty-copy")
            row.set_child(label)
            self.note_list.append(row)

    def _note_row(self, note: Note) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.note_id = note.id
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        content.set_margin_start(10)
        content.set_margin_end(10)
        content.set_margin_top(9)
        content.set_margin_bottom(9)

        title = Gtk.Label(
            label=note.title,
            xalign=0,
            ellipsize=3,
        )
        title.add_css_class("item-title")
        content.append(title)

        if note.is_context:
            badge = Gtk.Label(
                label=(
                    "Always included"
                    if note.always_include
                    else "Used when relevant"
                    if note.use_as_context
                    else "Disabled"
                ),
                xalign=0,
                halign=Gtk.Align.START,
            )
            badge.add_css_class("accent-badge")
            content.append(badge)

        if self.context_view:
            metadata: list[str] = []
            if note.project_name:
                metadata.append(note.project_name)
            try:
                updated = datetime.fromisoformat(note.updated_at).astimezone()
                metadata.append(f"Updated {updated.strftime('%b %-d, %Y')}")
            except ValueError:
                metadata.append("Updated recently")
            details = Gtk.Label(
                label=" · ".join(metadata),
                xalign=0,
                ellipsize=3,
            )
            details.add_css_class("muted")
            content.append(details)

        excerpt_text = (
            " ".join(readable_markdown(note.body).split()) or "Empty note"
        )
        excerpt = Gtk.Label(
            label=excerpt_text,
            xalign=0,
            ellipsize=3,
            max_width_chars=28,
        )
        excerpt.add_css_class("muted")
        content.append(excerpt)
        row.set_child(content)
        return row

    def _on_new(self, _button: Gtk.Button) -> None:
        self.note_list.unselect_all()
        self.current_note_id = None
        self.title_entry.set_text("")
        self.tags_entry.set_text("")
        self.refresh_projects()
        self.context_note_switch.set_active(self.context_view)
        self.context_switch.set_active(self.context_view)
        self.always_switch.set_active(False)
        self.context_switch.set_sensitive(self.context_view)
        self.always_switch.set_sensitive(self.context_view)
        self.body_view.get_buffer().set_text("")
        self.delete_button.set_visible(False)
        self.properties.set_expanded(self.context_view)
        self.editor_stack.set_visible_child_name("editor")
        if self.split_view.get_collapsed():
            self.split_view.set_show_sidebar(False)
        self.title_entry.grab_focus()

    def _on_note_selected(
        self, _list_box: Gtk.ListBox, row: Gtk.ListBoxRow | None
    ) -> None:
        if row is None or not hasattr(row, "note_id"):
            return
        note = self.database.get_note(row.note_id)
        self.current_note_id = note.id
        self.title_entry.set_text(note.title)
        self.tags_entry.set_text(note.tags)
        self.refresh_projects(note.project_id)
        self.context_note_switch.set_active(note.is_context)
        self.context_switch.set_active(note.use_as_context)
        self.always_switch.set_active(note.always_include)
        self.always_switch.set_sensitive(note.use_as_context)
        self.body_view.get_buffer().set_text(note.body)
        self.delete_button.set_visible(True)
        self.reader_delete_button.set_visible(True)
        self._show_note_reader(note)
        if self.split_view.get_collapsed():
            self.split_view.set_show_sidebar(False)

    def _show_note_reader(self, note: Note) -> None:
        self.reader_title.set_label(note.title)
        details: list[str] = []
        if note.project_name:
            details.append(f"Project: {note.project_name}")
        if note.tags.strip():
            details.append(f"Tags: {note.tags}")
        if note.is_context:
            if not note.use_as_context:
                details.append("Assistant Context · Disabled")
            elif note.always_include:
                details.append("Assistant Context · Used in every conversation")
            else:
                details.append("Assistant Context · Used when relevant")
        try:
            updated = datetime.fromisoformat(note.updated_at).astimezone()
            details.append(f"Updated {updated.strftime('%b %-d, %Y at %-I:%M %p')}")
        except ValueError:
            pass
        self.reader_details.set_label(" · ".join(details))
        self.reader_details.set_visible(bool(details))
        self.reader_body.get_buffer().set_text(
            readable_markdown(note.body)
            if note.body.strip()
            else "This note is empty."
        )
        self.editor_stack.set_visible_child_name("reader")

    def _on_edit(self, _button: Gtk.Button) -> None:
        if self.current_note_id is None:
            return
        note = self.database.get_note(self.current_note_id)
        self.properties.set_expanded(note.is_context)
        self.editor_stack.set_visible_child_name("editor")
        self.body_view.grab_focus()

    def _on_save(self, _button: Gtk.Button) -> None:
        buffer = self.body_view.get_buffer()
        body = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True)
        selected = self.project_dropdown.get_selected()
        project = self.projects[selected] if selected < len(self.projects) else None
        values = {
            "title": self.title_entry.get_text(),
            "body": body,
            "tags": self.tags_entry.get_text(),
            "project_id": project.id if project is not None else None,
            "is_context": self.context_note_switch.get_active(),
            "use_as_context": self.context_switch.get_active(),
            "always_include": self.always_switch.get_active(),
        }
        if self.current_note_id is not None:
            existing = self.database.get_note(self.current_note_id)
            if replaces_substantial_content(existing.body, body):
                present_confirmation(
                    self,
                    heading="Replace most of this note?",
                    changes=(
                        f'Note: “{existing.title}”',
                        "Most of the existing content will be replaced.",
                    ),
                    confirm_label="Replace",
                    on_confirm=lambda: self._commit_save(values),
                    destructive=True,
                )
                return
        self._commit_save(values)

    def _commit_save(self, values: dict[str, object]) -> None:
        if self.current_note_id is None:
            note = self.database.create_note(
                values["title"],
                values["body"],
                values["tags"],
                project_id=values["project_id"],
                is_context=values["is_context"],
                use_as_context=values["use_as_context"],
                always_include=values["always_include"],
            )
            action = UndoAction(
                f'saving note “{note.title}”',
                lambda database, note_id=note.id: database.delete_note(note_id),
            )
            self.current_note_id = note.id
            self.delete_button.set_visible(True)
        else:
            before = self.database.get_note(self.current_note_id)
            note = self.database.update_note(
                self.current_note_id,
                values["title"],
                values["body"],
                values["tags"],
                project_id=values["project_id"],
                is_context=values["is_context"],
                use_as_context=values["use_as_context"],
                always_include=values["always_include"],
            )
            action = UndoAction(
                f'editing note “{note.title}”',
                lambda database, before=before: database.restore_note(before),
            )
        self.title_entry.set_text(note.title)
        if note.is_context != self.context_view:
            self.current_note_id = None
            self.editor_stack.set_visible_child_name("empty")
            self.refresh_list()
        else:
            self.refresh_list(select_id=note.id)
            self._show_note_reader(note)
        self.on_undo(f'Saved note “{note.title}”.', action)
        self.on_changed()

    def _on_context_view(self, button: Gtk.ToggleButton) -> None:
        self.context_view = button.get_active()
        self.current_note_id = None
        self.editor_stack.set_visible_child_name("empty")
        self.page_title.set_label(
            "Assistant Context" if self.context_view else "Notes"
        )
        self.page_subtitle.set_label(
            "Review and control what Disciple may use in conversations."
            if self.context_view
            else "Write it down. Find it later."
        )
        self.new_button.set_label(
            "New context" if self.context_view else "New note"
        )
        self.search.set_placeholder_text(
            "Search Assistant Context"
            if self.context_view
            else "Search notes"
        )
        self.refresh_list()

    def _on_context_note_toggled(
        self, switch: Gtk.Switch, _param: object
    ) -> None:
        active = switch.get_active()
        self.context_switch.set_sensitive(active)
        if not active:
            self.context_switch.set_active(False)
            self.always_switch.set_active(False)

    def _on_context_toggled(self, switch: Gtk.Switch, _param: object) -> None:
        active = switch.get_active()
        self.always_switch.set_sensitive(
            active and self.context_note_switch.get_active()
        )
        if not active:
            self.always_switch.set_active(False)

    def _on_delete(self, _button: Gtk.Button) -> None:
        if self.current_note_id is None:
            return
        note_id = self.current_note_id
        note = self.database.get_note(note_id)
        dialog = Adw.AlertDialog(
            heading=f'Delete “{note.title}”?',
            body="This permanently removes the note from this device.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.set_response_appearance(
            "delete", Adw.ResponseAppearance.DESTRUCTIVE
        )
        dialog.choose(
            self.get_root(),
            None,
            lambda source, result: self._finish_delete(source, result, note_id),
        )

    def _finish_delete(
        self,
        dialog: Adw.AlertDialog,
        result: object,
        note_id: int,
    ) -> None:
        if dialog.choose_finish(result) != "delete":
            return
        self.database.delete_note(note_id)
        self.current_note_id = None
        self.editor_stack.set_visible_child_name("empty")
        self.refresh_list()
        self.on_changed()
