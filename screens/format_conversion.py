"""
Image format conversion screen.

Converts between forensic image formats in Quick Tools mode without any
database writes. Supported conversions:

  Raw (.img/.dd/.raw/.bin)  -->  EWF (.E01)   via ewfacquire
  Raw                       -->  AFF4 (.aff4)  via aff4imager
  EWF (.E01)                -->  Raw (.raw)    via ewfexport
  AFF4 (.aff4)              -->  Raw (.img)    via aff4imager -e

The source format is auto-detected from the file extension. Only valid
target formats are enabled based on the detected source format.
"""

from pathlib import Path
from threading import Event
from typing import Optional

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import (
    Button,
    DirectoryTree,
    Footer,
    Header,
    Input,
    Label,
    ProgressBar,
    RichLog,
)
from textual.containers import Horizontal, Vertical

from core.prefs import real_home
from core.conversion import detect_format


_TARGET_EXTENSIONS = {
    "raw": ".raw",
    "ewf": ".E01",
    "aff4": ".aff4",
}

# aff4imager -e writes to the path given by -o directly, so .img is used.
_AFF4_TO_RAW_EXT = ".img"

_FORMAT_DISPLAY = {
    "raw": "Raw image (.img / .dd / .raw / .bin)",
    "ewf": "Expert Witness Format (.E01)",
    "aff4": "Advanced Forensic Format (.aff4)",
}


class FormatConversionScreen(Screen):
    """Format conversion screen — converts between Raw, EWF, and AFF4 image formats."""

    BINDINGS = [("escape", "action_go_back", "Back")]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._selected_source: Optional[str] = None
        self._source_format: Optional[str] = None
        self._target_format: Optional[str] = None
        self._selected_dest_dir: Optional[str] = None
        self._cancel_event = Event()

    # ── Compose ───────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        yield Header()
        yield from self._compose_setup()
        yield from self._compose_run()
        yield Footer()

    def _compose_setup(self) -> ComposeResult:
        yield Vertical(
            Label("Quick Tools — Format Conversion", id="fc-heading"),
            Label("Source Image", classes="section-label"),
            Label(
                "Navigate to and select the image file to convert.",
                classes="meta",
            ),
            Label("", id="fc-selected-source", classes="selected-path-label"),
            DirectoryTree(str(real_home()), id="fc-source-tree"),
            Label("", id="fc-detected-fmt", classes="meta"),
            Label("Target Format", classes="section-label"),
            Horizontal(
                Button("Raw (.raw)", id="btn-fc-to-raw", disabled=True),
                Button("EWF (.E01)", id="btn-fc-to-ewf", disabled=True),
                Button("AFF4 (.aff4)", id="btn-fc-to-aff4", disabled=True),
                id="fc-target-row",
            ),
            Label("Output Directory", classes="section-label"),
            Horizontal(
                Button("Browse", id="btn-fc-browse-dest", classes="btn-inline"),
                Button("Create Dir", id="btn-fc-create-dir", classes="btn-inline"),
                Label("No directory selected", id="fc-dest-dir-label", classes="meta"),
                id="fc-dest-dir-row",
            ),
            Label("Filename (without extension)", classes="field-label"),
            Input(placeholder="output", id="fc-filename"),
            Label("", id="fc-preview", classes="preview-label"),
            Label("", id="fc-setup-error", classes="error-msg"),
            Horizontal(
                Button("Convert", variant="primary", id="btn-fc-start"),
                Button("Back", id="btn-fc-back"),
                id="fc-setup-buttons",
            ),
            id="fc-setup-panel",
        )

    def _compose_run(self) -> ComposeResult:
        yield Vertical(
            Label("", id="fc-run-status"),
            ProgressBar(id="fc-progress", total=100, show_eta=False),
            Horizontal(
                Label("Speed:", classes="label"),
                Label("--", id="fc-speed"),
                Label("  Elapsed:", classes="label"),
                Label("--", id="fc-elapsed"),
                id="fc-stats-row",
            ),
            RichLog(id="fc-log", wrap=True, highlight=False, markup=False),
            Horizontal(
                Button("Cancel", variant="error", id="btn-fc-cancel"),
                Button("New Conversion", id="btn-fc-new", disabled=True),
                Button("Dashboard", id="btn-fc-dashboard", disabled=True),
                id="fc-run-buttons",
            ),
            id="fc-run-panel",
        )

    # ── Mount ─────────────────────────────────────────────────────────────────

    def on_mount(self) -> None:
        self.query_one("#fc-run-panel").display = False

    # ── Source selection ──────────────────────────────────────────────────────

    def on_tree_node_highlighted(self, event: DirectoryTree.NodeHighlighted) -> None:
        """Preview the source format as the cursor moves over files."""
        node = event.node
        if node is None or node.data is None:
            return
        path = str(node.data.path)
        if Path(path).is_file():
            self._update_source_selection(path)

    def on_directory_tree_file_selected(
        self, event: DirectoryTree.FileSelected
    ) -> None:
        """Confirm source file selection on Enter or click."""
        self._update_source_selection(str(event.path))

    def _update_source_selection(self, path: str) -> None:
        self._selected_source = path
        self._source_format = detect_format(path)
        self.query_one("#fc-selected-source", Label).update(path)

        if self._source_format:
            fmt_display = _FORMAT_DISPLAY[self._source_format]
            self.query_one("#fc-detected-fmt", Label).update(
                f"Detected Format: {fmt_display}"
            )
        else:
            self.query_one("#fc-detected-fmt", Label).update(
                "Detected Format: not recognised — select a .img, .dd, .raw, .bin, .E01, or .aff4 file"
            )

        self._update_target_buttons()
        self._update_preview()

    def _update_target_buttons(self) -> None:
        """Enable only the valid target formats for the current source format."""
        fmt = self._source_format
        can_raw = fmt in ("ewf", "aff4")
        can_ewf = fmt == "raw"
        can_aff4 = fmt == "raw"

        self.query_one("#btn-fc-to-raw", Button).disabled = not can_raw
        self.query_one("#btn-fc-to-ewf", Button).disabled = not can_ewf
        self.query_one("#btn-fc-to-aff4", Button).disabled = not can_aff4

        # Clear selected target if it is no longer valid for the new source.
        if self._target_format and not self._is_target_valid():
            self._target_format = None
            for btn_id in ("btn-fc-to-raw", "btn-fc-to-ewf", "btn-fc-to-aff4"):
                self.query_one(f"#{btn_id}", Button).variant = "default"

    def _is_target_valid(self) -> bool:
        if self._target_format == "raw":
            return self._source_format in ("ewf", "aff4")
        if self._target_format in ("ewf", "aff4"):
            return self._source_format == "raw"
        return False

    def _select_target(self, fmt: str) -> None:
        self._target_format = fmt
        for f, btn_id in (
            ("raw", "btn-fc-to-raw"),
            ("ewf", "btn-fc-to-ewf"),
            ("aff4", "btn-fc-to-aff4"),
        ):
            self.query_one(f"#{btn_id}", Button).variant = (
                "primary" if f == fmt else "default"
            )
        self._update_preview()

    # ── Form events ───────────────────────────────────────────────────────────

    def on_input_changed(self, _event: Input.Changed) -> None:
        self._update_preview()

    def _get_target_ext(self) -> str:
        if self._target_format == "raw" and self._source_format == "aff4":
            return _AFF4_TO_RAW_EXT
        return _TARGET_EXTENSIONS.get(self._target_format or "", "")

    def _update_preview(self) -> None:
        try:
            filename = self.query_one("#fc-filename", Input).value.strip()
            preview = self.query_one("#fc-preview", Label)
            ext = self._get_target_ext()
            if filename and self._selected_dest_dir and ext:
                full = str(Path(self._selected_dest_dir) / f"{filename}{ext}")
                preview.update(f"Output: {full}")
            else:
                preview.update("")
        except Exception:
            pass

    # ── Button handlers ───────────────────────────────────────────────────────

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-fc-to-raw":
            self._select_target("raw")
        elif bid == "btn-fc-to-ewf":
            self._select_target("ewf")
        elif bid == "btn-fc-to-aff4":
            self._select_target("aff4")
        elif bid == "btn-fc-browse-dest":
            self._browse_dest()
        elif bid == "btn-fc-create-dir":
            self._create_dest_dir()
        elif bid == "btn-fc-start":
            self._start()
        elif bid == "btn-fc-back":
            self.action_go_back()
        elif bid == "btn-fc-cancel":
            self._cancel_event.set()
            self.query_one("#btn-fc-cancel", Button).disabled = True
            self.query_one("#fc-run-status", Label).update(
                "[yellow]Cancelling — waiting for subprocess to terminate...[/yellow]"
            )
        elif bid == "btn-fc-new":
            self.app.pop_screen()
        elif bid == "btn-fc-dashboard":
            self._go_to_dashboard()

    def _browse_dest(self) -> None:
        from screens.dir_picker import DirectoryPickerModal

        def on_picked(path: Optional[str]) -> None:
            if path is None:
                return
            self._selected_dest_dir = path
            self.query_one("#fc-dest-dir-label", Label).update(path)
            self._update_preview()

        self.app.push_screen(DirectoryPickerModal(), on_picked)

    def _create_dest_dir(self) -> None:
        from screens.dir_picker import CreateDirectoryModal

        parent = self._selected_dest_dir or str(real_home())

        def on_created(path: Optional[str]) -> None:
            if path is None:
                return
            self._selected_dest_dir = path
            self.query_one("#fc-dest-dir-label", Label).update(path)
            self._update_preview()
            self.query_one("#fc-setup-error", Label).update("")

        self.app.push_screen(CreateDirectoryModal(parent), on_created)

    def _go_to_dashboard(self) -> None:
        from screens.dashboard import DashboardScreen

        while len(self.app.screen_stack) > 1 and not isinstance(
            self.app.screen, DashboardScreen
        ):
            self.app.pop_screen()

    def action_go_back(self) -> None:
        self.app.pop_screen()

    # ── Validation and start ──────────────────────────────────────────────────

    def _validate(self) -> Optional[str]:
        if not self._selected_source:
            return "Select a source image file."
        if not Path(self._selected_source).is_file():
            return "Selected source is not a file."
        if not self._source_format:
            return "Source format not recognised. Select a .img, .dd, .raw, .bin, .E01, or .aff4 file."
        if not self._target_format:
            return "Select a target format."
        if not self._is_target_valid():
            return f"Cannot convert {self._source_format.upper()} to {self._target_format.upper()}."
        if not self._selected_dest_dir:
            return "Select an output directory."
        filename = self.query_one("#fc-filename", Input).value.strip()
        if not filename:
            return "Enter a filename for the output file."
        ext = self._get_target_ext()
        full = Path(self._selected_dest_dir) / f"{filename}{ext}"
        if full.exists():
            return f"Output file already exists: {full}"
        return None

    def _start(self) -> None:
        error = self._validate()
        if error:
            self.query_one("#fc-setup-error", Label).update(error)
            return

        filename = self.query_one("#fc-filename", Input).value.strip()
        ext = self._get_target_ext()
        dest_path = str(Path(self._selected_dest_dir) / f"{filename}{ext}")

        try:
            Path(self._selected_dest_dir).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.query_one("#fc-setup-error", Label).update(
                f"Cannot create output directory: {exc}"
            )
            return

        self.query_one("#fc-setup-panel").display = False
        self.query_one("#fc-run-panel").display = True
        self.query_one("#fc-log", RichLog).auto_scroll = False
        self._cancel_event.clear()
        self.run_worker(
            lambda: self._run_conversion(dest_path),
            thread=True,
        )

    # ── Worker ────────────────────────────────────────────────────────────────

    def _run_conversion(self, dest_path: str) -> None:
        from core.conversion import (
            run_raw_to_ewf,
            run_raw_to_aff4,
            run_ewf_to_raw,
            run_aff4_to_raw,
        )
        from core.imaging import DiskProgress

        def on_progress(p: DiskProgress) -> None:
            self.app.call_from_thread(self._update_progress, p)

        def on_log(level: str, msg: str) -> None:
            self.app.call_from_thread(self._append_log, msg)

        conversion_map = {
            ("raw", "ewf"): run_raw_to_ewf,
            ("raw", "aff4"): run_raw_to_aff4,
            ("ewf", "raw"): run_ewf_to_raw,
            ("aff4", "raw"): run_aff4_to_raw,
        }

        run_fn = conversion_map[(self._source_format, self._target_format)]

        src_label = _FORMAT_DISPLAY[self._source_format]
        tgt_label = _FORMAT_DISPLAY[self._target_format]
        self.app.call_from_thread(
            self.query_one("#fc-run-status", Label).update,
            f"Converting {src_label} to {tgt_label}...",
        )

        result = run_fn(
            source=self._selected_source,
            destination=dest_path,
            on_progress=on_progress,
            on_log=on_log,
            cancel_event=self._cancel_event,
        )

        self.app.call_from_thread(self._conversion_done, result)

    # ── UI updates (main thread) ──────────────────────────────────────────────

    def _update_progress(self, p) -> None:
        self.query_one("#fc-progress", ProgressBar).progress = p.percent
        self.query_one("#fc-speed", Label).update(p.speed)
        self.query_one("#fc-elapsed", Label).update(f"{p.elapsed_s:.0f}s")

    def _append_log(self, msg: str) -> None:
        log = self.query_one("#fc-log", RichLog)
        at_bottom = log.scroll_y >= log.max_scroll_y
        log.write(msg)
        if at_bottom:
            log.scroll_end(animate=False)

    def _conversion_done(self, result) -> None:
        cancel_btn = self.query_one("#btn-fc-cancel", Button)

        if result.cancelled:
            self.query_one("#fc-run-status", Label).update(
                "[yellow]Conversion cancelled. Partial output has been left in place.[/yellow]"
            )
            cancel_btn.label = "Close"
            cancel_btn.disabled = False

        elif result.success:
            self.query_one("#fc-run-status", Label).update(
                "[green]Conversion complete.[/green]"
            )
            self.query_one("#fc-progress", ProgressBar).progress = 100
            if result.output_path:
                self._append_log(f"Output:  {result.output_path}")
            if result.md5:
                self._append_log(f"MD5:     {result.md5}")
            if result.sha256:
                self._append_log(f"SHA-256: {result.sha256}")
            cancel_btn.display = False
            self.query_one("#btn-fc-new", Button).disabled = False
            self.query_one("#btn-fc-dashboard", Button).disabled = False

        else:
            self.query_one("#fc-run-status", Label).update(
                f"[red]CONVERSION FAILED: {result.error or 'Unknown error'}[/red]"
            )
            cancel_btn.label = "Close"
            cancel_btn.disabled = False
