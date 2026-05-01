"""
Dashboard screen — the application entry point.

Shows the active library name, a case/evidence tree for that library, and
provides navigation to select or create a library, create a new case, start
an acquisition, recover files from an image, or delete a case or evidence item.

The tree is three levels deep: Case -> Evidence -> Recovery runs.
The right panel is split vertically: the top half is the tree, the bottom
half is a detail panel that populates when any node is highlighted.
"""

import shutil
from pathlib import Path

from textual.app import ComposeResult
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, Footer, Header, Label, Tree
from textual.containers import Horizontal, Vertical

from core.database import get_session, get_current_library, set_library
from core.prefs import get_last_library, set_last_library
from sqlmodel import select


class ConfirmDeleteModal(ModalScreen):
    """Confirmation dialog for destructive delete actions."""

    def __init__(self, message: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self._message = message

    def compose(self) -> ComposeResult:
        yield Vertical(
            Label("Confirm Delete", id="confirm-title"),
            Label(self._message, id="confirm-msg"),
            Horizontal(
                Button("Delete", variant="error", id="btn-confirm-delete"),
                Button("Cancel", id="btn-confirm-cancel"),
                id="confirm-buttons",
            ),
            id="confirm-panel",
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "btn-confirm-delete")


class DashboardScreen(Screen):
    """Main application screen with library selection, case tree, and primary navigation."""

    BINDINGS = [
        ("s", "select_library", "Select Library"),
        ("c", "create_library", "Create Library"),
        ("n", "new_case", "New Case"),
        ("a", "new_acquisition", "New Acquisition"),
        ("r", "recover", "Recover Files"),
        ("b", "browse_files", "Browse Files"),
        ("v", "verify_files", "Verify Files"),
        ("d", "delete_selected", "Delete"),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._selected_node_data: dict | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Horizontal(
            # ── Left sidebar ─────────────────────────────────────────
            Vertical(
                Label("Library:", classes="section-label"),
                Label("No library selected", id="lbl-library-name"),
                Button(
                    "Select Library", id="btn-select-library", classes="btn-secondary"
                ),
                Button(
                    "Create Library", id="btn-create-library", classes="btn-secondary"
                ),
                Button("Quick Tools", id="btn-quick-tools"),
                Label("", classes="spacer"),
                Label("Cases:", classes="section-label"),
                Button("New Case", id="btn-new-case", variant="primary", disabled=True),
                Button("New Acquisition", id="btn-new-acq", disabled=True),
                Button("Recover Files", id="btn-recover", disabled=True),
                Button("Browse Files", id="btn-browse", disabled=True),
                Button("Verify Files", id="btn-verify", disabled=True),
                Button("Delete", id="btn-delete", variant="error", disabled=True),
                id="sidebar",
            ),
            # ── Right panel: tree (top) + detail (bottom) ────────────
            Vertical(
                Label("Cases", id="cases-title"),
                Label(
                    "Select or create a library to begin.",
                    id="lbl-no-library",
                    classes="meta",
                ),
                Tree("Cases", id="case-tree"),
                # Detail panel — always present, content updates on highlight
                Vertical(
                    Label(
                        "Highlight a case or acquisition to see details.",
                        id="detail-heading",
                        classes="detail-heading",
                    ),
                    Horizontal(
                        Label("", id="detail-k1", classes="detail-key"),
                        Label("", id="detail-v1", classes="detail-val"),
                    ),
                    Horizontal(
                        Label("", id="detail-k2", classes="detail-key"),
                        Label("", id="detail-v2", classes="detail-val"),
                    ),
                    Horizontal(
                        Label("", id="detail-k3", classes="detail-key"),
                        Label("", id="detail-v3", classes="detail-val"),
                    ),
                    Horizontal(
                        Label("", id="detail-k4", classes="detail-key"),
                        Label("", id="detail-v4", classes="detail-val"),
                    ),
                    Horizontal(
                        Label("", id="detail-k5", classes="detail-key"),
                        Label("", id="detail-v5", classes="detail-val"),
                    ),
                    Horizontal(
                        Label("", id="detail-k6", classes="detail-key"),
                        Label("", id="detail-v6", classes="detail-val"),
                    ),
                    Horizontal(
                        Label("", id="detail-k7", classes="detail-key"),
                        Label("", id="detail-v7", classes="detail-val"),
                    ),
                    Horizontal(
                        Label("", id="detail-k8", classes="detail-key"),
                        Label("", id="detail-v8", classes="detail-val"),
                    ),
                    Horizontal(
                        Label("", id="detail-k9", classes="detail-key"),
                        Label("", id="detail-v9", classes="detail-val"),
                    ),
                    id="detail-section",
                ),
                id="main-panel",
            ),
        )
        yield Footer()

    def on_mount(self) -> None:
        tree = self.query_one("#case-tree", Tree)
        tree.show_root = False
        tree.display = False
        self.query_one("#detail-section").display = False

        last = get_last_library()
        if last is not None:
            set_library(last)
        self._sync_library_state()

    def on_screen_resume(self) -> None:
        """Refresh the tree whenever the dashboard comes back into view."""
        if get_current_library() is not None:
            self._load_cases()

    # ── Library state ─────────────────────────────────────────────────────────

    def _sync_library_state(self) -> None:
        """Update sidebar labels, button states, and panels to match the active library."""
        library = get_current_library()
        lbl = self.query_one("#lbl-library-name", Label)
        new_case_btn = self.query_one("#btn-new-case", Button)
        no_library_lbl = self.query_one("#lbl-no-library", Label)
        tree = self.query_one("#case-tree", Tree)
        cases_title = self.query_one("#cases-title", Label)

        if library is None:
            lbl.update("No library selected")
            new_case_btn.disabled = True
            no_library_lbl.display = True
            tree.display = False
            cases_title.update("Cases")
            self._selected_node_data = None
            self.query_one("#btn-delete", Button).disabled = True
            self.query_one("#btn-new-acq", Button).disabled = True
            self.query_one("#btn-recover", Button).disabled = True
            self.query_one("#btn-browse", Button).disabled = True
            self.query_one("#btn-verify", Button).disabled = True
            self.query_one("#detail-section").display = False
            self.query_one("#btn-select-library", Button).focus()
        else:
            lbl.update(library.name)
            new_case_btn.disabled = False
            no_library_lbl.display = False
            tree.display = True
            self.query_one("#detail-section").display = True
            cases_title.update(f"Cases  —  {library.name}")
            self._load_cases()
            self.query_one("#btn-new-case", Button).focus()

    # ── Tree population ───────────────────────────────────────────────────────

    def _load_cases(self) -> None:
        """Rebuild the case/evidence/recovery tree from the current library database."""
        from rich.text import Text
        from core.models import Case, Evidence, Recovery

        tree = self.query_one("#case-tree", Tree)
        tree.clear()
        self._selected_node_data = None
        self.query_one("#btn-delete", Button).disabled = True
        self.query_one("#btn-new-acq", Button).disabled = True
        self.query_one("#btn-recover", Button).disabled = True
        self.query_one("#btn-browse", Button).disabled = True
        self.query_one("#btn-verify", Button).disabled = True
        self._clear_detail()

        first_node = None

        with get_session() as session:
            cases = session.exec(select(Case).order_by(Case.created_at.desc())).all()

            for case in cases:
                case_label = Text()
                case_label.append(case.case_number, style="bold")
                case_label.append(f"  {case.examiner}", style="dim")

                case_node = tree.root.add(
                    case_label,
                    data={
                        "type": "case",
                        "id": case.id,
                        "case_number": case.case_number,
                    },
                    expand=True,
                )
                if first_node is None:
                    first_node = case_node

                evidences = session.exec(
                    select(Evidence)
                    .where(Evidence.case_id == case.id)
                    .order_by(Evidence.started_at)
                ).all()

                for ev in evidences:
                    status_style = {
                        "complete": "green",
                        "failed": "red",
                        "running": "yellow",
                        "cancelled": "dim",
                        "pending": "dim",
                    }.get(ev.status, "dim")

                    ev_label = Text()
                    ev_label.append(ev.label)
                    ev_label.append(f"  {ev.status}", style=status_style)

                    ev_data = {
                        "type": "evidence",
                        "id": ev.id,
                        "case_id": ev.case_id,
                        "label": ev.label,
                        "destination_path": ev.destination_path,
                        "status": ev.status,
                        "source_type": ev.source_type,
                    }

                    recoveries = session.exec(
                        select(Recovery)
                        .where(Recovery.evidence_id == ev.id)
                        .order_by(Recovery.started_at)
                    ).all()

                    if recoveries:
                        ev_node = case_node.add(ev_label, data=ev_data, expand=True)
                        for rec in recoveries:
                            rec_style = {
                                "complete": "green",
                                "failed": "red",
                                "running": "yellow",
                                "cancelled": "dim",
                                "pending": "dim",
                            }.get(rec.status, "dim")

                            rec_label = Text()
                            rec_label.append(rec.tool)
                            if rec.started_at:
                                rec_label.append(
                                    f"  {rec.started_at.strftime('%Y-%m-%d')}",
                                    style="dim",
                                )
                            rec_label.append(f"  {rec.status}", style=rec_style)

                            ev_node.add_leaf(
                                rec_label,
                                data={
                                    "type": "recovery",
                                    "id": rec.id,
                                    "evidence_id": rec.evidence_id,
                                    "tool": rec.tool,
                                    "status": rec.status,
                                    "output_directory": rec.output_directory,
                                },
                            )
                    else:
                        case_node.add_leaf(ev_label, data=ev_data)

        # After clear()+rebuild the cursor lands on the invisible root, so the
        # initial NodeHighlighted carries no data and buttons stay disabled.
        # After clear()+rebuild the cursor_line doesn't change (first node is
        # still line 0), so watch_cursor_line sees no change and never posts
        # NodeHighlighted. Apply selection state directly instead.
        if first_node is not None:
            self.call_after_refresh(
                lambda n=first_node: self._apply_node_selection(n.data)
            )

    # ── Tree events ───────────────────────────────────────────────────────────

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
        """Track the highlighted node and update the detail panel and button states."""
        self._apply_node_selection(event.node.data)

    def _apply_node_selection(self, data) -> None:
        """Apply button states and detail panel for the given node data dict."""
        node_type = data.get("type") if data else None

        is_case = node_type == "case"
        is_evidence = node_type == "evidence"
        is_recovery = node_type == "recovery"
        is_selectable = node_type in ("case", "evidence", "recovery")

        # Recover is only available for complete disk image acquisitions
        can_recover = (
            is_evidence
            and data.get("status") == "complete"
            and data.get("source_type") == "disk"
        )
        # Browse shows all recovered files from the output directory on disk
        can_browse = is_recovery
        # Verify hashes all recovered files; only meaningful once the run is complete
        can_verify = is_recovery and data.get("status") == "complete"

        self._selected_node_data = data if is_selectable else None
        self.query_one("#btn-delete", Button).disabled = not is_selectable
        self.query_one("#btn-new-acq", Button).disabled = not is_case
        self.query_one("#btn-recover", Button).disabled = not can_recover
        self.query_one("#btn-browse", Button).disabled = not can_browse
        self.query_one("#btn-verify", Button).disabled = not can_verify

        if is_selectable:
            self._update_detail(data)
        else:
            self._clear_detail()

    # ── Detail panel ──────────────────────────────────────────────────────────

    _DETAIL_ROW_COUNT = 9

    def _clear_detail(self) -> None:
        self.query_one("#detail-heading", Label).update(
            "Highlight a case or acquisition to see details."
        )
        for i in range(1, self._DETAIL_ROW_COUNT + 1):
            self.query_one(f"#detail-k{i}", Label).update("")
            self.query_one(f"#detail-v{i}", Label).update("")

    def _update_detail(self, data: dict) -> None:
        node_type = data.get("type")
        if node_type == "case":
            self._show_case_detail(data["id"])
        elif node_type == "evidence":
            self._show_evidence_detail(data["id"])
        elif node_type == "recovery":
            self._show_recovery_detail(data["id"])

    def _set_detail_rows(self, heading: str, rows: list[tuple[str, str]]) -> None:
        """Populate the detail panel heading and up to _DETAIL_ROW_COUNT key/value rows."""
        self.query_one("#detail-heading", Label).update(heading)
        for i, (key, val) in enumerate(rows[: self._DETAIL_ROW_COUNT], start=1):
            self.query_one(f"#detail-k{i}", Label).update(key)
            self.query_one(f"#detail-v{i}", Label).update(val)
        for i in range(len(rows) + 1, self._DETAIL_ROW_COUNT + 1):
            self.query_one(f"#detail-k{i}", Label).update("")
            self.query_one(f"#detail-v{i}", Label).update("")

    def _show_case_detail(self, case_id: int) -> None:
        from core.models import Case, Evidence

        with get_session() as session:
            case = session.get(Case, case_id)
            if not case:
                return
            count = len(
                session.exec(select(Evidence).where(Evidence.case_id == case_id)).all()
            )
            case_number = case.case_number
            examiner = case.examiner
            description = case.description
            created = case.created_at.strftime("%Y-%m-%d")

        self._set_detail_rows(
            "CASE DETAILS",
            [
                ("Case Number:", case_number),
                ("Examiner:", examiner),
                ("Created:", created),
                ("Acquisitions:", str(count)),
                ("Description:", description),
            ],
        )

    def _show_evidence_detail(self, evidence_id: int) -> None:
        from core.models import Evidence

        with get_session() as session:
            ev = session.get(Evidence, evidence_id)
            if not ev:
                return
            label = ev.label
            source_type = ev.source_type.capitalize()
            status = ev.status
            date = ev.started_at.strftime("%Y-%m-%d %H:%M") if ev.started_at else "N/A"
            duration = _duration(ev.started_at, ev.completed_at)
            size = (
                f"{ev.bytes_copied:,} bytes ({_fmt_bytes(ev.bytes_copied)})"
                if ev.bytes_copied
                else "N/A"
            )
            source = ev.source_path or "N/A"
            destination = ev.destination_path or "N/A"
            md5 = ev.md5_hash or "N/A"

        status_markup = {
            "complete": "[green]complete[/green]",
            "failed": "[red]failed[/red]",
            "running": "[yellow]running[/yellow]",
            "cancelled": "cancelled",
        }.get(status, status)

        self._set_detail_rows(
            "ACQUISITION DETAILS",
            [
                ("Label:", label),
                ("Type:", source_type),
                ("Status:", status_markup),
                ("Date:", date),
                ("Duration:", duration),
                ("Image Size:", size),
                ("Source:", source),
                ("Destination:", destination),
                ("MD5:", md5),
            ],
        )

    def _show_recovery_detail(self, recovery_id: int) -> None:
        from core.models import Recovery, RecoveredFile
        from sqlmodel import select

        with get_session() as session:
            rec = session.get(Recovery, recovery_id)
            if not rec:
                return
            tool = rec.tool.capitalize()
            status = rec.status
            date = (
                rec.started_at.strftime("%Y-%m-%d %H:%M") if rec.started_at else "N/A"
            )
            duration = _duration(rec.started_at, rec.completed_at)
            file_count = str(rec.file_count) if rec.file_count is not None else "N/A"
            output_dir = rec.output_directory or "N/A"
            error = rec.error_message or ""
            hashed_count = len(
                session.exec(
                    select(RecoveredFile).where(
                        RecoveredFile.recovery_id == recovery_id
                    )
                ).all()
            )

        status_markup = {
            "complete": "[green]complete[/green]",
            "failed": "[red]failed[/red]",
            "running": "[yellow]running[/yellow]",
            "cancelled": "cancelled",
        }.get(status, status)

        rows = [
            ("Tool:", tool),
            ("Status:", status_markup),
            ("Date:", date),
            ("Duration:", duration),
            ("Files:", file_count),
            ("Hashed:", f"{hashed_count} files" if hashed_count else "No"),
            ("Output:", output_dir),
        ]
        if error:
            rows.append(("Error:", error))

        self._set_detail_rows("RECOVERY DETAILS", rows)

    # ── Button and action handlers ────────────────────────────────────────────

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-new-case":
            self.action_new_case()
        elif event.button.id == "btn-new-acq":
            self.action_new_acquisition()
        elif event.button.id == "btn-recover":
            self.action_recover()
        elif event.button.id == "btn-browse":
            self.action_browse_files()
        elif event.button.id == "btn-verify":
            self.action_verify_files()
        elif event.button.id == "btn-delete":
            self.action_delete_selected()
        elif event.button.id == "btn-quick-tools":
            self.action_quick_tools()
        elif event.button.id == "btn-select-library":
            self.action_select_library()
        elif event.button.id == "btn-create-library":
            self.action_create_library()

    def action_quick_tools(self) -> None:
        from screens.quick_tools import QuickToolsScreen

        self.app.push_screen(QuickToolsScreen())

    def action_select_library(self) -> None:
        from screens.dir_picker import DirectoryPickerModal

        def on_picked(path: str | None) -> None:
            if path is None:
                return
            library = Path(path)
            set_library(library)
            set_last_library(library)
            self._sync_library_state()

        self.app.push_screen(DirectoryPickerModal(), on_picked)

    def action_create_library(self) -> None:
        from screens.dir_picker import DirectoryPickerModal

        def on_parent_picked(parent: str | None) -> None:
            if parent is None:
                return
            from screens.library_name import LibraryNameModal

            def on_named(library_path: str | None) -> None:
                if library_path is None:
                    return
                set_last_library(Path(library_path))
                self._sync_library_state()

            self.app.push_screen(LibraryNameModal(parent_dir=parent), on_named)

        self.app.push_screen(DirectoryPickerModal(), on_parent_picked)

    def action_new_acquisition(self) -> None:
        data = self._selected_node_data
        if not data or data.get("type") != "case":
            return
        from screens.acq_type import AcquisitionTypeScreen

        self.app.push_screen(AcquisitionTypeScreen(case_id=data["id"]))

    def action_recover(self) -> None:
        """Open the recovery screen for the highlighted complete disk evidence item."""
        data = self._selected_node_data
        if (
            not data
            or data.get("type") != "evidence"
            or data.get("status") != "complete"
            or data.get("source_type") != "disk"
        ):
            return
        from screens.recovery import RecoveryScreen

        self.app.push_screen(RecoveryScreen(evidence_id=data["id"]))

    def action_browse_files(self) -> None:
        """Open the recovered file browser for the highlighted recovery node."""
        data = self._selected_node_data
        if not data or data.get("type") != "recovery":
            return
        from screens.recovery_browser import RecoveryBrowserScreen

        self.app.push_screen(RecoveryBrowserScreen(recovery_id=data["id"]))

    def action_verify_files(self) -> None:
        """Open the hash verification screen for the highlighted complete recovery node."""
        data = self._selected_node_data
        if (
            not data
            or data.get("type") != "recovery"
            or data.get("status") != "complete"
        ):
            return
        from screens.recovery_verify import RecoveryVerifyScreen

        self.app.push_screen(RecoveryVerifyScreen(recovery_id=data["id"]))

    def action_new_case(self) -> None:
        if get_current_library() is None:
            return
        from screens.new_case import NewCaseScreen

        self.app.push_screen(NewCaseScreen(), self._on_case_created)

    def _on_case_created(self, case_id: int | None) -> None:
        if case_id is not None:
            self._load_cases()
            from screens.acq_type import AcquisitionTypeScreen

            self.app.push_screen(AcquisitionTypeScreen(case_id=case_id))

    # ── Delete ────────────────────────────────────────────────────────────────

    def action_delete_selected(self) -> None:
        data = self._selected_node_data
        if not data:
            return

        node_type = data.get("type")

        if node_type == "case":
            message = (
                f"Delete case '{data['case_number']}' and ALL its acquisitions?\n\n"
                "All image files on disk will also be removed.\n"
                "This cannot be undone."
            )
        elif node_type == "evidence":
            message = (
                f"Delete acquisition '{data['label']}'?\n\n"
                "The image file and associated files on disk will also be removed.\n"
                "This cannot be undone."
            )
        else:
            # Recovery nodes are not directly deletable — deleting the parent
            # evidence item removes them along with the output directory.
            return

        def on_confirmed(confirmed: bool) -> None:
            if not confirmed:
                return
            if node_type == "case":
                self._do_delete_case(data["id"])
            else:
                self._do_delete_evidence(data["id"])
            self._load_cases()

        self.app.push_screen(ConfirmDeleteModal(message), on_confirmed)

    def _do_delete_evidence(self, evidence_id: int) -> None:
        from core.models import Evidence, AcquisitionLog, Recovery

        with get_session() as session:
            evidence = session.get(Evidence, evidence_id)
            if not evidence:
                return

            dest_dir = Path(evidence.destination_path).parent

            logs = session.exec(
                select(AcquisitionLog).where(AcquisitionLog.evidence_id == evidence_id)
            ).all()
            for log in logs:
                session.delete(log)

            recoveries = session.exec(
                select(Recovery).where(Recovery.evidence_id == evidence_id)
            ).all()
            for rec in recoveries:
                session.delete(rec)

            session.delete(evidence)
            session.commit()

        library = get_current_library()
        if library and _is_within(dest_dir, library) and dest_dir.exists():
            try:
                shutil.rmtree(dest_dir)
            except OSError:
                pass

    def _do_delete_case(self, case_id: int) -> None:
        from core.models import Case, Evidence, AcquisitionLog, Recovery

        library = get_current_library()
        case_dirs: set[Path] = set()
        case_number: str = ""

        with get_session() as session:
            case = session.get(Case, case_id)
            if not case:
                return

            case_number = case.case_number

            evidences = session.exec(
                select(Evidence).where(Evidence.case_id == case_id)
            ).all()

            for ev in evidences:
                case_dirs.add(Path(ev.destination_path).parent.parent)

                logs = session.exec(
                    select(AcquisitionLog).where(AcquisitionLog.evidence_id == ev.id)
                ).all()
                for log in logs:
                    session.delete(log)

                recoveries = session.exec(
                    select(Recovery).where(Recovery.evidence_id == ev.id)
                ).all()
                for rec in recoveries:
                    session.delete(rec)

                session.delete(ev)

            session.delete(case)
            session.commit()

        if not case_dirs and library and case_number:
            candidate = library / case_number.replace("/", "-").lstrip(".")
            if candidate.exists():
                case_dirs.add(candidate)

        if library:
            for case_dir in case_dirs:
                if _is_within(case_dir, library) and case_dir.exists():
                    try:
                        shutil.rmtree(case_dir)
                    except OSError:
                        pass


def _fmt_bytes(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"


def _duration(start, end) -> str:
    if start is None or end is None:
        return "N/A"
    total = int((end - start).total_seconds())
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _is_within(path: Path, parent: Path) -> bool:
    """Return True if path is inside parent (prevents deleting outside the library)."""
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False
