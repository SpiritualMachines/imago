"""
Imago — Digital Forensic Imager

Entry point for the Textual TUI application.

Checks for required external tools at startup and launches the dashboard screen.
No database is opened until the user selects or creates a library.
"""

from textual.app import App, ComposeResult
from textual.events import Key
from textual.widgets import Button

from core.devices import check_lsblk_available
from core.imaging import (
    check_dc3dd_available,
    check_ewfacquire_available,
    check_aff4_available,
)
from core.conversion import check_ewfexport_available
from core.directory import check_mksquashfs_available
from core.recovery import (
    check_photorec_available,
    check_foremost_available,
    check_extundelete_available,
    check_ntfsundelete_available,
)
from screens.dashboard import DashboardScreen


_STARTUP_WARNINGS: list[str] = []


def _check_dependencies() -> list[str]:
    """
    Check that required external tools are present on the system PATH.

    Returns a list of warning strings for any tools that are missing.
    These are surfaced to the user on the dashboard rather than blocking startup,
    since the user may only need a subset of the tools for their current task.
    """
    warnings = []
    if not check_lsblk_available():
        warnings.append("lsblk not found — block device listing will be unavailable.")
    if not check_dc3dd_available():
        warnings.append(
            "dc3dd not found — disk imaging will be unavailable. "
            "Install with: sudo dnf install dc3dd  (Fedora) or  sudo apt install dc3dd  (Ubuntu)"
        )
    if not check_ewfacquire_available():
        warnings.append(
            "ewfacquire not found — EWF (.E01) format imaging unavailable (optional). "
            "Install with: sudo dnf install ewftools  (Fedora) or  sudo apt install ewf-tools  (Ubuntu)"
        )
    if not check_aff4_available():
        warnings.append(
            "aff4imager not found — AFF4 format imaging unavailable (optional). "
            "Note: AFF4 support requires the c-aff4 package, which is not in standard repos."
        )
    if not check_ewfexport_available():
        warnings.append(
            "ewfexport not found — EWF-to-raw conversion unavailable (optional). "
            "Install with: sudo dnf install ewftools  (Fedora) or  sudo apt install ewf-tools  (Ubuntu)"
        )
    if not check_mksquashfs_available():
        warnings.append(
            "mksquashfs not found — directory acquisition will be unavailable. "
            "Install with: sudo dnf install squashfs-tools  (Fedora) or  sudo apt install squashfs-tools  (Ubuntu)"
        )
    if not check_photorec_available():
        warnings.append(
            "photorec not found — file recovery will be unavailable. "
            "Install with: sudo dnf install testdisk  (Fedora) or  sudo apt install testdisk  (Ubuntu)"
        )
    if not check_foremost_available():
        warnings.append(
            "foremost not found — foremost file carving will be unavailable. "
            "Install with: sudo dnf install foremost  (Fedora) or  sudo apt install foremost  (Ubuntu)"
        )
    if not check_extundelete_available():
        warnings.append(
            "extundelete not found — ext3/ext4 undelete will be unavailable. "
            "Install with: sudo dnf install extundelete  (Fedora) or  sudo apt install extundelete  (Ubuntu)"
        )
    if not check_ntfsundelete_available():
        warnings.append(
            "ntfsundelete not found — NTFS undelete will be unavailable. "
            "Install with: sudo dnf install ntfsprogs  (Fedora) or  sudo apt install ntfs-3g  (Ubuntu)"
        )
    return warnings


class ImagoApp(App):
    """Imago digital forensic imaging application."""

    CSS_PATH = "theme/imago.tcss"
    TITLE = "Imago"
    SUB_TITLE = "Digital Forensic Imager"

    BINDINGS = [
        ("q", "quit", "Quit"),
    ]

    def on_mount(self) -> None:
        self.push_screen(DashboardScreen())

    def on_key(self, event: Key) -> None:
        """Press the focused button when Enter is hit.

        Only activates when a Button specifically has focus — does not
        interfere with Input fields or the DirectoryTree widget.
        """
        if event.key == "enter":
            focused = self.focused
            if isinstance(focused, Button) and not focused.disabled:
                focused.press()
                event.stop()

    def compose(self) -> ComposeResult:
        # The App itself yields nothing — screens handle all layout
        return
        yield  # required to make this a valid generator


if __name__ == "__main__":
    warnings = _check_dependencies()
    # Store warnings on the module so DashboardScreen can display them if needed
    _STARTUP_WARNINGS.extend(warnings)
    ImagoApp().run()
