from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk

from disciple.db import Database, Project
from disciple.undo import UndoAction
from disciple.views.confirmation import present_confirmation


STATUSES = ("active", "paused", "completed")


class ProjectsPage(Gtk.Box):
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
        self.archived_view = False

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.add_css_class("page-header")
        title_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True
        )
        title = Gtk.Label(label="Projects", xalign=0)
        title.add_css_class("page-title")
        title_box.append(title)
        subtitle = Gtk.Label(
            label="Keep active work clear and connected.",
            xalign=0,
        )
        subtitle.add_css_class("page-subtitle")
        title_box.append(subtitle)
        header.append(title_box)
        add = Gtk.Button(label="New project")
        add.add_css_class("suggested-action")
        add.set_valign(Gtk.Align.CENTER)
        add.connect("clicked", lambda _button: self._open_editor(None))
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
        projects = self.database.list_projects(archived_only=self.archived_view)
        if not projects:
            self.list_box.append(self._empty_state())
            return
        for project in projects:
            self.list_box.append(self._project_card(project))

    def _empty_state(self) -> Gtk.Widget:
        empty = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=10,
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
            vexpand=True,
        )
        icon = Gtk.Image.new_from_icon_name("folder-symbolic")
        icon.set_pixel_size(42)
        icon.add_css_class("empty-icon")
        empty.append(icon)
        title = Gtk.Label(
            label=(
                "No archived projects."
                if self.archived_view
                else "No active projects."
            )
        )
        title.add_css_class("section-title")
        empty.append(title)
        copy = Gtk.Label(label=(
            "Archived projects will appear here."
            if self.archived_view
            else "Create a project when a piece of work needs a home."
        ))
        copy.add_css_class("empty-copy")
        empty.append(copy)
        return empty

    def _project_card(self, project: Project) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        card.add_css_class("card")

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title = Gtk.Label(
            label=project.name,
            xalign=0,
            hexpand=True,
            ellipsize=3,
        )
        title.set_size_request(0, -1)
        title.add_css_class("section-title")
        top.append(title)
        status = Gtk.Label(label=project.status.title())
        status.add_css_class("status-badge")
        status.add_css_class(f"status-{project.status}")
        status.set_valign(Gtk.Align.CENTER)
        top.append(status)
        actions = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=4,
            halign=Gtk.Align.END,
            valign=Gtk.Align.CENTER,
        )
        if self.archived_view:
            restore = Gtk.Button(label="Restore")
            restore.add_css_class("flat")
            restore.connect("clicked", lambda _button: self._restore(project.id))
            actions.append(restore)
            delete = Gtk.Button(label="Delete permanently")
            delete.add_css_class("flat")
            delete.add_css_class("danger")
            delete.connect(
                "clicked", lambda _button: self._confirm_delete(project)
            )
            actions.append(delete)
        else:
            edit = Gtk.Button(label="Edit")
            edit.add_css_class("flat")
            edit.connect("clicked", lambda _button: self._open_editor(project))
            actions.append(edit)
            archive = Gtk.Button(label="Archive")
            archive.add_css_class("flat")
            archive.connect(
                "clicked", lambda _button: self._archive(project.id)
            )
            actions.append(archive)
        top.append(actions)
        card.append(top)

        if project.description:
            description = Gtk.Label(
                label=project.description,
                xalign=0,
                wrap=True,
                wrap_mode=Gtk.WrapMode.WORD_CHAR,
                max_width_chars=80,
            )
            description.set_width_chars(1)
            description.set_size_request(0, -1)
            description.add_css_class("muted")
            card.append(description)

        notes = self.database.list_project_notes(project.id)
        if notes:
            note_heading = Gtk.Label(
                label=f"Notes · {len(notes)}",
                xalign=0,
            )
            note_heading.add_css_class("item-title")
            card.append(note_heading)
            for note in notes[:3]:
                linked = Gtk.Label(
                    label=f"• {note.title}",
                    xalign=0,
                    ellipsize=3,
                )
                linked.add_css_class("muted")
                card.append(linked)
            if len(notes) > 3:
                more = Gtk.Label(label=f"+ {len(notes) - 3} more", xalign=0)
                more.add_css_class("muted")
                card.append(more)
        else:
            no_notes = Gtk.Label(label="No linked notes", xalign=0)
            no_notes.add_css_class("muted")
            card.append(no_notes)
        return card

    def _open_editor(self, project: Project | None) -> None:
        ProjectEditor(
            parent=self.get_root(),
            project=project,
            on_save=lambda values: self._confirm_save(project, values),
        ).present()

    def _confirm_save(
        self, project: Project | None, values: dict[str, str]
    ) -> None:
        if project is None:
            saved = self.database.create_project(**values)
            action = UndoAction(
                f'creating project “{saved.name}”',
                lambda database, project_id=saved.id: database.delete_project(
                    project_id
                ),
            )
            message = f'Created project “{saved.name}”.'
        else:
            before = self.database.get_project(project.id)
            saved = self.database.update_project(project.id, **values)
            action = UndoAction(
                f'editing project “{saved.name}”',
                lambda database, before=before: database.restore_project(before),
            )
            message = f'Saved changes to project “{saved.name}”.'
        self.on_undo(message, action)
        self.on_changed()

    def _archive(self, project_id: int) -> None:
        before = self.database.get_project(project_id)
        self.database.set_project_archived(project_id)
        self.on_undo(
            f'Archived “{before.name}”.',
            UndoAction(
                f'archiving “{before.name}”',
                lambda database, before=before: database.restore_project(before),
            ),
        )
        self.on_changed()

    def _on_archive_view(self, button: Gtk.ToggleButton) -> None:
        self.archived_view = button.get_active()
        self.refresh()

    def _restore(self, project_id: int) -> None:
        before = self.database.get_project(project_id)
        self.database.set_project_archived(project_id, False)
        self.on_undo(
            f'Restored “{before.name}”.',
            UndoAction(
                f'restoring “{before.name}”',
                lambda database, before=before: database.restore_project(before),
            ),
        )
        self.on_changed()

    def _confirm_delete(self, project: Project) -> None:
        present_confirmation(
            self,
            heading="Permanently delete project?",
            changes=(
                f'Project: “{project.name}”',
                "Linked notes are kept but will no longer belong to this project.",
                "Linked events are kept without this project.",
            ),
            confirm_label="Delete permanently",
            on_confirm=lambda: self._delete(project.id),
            destructive=True,
        )

    def _delete(self, project_id: int) -> None:
        self.database.delete_project(project_id)
        self.on_changed()


class ProjectEditor(Adw.Dialog):
    def __init__(
        self,
        *,
        parent: Gtk.Widget,
        project: Project | None,
        on_save: Callable[[dict[str, str]], None],
    ) -> None:
        super().__init__()
        self.parent_window = parent
        self.on_save = on_save
        self.set_title("Edit project" if project else "New project")
        self.set_content_width(520)
        self.set_content_height(480)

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

        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        form.set_margin_start(24)
        form.set_margin_end(24)
        form.set_margin_top(20)
        form.set_margin_bottom(24)
        self.name_entry = Gtk.Entry(placeholder_text="Project name")
        self.name_entry.set_text(project.name if project else "")
        form.append(self._field("Name", self.name_entry))

        self.description = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            top_margin=10,
            bottom_margin=10,
            left_margin=10,
            right_margin=10,
        )
        self.description.add_css_class("editor-field")
        self.description.get_buffer().set_text(project.description if project else "")
        description_scroll = Gtk.ScrolledWindow(min_content_height=110)
        description_scroll.set_child(self.description)
        form.append(self._field("Description (optional)", description_scroll))

        self.status = Gtk.DropDown.new_from_strings(
            ["Active", "Paused", "Completed"]
        )
        self.status.set_selected(
            STATUSES.index(project.status) if project else 0
        )
        form.append(self._field("Status", self.status))
        self.error = Gtk.Label(xalign=0, wrap=True)
        self.error.add_css_class("error-label")
        self.error.set_visible(False)
        form.append(self.error)
        toolbar.set_content(form)
        self.set_child(toolbar)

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

    def _save(self, _button: Gtk.Button) -> None:
        name = self.name_entry.get_text().strip()
        if not name:
            self.error.set_label("Project name is required.")
            self.error.set_visible(True)
            return
        buffer = self.description.get_buffer()
        description = buffer.get_text(
            buffer.get_start_iter(), buffer.get_end_iter(), True
        )
        self.on_save(
            {
                "name": name,
                "description": description,
                "status": STATUSES[self.status.get_selected()],
            }
        )
        self.close()
