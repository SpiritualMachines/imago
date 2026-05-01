"""
Library name modal.

Shown after the user picks a parent directory when creating a new library.
Prompts for a name, creates the library directory, and initialises its database.
Dismisses with the library path string on success, or None on cancel.
"""

from pathlib import Path

from textual.app import ComposeResult
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label
from textual.containers import Horizontal, Vertical

from core.database import set_library


class LibraryNameModal(ModalScreen):
    """Prompts for a library name, then creates the directory and database."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, parent_dir: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self._parent_dir = Path(parent_dir)

    def compose(self) -> ComposeResult:
        yield Vertical(
            Label("New Library", id="lib-modal-title"),
            Label(
                f"Location: {self._parent_dir}", id="lib-modal-location", classes="meta"
            ),
            Label("Library Name", classes="field-label"),
            Input(placeholder="e.g. Case Files 2026", id="lib-name-input"),
            Label("", id="lib-error-msg", classes="error-msg"),
            Horizontal(
                Button("Create", variant="primary", id="btn-create-lib"),
                Button("Cancel", id="btn-cancel-lib"),
                id="lib-modal-buttons",
            ),
            id="lib-name-modal",
        )

    def on_mount(self) -> None:
        self.query_one("#lib-name-input", Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-create-lib":
            self._submit()
        elif event.button.id == "btn-cancel-lib":
            self.action_cancel()

    def _submit(self) -> None:
        name = self.query_one("#lib-name-input", Input).value.strip()
        error = self.query_one("#lib-error-msg", Label)

        if not name:
            error.update("Library name is required.")
            return

        # Strip leading dots and path separators to produce a valid directory name.
        safe_name = name.replace("/", "-").replace("\\", "-").lstrip(".")
        if not safe_name:
            error.update("Invalid library name.")
            return

        library_path = self._parent_dir / safe_name
        try:
            set_library(library_path)
        except Exception as exc:
            error.update(f"Could not create library: {exc}")
            return

        self.dismiss(str(library_path))

    def action_cancel(self) -> None:
        self.dismiss(None)
