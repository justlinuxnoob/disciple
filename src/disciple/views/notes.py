from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk

from disciple.db import Database, Note
from disciple.views.confirmation import present_confirmation


class NotesPage(Gtk.Box):
    def __init__(
        self,
        database: Database,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.database = database
        self.on_changed = on_changed or (lambda: None)
        self.current_note_id: int | None = None
        self.projects = []

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.add_css_class("page-header")
        title_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True
        )
        title = Gtk.Label(label="Notes", xalign=0)
        title.add_css_class("page-title")
        title_box.append(title)
        subtitle = Gtk.Label(label="Write it down. Find it later.", xalign=0)
        subtitle.add_css_class("page-subtitle")
        title_box.append(subtitle)
        header.append(title_box)
        new_button = Gtk.Button(label="New note")
        new_button.add_css_class("suggested-action")
        new_button.set_valign(Gtk.Align.CENTER)
        new_button.connect("clicked", self._on_new)
        header.append(new_button)
        self.append(header)

        body = Gtk.Paned(
            orientation=Gtk.Orientation.HORIZONTAL,
            hexpand=True,
            vexpand=True,
            shrink_start_child=False,
            shrink_end_child=False,
        )
        body.set_position(330)
        body.set_start_child(self._build_note_list())
        body.set_end_child(self._build_editor())
        self.append(body)
        self.refresh_list()

    def _build_note_list(self) -> Gtk.Widget:
        pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        pane.add_css_class("note-list")
        pane.set_size_request(260, -1)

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

        editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        editor.set_margin_start(28)
        editor.set_margin_end(32)
        editor.set_margin_bottom(28)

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

        self.tags_entry = Gtk.Entry(
            placeholder_text="Tags, separated by commas"
        )
        self.tags_entry.add_css_class("editor-field")
        editor.append(self.tags_entry)

        project_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        project_label = Gtk.Label(label="Project", xalign=0, hexpand=True)
        project_label.add_css_class("item-title")
        project_row.append(project_label)
        self.project_dropdown = Gtk.DropDown()
        self.project_dropdown.set_size_request(190, -1)
        project_row.append(self.project_dropdown)
        editor.append(project_row)
        self.refresh_projects()

        context_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        context_card.add_css_class("context-options")
        context_card.append(
            self._switch_row(
                "Use as assistant context",
                "Only retrieve this note when it is relevant.",
                "context_switch",
            )
        )
        context_card.append(
            self._switch_row(
                "Always include in assistant context",
                "Include within the small context budget on every request.",
                "always_switch",
            )
        )
        self.context_switch.connect("notify::active", self._on_context_toggled)
        editor.append(context_card)

        body_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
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
            self.editor_stack.set_visible_child_name("empty")

    def refresh_list(self, select_id: int | None = None) -> None:
        selected = select_id if select_id is not None else self.current_note_id
        while child := self.note_list.get_first_child():
            self.note_list.remove(child)

        notes = self.database.list_notes(self.search.get_text())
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
                    else "No notes yet."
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

        if note.use_as_context:
            badge = Gtk.Label(
                label="Always context" if note.always_include else "Context",
                xalign=0,
                halign=Gtk.Align.START,
            )
            badge.add_css_class("accent-badge")
            content.append(badge)

        excerpt_text = " ".join(note.body.split()) or "Empty note"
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
        self.context_switch.set_active(False)
        self.always_switch.set_active(False)
        self.always_switch.set_sensitive(False)
        self.body_view.get_buffer().set_text("")
        self.delete_button.set_visible(False)
        self.editor_stack.set_visible_child_name("editor")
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
        self.context_switch.set_active(note.use_as_context)
        self.always_switch.set_active(note.always_include)
        self.always_switch.set_sensitive(note.use_as_context)
        self.body_view.get_buffer().set_text(note.body)
        self.delete_button.set_visible(True)
        self.editor_stack.set_visible_child_name("editor")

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
            "use_as_context": self.context_switch.get_active(),
            "always_include": self.always_switch.get_active(),
        }
        needs_confirmation = (
            self.current_note_id is not None or values["use_as_context"]
        )
        if needs_confirmation:
            changes = (
                f'Title: “{values["title"].strip() or "Untitled"}”',
                f'Project: {project.name if project is not None else "(none)"}',
                "Assistant context: "
                + ("enabled" if values["use_as_context"] else "disabled"),
                "Always include: "
                + ("yes" if values["always_include"] else "no"),
            )
            present_confirmation(
                self,
                heading=(
                    "Save personal context?"
                    if values["use_as_context"]
                    else "Update note?"
                ),
                changes=changes,
                confirm_label="Save",
                on_confirm=lambda: self._commit_save(values),
            )
        else:
            self._commit_save(values)

    def _commit_save(self, values: dict[str, object]) -> None:
        if self.current_note_id is None:
            note = self.database.create_note(
                values["title"],
                values["body"],
                values["tags"],
                project_id=values["project_id"],
                use_as_context=values["use_as_context"],
                always_include=values["always_include"],
            )
            self.current_note_id = note.id
            self.delete_button.set_visible(True)
        else:
            note = self.database.update_note(
                self.current_note_id,
                values["title"],
                values["body"],
                values["tags"],
                project_id=values["project_id"],
                use_as_context=values["use_as_context"],
                always_include=values["always_include"],
            )
        self.title_entry.set_text(note.title)
        self.refresh_list(select_id=note.id)
        self.on_changed()

    def _on_context_toggled(self, switch: Gtk.Switch, _param: object) -> None:
        active = switch.get_active()
        self.always_switch.set_sensitive(active)
        if not active:
            self.always_switch.set_active(False)

    def _on_delete(self, _button: Gtk.Button) -> None:
        if self.current_note_id is None:
            return
        note_id = self.current_note_id
        dialog = Adw.AlertDialog(
            heading="Delete this note?",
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
