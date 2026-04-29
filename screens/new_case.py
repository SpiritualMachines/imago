"""
New case form screen.

Collects case metadata (case number, examiner, description) and writes
a Case record to the database. Dismisses with the new case ID on success
or None on cancel.
"""

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label
from textual.containers import Horizontal, Vertical

from core.database import get_session
from core.models import Case


class NewCaseScreen(Screen):
    """Form for creating a new forensic case."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Vertical(
            Label("New Case", id="form-title"),
            Label("Case Number", classes="field-label"),
            Input(placeholder="e.g. IR-2024-001", id="case-number"),
            Label("Examiner Name", classes="field-label"),
            Input(placeholder="Full name of examining officer", id="examiner"),
            Label("Description", classes="field-label"),
            Input(placeholder="Brief description of this case", id="description"),
            Label("", id="error-msg", classes="error-msg"),
            Horizontal(
                Button("Create Case", variant="primary", id="btn-create"),
                Button("Cancel", id="btn-cancel"),
                id="form-buttons",
            ),
            id="new-case-form",
        )
        yield Footer()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-create":
            self._submit()
        elif event.button.id == "btn-cancel":
            self.action_cancel()

    def _submit(self) -> None:
        case_number = self.query_one("#case-number", Input).value.strip()
        examiner = self.query_one("#examiner", Input).value.strip()
        description = self.query_one("#description", Input).value.strip()
        error = self.query_one("#error-msg", Label)

        if not case_number:
            error.update("Case number is required.")
            return
        if not examiner:
            error.update("Examiner name is required.")
            return
        if not description:
            error.update("Description is required.")
            return

        with get_session() as session:
            case = Case(
                case_number=case_number,
                examiner=examiner,
                description=description,
            )
            session.add(case)
            session.commit()
            session.refresh(case)
            case_id = case.id

        self.dismiss(case_id)

    def action_cancel(self) -> None:
        self.dismiss(None)
