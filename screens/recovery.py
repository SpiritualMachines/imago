"""
File recovery screen.

Presents a tool selection step before running. The user chooses between
photorec and foremost, then starts the run. Progress streams to a log viewer
and results are written to the Recovery database record on completion.
"""

from datetime import datetime, timezone
from threading import Event

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Label, RichLog
from textual.containers import Horizontal, Vertical


class RecoveryScreen(Screen):
    """Tool selection followed by file carving against an acquired disk image."""

    BINDINGS = [("escape", "action_go_back", "Back")]

    def __init__(self, evidence_id: int, **kwargs) -> None:
        super().__init__(**kwargs)
        self.evidence_id = evidence_id
        self._cancel_event = Event()
        self._recovery_id: int | None = None
        self._tool: str = "photorec"

    def compose(self) -> ComposeResult:
        yield Header()
        # Setup phase — tool selection
        yield Vertical(
            Label("", id="rec-heading"),
            Label("", id="rec-meta", classes="meta"),
            Label("Recovery Tool", classes="section-label"),
            Horizontal(
                Button("photorec", id="btn-tool-photorec", variant="primary"),
                Button("foremost", id="btn-tool-foremost"),
                Button("extundelete", id="btn-tool-extundelete"),
                Button("ntfsundelete", id="btn-tool-ntfsundelete"),
                id="rec-tool-toggle",
            ),
            Label("", id="rec-tool-desc", classes="meta"),
            Label("", classes="spacer"),
            Horizontal(
                Button("Start Recovery", variant="primary", id="btn-start"),
                Button("Back", id="btn-back"),
                id="rec-setup-buttons",
            ),
            id="rec-setup-panel",
        )
        # Run phase — log and result
        yield Vertical(
            Label("", id="rec-run-heading"),
            Label("", id="rec-status", classes="meta"),
            RichLog(id="log-viewer", wrap=True, highlight=False, markup=False),
            Horizontal(
                Button("Cancel", variant="error", id="btn-cancel"),
                Button("Dashboard", id="btn-dashboard", disabled=True),
                id="btn-row",
            ),
            id="rec-run-panel",
        )
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#rec-run-panel").display = False
        self.query_one("#log-viewer", RichLog).auto_scroll = False
        self._load_evidence_meta()
        self._update_tool_desc()

    def _load_evidence_meta(self) -> None:
        from core.database import get_session
        from core.models import Case, Evidence

        with get_session() as session:
            ev = session.get(Evidence, self.evidence_id)
            if not ev:
                return
            case = session.get(Case, ev.case_id)
            label = ev.label
            case_num = case.case_number if case else "Unknown"
            source = ev.source_path

        self.query_one("#rec-heading", Label).update(f"Recover Files — {label}")
        self.query_one("#rec-meta", Label).update(
            f"Case: {case_num}  |  Image: {source}"
        )

    def _update_tool_desc(self) -> None:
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
        self.query_one("#rec-tool-desc", Label).update(descriptions[self._tool])

    # ── Tool selection ────────────────────────────────────────────────────────

    def _select_tool(self, tool: str) -> None:
        self._tool = tool
        for t in ("photorec", "foremost", "extundelete", "ntfsundelete"):
            self.query_one(f"#btn-tool-{t}", Button).variant = (
                "primary" if t == tool else "default"
            )
        self._update_tool_desc()

    # ── Button handling ───────────────────────────────────────────────────────

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-tool-photorec":
            self._select_tool("photorec")
        elif bid == "btn-tool-foremost":
            self._select_tool("foremost")
        elif bid == "btn-tool-extundelete":
            self._select_tool("extundelete")
        elif bid == "btn-tool-ntfsundelete":
            self._select_tool("ntfsundelete")
        elif bid == "btn-start":
            self._start_recovery()
        elif bid == "btn-back":
            self.action_go_back()
        elif bid == "btn-cancel":
            self._cancel_event.set()
            self._set_status("Cancelling...")
            self.query_one("#btn-cancel", Button).disabled = True
        elif bid == "btn-dashboard":
            self._go_to_dashboard()

    def action_go_back(self) -> None:
        self.app.pop_screen()

    # ── Recovery run ──────────────────────────────────────────────────────────

    def _start_recovery(self) -> None:
        self.query_one("#rec-setup-panel").display = False
        self.query_one("#rec-run-panel").display = True
        self.query_one("#rec-run-heading", Label).update(
            self.query_one("#rec-heading", Label).renderable
        )
        self._set_status(f"Starting {self._tool}...")
        self.run_worker(self._run_recovery, thread=True)

    def _run_recovery(self) -> None:
        """Worker: creates the DB record, runs the chosen tool, updates DB on completion."""
        from pathlib import Path
        from core.database import get_session
        from core.models import Evidence, Recovery
        from core.recovery import (
            run_photorec,
            run_foremost,
            run_extundelete,
            run_ntfsundelete,
        )

        with get_session() as session:
            ev = session.get(Evidence, self.evidence_id)
            if not ev:
                self.app.call_from_thread(
                    self._set_status, "Evidence record not found."
                )
                return
            image_path = ev.destination_path
            image_dir = Path(image_path).parent

        output_dir = str(image_dir / f"{self._tool}_recovery")

        with get_session() as session:
            rec = Recovery(
                evidence_id=self.evidence_id,
                tool=self._tool,
                started_at=datetime.now(timezone.utc),
                status="running",
                output_directory=output_dir,
            )
            session.add(rec)
            session.commit()
            session.refresh(rec)
            self._recovery_id = rec.id

        def on_log(level: str, msg: str) -> None:
            self.app.call_from_thread(self._append_log, msg)

        _run_fns = {
            "photorec": run_photorec,
            "foremost": run_foremost,
            "extundelete": run_extundelete,
            "ntfsundelete": run_ntfsundelete,
        }
        run_fn = _run_fns[self._tool]
        result = run_fn(
            image_path=image_path,
            output_dir=output_dir,
            on_log=on_log,
            cancel_event=self._cancel_event,
        )

        # foremost may have shifted the output path to avoid an existing directory
        actual_output_dir = result.output_directory or output_dir

        completed_at = datetime.now(timezone.utc)

        if self._recovery_id is not None:
            with get_session() as session:
                rec = session.get(Recovery, self._recovery_id)
                if rec:
                    rec.completed_at = completed_at
                    rec.file_count = result.file_count
                    rec.output_directory = actual_output_dir
                    if result.cancelled:
                        rec.status = "cancelled"
                    elif result.success:
                        rec.status = "complete"
                    else:
                        rec.status = "failed"
                        rec.error_message = result.error
                    session.add(rec)
                    session.commit()

        # Write a summary entry to the evidence acquisition log so recovery
        # results appear in the generated report for this evidence item.
        with get_session() as session:
            from core.models import AcquisitionLog

            if result.cancelled:
                log_msg = (
                    f"Recovery ({self._tool}) cancelled — "
                    f"{result.file_count} files recovered before cancellation"
                )
            elif result.success:
                log_msg = (
                    f"Recovery ({self._tool}) complete — "
                    f"{result.file_count} files recovered to {actual_output_dir}"
                )
            else:
                log_msg = (
                    f"Recovery ({self._tool}) failed — "
                    f"{result.error or 'unknown error'}"
                )
            session.add(
                AcquisitionLog(
                    evidence_id=self.evidence_id,
                    timestamp=completed_at,
                    level="info",
                    message=log_msg,
                )
            )
            session.commit()

        self.app.call_from_thread(self._on_complete, result)

    def _append_log(self, msg: str) -> None:
        log = self.query_one("#log-viewer", RichLog)
        at_bottom = log.scroll_y >= log.max_scroll_y
        log.write(msg)
        if at_bottom:
            log.scroll_end(animate=False)

    def _set_status(self, msg: str) -> None:
        self.query_one("#rec-status", Label).update(msg)

    def _on_complete(self, result) -> None:
        if result.cancelled:
            self._set_status("Recovery cancelled.")
        elif result.success:
            self._set_status(
                f"Recovery complete — {result.file_count} files recovered."
            )
        else:
            self._set_status(f"Recovery failed: {result.error}")

        self.query_one("#btn-cancel", Button).disabled = True
        self.query_one("#btn-dashboard", Button).disabled = False

    def _go_to_dashboard(self) -> None:
        from screens.dashboard import DashboardScreen

        while len(self.app.screen_stack) > 1 and not isinstance(
            self.app.screen, DashboardScreen
        ):
            self.app.pop_screen()
