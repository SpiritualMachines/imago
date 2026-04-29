"""
Quick run screen.

Handles source + destination selection and then in-place tool execution for
all three quick-mode tools (disk imaging, directory acquisition, file recovery)
without writing any case or library records to the database.

The screen has two phases toggled by display flags:
  - Setup: source picker + destination inputs + Start button
  - Run:   log viewer + result summary + Cancel / Done buttons

For file recovery, the source can be either an image file (directory tree
picker) or a mounted block device (device table), toggled by two buttons.
"""

import os
from pathlib import Path
from threading import Event

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import (
    Button, DataTable, DirectoryTree, Footer, Header, Input, Label, RichLog,
)
from textual.containers import Horizontal, Vertical

from core.prefs import real_home


class _DirOnlyTree(DirectoryTree):
    """DirectoryTree variant that hides files — used for directory source picking."""

    def filter_paths(self, paths):
        return [p for p in paths if p.is_dir()]


_TOOL_TITLES = {
    "disk": "Quick Tools — Disk Imaging",
    "directory": "Quick Tools — Directory Acquisition",
    "recovery": "Quick Tools — File Recovery",
}

_TOOL_EXTENSIONS = {
    "disk": ".img",
    "directory": ".sqfs",
}



class QuickRunScreen(Screen):
    """Source/dest setup followed by in-place tool execution for quick-mode operations."""

    BINDINGS = [("escape", "action_go_back", "Back")]

    def __init__(self, tool_type: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self.tool_type = tool_type              # "disk" | "directory" | "recovery"
        self._selected_source: str | None = None
        self._selected_dest_dir: str | None = None
        self._cancel_event = Event()
        self._recovery_source_mode = "file"     # "file" | "device" (recovery only)
        self._recovery_tool = "photorec"        # "photorec" | "foremost" (recovery only)
        self._recovery_output_dir: str | None = None  # set on completion for Browse Files

    # ── Compose ──────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        yield Header()
        yield from self._compose_setup_panel()
        yield from self._compose_run_panel()
        yield Footer()

    def _compose_setup_panel(self) -> ComposeResult:
        title = _TOOL_TITLES[self.tool_type]

        if self.tool_type == "recovery":
            # Recovery uses a horizontal split so the device table and file tree
            # are not competing with the controls for vertical height.
            yield from self._compose_recovery_setup(title)
            return

        if self.tool_type == "disk":
            source_widgets = [
                Label("Source Device", classes="section-label"),
                Label(
                    "Select the block device to image. Use a write-blocker where possible.",
                    classes="meta",
                ),
                Label("", id="qt-dev-warning", classes="warning-msg"),
                DataTable(id="qt-device-table", cursor_type="row"),
                Button("Refresh Devices", id="btn-qt-refresh", classes="btn-secondary"),
            ]
        else:  # directory
            source_widgets = [
                Label("Source Directory", classes="section-label"),
                Label(
                    "Navigate the tree and highlight the directory to acquire.",
                    classes="meta",
                ),
                Label("", id="qt-selected-source", classes="selected-path-label"),
                _DirOnlyTree(str(real_home()), id="qt-source-tree"),
            ]

        ext = _TOOL_EXTENSIONS[self.tool_type]
        dest_widgets = [
            Label("Destination", classes="section-label"),
            Horizontal(
                Button("Browse", id="btn-qt-browse-dest", classes="btn-inline"),
                Button("Create Dir", id="btn-qt-create-dir", classes="btn-inline"),
                Label("No directory selected", id="qt-dest-dir-label", classes="meta"),
                id="qt-dest-dir-row",
            ),
            Label("Filename:", classes="field-label"),
            Input(placeholder=f"output{ext}", id="qt-filename"),
            Label("", id="qt-dest-preview", classes="preview-label"),
        ]

        yield Vertical(
            Label(title, id="qt-setup-heading"),
            *source_widgets,
            *dest_widgets,
            Label("", id="qt-setup-error", classes="error-msg"),
            Horizontal(
                Button("Start", variant="primary", id="btn-qt-start"),
                Button("Back", id="btn-qt-back"),
                id="qt-setup-buttons",
            ),
            id="qt-setup-panel",
        )

    def _compose_recovery_setup(self, title: str) -> ComposeResult:
        """
        Compose the recovery setup panel using a horizontal split.

        The left panel holds the source picker (file tree or device table) at
        full height. The right panel holds the tool selection, destination, and
        action buttons as fixed-height items. Keeping these separate prevents
        the source picker from being squeezed to zero height by the controls.
        """
        yield Vertical(
            Label(title, id="qt-setup-heading"),
            Horizontal(
                # Left: source picker — takes all available height
                Vertical(
                    Label("Source", classes="section-label"),
                    Label(
                        "Select an image file or a block device.",
                        classes="meta",
                    ),
                    Horizontal(
                        Button("Image File", id="btn-qt-src-file", variant="primary"),
                        Button("Block Device", id="btn-qt-src-device"),
                        id="qt-source-toggle",
                    ),
                    Label("", id="qt-selected-source", classes="selected-path-label"),
                    DirectoryTree(str(real_home()), id="qt-source-tree"),
                    Label("", id="qt-rec-dev-warning", classes="warning-msg"),
                    DataTable(id="qt-rec-device-table", cursor_type="row"),
                    Button("Refresh Devices", id="btn-qt-refresh-rec", classes="btn-secondary"),
                    id="qt-rec-source-panel",
                ),
                # Right: tool selection, destination, and action controls
                Vertical(
                    Label("Recovery Tool", classes="section-label"),
                    Horizontal(
                        Button("photorec", id="btn-qt-tool-photorec", variant="primary"),
                        Button("foremost", id="btn-qt-tool-foremost"),
                        id="qt-tool-row1",
                    ),
                    Horizontal(
                        Button("extundelete", id="btn-qt-tool-extundelete"),
                        Button("ntfsundelete", id="btn-qt-tool-ntfsundelete"),
                        id="qt-tool-row2",
                    ),
                    Label("", id="qt-tool-desc", classes="meta"),
                    Label("Output Directory", classes="section-label"),
                    Horizontal(
                        Button("Browse", id="btn-qt-browse-dest", classes="btn-inline"),
                        Button("Create Dir", id="btn-qt-create-dir", classes="btn-inline"),
                        Label("No directory selected", id="qt-dest-dir-label", classes="meta"),
                        id="qt-dest-dir-row",
                    ),
                    Label("", classes="spacer"),
                    Label("", id="qt-setup-error", classes="error-msg"),
                    Horizontal(
                        Button("Start", variant="primary", id="btn-qt-start"),
                        Button("Back", id="btn-qt-back"),
                        id="qt-setup-buttons",
                    ),
                    id="qt-rec-controls-panel",
                ),
                id="qt-rec-layout",
            ),
            id="qt-setup-panel",
        )

    def _compose_run_panel(self) -> ComposeResult:
        yield Vertical(
            Label("", id="qt-status"),
            RichLog(id="qt-log", wrap=True, highlight=False, markup=False),
            # Results are hidden while running and revealed on completion.
            Vertical(
                Horizontal(
                    Label("", id="qt-r1-k", classes="hash-label"),
                    Label("", id="qt-r1-v", classes="hash-value"),
                ),
                Horizontal(
                    Label("", id="qt-r2-k", classes="hash-label"),
                    Label("", id="qt-r2-v", classes="hash-value"),
                ),
                Horizontal(
                    Label("", id="qt-r3-k", classes="hash-label"),
                    Label("", id="qt-r3-v", classes="hash-value"),
                ),
                id="qt-results",
            ),
            Horizontal(
                Button("Cancel", variant="error", id="btn-qt-cancel"),
                Button("Browse Files", id="btn-qt-browse-files", disabled=True),
                Button("New Run", id="btn-qt-new", disabled=True),
                Button("Dashboard", id="btn-qt-dashboard", disabled=True),
                id="qt-run-buttons",
            ),
            id="qt-run-panel",
        )

    # ── Mount ────────────────────────────────────────────────────────────────

    def on_mount(self) -> None:
        self.query_one("#qt-run-panel").display = False
        self.query_one("#qt-results").display = False
        if self.tool_type != "recovery":
            self.query_one("#btn-qt-browse-files").display = False

        if self.tool_type == "disk":
            self._populate_disk_device_table()

        elif self.tool_type == "recovery":
            # Start in file mode — hide device widgets
            self.query_one("#qt-rec-dev-warning").display = False
            self.query_one("#qt-rec-device-table").display = False
            self.query_one("#btn-qt-refresh-rec").display = False
            # Pre-populate the device table while it is hidden so it is ready
            # when the user switches to block device mode. Populating after a
            # display toggle can miss the first render pass in some Textual versions.
            self._populate_rec_device_table()
            # Set initial tool description
            self._switch_recovery_tool("photorec")

    # ── Recovery source toggle ────────────────────────────────────────────────

    def _switch_recovery_source_mode(self, mode: str) -> None:
        """Toggle the recovery source between image file and block device."""
        self._recovery_source_mode = mode
        self._selected_source = None
        self.query_one("#qt-selected-source", Label).update("")
        self.query_one("#qt-setup-error", Label).update("")

        is_file = mode == "file"

        self.query_one("#qt-source-tree").display = is_file
        self.query_one("#qt-rec-dev-warning").display = not is_file
        self.query_one("#qt-rec-device-table").display = not is_file
        self.query_one("#btn-qt-refresh-rec").display = not is_file

        self.query_one("#btn-qt-src-file", Button).variant = "primary" if is_file else "default"
        self.query_one("#btn-qt-src-device", Button).variant = "primary" if not is_file else "default"

        if not is_file:
            self._populate_rec_device_table()

    def _switch_recovery_tool(self, tool: str) -> None:
        """Toggle between photorec and foremost for the recovery tool."""
        self._recovery_tool = tool
        descriptions = {
            "photorec": (
                "photorec: carves files by signature — works on any filesystem "
                "regardless of the original directory structure."
            ),
            "foremost": (
                "foremost: carves files by header/footer patterns — organises "
                "output into per-type directories (jpg/, pdf/, etc.)."
            ),
            "extundelete": (
                "extundelete: undeletes files from ext3/ext4 images using inode records — "
                "recovers original filenames and directory structure where the journal allows."
            ),
            "ntfsundelete": (
                "ntfsundelete: undeletes files from NTFS images using the Master File Table — "
                "recovers original filenames where the MFT entry is still intact."
            ),
        }
        self.query_one("#qt-tool-desc", Label).update(descriptions[tool])
        for t in ("photorec", "foremost", "extundelete", "ntfsundelete"):
            self.query_one(f"#btn-qt-tool-{t}", Button).variant = "primary" if t == tool else "default"

    # ── Device table population ───────────────────────────────────────────────

    def _populate_disk_device_table(self) -> None:
        """Populate the block device table for disk imaging mode."""
        from core.devices import list_block_devices

        include_loop = os.environ.get("IMAGO_INCLUDE_LOOP", "0") == "1"
        table = self.query_one("#qt-device-table", DataTable)
        table.clear(columns=True)
        table.add_columns("Device", "Size", "Type", "Model", "Serial", "FS", "Mounted")

        devices = list_block_devices(include_loop=include_loop)
        warning = self.query_one("#qt-dev-warning", Label)

        if not devices:
            warning.update("No block devices detected. May require elevated privileges.")
            return

        warning.update("")
        for dev in devices:
            table.add_row(
                dev.path, dev.size_human, dev.device_type,
                dev.model or "", dev.serial or "", dev.fstype or "",
                "Yes" if dev.is_mounted else "No",
                key=dev.path,
            )

    def _populate_rec_device_table(self) -> None:
        """Populate the block device table for recovery source mode."""
        from core.devices import list_block_devices

        include_loop = os.environ.get("IMAGO_INCLUDE_LOOP", "0") == "1"
        table = self.query_one("#qt-rec-device-table", DataTable)
        table.clear(columns=True)
        table.add_columns("Device", "Size", "Type", "Model", "Serial", "FS", "Mounted")

        devices = list_block_devices(include_loop=include_loop)
        warning = self.query_one("#qt-rec-dev-warning", Label)

        if not devices:
            warning.update("No block devices detected. May require elevated privileges.")
            return

        warning.update("")
        for dev in devices:
            table.add_row(
                dev.path, dev.size_human, dev.device_type,
                dev.model or "", dev.serial or "", dev.fstype or "",
                "Yes" if dev.is_mounted else "No",
                key=dev.path,
            )

    # ── Source events ─────────────────────────────────────────────────────────

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._selected_source = event.row_key.value

    def on_tree_node_highlighted(self, event: DirectoryTree.NodeHighlighted) -> None:
        """Update selected source label as the cursor moves (directory and file modes)."""
        if self.tool_type not in ("directory", "recovery"):
            return
        # In recovery device mode the tree is hidden — ignore tree events
        if self.tool_type == "recovery" and self._recovery_source_mode == "device":
            return
        node = event.node
        if node is not None and node.data is not None:
            path = str(node.data.path)
            self._selected_source = path
            self.query_one("#qt-selected-source", Label).update(path)

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected) -> None:
        """Confirm file selection for recovery file mode."""
        if self.tool_type != "recovery" or self._recovery_source_mode != "file":
            return
        path = str(event.path)
        self._selected_source = path
        self.query_one("#qt-selected-source", Label).update(path)

    def on_directory_tree_directory_selected(
        self, event: DirectoryTree.DirectorySelected
    ) -> None:
        """Confirm directory selection for directory acquisition mode."""
        if self.tool_type != "directory":
            return
        path = str(event.path)
        self._selected_source = path
        self.query_one("#qt-selected-source", Label).update(path)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "qt-filename" and self._selected_dest_dir:
            self._update_dest_preview()

    def _update_dest_preview(self) -> None:
        if self.tool_type == "recovery":
            return
        try:
            filename = self.query_one("#qt-filename", Input).value.strip()
            if filename and self._selected_dest_dir:
                preview = str(Path(self._selected_dest_dir) / filename)
                self.query_one("#qt-dest-preview", Label).update(f"Output: {preview}")
            else:
                self.query_one("#qt-dest-preview", Label).update("")
        except Exception:
            pass

    # ── Button handlers ───────────────────────────────────────────────────────

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-qt-src-file":
            self._switch_recovery_source_mode("file")
        elif bid == "btn-qt-src-device":
            self._switch_recovery_source_mode("device")
        elif bid == "btn-qt-tool-photorec":
            self._switch_recovery_tool("photorec")
        elif bid == "btn-qt-tool-foremost":
            self._switch_recovery_tool("foremost")
        elif bid == "btn-qt-tool-extundelete":
            self._switch_recovery_tool("extundelete")
        elif bid == "btn-qt-tool-ntfsundelete":
            self._switch_recovery_tool("ntfsundelete")
        elif bid == "btn-qt-refresh":
            self._populate_disk_device_table()
        elif bid == "btn-qt-refresh-rec":
            self._populate_rec_device_table()
        elif bid == "btn-qt-browse-dest":
            self._browse_dest()
        elif bid == "btn-qt-create-dir":
            self._create_dest_dir()
        elif bid == "btn-qt-start":
            self._start()
        elif bid == "btn-qt-back":
            self.action_go_back()
        elif bid == "btn-qt-cancel":
            self._cancel_event.set()
            self.query_one("#btn-qt-cancel", Button).disabled = True
            self.query_one("#qt-status", Label).update("Cancelling...")
        elif bid == "btn-qt-browse-files":
            self._open_file_browser()
        elif bid == "btn-qt-new":
            self.app.pop_screen()
        elif bid == "btn-qt-dashboard":
            self._go_to_dashboard()

    def _browse_dest(self) -> None:
        from screens.dir_picker import DirectoryPickerModal

        def on_picked(path: str | None) -> None:
            if path is None:
                return
            self._selected_dest_dir = path
            self.query_one("#qt-dest-dir-label", Label).update(path)
            self._update_dest_preview()

        self.app.push_screen(DirectoryPickerModal(), on_picked)

    def _create_dest_dir(self) -> None:
        from screens.dir_picker import CreateDirectoryModal

        if not self._selected_dest_dir:
            self.query_one("#qt-setup-error", Label).update(
                "Browse to a parent directory first, then create a subdirectory."
            )
            return

        def on_created(new_path: str | None) -> None:
            if new_path is None:
                return
            self._selected_dest_dir = new_path
            self.query_one("#qt-dest-dir-label", Label).update(new_path)
            self._update_dest_preview()
            self.query_one("#qt-setup-error", Label).update("")

        self.app.push_screen(CreateDirectoryModal(self._selected_dest_dir), on_created)

    def action_go_back(self) -> None:
        self.app.pop_screen()

    def _open_file_browser(self) -> None:
        if not self._recovery_output_dir:
            return
        from screens.recovery_browser import RecoveryBrowserScreen
        self.app.push_screen(
            RecoveryBrowserScreen(
                output_dir=self._recovery_output_dir,
                tool=self._recovery_tool,
            )
        )

    def _go_to_dashboard(self) -> None:
        from screens.dashboard import DashboardScreen
        while len(self.app.screen_stack) > 1 and not isinstance(
            self.app.screen, DashboardScreen
        ):
            self.app.pop_screen()

    # ── Validation and start ──────────────────────────────────────────────────

    def _start(self) -> None:
        error = self._validate()
        if error:
            self.query_one("#qt-setup-error", Label).update(error)
            return

        self.query_one("#qt-setup-panel").display = False
        self.query_one("#qt-run-panel").display = True
        self.query_one("#qt-log", RichLog).auto_scroll = False
        self._cancel_event.clear()
        self.run_worker(self._run_tool, thread=True)

    def _validate(self) -> str | None:
        """Return an error message if inputs are incomplete, or None if valid."""
        if not self._selected_source:
            return "Select a source before starting."

        if self.tool_type == "recovery":
            if not self._selected_dest_dir:
                return "Select an output directory before starting."
            # Only validate as a regular file when in file mode — block devices
            # are not regular files but photorec accepts them as valid input.
            if (
                self._recovery_source_mode == "file"
                and not Path(self._selected_source).is_file()
            ):
                return "Selected source is not a file. Navigate to a disk image file."
        else:
            if not self._selected_dest_dir:
                return "Select a destination directory before starting."
            filename = self.query_one("#qt-filename", Input).value.strip()
            if not filename:
                return "Enter a filename for the output file."

        return None

    # ── Workers ───────────────────────────────────────────────────────────────

    def _run_tool(self) -> None:
        if self.tool_type == "disk":
            self._run_disk()
        elif self.tool_type == "directory":
            self._run_directory()
        else:
            self._run_recovery()

    def _run_disk(self) -> None:
        from core.imaging import run_disk_image, DiskProgress

        filename = self.query_one("#qt-filename", Input).value.strip()
        destination = str(Path(self._selected_dest_dir) / filename)

        self.app.call_from_thread(
            self.query_one("#qt-status", Label).update,
            f"Running dc3dd: {self._selected_source} -> {destination}",
        )

        def on_progress(p: DiskProgress) -> None:
            self.app.call_from_thread(
                self.query_one("#qt-status", Label).update,
                f"{p.percent}%  {p.speed}  elapsed: {p.elapsed_s:.0f}s",
            )

        def on_log(level: str, msg: str) -> None:
            self.app.call_from_thread(self._append_log, msg)

        result = run_disk_image(
            source=self._selected_source,
            destination=destination,
            on_progress=on_progress,
            on_log=on_log,
            cancel_event=self._cancel_event,
        )

        def finish() -> None:
            if result.cancelled:
                self.query_one("#qt-status", Label).update("[dim]Cancelled.[/dim]")
            elif result.success:
                self.query_one("#qt-status", Label).update("[green]Disk image complete.[/green]")
                self._set_results([
                    ("MD5:", result.md5 or "N/A"),
                    ("SHA-256:", result.sha256 or "N/A"),
                    ("Bytes:", f"{result.bytes_copied:,}" if result.bytes_copied else "N/A"),
                ])
            else:
                self.query_one("#qt-status", Label).update(f"[red]Failed:[/red] {result.error}")
            self._on_run_complete()

        self.app.call_from_thread(finish)

    def _run_directory(self) -> None:
        from core.directory import run_directory_acquisition, DirectoryProgress

        filename = self.query_one("#qt-filename", Input).value.strip()
        destination = str(Path(self._selected_dest_dir) / filename)

        self.app.call_from_thread(
            self.query_one("#qt-status", Label).update,
            f"Running mksquashfs: {self._selected_source} -> {destination}",
        )

        def on_progress(p: DirectoryProgress) -> None:
            self.app.call_from_thread(
                self.query_one("#qt-status", Label).update,
                f"{p.percent}%  ({p.files_processed}/{p.files_total} files)",
            )

        def on_log(level: str, msg: str) -> None:
            self.app.call_from_thread(self._append_log, msg)

        result = run_directory_acquisition(
            source=self._selected_source,
            destination=destination,
            on_progress=on_progress,
            on_log=on_log,
            cancel_event=self._cancel_event,
        )

        def finish() -> None:
            if result.cancelled:
                self.query_one("#qt-status", Label).update("[dim]Cancelled.[/dim]")
            elif result.success:
                self.query_one("#qt-status", Label).update("[green]Directory acquisition complete.[/green]")
                self._set_results([
                    ("MD5:", result.image_md5 or "N/A"),
                    ("SHA-256:", result.image_sha256 or "N/A"),
                    ("Files:", str(result.file_count)),
                ])
            else:
                self.query_one("#qt-status", Label).update(f"[red]Failed:[/red] {result.error}")
            self._on_run_complete()

        self.app.call_from_thread(finish)

    def _run_recovery(self) -> None:
        from core.recovery import run_photorec, run_foremost, run_extundelete, run_ntfsundelete

        output_dir = str(Path(self._selected_dest_dir) / f"{self._recovery_tool}_recovery")
        _run_fns = {
            "photorec": run_photorec,
            "foremost": run_foremost,
            "extundelete": run_extundelete,
            "ntfsundelete": run_ntfsundelete,
        }
        run_fn = _run_fns[self._recovery_tool]

        self.app.call_from_thread(
            self.query_one("#qt-status", Label).update,
            f"Running {self._recovery_tool} on {self._selected_source} ...",
        )

        def on_log(level: str, msg: str) -> None:
            self.app.call_from_thread(self._append_log, msg)

        result = run_fn(
            image_path=self._selected_source,
            output_dir=output_dir,
            on_log=on_log,
            cancel_event=self._cancel_event,
        )

        def finish() -> None:
            if result.cancelled:
                self.query_one("#qt-status", Label).update("[dim]Cancelled.[/dim]")
            elif result.success:
                self.query_one("#qt-status", Label).update(
                    f"[green]Recovery complete[/green] — {result.file_count} files recovered."
                )
                self._set_results([
                    ("Files:", str(result.file_count)),
                    ("Output:", result.output_directory or output_dir),
                ])
                self._recovery_output_dir = result.output_directory or output_dir
                self.query_one("#btn-qt-browse-files", Button).disabled = False
            else:
                self.query_one("#qt-status", Label).update(
                    f"[red]Failed:[/red] {result.error}"
                )
            self._on_run_complete()

        self.app.call_from_thread(finish)

    # ── UI helpers ────────────────────────────────────────────────────────────

    def _append_log(self, msg: str) -> None:
        log = self.query_one("#qt-log", RichLog)
        at_bottom = log.scroll_y >= log.max_scroll_y
        log.write(msg)
        if at_bottom:
            log.scroll_end(animate=False)

    def _set_results(self, rows: list[tuple[str, str]]) -> None:
        self.query_one("#qt-results").display = True
        for i, (key, val) in enumerate(rows[:3], start=1):
            self.query_one(f"#qt-r{i}-k", Label).update(key)
            self.query_one(f"#qt-r{i}-v", Label).update(val)

    def _on_run_complete(self) -> None:
        self.query_one("#btn-qt-cancel", Button).disabled = True
        self.query_one("#btn-qt-new", Button).disabled = False
        self.query_one("#btn-qt-dashboard", Button).disabled = False
