"""
Quick Tools selection screen.

Lets the user run imaging and recovery tools without creating a case or library.
Presents three options that each push a QuickRunScreen configured for that tool.
"""

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Label
from textual.containers import Vertical


class QuickToolsScreen(Screen):
    """Tool selection screen for the case-free quick workflow."""

    BINDINGS = [("escape", "go_back", "Back")]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Vertical(
            Label("Quick Tools", id="qt-title"),
            Label(
                "Run imaging and recovery tools without creating a case or library.",
                classes="meta",
            ),
            Label("", classes="spacer"),
            Button("Disk Image", id="btn-disk", variant="primary"),
            Label("Image a block device to a raw disk image via dc3dd.", classes="btn-desc"),
            Button("Directory Acquisition", id="btn-directory"),
            Label(
                "Acquire a directory as a read-only SquashFS image via mksquashfs.",
                classes="btn-desc",
            ),
            Button("File Recovery", id="btn-recovery"),
            Label(
                "Recover deleted files from a disk image via photorec.",
                classes="btn-desc",
            ),
            Button("Mount / Unmount Image", id="btn-mount"),
            Label(
                "Mount a disk image read-only for examination in any file manager or tool.",
                classes="btn-desc",
            ),
            Label("", classes="spacer"),
            Button("Back", id="btn-back", classes="btn-secondary"),
            id="qt-select-panel",
        )
        yield Footer()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        from screens.quick_run import QuickRunScreen

        if event.button.id == "btn-disk":
            self.app.push_screen(QuickRunScreen(tool_type="disk"))
        elif event.button.id == "btn-directory":
            self.app.push_screen(QuickRunScreen(tool_type="directory"))
        elif event.button.id == "btn-recovery":
            self.app.push_screen(QuickRunScreen(tool_type="recovery"))
        elif event.button.id == "btn-mount":
            from screens.quick_mount import QuickMountScreen
            self.app.push_screen(QuickMountScreen())
        elif event.button.id == "btn-back":
            self.action_go_back()

    def action_go_back(self) -> None:
        self.app.pop_screen()
