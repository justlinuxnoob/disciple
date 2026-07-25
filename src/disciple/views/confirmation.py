from __future__ import annotations

from collections.abc import Callable, Iterable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk

from disciple.undo import UndoAction, UndoManager, UndoUnavailable


def present_confirmation(
    parent: Gtk.Widget,
    *,
    heading: str,
    changes: Iterable[str],
    confirm_label: str,
    on_confirm: Callable[[], None],
    destructive: bool = False,
) -> None:
    body = "\n".join(f"• {change}" for change in changes)
    dialog = Adw.AlertDialog(heading=heading, body=body)
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("confirm", confirm_label)
    dialog.set_default_response("cancel")
    dialog.set_close_response("cancel")
    dialog.set_response_appearance(
        "confirm",
        (
            Adw.ResponseAppearance.DESTRUCTIVE
            if destructive
            else Adw.ResponseAppearance.SUGGESTED
        ),
    )

    def finish(source: Adw.AlertDialog, result: object) -> None:
        if source.choose_finish(result) == "confirm":
            on_confirm()

    dialog.choose(parent.get_root(), None, finish)


class ConfirmationCard(Gtk.Box):
    def __init__(
        self,
        *,
        changes: Iterable[str],
        on_confirm: Callable[[], None],
        on_cancel: Callable[[], None],
        title: str = "Review this change",
        confirm_label: str = "Confirm",
        destructive: bool = False,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add_css_class("confirmation-card")
        heading = Gtk.Label(label=title, xalign=0)
        heading.add_css_class("item-title")
        self.append(heading)
        for change in changes:
            label = Gtk.Label(
                label=f"• {change}",
                xalign=0,
                wrap=True,
                wrap_mode=Gtk.WrapMode.CHAR,
                max_width_chars=72,
                hexpand=True,
            )
            label.set_width_chars(1)
            label.set_size_request(0, -1)
            clamp = Adw.Clamp(
                maximum_size=720,
                tightening_threshold=560,
                hexpand=True,
            )
            clamp.set_child(label)
            self.append(clamp)
        actions = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
            halign=Gtk.Align.END,
        )
        self.cancel_button = Gtk.Button(label="Cancel")
        self.cancel_button.connect("clicked", lambda _button: on_cancel())
        actions.append(self.cancel_button)
        self.confirm_button = Gtk.Button(label=confirm_label)
        self._pending_label = (
            "Deleting…" if destructive else "Saving…"
        )
        self.confirm_button.add_css_class(
            "destructive-action" if destructive else "suggested-action"
        )
        self.confirm_button.connect("clicked", lambda _button: on_confirm())
        actions.append(self.confirm_button)
        self.append(actions)
        self._resolved = False

    def set_pending(self) -> None:
        if self._resolved:
            return
        self.cancel_button.set_sensitive(False)
        self.confirm_button.set_sensitive(False)
        self.confirm_button.set_label(self._pending_label)

    def resolve(self, message: str) -> None:
        if self._resolved:
            return
        self._resolved = True
        self.cancel_button.set_visible(False)
        self.confirm_button.set_visible(False)
        label = Gtk.Label(
            label=message,
            xalign=0,
            wrap=True,
            wrap_mode=Gtk.WrapMode.CHAR,
        )
        label.add_css_class("muted")
        self.append(label)


class UndoResultCard(Gtk.Box):
    """Compact committed action result with a one-shot Undo button."""

    def __init__(
        self,
        *,
        message: str,
        action: UndoAction,
        manager: UndoManager,
        on_undone: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.add_css_class("action-result")
        self.message = Gtk.Label(
            label=message,
            xalign=0,
            wrap=True,
            wrap_mode=Gtk.WrapMode.CHAR,
            hexpand=True,
        )
        self.append(self.message)
        self.undo_button = Gtk.Button(label="Undo")
        self.undo_button.add_css_class("flat")
        self.undo_button.connect(
            "clicked",
            self._undo,
            action,
            manager,
            on_undone,
        )
        self.append(self.undo_button)

    def _undo(
        self,
        _button: Gtk.Button,
        action: UndoAction,
        manager: UndoManager,
        on_undone: Callable[[], None],
    ) -> None:
        self.undo_button.set_sensitive(False)
        try:
            result = manager.undo(action)
        except (UndoUnavailable, ValueError, KeyError) as exc:
            self.message.set_label(str(exc))
            return
        self.message.set_label(result)
        self.undo_button.set_visible(False)
        on_undone()
