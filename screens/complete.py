"""
Acquisition complete screen.

Loads the full evidence and case record from the database so all relevant
details are visible without having to open the report. Provides options to
generate the plain-text report, start another acquisition, or return to
the dashboard.
"""

from datetime import datetime

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Label
from textual.containers import Horizontal, Vertical


class CompleteScreen(Screen):
    """Summary screen shown after a successful acquisition."""

    BINDINGS = []

    def __init__(self, evidence_id: int, **kwargs) -> None:
        super().__init__(**kwargs)
        self.evidence_id = evidence_id

    def compose(self) -> ComposeResult:
        yield Header()
        yield Vertical(
            Label("Acquisition Complete", id="complete-title"),
            Label("", classes="spacer"),
            Label("EVIDENCE", classes="complete-section"),
            Horizontal(
                Label("Label:", classes="complete-key"),
                Label("", id="lbl-ev-label", classes="complete-val"),
            ),
            Horizontal(
                Label("Case:", classes="complete-key"),
                Label("", id="lbl-ev-case", classes="complete-val"),
            ),
            Horizontal(
                Label("Source:", classes="complete-key"),
                Label("", id="lbl-ev-source", classes="complete-val"),
            ),
            Horizontal(
                Label("Destination:", classes="complete-key"),
                Label("", id="lbl-ev-dest", classes="complete-val"),
            ),
            Label("", classes="spacer"),
            Label("ACQUISITION", classes="complete-section"),
            Horizontal(
                Label("Started:", classes="complete-key"),
                Label("", id="lbl-ev-started", classes="complete-val"),
            ),
            Horizontal(
                Label("Duration:", classes="complete-key"),
                Label("", id="lbl-ev-duration", classes="complete-val"),
            ),
            Horizontal(
                Label("Data:", classes="complete-key"),
                Label("", id="lbl-ev-bytes", classes="complete-val"),
            ),
            Label("", classes="spacer"),
            Label("INTEGRITY", classes="complete-section"),
            Horizontal(
                Label("MD5:", classes="complete-key"),
                Label("", id="lbl-md5", classes="hash-value"),
            ),
            Horizontal(
                Label("SHA-256:", classes="complete-key"),
                Label("", id="lbl-sha256", classes="hash-value"),
            ),
            Label("", classes="spacer"),
            Horizontal(
                Button("Generate Report", variant="primary", id="btn-report"),
                Button("New Acquisition", id="btn-new"),
                Button("Dashboard", id="btn-dashboard"),
                id="complete-buttons",
            ),
            Label("", id="report-status"),
            id="complete-panel",
        )
        yield Footer()

    def on_mount(self) -> None:
        self._load_evidence()

    def _load_evidence(self) -> None:
        from core.database import get_session
        from core.models import Case, Evidence

        with get_session() as session:
            evidence = session.get(Evidence, self.evidence_id)
            if not evidence:
                return
            case = session.get(Case, evidence.case_id)

            self.query_one("#lbl-ev-label", Label).update(evidence.label or "")
            self.query_one("#lbl-ev-case", Label).update(
                f"{case.case_number}" if case else "Unknown"
            )
            self.query_one("#lbl-ev-source", Label).update(evidence.source_path or "")
            self.query_one("#lbl-ev-dest", Label).update(
                evidence.destination_path or ""
            )

            started = evidence.started_at
            completed = evidence.completed_at
            self.query_one("#lbl-ev-started", Label).update(_fmt_dt(started))
            self.query_one("#lbl-ev-duration", Label).update(
                _duration(started, completed)
            )

            bc = evidence.bytes_copied
            if bc is not None:
                self.query_one("#lbl-ev-bytes", Label).update(
                    f"{bc:,} bytes ({_fmt_bytes(bc)})"
                )
            else:
                self.query_one("#lbl-ev-bytes", Label).update("N/A")

            self.query_one("#lbl-md5", Label).update(evidence.md5_hash or "N/A")
            self.query_one("#lbl-sha256", Label).update(evidence.sha256_hash or "N/A")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-report":
            self._generate_report()
        elif event.button.id == "btn-new":
            self._go_to_new_acquisition()
        elif event.button.id == "btn-dashboard":
            self._go_to_dashboard()

    def _generate_report(self) -> None:
        from pathlib import Path
        from core.database import get_session
        from core.models import Evidence
        from core.reports import write_report

        with get_session() as session:
            evidence = session.get(Evidence, self.evidence_id)
            if not evidence:
                self.query_one("#report-status", Label).update(
                    "[red]Evidence record not found.[/red]"
                )
                return
            dest = Path(evidence.destination_path)

        report_path = dest.with_suffix(".report.txt")
        write_report(self.evidence_id, report_path)
        self.query_one("#report-status", Label).update(
            f"[green]Report saved: {report_path}[/green]"
        )

    def _go_to_new_acquisition(self) -> None:
        # Stack: Dashboard -> AcqType -> Source -> Destination -> Acquire -> Complete
        # Pop all the way back to AcqType (4 screens above Complete).
        for _ in range(4):
            if len(self.app.screen_stack) > 2:
                self.app.pop_screen()

    def _go_to_dashboard(self) -> None:
        from screens.dashboard import DashboardScreen

        while len(self.app.screen_stack) > 1 and not isinstance(
            self.app.screen, DashboardScreen
        ):
            self.app.pop_screen()


def _fmt_dt(dt: datetime | None) -> str:
    if dt is None:
        return "N/A"
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def _duration(start: datetime | None, end: datetime | None) -> str:
    if start is None or end is None:
        return "N/A"
    total = int((end - start).total_seconds())
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _fmt_bytes(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"
