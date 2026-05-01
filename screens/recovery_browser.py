"""
Recovered file browser screen.

Displays the files produced by a completed recovery run in a DataTable,
showing filename, type, size, and MD5 hash (if verification has been run).

Can be opened with a recovery_id (case-linked runs, looks up the DB record)
or with output_dir + tool directly (Quick Tools runs, no DB record needed).
Files are enumerated from disk, so the view is always live.
"""

from pathlib import Path

from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Button, DataTable, Footer, Header, Label
from textual.containers import Horizontal, Vertical


def _fmt_bytes(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"


_TOOL_OUTPUT_DESCRIPTIONS = {
    "photorec": (
        "Files are grouped into numbered recovery folders by file type. "
        "Original filenames are not preserved — each recovered file is renamed using its type and a sequence number."
    ),
    "foremost": (
        "Files are sorted into subdirectories by type (jpg/, pdf/, etc.). "
        "Original filenames are not preserved."
    ),
    "extundelete": (
        "Files are in RECOVERED_FILES/ with the original directory structure "
        "and filenames where the journal allowed reconstruction."
    ),
    "ntfsundelete": (
        "Files are recovered directly into the output folder. "
        "Original filenames are preserved where the MFT entry was intact."
    ),
}


class RecoveryBrowserScreen(Screen):
    """Browse the files produced by a recovery run."""

    BINDINGS = [("escape", "action_go_back", "Back")]

    def __init__(
        self,
        recovery_id: int | None = None,
        output_dir: str | None = None,
        tool: str | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._recovery_id = recovery_id
        self._output_dir = output_dir
        self._tool = tool

    def compose(self) -> ComposeResult:
        yield Header()
        yield Vertical(
            Label("", id="rb-heading"),
            Label("", id="rb-meta", classes="meta"),
            Label("", id="rb-desc", classes="meta"),
            Label("", id="rb-status", classes="meta"),
            DataTable(id="rb-table", cursor_type="row"),
            Horizontal(
                Button("Back", id="btn-rb-back"),
                id="rb-buttons",
            ),
            id="rb-panel",
        )
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#rb-table", DataTable)
        table.add_columns("Filename", "Type", "Size", "MD5")
        self._set_status("Loading files...")
        self.run_worker(self._load_files, thread=True)

    def _load_files(self) -> None:
        """Worker: resolve tool/output_dir then enumerate files and any stored hashes."""
        from core.recovery import enumerate_recovered_files

        # Resolve source of truth: DB record or direct parameters.
        if self._recovery_id is not None:
            from core.database import get_session
            from core.models import Recovery, RecoveredFile
            from sqlmodel import select

            with get_session() as session:
                rec = session.get(Recovery, self._recovery_id)
                if not rec:
                    self.app.call_from_thread(
                        self._set_status, "Recovery record not found."
                    )
                    return
                tool = rec.tool
                output_dir = rec.output_directory
                hashed_rows = session.exec(
                    select(RecoveredFile).where(
                        RecoveredFile.recovery_id == self._recovery_id
                    )
                ).all()
                hash_map = {rf.file_path: rf.md5_hash or "" for rf in hashed_rows}
        else:
            tool = self._tool or "photorec"
            output_dir = self._output_dir or ""
            hash_map = {}

        self.app.call_from_thread(
            self.query_one("#rb-heading", Label).update,
            f"Recovered Files — {tool}",
        )
        self.app.call_from_thread(
            self.query_one("#rb-meta", Label).update,
            f"Output: {output_dir}",
        )
        self.app.call_from_thread(
            self.query_one("#rb-desc", Label).update,
            _TOOL_OUTPUT_DESCRIPTIONS.get(tool, ""),
        )

        files = enumerate_recovered_files(output_dir, tool)

        if not files:
            self.app.call_from_thread(
                self._set_status, "No recovered files found in output directory."
            )
            return

        rows = []
        for rel_path, file_type, file_size in files:
            filename = Path(rel_path).name
            size_str = _fmt_bytes(file_size)
            md5 = hash_map.get(rel_path, "")
            rows.append((filename, file_type, size_str, md5))

        self.app.call_from_thread(self._populate_table, rows)

    def _populate_table(self, rows: list[tuple]) -> None:
        table = self.query_one("#rb-table", DataTable)
        for row in rows:
            table.add_row(*row)
        self._set_status(f"{len(rows)} files")

    def _set_status(self, msg: str) -> None:
        self.query_one("#rb-status", Label).update(msg)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-rb-back":
            self.action_go_back()

    def action_go_back(self) -> None:
        self.app.pop_screen()
