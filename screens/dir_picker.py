"""
Directory picker and creation modals.

DirectoryPickerModal provides a browsable directory tree so users can select
a path without typing it manually.

CreateDirectoryModal prompts for a name and creates a new subdirectory under
a given parent path, returning the new path on success.
"""

from pathlib import Path

from textual.app import ComposeResult
from core.prefs import real_home
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Footer, Input, Label
from textual.containers import Horizontal, Vertical


class DirectoryOnlyTree(DirectoryTree):
    """A DirectoryTree that filters out files, showing only directories."""

    def filter_paths(self, paths):
        return [p for p in paths if p.is_dir()]


class DirectoryPickerModal(ModalScreen):
    """
    Modal directory browser.

    Dismisses with the selected path as a string, or None if cancelled.
    The path is taken from the cursor node at the moment Select is pressed,
    so it works regardless of whether DirectorySelected fires.
    """

    BINDINGS = [
        ("escape", "cancel", "Cancel"),
        ("enter", "select_dir", "Select"),
    ]

    def __init__(self, start_path: str | None = None, **kwargs) -> None:
        super().__init__(**kwargs)
        raw = Path(start_path) if start_path else real_home()
        # Walk up to the nearest existing directory so the label always shows a valid path.
        while raw != raw.parent and not raw.is_dir():
            raw = raw.parent
        self._start_path = raw

    def compose(self) -> ComposeResult:
        # Root the tree at filesystem root so mounted drives and network shares are reachable.
        # _start_path is used only as the initial label; the tree itself starts at /.
        fs_root = Path(self._start_path.anchor)
        yield Vertical(
            Label("Select Directory", id="picker-title"),
            Label(
                "Navigate with arrow keys. Enter expands. Press Select when done.",
                classes="meta",
            ),
            Label(str(self._start_path), id="picker-current"),
            DirectoryOnlyTree(str(fs_root), id="dir-tree"),
            Horizontal(
                Button("Select", variant="primary", id="btn-select"),
                Button("Cancel", id="btn-cancel"),
                id="picker-buttons",
            ),
            id="dir-picker",
        )
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#dir-tree", DirectoryOnlyTree).focus()

    def _get_cursor_path(self) -> Path | None:
        """Return the path of the currently highlighted tree node."""
        tree = self.query_one("#dir-tree", DirectoryOnlyTree)
        node = tree.cursor_node
        if node is not None and node.data is not None:
            return node.data.path
        return None

    def on_tree_node_highlighted(self, event) -> None:
        """Update the path label whenever the cursor moves."""
        node = event.node
        if node is not None and node.data is not None:
            self.query_one("#picker-current", Label).update(str(node.data.path))

    def on_directory_tree_directory_selected(
        self, event: DirectoryTree.DirectorySelected
    ) -> None:
        """Also update on explicit directory selection (mouse click on label)."""
        self.query_one("#picker-current", Label).update(str(event.path))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-select":
            self.action_select_dir()
        elif event.button.id == "btn-cancel":
            self.action_cancel()

    def action_select_dir(self) -> None:
        """Dismiss with whichever path is currently under the cursor."""
        path = self._get_cursor_path()
        if path is None:
            path = self._start_path
        self.dismiss(str(path))

    def action_cancel(self) -> None:
        self.dismiss(None)


class CreateDirectoryModal(ModalScreen):
    """
    Modal that creates a new directory under a given parent path.

    Dismisses with the new directory path as a string on success, or None
    if the user cancels. Ownership is corrected to the invoking user when
    Imago is run with sudo.
    """

    BINDINGS = [("escape", "action_cancel", "Cancel")]

    def __init__(self, parent_path: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self._parent_path = Path(parent_path)

    def compose(self) -> ComposeResult:
        yield Vertical(
            Label("Create Directory", id="create-dir-title"),
            Label(
                f"Parent: {self._parent_path}", id="create-dir-parent", classes="meta"
            ),
            Label("Directory name:", classes="field-label"),
            Input(placeholder="new_folder", id="create-dir-input"),
            Label("", id="create-dir-error", classes="error-msg"),
            Horizontal(
                Button("Create", variant="primary", id="btn-create-dir-ok"),
                Button("Cancel", id="btn-create-dir-cancel"),
                id="create-dir-buttons",
            ),
            id="create-dir-panel",
        )

    def on_mount(self) -> None:
        self.query_one("#create-dir-input", Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-create-dir-ok":
            self._do_create()
        elif event.button.id == "btn-create-dir-cancel":
            self.dismiss(None)

    def on_input_submitted(self, _event: Input.Submitted) -> None:
        self._do_create()

    def _do_create(self) -> None:
        name = self.query_one("#create-dir-input", Input).value.strip()
        error = self.query_one("#create-dir-error", Label)

        if not name:
            error.update("Enter a directory name.")
            return
        if "/" in name or "\\" in name:
            error.update("Name cannot contain path separators.")
            return

        new_path = self._parent_path / name

        try:
            new_path.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            error.update(f"Already exists: {name}")
            return
        except OSError as exc:
            error.update(f"Cannot create: {exc}")
            return

        from core.prefs import fix_ownership

        fix_ownership(new_path)

        self.dismiss(str(new_path))

    def action_cancel(self) -> None:
        self.dismiss(None)
