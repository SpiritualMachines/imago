"""
Quick mount/unmount screen.

Allows mounting and unmounting disk images in various formats without creating
a case or library. All mounts are read-only. Active mounts are tracked for the
duration of the Imago session — closing the app without unmounting leaves them
in place; the user must unmount via this screen or the OS.

Supported formats: raw (.img .dd .raw .bin), SquashFS, ISO, EWF (.e01),
AFF (.aff), VMDK, VHD/VHDX, QCOW2.
"""

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import (
    Button,
    DataTable,
    DirectoryTree,
    Footer,
    Header,
    Label,
    RichLog,
)
from textual.containers import Horizontal, Vertical

from core.mounter import (
    detect_image_type,
    list_active_mounts,
    mount_image,
    unmount_image,
)
from core.prefs import real_home


class QuickMountScreen(Screen):
    """Mount and unmount disk images for examination outside Imago."""

    BINDINGS = [("escape", "action_go_back", "Back")]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._selected_image: str | None = None
        self._selected_mount_point: str | None = None
        self._read_only: bool = True

    def compose(self) -> ComposeResult:
        yield Header()
        yield Horizontal(
            Vertical(
                Label("Image File", classes="section-label"),
                Label("Navigate to and select a disk image file.", classes="meta"),
                DirectoryTree(str(real_home()), id="mount-file-tree"),
                id="mount-tree-panel",
            ),
            Vertical(
                Label("Mount / Unmount Image", id="mount-heading"),
                Label(
                    "No file selected",
                    id="mount-selected",
                    classes="selected-path-label",
                ),
                Label("", id="mount-type", classes="meta"),
                Horizontal(
                    Button(
                        "Mount Read-Only",
                        variant="primary",
                        id="btn-mount-ro",
                        disabled=True,
                    ),
                    Button(
                        "Mount Read-Write",
                        variant="warning",
                        id="btn-mount-rw",
                        disabled=True,
                    ),
                    id="mount-btn-row",
                ),
                Label(
                    "Read-write mounts allow modifying the image. Use only if intentional.",
                    id="mount-rw-warning",
                    classes="warning-msg",
                ),
                Label("", id="mount-status", classes="meta"),
                RichLog(id="mount-log", wrap=True, markup=False, highlight=False),
                Label("Active Mounts", classes="section-label"),
                DataTable(id="mount-table", cursor_type="row"),
                Horizontal(
                    Button("Unmount Selected", id="btn-unmount", disabled=True),
                    Button("Back", id="btn-mount-back"),
                    id="mount-action-row",
                ),
                id="mount-controls-panel",
            ),
            id="mount-layout",
        )
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#mount-rw-warning").display = False
        table = self.query_one("#mount-table", DataTable)
        table.add_columns("Image", "Type", "Mode", "Mount Point(s)")
        self._refresh_table()

    # ── Tree events ───────────────────────────────────────────────────────────

    def on_tree_node_highlighted(self, event) -> None:
        node = event.node
        if node is None or node.data is None:
            return
        path = node.data.path
        if not path.is_file():
            return
        self._set_selected_image(str(path))

    def on_directory_tree_file_selected(
        self, event: DirectoryTree.FileSelected
    ) -> None:
        self._set_selected_image(str(event.path))

    def _set_selected_image(self, path: str) -> None:
        from pathlib import Path as _Path

        self._selected_image = path
        self.query_one("#mount-selected", Label).update(path)
        info = detect_image_type(_Path(path))
        if info:
            display_name, _ = info
            self.query_one("#mount-type", Label).update(f"Type: {display_name}")
        else:
            self.query_one("#mount-type", Label).update(
                "Type: Unrecognised — will attempt raw loop mount"
            )
        self.query_one("#btn-mount-ro", Button).disabled = False
        self.query_one("#btn-mount-rw", Button).disabled = False

    # ── Table events ──────────────────────────────────────────────────────────

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is not None:
            self._selected_mount_point = event.row_key.value
            self.query_one("#btn-unmount", Button).disabled = False

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._selected_mount_point = event.row_key.value
        self.query_one("#btn-unmount", Button).disabled = False

    # ── Button events ─────────────────────────────────────────────────────────

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-mount-ro":
            self._read_only = True
            self.query_one("#mount-rw-warning").display = False
            self._do_mount()
        elif bid == "btn-mount-rw":
            self._read_only = False
            self.query_one("#mount-rw-warning").display = True
            self._do_mount()
        elif bid == "btn-unmount":
            self._do_unmount()
        elif bid == "btn-mount-back":
            self.action_go_back()

    # ── Mount ─────────────────────────────────────────────────────────────────

    def _do_mount(self) -> None:
        if not self._selected_image:
            return
        self.query_one("#btn-mount-ro", Button).disabled = True
        self.query_one("#btn-mount-rw", Button).disabled = True
        self.query_one("#mount-status", Label).update("Mounting...")
        self.run_worker(self._mount_worker, thread=True)

    def _mount_worker(self) -> None:
        def on_log(level: str, msg: str) -> None:
            self.app.call_from_thread(self._append_log, msg)

        result = mount_image(self._selected_image, on_log, self._read_only)

        def finish() -> None:
            if result.success:
                self.query_one("#mount-status", Label).update(
                    f"Mounted at: {result.mount_point}"
                )
            else:
                self.query_one("#mount-status", Label).update(
                    f"Mount failed: {result.error}"
                )
            self.query_one("#btn-mount-ro", Button).disabled = False
            self.query_one("#btn-mount-rw", Button).disabled = False
            self._refresh_table()

        self.app.call_from_thread(finish)

    # ── Unmount ───────────────────────────────────────────────────────────────

    def _do_unmount(self) -> None:
        if not self._selected_mount_point:
            return
        self.query_one("#btn-unmount", Button).disabled = True
        self.query_one("#mount-status", Label).update("Unmounting...")
        self.run_worker(self._unmount_worker, thread=True)

    def _unmount_worker(self) -> None:
        def on_log(level: str, msg: str) -> None:
            self.app.call_from_thread(self._append_log, msg)

        success = unmount_image(self._selected_mount_point, on_log)

        def finish() -> None:
            self.query_one("#mount-status", Label).update(
                "Unmounted successfully."
                if success
                else "Unmount failed — see log for details."
            )
            self._selected_mount_point = None
            self._refresh_table()

        self.app.call_from_thread(finish)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _append_log(self, msg: str) -> None:
        log = self.query_one("#mount-log", RichLog)
        at_bottom = log.scroll_y >= log.max_scroll_y
        log.write(msg)
        if at_bottom:
            log.scroll_end(animate=False)

    def _refresh_table(self) -> None:
        from pathlib import Path as _Path

        table = self.query_one("#mount-table", DataTable)
        table.clear()
        for record in list_active_mounts():
            image_name = _Path(record.image_path).name
            mode = "RO" if record.read_only else "RW"
            mps = ", ".join(record.all_mount_points)
            table.add_row(
                image_name, record.image_type, mode, mps, key=record.mount_point
            )

    def action_go_back(self) -> None:
        self.app.pop_screen()
