from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gio, GLib, Gtk

from disciple.backup import (
    BackupError,
    export_backup,
    read_backup,
    restore_backup,
    validate_backup,
)
from disciple.db import Database
from disciple.credentials import (
    CredentialError,
    CredentialStore,
    default_credential_store,
)
from disciple.provider import (
    DEFAULT_BASE_URL,
    OpenAICompatibleProvider,
    ProviderConfig,
    ProviderError,
    connection_status_message,
)
from disciple.prompts import RESPONSE_LENGTHS
from disciple.prompts import (
    DEFAULT_CONVERSATION_STYLE,
    DEFAULT_ORGANIZER_BEHAVIOR,
    DEFAULT_PERSONAL_PREFERENCE,
)
from disciple.settings import (
    AppSettings,
    PromptSections,
    load_discovered_models,
    load_prompt_sections,
    load_settings,
    provider_config,
    provider_config_for_settings,
    save_discovered_models,
    save_prompt_sections,
    save_settings,
    validate_settings,
)
from disciple.views.confirmation import present_confirmation


class SettingsPage(Gtk.Box):
    def __init__(
        self,
        database: Database,
        on_changed: Callable[[], None],
        can_restore: Callable[[], bool] | None = None,
        on_settings_changed: Callable[[], None] | None = None,
        credentials: CredentialStore | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.database = database
        self.on_changed = on_changed
        self.can_restore = can_restore or (lambda: True)
        self.on_settings_changed = on_settings_changed or on_changed
        self.credentials = credentials or default_credential_store()

        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        header.add_css_class("page-header")
        title = Gtk.Label(label="Settings", xalign=0)
        title.add_css_class("page-title")
        header.append(title)
        subtitle = Gtk.Label(
            label="A few local preferences and recovery tools.",
            xalign=0,
        )
        subtitle.add_css_class("page-subtitle")
        header.append(subtitle)
        self.append(header)

        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_width(False)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        content.set_margin_start(32)
        content.set_margin_end(32)
        content.set_margin_bottom(32)
        content.set_halign(Gtk.Align.FILL)

        provider_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=13)
        provider_card.add_css_class("card")
        provider_card.append(self._heading("AI Provider"))
        provider_help = Gtk.Label(
            label=(
                "AI chat and natural-language actions are optional; the rest "
                "of Disciple works without them. To enable AI, create a free "
                "API key at console.groq.com/keys and paste it below, or "
                "choose Custom OpenAI-compatible to point at a local endpoint "
                "(no key needed). Your key is stored only in the Linux "
                "keyring (Secret Service), never in a file or backup."
            ),
            xalign=0,
            wrap=True,
        )
        provider_help.add_css_class("muted")
        provider_card.append(provider_help)
        self.provider_type = Gtk.DropDown.new_from_strings(
            ["Groq", "Custom OpenAI-compatible"]
        )
        self.provider_type.connect("notify::selected", self._provider_changed)
        provider_card.append(self._field("Provider", self.provider_type))
        self.api_key = Gtk.PasswordEntry(
            show_peek_icon=True,
            placeholder_text="Enter API key",
        )
        provider_card.append(self._field("API key", self.api_key))
        self.base_url = Gtk.Entry()
        provider_card.append(self._field("OpenAI-compatible base URL", self.base_url))
        self.model = Gtk.Entry()
        provider_card.append(self._field("Model name", self.model))
        model_tools = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.discovered_models = Gtk.DropDown.new_from_strings(
            ["Choose a discovered model"]
        )
        self.discovered_models.set_hexpand(True)
        self.discovered_models.set_sensitive(False)
        self.discovered_models.connect(
            "notify::selected", self._discovered_model_changed
        )
        model_tools.append(self.discovered_models)
        self.refresh_models_button = Gtk.Button(label="Refresh Models")
        self.refresh_models_button.connect("clicked", self._refresh_models)
        model_tools.append(self.refresh_models_button)
        provider_card.append(model_tools)
        self.override_hint = Gtk.Label(
            label=(
                "Environment overrides are active for this process."
            ),
            xalign=0,
            wrap=True,
        )
        self.override_hint.add_css_class("context-options")
        self.override_hint.set_visible(False)
        provider_card.append(self.override_hint)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        save_provider = Gtk.Button(label="Save")
        save_provider.add_css_class("suggested-action")
        save_provider.connect("clicked", self._save)
        actions.append(save_provider)
        self.test_button = Gtk.Button(label="Test Connection")
        self.test_button.connect("clicked", self._test_connection)
        actions.append(self.test_button)
        clear = Gtk.Button(label="Clear Credentials")
        clear.add_css_class("destructive-action")
        clear.connect("clicked", self._confirm_clear_credentials)
        actions.append(clear)
        provider_card.append(actions)
        self.provider_status = Gtk.Label(xalign=0, wrap=True)
        self.provider_status.add_css_class("muted")
        provider_card.append(self.provider_status)
        content.append(provider_card)

        preferences = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=13)
        preferences.add_css_class("card")
        preferences.append(self._heading("Local preferences"))
        self.timezone = Gtk.Entry(placeholder_text="Europe/Vilnius")
        preferences.append(self._field("Timezone (IANA name)", self.timezone))
        self.response_length = Gtk.DropDown.new_from_strings(
            ["Concise", "Normal", "Detailed"]
        )
        preferences.append(
            self._field("Response length", self.response_length)
        )
        self.appearance = Gtk.DropDown.new_from_strings(
            ["Follow system", "Light", "Dark"]
        )
        preferences.append(self._field("Appearance", self.appearance))
        save_preferences = Gtk.Button(
            label="Save preferences", halign=Gtk.Align.START
        )
        save_preferences.connect("clicked", self._save_preferences)
        preferences.append(save_preferences)
        content.append(preferences)

        instructions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=13)
        instructions.add_css_class("card")
        instructions.append(self._heading("Assistant instructions"))
        instructions_copy = Gtk.Label(
            label=(
                "Adjust how the assistant talks and how organizer requests "
                "are phrased to the model. Core safety rules stay fixed."
            ),
            xalign=0,
            wrap=True,
        )
        instructions_copy.add_css_class("muted")
        instructions.append(instructions_copy)
        edit_instructions = Gtk.Button(
            label="Edit instructions", halign=Gtk.Align.START
        )
        edit_instructions.connect("clicked", self._open_prompt_editor)
        instructions.append(edit_instructions)
        content.append(instructions)

        backup = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=13)
        backup.add_css_class("card")
        backup.append(self._heading("Backup and restore"))
        copy = Gtk.Label(
            label=(
                "Export all Disciple data to one readable JSON file. Restore "
                "validates first and creates a safety copy of the current database."
            ),
            xalign=0,
            wrap=True,
        )
        copy.add_css_class("muted")
        backup.append(copy)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        export = Gtk.Button(label="Export backup")
        export.connect("clicked", self._export)
        actions.append(export)
        restore = Gtk.Button(label="Restore backup")
        restore.connect("clicked", self._choose_restore)
        actions.append(restore)
        backup.append(actions)
        content.append(backup)

        self.status = Gtk.Label(xalign=0, wrap=True)
        self.status.set_visible(False)
        content.append(self.status)
        clamp = Adw.Clamp(
            maximum_size=960,
            tightening_threshold=760,
            hexpand=True,
        )
        clamp.set_child(content)
        scroll.set_child(clamp)
        self.append(scroll)
        self.refresh()

    def refresh(self) -> None:
        settings = load_settings(self.database)
        self.provider_type.set_selected(
            0 if settings.provider_type == "groq" else 1
        )
        self.base_url.set_text(settings.base_url)
        self.model.set_text(settings.model)
        self.timezone.set_text(settings.timezone)
        self.response_length.set_selected(
            RESPONSE_LENGTHS.index(settings.response_length)
            if settings.response_length in RESPONSE_LENGTHS
            else 1
        )
        self.appearance.set_selected(
            {"system": 0, "light": 1, "dark": 2}.get(settings.appearance, 0)
        )
        self.api_key.set_text("")
        self._set_discovered_models(
            load_discovered_models(self.database), settings.model
        )
        effective = provider_config(self.database, self.credentials)
        if effective.credential_source == "keyring":
            self.api_key.set_property(
                "placeholder-text", "•••••••• saved in system keyring"
            )
        elif effective.credential_source == "session":
            self.api_key.set_property(
                "placeholder-text", "•••••••• available this session"
            )
        elif effective.credential_source == "environment":
            self.api_key.set_property(
                "placeholder-text", "Environment API key override active"
            )
        else:
            self.api_key.set_property("placeholder-text", "Enter API key")
        if effective.environment_overrides:
            variables = ", ".join(effective.environment_overrides)
            self.override_hint.set_label(
                f"Environment override active: {variables}. "
                "Saved values remain unchanged."
            )
            self.override_hint.set_visible(True)
        else:
            self.override_hint.set_visible(False)
        if effective.credential_error:
            self._show_provider_status(effective.credential_error, error=True)
        elif effective.configured:
            source = {
                "keyring": "API key stored in Linux Secret Service.",
                "session": "API key is available for this session only.",
                "environment": "API key comes from an environment override.",
            }.get(effective.credential_source, "AI provider is configured.")
            self._show_provider_status(source)
        elif effective.provider_type == "custom" and effective.configured:
            self._show_provider_status(
                "Custom provider configured without an API key."
            )
        else:
            self._show_provider_status("No API key is configured.")
        self._sync_provider_fields()

    @staticmethod
    def _heading(text: str) -> Gtk.Label:
        label = Gtk.Label(label=text, xalign=0)
        label.add_css_class("section-title")
        return label

    @staticmethod
    def _field(label_text: str, child: Gtk.Widget) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        label = Gtk.Label(label=label_text, xalign=0)
        label.add_css_class("item-title")
        box.append(label)
        box.append(child)
        return box

    def _save(self, _button: Gtk.Button) -> None:
        values = self._form_settings()
        entered_key = self.api_key.get_text()
        try:
            validate_settings(values)
            if entered_key.strip():
                self.credentials.save(entered_key)
            save_settings(self.database, values)
        except CredentialError as exc:
            self._offer_session_only(entered_key, values, str(exc))
            return
        except ValueError as exc:
            self._show_provider_status(str(exc), error=True)
            return
        self._show_provider_status(
            "Provider settings saved. No connection request was sent."
        )
        self.on_settings_changed()
        self.refresh()

    def _form_settings(self) -> AppSettings:
        return AppSettings(
            provider_type=(
                "groq" if self.provider_type.get_selected() == 0 else "custom"
            ),
            base_url=self.base_url.get_text(),
            model=self.model.get_text(),
            timezone=self.timezone.get_text(),
            response_length=RESPONSE_LENGTHS[
                min(self.response_length.get_selected(), 2)
            ],
            appearance=("system", "light", "dark")[
                min(self.appearance.get_selected(), 2)
            ],
        )

    def _save_preferences(self, _button: Gtk.Button) -> None:
        try:
            save_settings(self.database, self._form_settings())
        except ValueError as exc:
            self._show_status(str(exc), error=True)
            return
        self._show_status("Preferences saved.")
        self.on_settings_changed()

    def _offer_session_only(
        self,
        entered_key: str,
        values: AppSettings,
        problem: str,
    ) -> None:
        dialog = Adw.AlertDialog(
            heading="System keyring unavailable",
            body=(
                f"{problem}\n\nDisciple can keep this API key only in memory "
                "until the application closes. It will not write the key to disk."
            ),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("session", "Use for this session")
        dialog.set_close_response("cancel")
        dialog.set_default_response("cancel")
        dialog.set_response_appearance(
            "session", Adw.ResponseAppearance.SUGGESTED
        )

        def finish(source: Adw.AlertDialog, result: object) -> None:
            if source.choose_finish(result) != "session":
                self.api_key.set_text("")
                return
            self.credentials.save(entered_key, session_only=True)
            save_settings(self.database, values)
            self.api_key.set_text("")
            self._show_provider_status(
                "Provider saved for this session only. No request was sent."
            )
            self.on_settings_changed()
            self.refresh()

        dialog.choose(self.get_root(), None, finish)

    def _test_connection(self, _button: Gtk.Button) -> None:
        try:
            config = provider_config_for_settings(
                self.database,
                self._form_settings(),
                self.credentials,
                self.api_key.get_text(),
            )
        except ValueError as exc:
            self._show_provider_status(str(exc), error=True)
            return
        self.test_button.set_sensitive(False)
        self._show_provider_status("Testing connection…")
        threading.Thread(
            target=self._run_connection_test,
            args=(config,),
            daemon=True,
        ).start()

    def _run_connection_test(self, config: ProviderConfig) -> None:
        try:
            OpenAICompatibleProvider(config, timeout_seconds=15).test_connection()
        except ProviderError as exc:
            message = connection_status_message(exc)
            GLib.idle_add(self._finish_connection_test, message, True)
        except Exception:
            GLib.idle_add(
                self._finish_connection_test,
                "The connection test failed unexpectedly.",
                True,
            )
        else:
            GLib.idle_add(
                self._finish_connection_test,
                connection_status_message(),
                False,
            )

    def _finish_connection_test(self, message: str, error: bool) -> bool:
        self.test_button.set_sensitive(True)
        self._show_provider_status(message, error=error)
        return GLib.SOURCE_REMOVE

    def _refresh_models(self, _button: Gtk.Button) -> None:
        try:
            values = self._form_settings()
            if not values.model.strip():
                values = replace(values, model="model-discovery-placeholder")
            config = provider_config_for_settings(
                self.database,
                values,
                self.credentials,
                self.api_key.get_text(),
            )
        except ValueError as exc:
            self._show_provider_status(str(exc), error=True)
            return
        self.refresh_models_button.set_sensitive(False)
        self._show_provider_status("Loading available models…")
        threading.Thread(
            target=self._run_model_refresh,
            args=(config,),
            daemon=True,
        ).start()

    def _run_model_refresh(self, config: ProviderConfig) -> None:
        try:
            models = OpenAICompatibleProvider(
                config, timeout_seconds=15
            ).list_models()
        except ProviderError as exc:
            GLib.idle_add(
                self._finish_model_refresh,
                [],
                connection_status_message(exc),
                True,
            )
        except Exception:
            GLib.idle_add(
                self._finish_model_refresh,
                [],
                "The provider returned an unexpected model-list error.",
                True,
            )
        else:
            GLib.idle_add(
                self._finish_model_refresh,
                models,
                f"Found {len(models)} available model"
                + ("" if len(models) == 1 else "s")
                + ".",
                False,
            )

    def _finish_model_refresh(
        self, models: list[str], message: str, error: bool
    ) -> bool:
        current = self.model.get_text().strip()
        if not error:
            save_discovered_models(self.database, models)
        self._set_discovered_models(models, current)
        self.refresh_models_button.set_sensitive(True)
        self._show_provider_status(message, error=error)
        return GLib.SOURCE_REMOVE

    def _set_discovered_models(
        self, models: list[str], current: str
    ) -> None:
        values = ["Choose a discovered model", *models]
        self.discovered_models.set_model(Gtk.StringList.new(values))
        self.discovered_models.set_sensitive(bool(models))
        self.discovered_models.set_selected(
            models.index(current) + 1 if current in models else 0
        )

    def _discovered_model_changed(
        self, dropdown: Gtk.DropDown, _parameter: object
    ) -> None:
        selected = dropdown.get_selected()
        model = dropdown.get_model()
        if selected > 0 and model is not None:
            item = model.get_item(selected)
            if item is not None:
                self.model.set_text(item.get_string())

    def _provider_changed(
        self, _dropdown: Gtk.DropDown, _parameter: object
    ) -> None:
        self._sync_provider_fields()

    def _sync_provider_fields(self) -> None:
        groq = self.provider_type.get_selected() == 0
        if groq and self.base_url.get_text() != DEFAULT_BASE_URL:
            self.base_url.set_text(DEFAULT_BASE_URL)
        self.base_url.set_sensitive(not groq)

    def _confirm_clear_credentials(self, _button: Gtk.Button) -> None:
        present_confirmation(
            self,
            heading="Clear AI credentials?",
            changes=(
                "Remove Disciple's API key from Linux Secret Service.",
                "Remove any session-only API key from memory.",
                "Environment overrides, if present, cannot be cleared here.",
            ),
            confirm_label="Clear Credentials",
            on_confirm=self._clear_credentials,
            destructive=True,
        )

    def _clear_credentials(self) -> None:
        try:
            self.credentials.clear()
        except CredentialError as exc:
            self._show_provider_status(str(exc), error=True)
            return
        self.api_key.set_text("")
        self._show_provider_status("Saved credentials cleared.")
        self.on_settings_changed()
        self.refresh()

    def _show_provider_status(
        self, message: str, error: bool = False
    ) -> None:
        self.provider_status.set_label(message)
        self.provider_status.remove_css_class("error-label")
        self.provider_status.remove_css_class("muted")
        self.provider_status.add_css_class("error-label" if error else "muted")

    def _export(self, _button: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(
            title="Export Disciple backup",
            initial_name="disciple-backup.json",
        )
        dialog.save(self.get_root(), None, self._finish_export_choice)

    def _finish_export_choice(self, dialog: Gtk.FileDialog, result: object) -> None:
        try:
            file = dialog.save_finish(result)
        except GLib.Error:
            return
        path = file.get_path()
        if not path:
            self._show_status("Choose a local file for the backup.", error=True)
            return
        threading.Thread(
            target=self._export_worker,
            args=(Path(path),),
            daemon=True,
        ).start()

    def _export_worker(self, path: Path) -> None:
        worker: Database | None = None
        try:
            worker = Database(self.database.path)
            export_backup(worker, path)
        except (BackupError, OSError) as exc:
            GLib.idle_add(self._show_status, f"Backup failed: {exc}", True)
        else:
            GLib.idle_add(self._show_status, f"Backup saved to {path}.", False)
        finally:
            if worker is not None:
                worker.close()

    def _choose_restore(self, _button: Gtk.Button) -> None:
        if not self.can_restore():
            self._show_status(
                "Stop the current Chat or Control request before restoring.",
                error=True,
            )
            return
        dialog = Gtk.FileDialog(title="Restore Disciple backup")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        json_filter = Gtk.FileFilter()
        json_filter.set_name("JSON backups")
        json_filter.add_pattern("*.json")
        filters.append(json_filter)
        dialog.set_filters(filters)
        dialog.open(self.get_root(), None, self._finish_restore_choice)

    def _finish_restore_choice(
        self, dialog: Gtk.FileDialog, result: object
    ) -> None:
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return
        path = file.get_path()
        if not path:
            self._show_status("Choose a local backup file.", error=True)
            return
        self._show_status("Validating backup…")
        threading.Thread(
            target=self._validate_restore_worker,
            args=(Path(path),),
            daemon=True,
        ).start()

    def _validate_restore_worker(self, path: Path) -> None:
        worker: Database | None = None
        try:
            payload = read_backup(path)
            worker = Database(self.database.path)
            validate_backup(worker, payload)
        except BackupError as exc:
            GLib.idle_add(self._show_status, str(exc), True)
        else:
            GLib.idle_add(self._confirm_restore, path, payload)
        finally:
            if worker is not None:
                worker.close()

    def _confirm_restore(self, path: Path, payload: dict) -> bool:
        present_confirmation(
            self,
            heading="Restore this backup?",
            changes=(
                f"File: {path.name}",
                "All current Disciple data will be replaced.",
                "A safety copy of the current database will be created first.",
            ),
            confirm_label="Restore",
            on_confirm=lambda: self._start_restore(payload),
            destructive=True,
        )
        return GLib.SOURCE_REMOVE

    def _start_restore(self, payload: dict) -> None:
        self._show_status("Restoring backup…")
        threading.Thread(
            target=self._restore_worker,
            args=(payload,),
            daemon=True,
        ).start()

    def _restore_worker(self, payload: dict) -> None:
        worker: Database | None = None
        try:
            worker = Database(self.database.path)
            safety = restore_backup(worker, payload)
        except BackupError as exc:
            GLib.idle_add(self._show_status, str(exc), True)
        else:
            GLib.idle_add(self._finish_restore, safety)
        finally:
            if worker is not None:
                worker.close()

    def _finish_restore(self, safety: Path) -> bool:
        self.refresh()
        self.on_changed()
        self.on_settings_changed()
        self._show_status(
            f"Backup restored. Safety copy: {safety.name}.",
            error=False,
        )
        return GLib.SOURCE_REMOVE

    def _open_prompt_editor(self, _button: Gtk.Button) -> None:
        PromptEditorDialog(
            parent=self.get_root(),
            sections=load_prompt_sections(self.database),
            on_save=self._save_prompt_sections,
        ).present_dialog()

    def _save_prompt_sections(self, sections: PromptSections) -> None:
        save_prompt_sections(self.database, sections)
        self._show_status("Assistant instructions saved.")
        self.on_settings_changed()

    def _show_status(self, message: str, error: bool = False) -> bool:
        self.status.set_label(message)
        self.status.set_visible(True)
        self.status.remove_css_class("error-label")
        self.status.remove_css_class("context-options")
        self.status.add_css_class("error-label" if error else "context-options")
        return GLib.SOURCE_REMOVE


class PromptEditorDialog(Adw.Dialog):
    """Native editor for the three user-editable assistant instructions."""

    _SECTIONS = (
        (
            "conversation_style",
            "Conversation style",
            "How the assistant talks in ordinary conversation.",
            DEFAULT_CONVERSATION_STYLE,
            "",
        ),
        (
            "organizer_behavior",
            "Organizer behavior",
            "Guidance sent with organizer requests such as creating notes "
            "or events.",
            DEFAULT_ORGANIZER_BEHAVIOR,
            "Changing this can reduce how reliably organizer actions work.",
        ),
        (
            "personal_preference",
            "Personal response preference",
            "Optional extra instruction in your own words, for example "
            "“keep answers very short”.",
            DEFAULT_PERSONAL_PREFERENCE,
            "",
        ),
    )

    def __init__(
        self,
        *,
        parent: Gtk.Widget,
        sections: PromptSections,
        on_save: Callable[[PromptSections], None],
    ) -> None:
        super().__init__()
        self.parent_window = parent
        self.on_save = on_save
        self.initial = sections
        self.set_title("Assistant instructions")
        self.set_content_width(560)
        self.set_content_height(640)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _b: self.close())
        header.pack_start(cancel)
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._save)
        header.pack_end(save)
        toolbar.add_top_bar(header)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        form.set_margin_start(20)
        form.set_margin_end(20)
        form.set_margin_top(16)
        form.set_margin_bottom(20)
        intro = Gtk.Label(
            label=(
                "These instructions shape tone and behavior for future "
                "requests. Core safety rules, confirmations, and Undo are "
                "fixed in the application and cannot be changed here. "
                "Saved locally with your settings; they are included in "
                "JSON backups."
            ),
            xalign=0,
            wrap=True,
        )
        intro.add_css_class("muted")
        form.append(intro)

        self.views: dict[str, Gtk.TextView] = {}
        for field, title, description, default, warning in self._SECTIONS:
            form.append(
                self._section(
                    field,
                    title,
                    description,
                    getattr(sections, field),
                    default,
                    warning,
                )
            )

        restore_all = Gtk.Button(
            label="Restore all defaults", halign=Gtk.Align.START
        )
        restore_all.connect("clicked", self._restore_all)
        form.append(restore_all)
        self.error = Gtk.Label(xalign=0, wrap=True)
        self.error.add_css_class("error-label")
        self.error.set_visible(False)
        form.append(self.error)
        scroll.set_child(form)
        toolbar.set_content(scroll)
        self.set_child(toolbar)
        self.connect("close-attempt", self._on_close_attempt)

    def present_dialog(self) -> None:
        super().present(self.parent_window)

    def _section(
        self,
        field: str,
        title: str,
        description: str,
        value: str,
        default: str,
        warning: str,
    ) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        heading_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        heading = Gtk.Label(label=title, xalign=0, hexpand=True)
        heading.add_css_class("item-title")
        heading_row.append(heading)
        restore = Gtk.Button(label="Restore default")
        restore.add_css_class("flat")
        restore.connect(
            "clicked",
            lambda _b, field=field, default=default: self._set_text(
                field, default
            ),
        )
        heading_row.append(restore)
        box.append(heading_row)
        copy = Gtk.Label(label=description, xalign=0, wrap=True)
        copy.add_css_class("muted")
        box.append(copy)
        if warning:
            caution = Gtk.Label(label=warning, xalign=0, wrap=True)
            caution.add_css_class("context-options")
            box.append(caution)
        view = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            top_margin=8,
            bottom_margin=8,
            left_margin=10,
            right_margin=10,
        )
        view.get_buffer().set_text(value)
        view_scroll = Gtk.ScrolledWindow(min_content_height=88)
        view_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        view_scroll.add_css_class("editor-field")
        view_scroll.set_child(view)
        box.append(view_scroll)
        self.views[field] = view
        return box

    def _set_text(self, field: str, value: str) -> None:
        self.views[field].get_buffer().set_text(value)

    def _restore_all(self, _button: Gtk.Button) -> None:
        for field, _title, _description, default, _warning in self._SECTIONS:
            self._set_text(field, default)

    def _text(self, field: str) -> str:
        buffer = self.views[field].get_buffer()
        return buffer.get_text(
            buffer.get_start_iter(), buffer.get_end_iter(), True
        )

    def _current_sections(self) -> PromptSections:
        return PromptSections(
            conversation_style=self._text("conversation_style"),
            organizer_behavior=self._text("organizer_behavior"),
            personal_preference=self._text("personal_preference"),
        )

    @property
    def _dirty(self) -> bool:
        return self._current_sections() != self.initial

    def _save(self, _button: Gtk.Button) -> None:
        sections = self._current_sections()
        try:
            self.on_save(sections)
        except ValueError as exc:
            self.error.set_label(str(exc))
            self.error.set_visible(True)
            return
        self.initial = sections
        self.force_close()

    def _on_close_attempt(self, _dialog: Adw.Dialog) -> None:
        if not self._dirty:
            self.force_close()
            return
        confirm = Adw.AlertDialog(
            heading="Discard changes?",
            body="Your edited assistant instructions have not been saved.",
        )
        confirm.add_response("keep", "Keep editing")
        confirm.add_response("discard", "Discard")
        confirm.set_default_response("keep")
        confirm.set_close_response("keep")
        confirm.set_response_appearance(
            "discard", Adw.ResponseAppearance.DESTRUCTIVE
        )

        def finish(source: Adw.AlertDialog, result: object) -> None:
            if source.choose_finish(result) == "discard":
                self.force_close()

        confirm.choose(self.parent_window, None, finish)
