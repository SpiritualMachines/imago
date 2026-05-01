"""
Destination configuration screen.

Split into two panels: a directory browser on the left and a form on the right.

Default output path is derived automatically from the active library and case:
    <library>/<case_number>/<evidence_label>/

The evidence label subfolder updates live as the user types. If the user
navigates the directory tree, auto mode disengages and the tree selection
takes over. The destination directory is created at acquisition start if it
does not already exist.

For disk acquisitions the image format (raw/EWF/AFF4) is selected via radio
buttons on this screen so the workflow has a single configuration step.
"""

from pathlib import Path

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import (
    Button,
    DirectoryTree,
    Footer,
    Header,
    Input,
    Label,
    RadioButton,
    RadioSet,
)
from textual.containers import Horizontal, Vertical

from core.database import get_session, get_current_library
from core.models import Case, Evidence
from core.prefs import real_home


_FORMAT_EXTENSIONS = {
    "disk": ".img",
    "disk_ewf": ".E01",
    "disk_aff4": ".aff4",
    "directory": ".sqfs",
}


class DirectoryOnlyTree(DirectoryTree):
    """A DirectoryTree that filters out files, showing only directories."""

    def filter_paths(self, paths):
        return [p for p in paths if p.is_dir()]


class DestinationScreen(Screen):
    """Configure the output directory and evidence details for the acquisition."""

    BINDINGS = [("escape", "go_back", "Back")]

    def __init__(
        self, case_id: int, source_type: str, source_path: str, **kwargs
    ) -> None:
        super().__init__(**kwargs)
        self.case_id = case_id
        self.source_type = source_type  # "disk" or "directory"
        self.source_path = source_path

        # Compute the default base directory: <library>/<case_number>.
        # The evidence label subfolder is appended automatically as the user types.
        library = get_current_library()
        case_number = self._fetch_case_number()

        if library and case_number:
            self._default_base: Path | None = library / self._safe_dirname(case_number)
        else:
            self._default_base = None

        self._selected_dir: str = (
            str(self._default_base) if self._default_base else str(real_home())
        )

        # When True the output directory tracks the evidence label automatically.
        # Flips to False the moment the user moves the directory tree cursor.
        self._auto_mode: bool = True

        # Guards against the tree's automatic on-mount highlight overwriting the default.
        self._tree_mounted: bool = False

    def _fetch_case_number(self) -> str | None:
        """Return the case number for the current case, or None on failure."""
        try:
            with get_session() as session:
                case = session.get(Case, self.case_id)
                return case.case_number if case else None
        except Exception:
            return None

    @staticmethod
    def _safe_dirname(name: str) -> str:
        """Strip characters that are unsafe as a directory name component."""
        return name.replace("/", "-").replace("\\", "-").lstrip(".")

    def compose(self) -> ComposeResult:
        form_widgets = [
            Label("Configure Acquisition", id="dest-title"),
            Label(f"Source: {self.source_path}", classes="meta"),
            Label("", classes="spacer"),
            Label("Evidence Label", classes="field-label"),
            Input(placeholder="e.g. Suspect USB Drive", id="evidence-label"),
            Label("Filename (without extension)", classes="field-label"),
            Input(placeholder="evidence_001", id="filename-base"),
        ]

        if self.source_type == "disk":
            form_widgets += [
                Label("Image Format", classes="field-label"),
                RadioSet(
                    RadioButton("Raw Image (.img) — dc3dd", value=True),
                    RadioButton("Expert Witness Format (.E01) — ewfacquire"),
                    RadioButton("Advanced Forensic Format (.aff4) — aff4imager"),
                    id="format-radio",
                ),
            ]

        form_widgets += [
            Label("", id="preview-label", classes="preview-label"),
            Label("", id="dest-error", classes="error-msg"),
            Label(
                "Ensure output is on a separate drive from the source.",
                classes="warning-msg",
            ),
            Label("", classes="spacer"),
            Horizontal(
                Button("Start Acquisition", variant="primary", id="btn-start"),
                Button("Back", id="btn-back"),
                id="dest-buttons",
            ),
        ]

        yield Header()
        yield Horizontal(
            Vertical(
                Label("Output Directory", id="dest-tree-title"),
                Label(
                    self._selected_dir,
                    id="dest-selected-path",
                    classes="selected-path-label",
                ),
                DirectoryOnlyTree("/", id="dest-dir-tree"),
                Button(
                    "Create Directory",
                    id="btn-dest-create-dir",
                    classes="btn-secondary",
                ),
                id="dest-tree-panel",
            ),
            Vertical(
                *form_widgets,
                id="dest-form-panel",
            ),
            id="dest-layout",
        )
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#dest-dir-tree", DirectoryOnlyTree).focus()
        # Defer the flag one render cycle so the tree's automatic initial highlight
        # event does not flip _auto_mode off before the user has touched anything.
        self.call_after_refresh(self._mark_tree_mounted)

    def _mark_tree_mounted(self) -> None:
        self._tree_mounted = True

    # ── Directory tree events ─────────────────────────────────────────────────

    def on_tree_node_highlighted(self, event) -> None:
        if not self._tree_mounted:
            return
        node = event.node
        if node is not None and node.data is not None:
            self._auto_mode = False
            self._selected_dir = str(node.data.path)
            self.query_one("#dest-selected-path", Label).update(self._selected_dir)
            self._update_preview()

    def on_directory_tree_directory_selected(
        self, event: DirectoryTree.DirectorySelected
    ) -> None:
        self._auto_mode = False
        self._selected_dir = str(event.path)
        self.query_one("#dest-selected-path", Label).update(self._selected_dir)
        self._update_preview()

    # ── Form events ───────────────────────────────────────────────────────────

    def on_input_changed(self, _event: Input.Changed) -> None:
        self._sync_auto_dir()
        self._update_preview()

    def on_radio_set_changed(self, _event: RadioSet.Changed) -> None:
        self._update_preview()

    def _sync_auto_dir(self) -> None:
        """Derive the output directory from library/case/label while in auto mode."""
        if not self._auto_mode or self._default_base is None:
            return
        label = self.query_one("#evidence-label", Input).value.strip()
        if label:
            self._selected_dir = str(self._default_base / self._safe_dirname(label))
        else:
            self._selected_dir = str(self._default_base)
        self.query_one("#dest-selected-path", Label).update(self._selected_dir)

    def _get_actual_source_type(self) -> str:
        """Return the effective source type, incorporating the format radio selection for disk."""
        if self.source_type != "disk":
            return self.source_type
        try:
            idx = self.query_one("#format-radio", RadioSet).pressed_index
            return ("disk", "disk_ewf", "disk_aff4")[idx]
        except Exception:
            return "disk"

    def _update_preview(self) -> None:
        filename = self.query_one("#filename-base", Input).value.strip()
        extension = _FORMAT_EXTENSIONS.get(self._get_actual_source_type(), ".img")
        preview = self.query_one("#preview-label", Label)
        if filename:
            preview.update(f"Output file: {filename}{extension}")
        else:
            preview.update("")

    # ── Validation and start ──────────────────────────────────────────────────

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-start":
            self._validate_and_start()
        elif event.button.id == "btn-back":
            self.action_go_back()
        elif event.button.id == "btn-dest-create-dir":
            self._create_directory()

    def _create_directory(self) -> None:
        from screens.dir_picker import CreateDirectoryModal

        def on_created(new_path: str | None) -> None:
            if new_path is None:
                return
            self._auto_mode = False
            self._selected_dir = new_path
            self.query_one("#dest-selected-path", Label).update(new_path)
            self._update_preview()

        self.app.push_screen(CreateDirectoryModal(self._selected_dir), on_created)

    def _validate_and_start(self) -> None:
        label = self.query_one("#evidence-label", Input).value.strip()
        filename = self.query_one("#filename-base", Input).value.strip()
        error = self.query_one("#dest-error", Label)

        if not label:
            error.update("Evidence label is required.")
            return
        if not self._selected_dir:
            error.update("Select an output directory from the browser on the left.")
            return
        if not filename:
            error.update("Filename is required.")
            return

        actual_type = self._get_actual_source_type()
        extension = _FORMAT_EXTENSIONS.get(actual_type, ".img")
        dest_dir = Path(self._selected_dir)
        full_path = str(dest_dir / f"{filename}{extension}")

        if Path(full_path).exists():
            error.update(f"Output file already exists: {full_path}")
            return

        error.update("")

        # Create the case and evidence directories if they do not yet exist.
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            error.update(f"Cannot create output directory: {exc}")
            return

        with get_session() as session:
            evidence = Evidence(
                case_id=self.case_id,
                label=label,
                source_path=self.source_path,
                source_type=actual_type,
                destination_path=full_path,
                status="pending",
            )
            session.add(evidence)
            session.commit()
            session.refresh(evidence)
            evidence_id = evidence.id

        from screens.acquire import AcquireScreen

        self.app.push_screen(
            AcquireScreen(
                evidence_id=evidence_id,
                source_path=self.source_path,
                dest_path=full_path,
                source_type=actual_type,
            )
        )

    def action_go_back(self) -> None:
        self.app.pop_screen()
