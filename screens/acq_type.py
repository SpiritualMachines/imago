"""
Acquisition type selection screen.

Presents the two primary acquisition workflows: disk imaging via dc3dd
and directory acquisition via mksquashfs.
"""

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Label
from textual.containers import Vertical

from core.database import get_session
from core.models import Case


class AcquisitionTypeScreen(Screen):
    """Choose whether to image a block device or acquire a directory."""

    BINDINGS = [("escape", "go_back", "Back")]

    def __init__(self, case_id: int, **kwargs) -> None:
        super().__init__(**kwargs)
        self.case_id = case_id

    def compose(self) -> ComposeResult:
        case_label = self._get_case_label()
        yield Header()
        yield Vertical(
            Label("Select Acquisition Type", id="acq-title"),
            Label(case_label, id="acq-case-meta", classes="meta"),
            Label("", classes="spacer"),
            Button("Disk / Block Device", id="btn-disk", variant="primary"),
            Label(
                "Image a hard drive, SSD, USB drive, or other block device.",
                classes="btn-desc",
            ),
            Label("", classes="spacer"),
            Button("Directory", id="btn-dir"),
            Label(
                "Capture a directory as a read-only SquashFS image using mksquashfs.",
                classes="btn-desc",
            ),
            Label("", classes="spacer"),
            Button("Back", id="btn-back", classes="btn-secondary"),
            id="acq-type-panel",
        )
        yield Footer()

    def _get_case_label(self) -> str:
        with get_session() as session:
            case = session.get(Case, self.case_id)
        if case:
            return f"Case: {case.case_number}  |  Examiner: {case.examiner}"
        return f"Case ID: {self.case_id}"

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-disk":
            self._go_to_source("disk")
        elif event.button.id == "btn-dir":
            self._go_to_source("directory")
        elif event.button.id == "btn-back":
            self.action_go_back()

    def _go_to_source(self, source_type: str) -> None:
        if source_type == "disk":
            from screens.disk_imaging import DiskImagingScreen

            self.app.push_screen(DiskImagingScreen(case_id=self.case_id))
        else:
            from screens.source_select import SourceSelectScreen

            self.app.push_screen(
                SourceSelectScreen(case_id=self.case_id, source_type=source_type)
            )

    def action_go_back(self) -> None:
        self.app.pop_screen()
