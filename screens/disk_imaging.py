"""
Unified disk imaging screen.

Handles source device selection, format choice, destination configuration,
and acquisition progress in a single screen. Used by both the case-linked
acquisition flow (New Acquisition) and Quick Tools — Disk Imaging.

Case mode  (case_id provided): creates an Evidence record in the database,
persists the acquisition log, and navigates to the completion screen when done.

Quick mode (case_id=None): runs without any database writes and shows the
result inline with New Run / Dashboard buttons at the end.
"""

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from typing import Optional

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    ProgressBar,
    RadioButton,
    RadioSet,
    RichLog,
)
from textual.containers import Horizontal, Vertical

from core.prefs import real_home


_FORMAT_EXTENSIONS = {
    "disk": ".img",
    "disk_ewf": ".E01",
    "disk_aff4": ".aff4",
}

_FORMAT_TOOLS = {
    "disk": "dc3dd",
    "disk_ewf": "ewfacquire",
    "disk_aff4": "aff4imager",
}

_INCLUDE_LOOP = os.environ.get("IMAGO_INCLUDE_LOOP", "0") == "1"


class DiskImagingScreen(Screen):
    """
    Source selection, format choice, destination, and acquisition progress
    for disk imaging — shared between case-linked and quick-mode workflows.
    """

    BINDINGS = [("escape", "action_go_back", "Back")]

    def __init__(self, case_id: Optional[int] = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.case_id = case_id  # None = quick mode; int = case mode
        self._evidence_id: Optional[int] = None
        self._selected_source: Optional[str] = None
        self._selected_dest_dir: Optional[str] = None
        self._cancel_event = Event()

    @property
    def _case_mode(self) -> bool:
        return self.case_id is not None

    # ── Compose ───────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        yield Header()
        yield from self._compose_setup()
        yield from self._compose_run()
        yield Footer()

    def _compose_setup(self) -> ComposeResult:
        title = "Disk Imaging" if not self._case_mode else self._get_case_label()

        setup_widgets = [
            Label(title, id="di-heading"),
            Label("Source Device", classes="section-label"),
            Label(
                "Select the block device to image. Use a write-blocker where possible.",
                classes="meta",
            ),
            Label("", id="di-dev-warning", classes="warning-msg"),
            DataTable(id="di-device-table", cursor_type="row"),
            Button("Refresh Devices", id="btn-di-refresh", classes="btn-secondary"),
            Label("Image Format", classes="field-label"),
            RadioSet(
                RadioButton("Raw Image (.img) — dc3dd", value=True),
                RadioButton("Expert Witness Format (.E01) — ewfacquire"),
                RadioButton("Advanced Forensic Format (.aff4) — aff4imager"),
                id="di-format-radio",
            ),
            Checkbox("Split image into segments", id="di-split-enable"),
            Input(
                placeholder="Segment size (e.g. 2G or 500M)",
                id="di-split-size",
                disabled=True,
            ),
            Label("Output Directory", classes="section-label"),
            Horizontal(
                Button("Browse", id="btn-di-browse-dest", classes="btn-inline"),
                Button("Create Dir", id="btn-di-create-dir", classes="btn-inline"),
                Label("No directory selected", id="di-dest-dir-label", classes="meta"),
                id="di-dest-dir-row",
            ),
        ]

        if self._case_mode:
            setup_widgets += [
                Label("Evidence Label", classes="field-label"),
                Input(placeholder="e.g. Suspect USB Drive", id="di-evidence-label"),
            ]

        setup_widgets += [
            Label("Filename (without extension)", classes="field-label"),
            Input(
                placeholder="evidence_001" if self._case_mode else "output",
                id="di-filename",
            ),
            Label("", id="di-preview", classes="preview-label"),
            Label("", id="di-setup-error", classes="error-msg"),
            Label(
                "Ensure output is on a separate drive from the source.",
                classes="warning-msg",
            ),
            Horizontal(
                Button("Start", variant="primary", id="btn-di-start"),
                Button("Back", id="btn-di-back"),
                id="di-setup-buttons",
            ),
        ]

        yield Vertical(*setup_widgets, id="di-setup-panel")

    def _compose_run(self) -> ComposeResult:
        run_buttons = [
            Button("Cancel", variant="error", id="btn-di-cancel"),
        ]
        if not self._case_mode:
            run_buttons += [
                Button("New Run", id="btn-di-new", disabled=True),
                Button("Dashboard", id="btn-di-dashboard", disabled=True),
            ]

        yield Vertical(
            Label("", id="di-run-status"),
            ProgressBar(id="di-progress", total=100, show_eta=False),
            Horizontal(
                Label("Speed:", classes="label"),
                Label("--", id="di-speed"),
                Label("  Elapsed:", classes="label"),
                Label("--", id="di-elapsed"),
                id="di-stats-row",
            ),
            RichLog(id="di-log", wrap=True, highlight=False, markup=False),
            Horizontal(*run_buttons, id="di-run-buttons"),
            id="di-run-panel",
        )

    # ── Mount ─────────────────────────────────────────────────────────────────

    def on_mount(self) -> None:
        self.query_one("#di-run-panel").display = False
        self._populate_device_table()

    # ── Device table ──────────────────────────────────────────────────────────

    def _populate_device_table(self) -> None:
        from core.devices import list_block_devices

        table = self.query_one("#di-device-table", DataTable)
        table.clear(columns=True)
        table.add_columns("Device", "Size", "Type", "Model", "Serial", "FS", "Mounted")

        devices = list_block_devices(include_loop=_INCLUDE_LOOP)
        warning = self.query_one("#di-dev-warning", Label)

        if not devices:
            warning.update(
                "No block devices detected. Imaging requires elevated privileges."
            )
            return

        warning.update("")
        for dev in devices:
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

    # ── Source events ─────────────────────────────────────────────────────────

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is not None:
            self._selected_source = event.row_key.value

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._selected_source = event.row_key.value

    # ── Form events ───────────────────────────────────────────────────────────

    def on_input_changed(self, _event: Input.Changed) -> None:
        self._update_preview()

    def on_radio_set_changed(self, _event: RadioSet.Changed) -> None:
        fmt = self._get_disk_format()
        # AFF4 is a single container — splitting is not applicable.
        split_visible = fmt != "disk_aff4"
        self.query_one("#di-split-enable").display = split_visible
        self.query_one("#di-split-size").display = split_visible
        self._update_preview()

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        if event.checkbox.id == "di-split-enable":
            self.query_one("#di-split-size", Input).disabled = not event.value

    def _get_disk_format(self) -> str:
        try:
            idx = self.query_one("#di-format-radio", RadioSet).pressed_index
            return ("disk", "disk_ewf", "disk_aff4")[idx]
        except Exception:
            return "disk"

    def _get_split_size(self) -> Optional[str]:
        """Return the segment size string if splitting is enabled, or None."""
        if self._get_disk_format() == "disk_aff4":
            return None
        try:
            if not self.query_one("#di-split-enable", Checkbox).value:
                return None
            val = self.query_one("#di-split-size", Input).value.strip()
            return val or None
        except Exception:
            return None

    def _update_preview(self) -> None:
        try:
            filename = self.query_one("#di-filename", Input).value.strip()
            fmt = self._get_disk_format()
            ext = _FORMAT_EXTENSIONS[fmt]
            preview = self.query_one("#di-preview", Label)
            if filename and self._selected_dest_dir:
                full = str(Path(self._selected_dest_dir) / f"{filename}{ext}")
                preview.update(f"Output: {full}")
            elif filename:
                preview.update(f"Output file: {filename}{ext}")
            else:
                preview.update("")
        except Exception:
            pass

    # ── Button events ─────────────────────────────────────────────────────────

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-di-refresh":
            self._populate_device_table()
        elif bid == "btn-di-browse-dest":
            self._browse_dest()
        elif bid == "btn-di-create-dir":
            self._create_dest_dir()
        elif bid == "btn-di-start":
            self._start()
        elif bid == "btn-di-back":
            self.action_go_back()
        elif bid == "btn-di-cancel":
            self._cancel()
        elif bid == "btn-di-new":
            self.app.pop_screen()
        elif bid == "btn-di-dashboard":
            self._go_to_dashboard()

    def _browse_dest(self) -> None:
        from screens.dir_picker import DirectoryPickerModal

        def on_picked(path: Optional[str]) -> None:
            if path is None:
                return
            self._selected_dest_dir = path
            self.query_one("#di-dest-dir-label", Label).update(path)
            self._update_preview()

        self.app.push_screen(DirectoryPickerModal(), on_picked)

    def _create_dest_dir(self) -> None:
        from screens.dir_picker import CreateDirectoryModal

        parent = self._selected_dest_dir or str(real_home())

        def on_created(path: Optional[str]) -> None:
            if path is None:
                return
            self._selected_dest_dir = path
            self.query_one("#di-dest-dir-label", Label).update(path)
            self._update_preview()
            self.query_one("#di-setup-error", Label).update("")

        self.app.push_screen(CreateDirectoryModal(parent), on_created)

    def _cancel(self) -> None:
        label = str(self.query_one("#btn-di-cancel", Button).label)
        if label == "Cancel":
            self._cancel_event.set()
            self.query_one("#di-run-status", Label).update(
                "[yellow]Cancelling — waiting for subprocess to terminate...[/yellow]"
            )
            self.query_one("#btn-di-cancel", Button).disabled = True
        else:
            self.app.pop_screen()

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
            return "Select a source device from the table."
        if not self._selected_dest_dir:
            return "Select an output directory."
        if self._case_mode:
            label = self.query_one("#di-evidence-label", Input).value.strip()
            if not label:
                return "Evidence label is required."
        filename = self.query_one("#di-filename", Input).value.strip()
        if not filename:
            return "Enter a filename for the output file."
        fmt = self._get_disk_format()
        ext = _FORMAT_EXTENSIONS[fmt]
        full = Path(self._selected_dest_dir) / f"{filename}{ext}"
        if full.exists():
            return f"Output file already exists: {full}"
        split_size = self._get_split_size()
        if split_size is not None and not re.fullmatch(r"\d+[MmGgTt]", split_size):
            return "Segment size must be a number followed by M, G, or T (e.g. 2G, 500M, 1T)."
        return None

    def _start(self) -> None:
        error = self._validate()
        if error:
            self.query_one("#di-setup-error", Label).update(error)
            return

        fmt = self._get_disk_format()
        ext = _FORMAT_EXTENSIONS[fmt]
        filename = self.query_one("#di-filename", Input).value.strip()
        dest_path = str(Path(self._selected_dest_dir) / f"{filename}{ext}")

        # Create the output directory if it does not already exist.
        try:
            Path(self._selected_dest_dir).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.query_one("#di-setup-error", Label).update(
                f"Cannot create output directory: {exc}"
            )
            return

        if self._case_mode:
            label = self.query_one("#di-evidence-label", Input).value.strip()
            self._create_evidence_record(label, fmt, dest_path)

        split_size = self._get_split_size()
        self.query_one("#di-setup-panel").display = False
        self.query_one("#di-run-panel").display = True
        self.query_one("#di-log", RichLog).auto_scroll = False
        self._cancel_event.clear()
        self.run_worker(
            lambda: self._run_imaging(dest_path, fmt, split_size),
            thread=True,
        )

    def _create_evidence_record(
        self, label: str, source_type: str, dest_path: str
    ) -> None:
        from core.database import get_session
        from core.models import Evidence

        with get_session() as session:
            ev = Evidence(
                case_id=self.case_id,
                label=label,
                source_path=self._selected_source,
                source_type=source_type,
                destination_path=dest_path,
                status="running",
                started_at=datetime.now(timezone.utc),
            )
            session.add(ev)
            session.commit()
            session.refresh(ev)
            self._evidence_id = ev.id

    # ── Worker ────────────────────────────────────────────────────────────────

    def _run_imaging(
        self, dest_path: str, fmt: str, split_size: Optional[str] = None
    ) -> None:
        from core.imaging import (
            run_disk_image,
            run_disk_image_ewf,
            run_disk_image_aff4,
            DiskProgress,
        )

        def on_progress(p: DiskProgress) -> None:
            self.app.call_from_thread(self._update_progress, p)

        def on_log(level: str, msg: str) -> None:
            if self._case_mode and self._evidence_id is not None:
                self._persist_log(level, msg)
            self.app.call_from_thread(self._append_log, msg)

        if fmt == "disk":
            result = run_disk_image(
                source=self._selected_source,
                destination=dest_path,
                on_progress=on_progress,
                on_log=on_log,
                cancel_event=self._cancel_event,
                split_size=split_size,
            )
        elif fmt == "disk_ewf":
            result = run_disk_image_ewf(
                source=self._selected_source,
                destination=dest_path,
                on_progress=on_progress,
                on_log=on_log,
                cancel_event=self._cancel_event,
                split_size=split_size,
            )
        else:
            result = run_disk_image_aff4(
                source=self._selected_source,
                destination=dest_path,
                on_progress=on_progress,
                on_log=on_log,
                cancel_event=self._cancel_event,
            )

        self.app.call_from_thread(self._imaging_done, result, fmt)

    def _persist_log(self, level: str, msg: str) -> None:
        from core.database import get_session
        from core.models import AcquisitionLog

        try:
            with get_session() as session:
                session.add(
                    AcquisitionLog(
                        evidence_id=self._evidence_id,
                        level=level,
                        message=msg,
                    )
                )
                session.commit()
        except Exception:
            pass

    # ── UI updates (main thread) ──────────────────────────────────────────────

    def _update_progress(self, p) -> None:
        self.query_one("#di-progress", ProgressBar).progress = p.percent
        self.query_one("#di-speed", Label).update(p.speed)
        self.query_one("#di-elapsed", Label).update(f"{p.elapsed_s:.0f}s")

    def _append_log(self, msg: str) -> None:
        log = self.query_one("#di-log", RichLog)
        at_bottom = log.scroll_y >= log.max_scroll_y
        log.write(msg)
        if at_bottom:
            log.scroll_end(animate=False)

    def _imaging_done(self, result, fmt: str) -> None:
        cancel_btn = self.query_one("#btn-di-cancel", Button)

        if self._case_mode and self._evidence_id is not None:
            self._finalise_evidence_record(result)

        if result.cancelled:
            self.query_one("#di-run-status", Label).update(
                "[yellow]Acquisition cancelled. Partial output has been left in place.[/yellow]"
            )
            cancel_btn.label = "Close"
            cancel_btn.disabled = False

        elif result.success:
            if self._case_mode:
                from screens.complete import CompleteScreen

                self.app.push_screen(CompleteScreen(evidence_id=self._evidence_id))
            else:
                self.query_one("#di-run-status", Label).update(
                    "[green]Disk image complete.[/green]"
                )
                self.query_one("#di-progress", ProgressBar).progress = 100
                self._append_log(f"MD5:     {result.md5 or 'N/A'}")
                self._append_log(f"SHA-256: {result.sha256 or 'N/A'}")
                self._append_log(
                    f"Bytes:   {result.bytes_copied:,}"
                    if result.bytes_copied
                    else "Bytes: N/A"
                )
                cancel_btn.display = False
                if not self._case_mode:
                    self.query_one("#btn-di-new", Button).disabled = False
                    self.query_one("#btn-di-dashboard", Button).disabled = False

        else:
            self.query_one("#di-run-status", Label).update(
                f"[red]ACQUISITION FAILED: {result.error or 'Unknown error'}[/red]"
            )
            cancel_btn.label = "Close"
            cancel_btn.disabled = False

    def _finalise_evidence_record(self, result) -> None:
        from core.database import get_session
        from core.models import Evidence

        try:
            with get_session() as session:
                ev = session.get(Evidence, self._evidence_id)
                if ev:
                    ev.completed_at = datetime.now(timezone.utc)
                    ev.md5_hash = result.md5
                    ev.sha256_hash = result.sha256
                    ev.bytes_copied = result.bytes_copied
                    if result.cancelled:
                        ev.status = "cancelled"
                    elif result.success:
                        ev.status = "complete"
                    else:
                        ev.status = "failed"
                        ev.error_message = result.error
                    session.add(ev)
                    session.commit()
        except Exception:
            pass

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _get_case_label(self) -> str:
        from core.database import get_session
        from core.models import Case

        try:
            with get_session() as session:
                case = session.get(Case, self.case_id)
                if case:
                    return f"Disk Imaging  —  {case.case_number}  |  {case.examiner}"
        except Exception:
            pass
        return "Disk Imaging"
