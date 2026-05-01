"""
Acquisition progress screen.

Runs the imaging subprocess in a background thread and updates the UI
via app.call_from_thread(). This is the bridge between core/ and the TUI —
core functions receive plain Python callbacks, and this screen routes
those callbacks safely onto the Textual main thread.
"""

from datetime import datetime, timezone
from threading import Event, Thread
from typing import Optional

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Label, ProgressBar, RichLog
from textual.containers import Horizontal, Vertical


class AcquireScreen(Screen):
    """Live acquisition progress display with cancel support."""

    # Escape is disabled during acquisition to prevent accidental navigation
    BINDINGS = []

    def __init__(
        self,
        evidence_id: int,
        source_path: str,
        dest_path: str,
        source_type: str,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.evidence_id = evidence_id
        self.source_path = source_path
        self.dest_path = dest_path
        self.source_type = source_type
        self._cancel_event = Event()
        self._thread: Optional[Thread] = None

    def compose(self) -> ComposeResult:
        yield Header()
        yield Vertical(
            Label("Acquisition in Progress", id="acq-heading"),
            Horizontal(
                Label("Source:", classes="label"),
                Label(self.source_path, id="lbl-source"),
            ),
            Horizontal(
                Label("Destination:", classes="label"),
                Label(self.dest_path, id="lbl-dest"),
            ),
            Label("", classes="spacer"),
            ProgressBar(id="progress", total=100, show_eta=False),
            Horizontal(
                Label("Speed:", classes="label"),
                Label("--", id="lbl-speed"),
                Label("  Elapsed:", classes="label"),
                Label("--", id="lbl-elapsed"),
                id="stats-row",
            ),
            Label("", id="lbl-status"),
            Label("", classes="spacer"),
            RichLog(id="log-viewer", highlight=True, markup=True, wrap=True),
            Label("", classes="spacer"),
            Horizontal(
                Button("Cancel", variant="error", id="btn-cancel"),
                id="btn-row",
            ),
            id="acquire-panel",
        )
        yield Footer()

    def on_mount(self) -> None:
        # Disable auto-scroll so new log lines don't force the view down
        # when the user has scrolled up to review earlier output.
        self.query_one("#log-viewer", RichLog).auto_scroll = False
        self._mark_started()
        self._thread = Thread(target=self._run_acquisition, daemon=True)
        self._thread.start()

    def _mark_started(self) -> None:
        from core.database import get_session

        with get_session() as session:
            from core.models import Evidence

            evidence = session.get(Evidence, self.evidence_id)
            if evidence:
                evidence.status = "running"
                evidence.started_at = datetime.now(timezone.utc)
                session.add(evidence)
                session.commit()

    def _run_acquisition(self) -> None:
        """Dispatch to the appropriate acquisition backend from the worker thread."""
        if self.source_type in ("disk", "disk_ewf", "disk_aff4"):
            self._run_disk_acquisition()
        else:
            self._run_directory_acquisition()

    def _run_disk_acquisition(self) -> None:
        from core.imaging import (
            run_disk_image,
            run_disk_image_ewf,
            run_disk_image_aff4,
            DiskProgress,
        )

        def on_progress(p: DiskProgress) -> None:
            self.app.call_from_thread(self._update_disk_progress, p)

        def on_log(level: str, msg: str) -> None:
            self._persist_log(level, msg)
            self.app.call_from_thread(self._append_log, level, msg)

        # Determine which imaging function to use
        # We'll need to get this information from the acquisition settings
        # For now, we'll default to dc3dd since it's the primary method
        if self.source_type == "disk_ewf":
            result = run_disk_image_ewf(
                source=self.source_path,
                destination=self.dest_path,
                on_progress=on_progress,
                on_log=on_log,
                cancel_event=self._cancel_event,
            )
        elif self.source_type == "disk_aff4":
            result = run_disk_image_aff4(
                source=self.source_path,
                destination=self.dest_path,
                on_progress=on_progress,
                on_log=on_log,
                cancel_event=self._cancel_event,
            )
        else:
            # Default to regular dc3dd imaging
            result = run_disk_image(
                source=self.source_path,
                destination=self.dest_path,
                on_progress=on_progress,
                on_log=on_log,
                cancel_event=self._cancel_event,
            )
        self.app.call_from_thread(
            self._acquisition_done,
            {
                "success": result.success,
                "cancelled": result.cancelled,
                "md5": result.md5,
                "sha256": result.sha256,
                "bytes_copied": result.bytes_copied,
                "error": result.error,
            },
        )

    def _run_directory_acquisition(self) -> None:
        from core.directory import run_directory_acquisition, DirectoryProgress

        def on_progress(p: DirectoryProgress) -> None:
            self.app.call_from_thread(self._update_dir_progress, p)

        def on_log(level: str, msg: str) -> None:
            self._persist_log(level, msg)
            self.app.call_from_thread(self._append_log, level, msg)

        result = run_directory_acquisition(
            source=self.source_path,
            destination=self.dest_path,
            on_progress=on_progress,
            on_log=on_log,
            cancel_event=self._cancel_event,
        )
        self.app.call_from_thread(
            self._acquisition_done,
            {
                "success": result.success,
                "cancelled": result.cancelled,
                "md5": result.image_md5,
                "sha256": result.image_sha256,
                "bytes_copied": None,
                "error": result.error,
            },
        )

    def _persist_log(self, level: str, msg: str) -> None:
        """Write a log entry to the database from the worker thread.

        Called directly in the worker thread before the UI callback so that
        the report log is always complete even if the UI lags behind.
        A failed write is silently swallowed — a log write must never abort
        an acquisition.
        """
        from core.database import get_session
        from core.models import AcquisitionLog

        try:
            with get_session() as session:
                session.add(
                    AcquisitionLog(
                        evidence_id=self.evidence_id,
                        level=level,
                        message=msg,
                    )
                )
                session.commit()
        except Exception:
            pass

    # --- UI update methods (called on the main thread via call_from_thread) ---

    def _update_disk_progress(self, p) -> None:
        bar = self.query_one("#progress", ProgressBar)
        bar.progress = p.percent
        self.query_one("#lbl-speed", Label).update(p.speed)
        self.query_one("#lbl-elapsed", Label).update(f"{p.elapsed_s:.0f}s")

    def _update_dir_progress(self, p) -> None:
        bar = self.query_one("#progress", ProgressBar)
        bar.progress = p.percent
        self.query_one("#lbl-speed", Label).update(
            f"{p.files_processed}/{p.files_total} files"
        )

    def _append_log(self, level: str, msg: str) -> None:
        log = self.query_one("#log-viewer", RichLog)
        # Capture scroll position before writing so we can tell whether the
        # user was already at the bottom (and therefore expects to follow new output).
        at_bottom = log.scroll_y >= log.max_scroll_y
        colour = {"info": "cyan", "warn": "yellow", "error": "red"}.get(level, "white")
        log.write(f"[{colour}][{level.upper():5s}][/{colour}] {msg}")
        if at_bottom:
            log.scroll_end(animate=False)

    def _acquisition_done(self, result: dict) -> None:
        """Persist the final result to the database and navigate to the next screen."""
        from core.database import get_session
        from core.models import Evidence

        with get_session() as session:
            evidence = session.get(Evidence, self.evidence_id)
            if evidence:
                evidence.completed_at = datetime.now(timezone.utc)
                evidence.md5_hash = result.get("md5")
                evidence.sha256_hash = result.get("sha256")
                evidence.bytes_copied = result.get("bytes_copied")

                if result.get("cancelled"):
                    evidence.status = "cancelled"
                elif result.get("success"):
                    evidence.status = "complete"
                else:
                    evidence.status = "failed"
                    evidence.error_message = result.get("error")

                session.add(evidence)
                session.commit()

        cancel_btn = self.query_one("#btn-cancel", Button)

        if result.get("cancelled"):
            self.query_one("#lbl-status", Label).update(
                "[yellow]Acquisition cancelled. Partial output has been left in place.[/yellow]"
            )
            cancel_btn.label = "Close"
            cancel_btn.disabled = False
        elif result.get("success"):
            from screens.complete import CompleteScreen

            self.app.push_screen(CompleteScreen(evidence_id=self.evidence_id))
        else:
            self.query_one("#lbl-status", Label).update(
                f"[red]ACQUISITION FAILED: {result.get('error', 'Unknown error')}[/red]"
            )
            cancel_btn.label = "Close"
            cancel_btn.disabled = False

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "btn-cancel":
            return

        label = str(self.query_one("#btn-cancel", Button).label)

        if label == "Cancel":
            # Signal the worker thread to stop the subprocess
            self._cancel_event.set()
            self.query_one("#lbl-status", Label).update(
                "[yellow]Cancelling — waiting for subprocess to terminate...[/yellow]"
            )
            event.button.disabled = True
        else:
            # Button was relabelled to "Close" after cancel or failure
            self.app.pop_screen()
