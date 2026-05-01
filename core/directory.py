"""
Directory acquisition via mksquashfs.

Creates a read-only SquashFS image of a source directory, preceded by a
per-file hash manifest. The three-phase workflow is:
  1. Build a hash manifest of every file in the source directory.
  2. Create the SquashFS image with mksquashfs.
  3. Hash the resulting image file for post-acquisition verification.

All progress callbacks are plain Python callables with no Textual dependency.
"""

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Callable, Optional

from core.hashing import hash_directory_manifest, hash_file, write_manifest


# mksquashfs progress lines use carriage returns and look like:
#   [===========================================================-] 1234/1234 100%
_PROGRESS_RE = re.compile(r"\[=*[/\\|]*\s*\]\s+(\d+)/(\d+)\s+(\d+)%")


@dataclass
class DirectoryProgress:
    """Snapshot of mksquashfs progress at a point in time."""

    files_processed: int
    files_total: int
    percent: int


@dataclass
class DirectoryResult:
    """Final result of a directory acquisition."""

    success: bool
    output_path: str = ""
    manifest_path: str = ""
    image_md5: Optional[str] = None
    image_sha256: Optional[str] = None
    file_count: int = 0
    error: Optional[str] = None
    cancelled: bool = False
    log_lines: list[str] = field(default_factory=list)


def check_mksquashfs_available() -> bool:
    """Return True if mksquashfs is available on the system PATH."""
    try:
        result = subprocess.run(["which", "mksquashfs"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def run_directory_acquisition(
    source: str,
    destination: str,
    on_progress: Callable[[DirectoryProgress], None],
    on_log: Callable[[str, str], None],
    cancel_event: Event,
) -> DirectoryResult:
    """
    Acquire a directory as a SquashFS image with a pre-image hash manifest.

    The source directory is never written to. The manifest is generated
    by reading each file; mksquashfs opens files read-only during compression.
    """
    source_path = Path(source)
    dest_path = Path(destination)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    manifest_path = dest_path.with_suffix(".manifest.txt")
    result = DirectoryResult(
        success=False,
        output_path=str(dest_path),
        manifest_path=str(manifest_path),
    )

    # Phase 1: Build per-file hash manifest before imaging begins.
    # This establishes a pre-image baseline for forensic integrity.
    on_log("info", "Phase 1/3: Building pre-image file hash manifest...")
    try:
        manifest = hash_directory_manifest(
            source_path,
            algorithms=["md5", "sha256"],
            progress_callback=lambda f: on_log("info", f"Hashing: {f}"),
        )
        write_manifest(manifest, manifest_path)
        result.file_count = len(manifest)
        on_log(
            "info", f"Manifest complete: {result.file_count} files -> {manifest_path}"
        )
    except (OSError, PermissionError) as exc:
        result.error = f"Manifest failed: {exc}"
        on_log("error", result.error)
        return result

    if cancel_event.is_set():
        result.cancelled = True
        on_log("warn", "Acquisition cancelled by user.")
        return result

    # Phase 2: Create the SquashFS image.
    on_log("info", "Phase 2/3: Creating SquashFS image...")
    cmd = [
        "mksquashfs",
        str(source_path),
        str(dest_path),
        "-noappend",
        "-progress",
        "-no-recovery",
    ]
    on_log("info", f"Command: {' '.join(cmd)}")

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=0,
        )
    except FileNotFoundError:
        result.error = (
            "mksquashfs not found. Install squashfs-tools to acquire directories."
        )
        on_log("error", result.error)
        return result

    _read_squashfs_output(proc, on_progress, on_log, cancel_event, result)
    proc.wait()

    if cancel_event.is_set():
        result.cancelled = True
        on_log("warn", "Acquisition cancelled by user.")
        return result

    if proc.returncode != 0:
        result.error = f"mksquashfs exited with code {proc.returncode}"
        on_log("error", result.error)
        return result

    # Phase 3: Hash the completed output image.
    on_log("info", "Phase 3/3: Computing hash of output image...")
    try:
        hashes = hash_file(dest_path, ["md5", "sha256"])
        result.image_md5 = hashes.get("md5")
        result.image_sha256 = hashes.get("sha256")
        on_log("info", f"Image MD5:    {result.image_md5}")
        on_log("info", f"Image SHA256: {result.image_sha256}")
    except OSError as exc:
        on_log("warn", f"Post-image hash failed: {exc}")

    result.success = True
    on_log("info", "Acquisition complete.")

    from core.prefs import fix_ownership

    fix_ownership(dest_path)
    fix_ownership(manifest_path)

    return result


def _read_squashfs_output(
    proc: subprocess.Popen,
    on_progress: Callable[[DirectoryProgress], None],
    on_log: Callable[[str, str], None],
    cancel_event: Event,
    result: DirectoryResult,
) -> None:
    """
    Read mksquashfs stdout character by character to handle carriage-return
    progress lines. mksquashfs overwrites its progress line using \\r, so
    a naive readline() would block. Accumulates into a buffer and flushes
    on both \\r and \\n.
    """
    buffer = ""
    files_total = max(result.file_count, 1)

    while True:
        if cancel_event.is_set():
            proc.terminate()
            return

        char = proc.stdout.read(1)
        if not char:
            # Flush any remaining buffer content when the stream closes
            if buffer.strip():
                _handle_squashfs_line(
                    buffer.strip(), on_progress, on_log, result, files_total
                )
            break

        if char in ("\r", "\n"):
            line = buffer.strip()
            buffer = ""
            if line:
                _handle_squashfs_line(line, on_progress, on_log, result, files_total)
        else:
            buffer += char


def _handle_squashfs_line(
    line: str,
    on_progress: Callable[[DirectoryProgress], None],
    on_log: Callable[[str, str], None],
    result: DirectoryResult,
    files_total: int,
) -> None:
    """Parse a single mksquashfs output line and dispatch to the appropriate callback."""
    result.log_lines.append(line)

    m = _PROGRESS_RE.search(line)
    if m:
        processed = int(m.group(1))
        total = int(m.group(2))
        percent = int(m.group(3))
        on_progress(
            DirectoryProgress(
                files_processed=processed,
                files_total=total,
                percent=percent,
            )
        )
    else:
        on_log("info", line)
