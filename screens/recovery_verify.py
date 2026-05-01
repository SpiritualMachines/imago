"""
Hash verification screen for recovered files.

Computes MD5 hashes for every file in a recovery output directory and stores
the results as RecoveredFile records in the database. Progress streams to a
log viewer. Re-running verification replaces any previously stored hashes.
"""

from threading import Event

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Label, RichLog
from textual.containers import Horizontal, Vertical


class RecoveryVerifyScreen(Screen):
    """MD5 hash verification for the files produced by a recovery run."""

    BINDINGS = [("escape", "action_go_back", "Back")]

    def __init__(self, recovery_id: int, **kwargs) -> None:
        super().__init__(**kwargs)
        self.recovery_id = recovery_id
        self._cancel_event = Event()

    def compose(self) -> ComposeResult:
        yield Header()
        yield Vertical(
            Label("", id="rv-heading"),
            Label("", id="rv-meta", classes="meta"),
            Label("", id="rv-status", classes="meta"),
            RichLog(id="rv-log", wrap=True, highlight=False, markup=False),
            Horizontal(
                Button("Start Hashing", variant="primary", id="btn-rv-start"),
                Button("Cancel", variant="error", id="btn-rv-cancel", disabled=True),
                Button("Back", id="btn-rv-back"),
                id="rv-buttons",
            ),
            id="rv-panel",
        )
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#rv-log", RichLog).auto_scroll = True
        self._load_meta()

    def _load_meta(self) -> None:
        from core.database import get_session
        from core.models import Recovery, Evidence, Case

        with get_session() as session:
            rec = session.get(Recovery, self.recovery_id)
            if not rec:
                return
            ev = session.get(Evidence, rec.evidence_id)
            case = session.get(Case, ev.case_id) if ev else None
            tool = rec.tool
            file_count = rec.file_count or 0
            output_dir = rec.output_directory
            case_num = case.case_number if case else "Unknown"

        self.query_one("#rv-heading", Label).update(f"Verify Recovered Files — {tool}")
        self.query_one("#rv-meta", Label).update(
            f"Case: {case_num}  |  {file_count} files  |  Output: {output_dir}"
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-rv-start":
            self._start_hashing()
        elif bid == "btn-rv-cancel":
            self._cancel_event.set()
            self.query_one("#btn-rv-cancel", Button).disabled = True
            self._set_status("Cancelling...")
        elif bid == "btn-rv-back":
            self.action_go_back()

    def _start_hashing(self) -> None:
        self.query_one("#btn-rv-start", Button).disabled = True
        self.query_one("#btn-rv-cancel", Button).disabled = False
        self.run_worker(self._run_hashing, thread=True)

    def _run_hashing(self) -> None:
        """Worker: hash all recovered files and store results in the database."""
        from core.database import get_session
        from core.models import Recovery
        from core.recovery import hash_recovered_files

        with get_session() as session:
            rec = session.get(Recovery, self.recovery_id)
            if not rec:
                self.app.call_from_thread(
                    self._set_status, "Recovery record not found."
                )
                return
            tool = rec.tool
            output_dir = rec.output_directory

        def on_log(level: str, msg: str) -> None:
            self.app.call_from_thread(self._append_log, msg)

        count = hash_recovered_files(
            recovery_id=self.recovery_id,
            output_dir=output_dir,
            tool=tool,
            on_log=on_log,
            cancel_event=self._cancel_event,
        )

        self.app.call_from_thread(self._on_done, count)

    def _append_log(self, msg: str) -> None:
        self.query_one("#rv-log", RichLog).write(msg)

    def _set_status(self, msg: str) -> None:
        self.query_one("#rv-status", Label).update(msg)

    def _on_done(self, count: int) -> None:
        self._set_status(f"Complete — {count} files hashed.")
        self.query_one("#btn-rv-cancel", Button).disabled = True

    def action_go_back(self) -> None:
        self.app.pop_screen()
