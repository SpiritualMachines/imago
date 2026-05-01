"""
Source selection screen.

For disk acquisitions: lists detected block devices in a DataTable.
For directory acquisitions: embeds a full directory browser directly
in the screen so the user never has to type a path manually.
"""

import os

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Button, DataTable, DirectoryTree, Footer, Header, Label
from textual.containers import Horizontal, Vertical

from core.devices import list_block_devices, BlockDevice

_INCLUDE_LOOP = os.environ.get("IMAGO_INCLUDE_LOOP", "0") == "1"


class DirectoryOnlyTree(DirectoryTree):
    """A DirectoryTree that filters out files, showing only directories."""

    def filter_paths(self, paths):
        return [p for p in paths if p.is_dir()]


class SourceSelectScreen(Screen):
    """Select the source device or directory for acquisition."""

    BINDINGS = [
        ("escape", "go_back", "Back"),
        ("r", "refresh_devices", "Refresh"),
    ]

    def __init__(self, case_id: int, source_type: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self.case_id = case_id
        self.source_type = source_type  # "disk" or "directory"
        self._devices: list[BlockDevice] = []
        self._selected_source: str | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        if self.source_type == "disk":
            yield Vertical(
                Label("Select Source Device", id="source-title"),
                Label(
                    "Select the device to image. Use a write-blocker where possible.",
                    classes="meta",
                ),
                Label(
                    "Disk imaging requires elevated privileges. If acquisition fails with "
                    "permission denied, restart Imago with: sudo venv/bin/python imago.py",
                    classes="warning-msg",
                ),
                Label("", id="source-warning", classes="warning-msg"),
                DataTable(id="device-table", cursor_type="row"),
                Horizontal(
                    Button("Refresh", id="btn-refresh"),
                    Button("Next", variant="primary", id="btn-next"),
                    Button("Back", id="btn-back"),
                    id="source-buttons",
                ),
                id="source-panel",
            )
        else:
            yield Vertical(
                Label("Select Source Directory", id="source-title"),
                Label(
                    "Navigate the tree and press Select when the target directory is highlighted.",
                    classes="meta",
                ),
                Label("/", id="selected-path", classes="selected-path-label"),
                DirectoryOnlyTree("/", id="dir-tree"),
                Label("", id="path-error", classes="error-msg"),
                Horizontal(
                    Button("Select", variant="primary", id="btn-next"),
                    Button("Back", id="btn-back"),
                    id="source-buttons",
                ),
                id="source-panel",
            )
        yield Footer()

    def on_mount(self) -> None:
        if self.source_type == "disk":
            self._populate_device_table()
        else:
            self.query_one("#dir-tree", DirectoryOnlyTree).focus()

    # ── Disk mode ────────────────────────────────────────────────────────────

    def _populate_device_table(self) -> None:
        table = self.query_one("#device-table", DataTable)
        table.clear(columns=True)
        table.add_columns("Device", "Size", "Type", "Model", "Serial", "FS", "Mounted")

        self._devices = list_block_devices(include_loop=_INCLUDE_LOOP)
        warning = self.query_one("#source-warning", Label)

        if not self._devices:
            warning.update(
                "No block devices detected. Check permissions — imaging may require root."
            )
            return

        warning.update("")
        for dev in self._devices:
            table.add_row(
                dev.path,
                dev.size_human,
                dev.device_type,
                dev.model or "",
                dev.serial or "",
                dev.fstype or "",
                "Yes" if dev.is_mounted else "No",
                key=dev.path,
            )

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is not None:
            self._selected_source = event.row_key.value

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._selected_source = event.row_key.value

    # ── Directory mode ───────────────────────────────────────────────────────

    def on_tree_node_highlighted(self, event) -> None:
        """Update the selected path label as the cursor moves through the tree."""
        node = event.node
        if node is not None and node.data is not None:
            self.query_one("#selected-path", Label).update(str(node.data.path))
            self._selected_source = str(node.data.path)

    def on_directory_tree_directory_selected(
        self, event: DirectoryTree.DirectorySelected
    ) -> None:
        """Also capture explicit directory selection (mouse click on label)."""
        self.query_one("#selected-path", Label).update(str(event.path))
        self._selected_source = str(event.path)

    # ── Shared ───────────────────────────────────────────────────────────────

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id in ("btn-next",):
            self._proceed()
        elif event.button.id == "btn-back":
            self.action_go_back()
        elif event.button.id == "btn-refresh":
            self.action_refresh_devices()

    def _proceed(self) -> None:
        if self.source_type == "disk":
            if not self._selected_source:
                self.query_one("#source-warning", Label).update(
                    "Select a device from the list before continuing."
                )
                return
            source = self._selected_source
        else:
            source = self._selected_source
            error_label = self.query_one("#path-error", Label)

            if not source:
                error_label.update("No directory selected.")
                return
            if not os.access(source, os.R_OK):
                error_label.update(
                    f"Cannot read directory (permission denied): {source}"
                )
                return

            error_label.update("")

        if self.source_type == "disk":
            from screens.destination import DestinationScreen

            self.app.push_screen(
                DestinationScreen(
                    case_id=self.case_id,
                    source_type="disk",
                    source_path=source,
                )
            )
        else:
            from screens.destination import DestinationScreen

            self.app.push_screen(
                DestinationScreen(
                    case_id=self.case_id,
                    source_type=self.source_type,
                    source_path=source,
                )
            )

    def action_go_back(self) -> None:
        self.app.pop_screen()

    def action_refresh_devices(self) -> None:
        if self.source_type == "disk":
            self._populate_device_table()
