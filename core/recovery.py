"""
File recovery via photorec, foremost, extundelete, and ntfsundelete.

photorec (part of testdisk) runs in scripted /cmd mode with TERM=dumb to
suppress ncurses. Recovered files land in recup_dir.N subdirectories.

foremost carves files by header/footer signatures defined in foremost.conf.
It organises output into per-type subdirectories (jpg/, pdf/, etc.) with a
summary audit.txt. foremost refuses to write into an existing directory, so
output paths are made unique if they already exist.

extundelete recovers deleted files from ext3/ext4 images using inode/journal
records. Output always goes to RECOVERED_FILES/ inside the working directory.

ntfsundelete recovers deleted files from NTFS images using the MFT. Output
files are written directly into the specified output directory.

Both file-carving tools open the source image read-only.
"""

import hashlib
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Callable, Optional


@dataclass
class RecoveryResult:
    """Final result of a photorec file recovery operation."""

    success: bool
    file_count: int = 0
    output_directory: str = ""
    error: Optional[str] = None
    cancelled: bool = False


def check_photorec_available() -> bool:
    """Return True if photorec is available on the system PATH."""
    try:
        result = subprocess.run(["which", "photorec"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def check_foremost_available() -> bool:
    """Return True if foremost is available on the system PATH."""
    try:
        result = subprocess.run(["which", "foremost"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def check_extundelete_available() -> bool:
    """Return True if extundelete is available on the system PATH."""
    try:
        result = subprocess.run(
            ["which", "extundelete"], capture_output=True, timeout=5
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def check_ntfsundelete_available() -> bool:
    """Return True if ntfsundelete is available on the system PATH."""
    try:
        result = subprocess.run(
            ["which", "ntfsundelete"], capture_output=True, timeout=5
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def count_recovered_files(output_dir: Path) -> int:
    """
    Count files written by photorec into its recup_dir.N output subdirectories.

    photorec creates one or more recup_dir.N directories inside output_dir and
    writes each carved file there. Directories and photorec's own report files
    are excluded from the count.
    """
    total = 0
    for recup_dir in output_dir.glob("recup_dir.*"):
        if recup_dir.is_dir():
            total += sum(1 for f in recup_dir.iterdir() if f.is_file())
    return total


def count_extundelete_files(output_dir: Path) -> int:
    """
    Count files recovered by extundelete from its RECOVERED_FILES subdirectory.

    extundelete always writes output to RECOVERED_FILES/ inside whatever directory
    it was launched from (the cwd passed to the subprocess call).
    """
    recovered = output_dir / "RECOVERED_FILES"
    if not recovered.exists():
        return 0
    return sum(1 for f in recovered.rglob("*") if f.is_file())


def count_ntfsundelete_files(output_dir: Path) -> int:
    """Count files recovered by ntfsundelete into the output directory."""
    if not output_dir.exists():
        return 0
    return sum(1 for f in output_dir.iterdir() if f.is_file())


def count_foremost_files(output_dir: Path) -> int:
    """
    Count files carved by foremost across its per-type subdirectories.

    foremost writes each file type into its own subdirectory (jpg/, pdf/, etc.).
    audit.txt in the root is excluded from the count.
    """
    total = 0
    for subdir in output_dir.iterdir():
        if subdir.is_dir():
            total += sum(1 for f in subdir.iterdir() if f.is_file())
    return total


def enumerate_recovered_files(
    output_dir: str,
    tool: str,
) -> list[tuple[str, str, int]]:
    """
    Walk a recovery output directory and return all recovered files.

    Returns a list of (relative_path, file_type, size_bytes) tuples sorted by
    type then filename. file_type is the foremost subdir name for foremost runs,
    or the lowercase extension (without dot) for all other tools.

    Handles the different output layouts produced by each tool:
    - photorec:     recup_dir.N/filename.ext
    - foremost:     type_name/filename
    - extundelete:  RECOVERED_FILES/**/filename
    - ntfsundelete: filename.ext (directly in output_dir)
    """
    out_path = Path(output_dir)
    files: list[tuple[str, str, int]] = []

    if not out_path.exists():
        return files

    if tool == "photorec":
        for recup_dir in sorted(out_path.glob("recup_dir.*")):
            if recup_dir.is_dir():
                for f in sorted(recup_dir.iterdir()):
                    if f.is_file():
                        ext = f.suffix.lstrip(".").lower() or "unknown"
                        rel = str(f.relative_to(out_path))
                        files.append((rel, ext, f.stat().st_size))

    elif tool == "foremost":
        for subdir in sorted(out_path.iterdir()):
            if subdir.is_dir():
                file_type = subdir.name
                for f in sorted(subdir.iterdir()):
                    if f.is_file():
                        rel = str(f.relative_to(out_path))
                        files.append((rel, file_type, f.stat().st_size))

    elif tool == "extundelete":
        recovered = out_path / "RECOVERED_FILES"
        if recovered.exists():
            for f in sorted(recovered.rglob("*")):
                if f.is_file():
                    ext = f.suffix.lstrip(".").lower() or "unknown"
                    rel = str(f.relative_to(out_path))
                    files.append((rel, ext, f.stat().st_size))

    elif tool == "ntfsundelete":
        for f in sorted(out_path.iterdir()):
            if f.is_file():
                ext = f.suffix.lstrip(".").lower() or "unknown"
                files.append((f.name, ext, f.stat().st_size))

    return files


def hash_recovered_files(
    recovery_id: int,
    output_dir: str,
    tool: str,
    on_log: Callable[[str, str], None],
    cancel_event: Event,
) -> int:
    """
    Compute MD5 hashes for all recovered files and store them in the database.

    Clears any existing RecoveredFile rows for this recovery_id before writing
    new ones, so re-running verification always gives a fresh result. Files are
    processed in batches of 100 to keep transaction overhead low.

    Returns the number of files successfully hashed.
    """
    from core.database import get_session
    from core.models import RecoveredFile
    from sqlmodel import select

    files = enumerate_recovered_files(output_dir, tool)
    out_path = Path(output_dir)

    on_log("info", f"Hashing {len(files)} recovered files...")

    with get_session() as session:
        existing = session.exec(
            select(RecoveredFile).where(RecoveredFile.recovery_id == recovery_id)
        ).all()
        for rf in existing:
            session.delete(rf)
        session.commit()

    BATCH_SIZE = 100
    batch: list[RecoveredFile] = []
    hashed = 0

    for i, (rel_path, file_type, file_size) in enumerate(files):
        if cancel_event.is_set():
            on_log("warn", "Hashing cancelled.")
            break

        abs_path = out_path / rel_path
        md5: Optional[str] = None

        try:
            h = hashlib.md5()
            with open(abs_path, "rb") as f:
                while chunk := f.read(1024 * 1024):
                    h.update(chunk)
            md5 = h.hexdigest()
        except OSError as exc:
            on_log("warn", f"Could not hash {rel_path}: {exc}")

        batch.append(
            RecoveredFile(
                recovery_id=recovery_id,
                file_path=rel_path,
                file_type=file_type,
                file_size=file_size,
                md5_hash=md5,
            )
        )
        hashed += 1

        if len(batch) >= BATCH_SIZE:
            with get_session() as session:
                for rf in batch:
                    session.add(rf)
                session.commit()
            batch.clear()
            on_log("info", f"Hashed {hashed} / {len(files)} files...")

    if batch:
        with get_session() as session:
            for rf in batch:
                session.add(rf)
            session.commit()
        on_log("info", f"Hashed {hashed} / {len(files)} files.")

    return hashed


def _unique_output_dir(base: Path) -> Path:
    """
    Return a path that does not yet exist, appending _1, _2, etc. as needed.

    foremost exits with an error if the output directory already exists, so
    callers must guarantee a fresh path before invoking it.
    """
    if not base.exists():
        return base
    i = 1
    while True:
        candidate = base.parent / f"{base.name}_{i}"
        if not candidate.exists():
            return candidate
        i += 1


def run_photorec(
    image_path: str,
    output_dir: str,
    on_log: Callable[[str, str], None],
    cancel_event: Event,
) -> RecoveryResult:
    """
    Run photorec against a disk image in scripted /cmd mode.

    photorec is a curses application. Setting TERM=dumb causes ncurses to fall
    back to plain line output, making stdout capturable. The "search" command
    tells photorec to scan the whole image; it exits automatically when done.

    cancel_event: set this Event to terminate photorec early. The output
    directory will contain whatever files were carved before cancellation.
    """
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    # photorec requires a trailing slash on the output directory path
    cmd = [
        "photorec",
        "/d",
        str(out_path) + "/",
        "/cmd",
        image_path,
        "search",
    ]

    on_log("info", f"Command: {' '.join(cmd)}")
    on_log("info", f"Output directory: {output_dir}")

    # TERM=dumb prevents ncurses from writing control sequences to stdout
    env = {**os.environ, "TERM": "dumb"}

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            bufsize=1,
            env=env,
        )
    except FileNotFoundError:
        return RecoveryResult(
            success=False,
            error=(
                "photorec not found. Install testdisk to use file recovery. "
                "Fedora: sudo dnf install testdisk  |  Ubuntu: sudo apt install testdisk"
            ),
        )

    result = RecoveryResult(success=False, output_directory=output_dir)

    for line in proc.stdout:
        if cancel_event.is_set():
            proc.terminate()
            result.cancelled = True
            on_log("warn", "Recovery cancelled by user.")
            break

        clean = line.strip()
        if clean:
            on_log("info", clean)

    proc.wait()

    if not result.cancelled:
        result.success = proc.returncode == 0
        if not result.success:
            result.error = f"photorec exited with code {proc.returncode}"

    result.file_count = count_recovered_files(out_path)
    on_log("info", f"Recovery complete — {result.file_count} files recovered.")

    from core.prefs import fix_ownership

    fix_ownership(out_path)

    return result


def run_foremost(
    image_path: str,
    output_dir: str,
    on_log: Callable[[str, str], None],
    cancel_event: Event,
) -> RecoveryResult:
    """
    Run foremost against a disk image to carve files by header/footer signatures.

    foremost writes per-type subdirectories (jpg/, pdf/, etc.) and an audit.txt
    summary inside output_dir. It refuses to run if output_dir already exists,
    so a unique path is derived automatically if needed.

    The -v flag enables verbose stdout output so progress can be forwarded to
    the log viewer. The source image is opened read-only by foremost.

    cancel_event: set this Event to terminate foremost early. Partially carved
    files will remain in the output directory.
    """
    out_path = _unique_output_dir(Path(output_dir))

    cmd = ["foremost", "-v", "-i", image_path, "-o", str(out_path)]
    on_log("info", f"Command: {' '.join(cmd)}")
    on_log("info", f"Output directory: {out_path}")

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
    except FileNotFoundError:
        return RecoveryResult(
            success=False,
            error=(
                "foremost not found. Install foremost to use this recovery tool. "
                "Fedora: sudo dnf install foremost  |  Ubuntu: sudo apt install foremost"
            ),
        )

    result = RecoveryResult(success=False, output_directory=str(out_path))

    for line in proc.stdout:
        if cancel_event.is_set():
            proc.terminate()
            result.cancelled = True
            on_log("warn", "Recovery cancelled by user.")
            break

        clean = line.strip()
        if clean:
            on_log("info", clean)

    proc.wait()

    if not result.cancelled:
        result.success = proc.returncode == 0
        if not result.success:
            result.error = f"foremost exited with code {proc.returncode}"

    result.file_count = count_foremost_files(out_path)
    on_log("info", f"Recovery complete — {result.file_count} files recovered.")

    from core.prefs import fix_ownership

    fix_ownership(out_path)

    return result


def run_extundelete(
    image_path: str,
    output_dir: str,
    on_log: Callable[[str, str], None],
    cancel_event: Event,
) -> RecoveryResult:
    """
    Recover deleted files from an ext3/ext4 filesystem image via extundelete.

    extundelete uses inode records and the journal to reconstruct deleted files,
    recovering original filenames and directory structure where the journal still
    holds the necessary metadata. It writes all output to RECOVERED_FILES/ inside
    its working directory, so the subprocess is launched with cwd=output_dir.

    Works on ext3/ext4 images only. Running against other filesystem types will
    produce an error from extundelete itself, visible in the log.
    """
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    # extundelete has no --output-dir flag; it always writes to RECOVERED_FILES/
    # relative to cwd, so we set cwd to the desired output directory.
    cmd = ["extundelete", "--restore-all", image_path]
    on_log("info", f"Command: {' '.join(cmd)}")
    on_log(
        "info", f"Output directory: {out_path} (recovered files in RECOVERED_FILES/)"
    )

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            bufsize=1,
            cwd=str(out_path),
        )
    except FileNotFoundError:
        return RecoveryResult(
            success=False,
            error=(
                "extundelete not found. Install extundelete to recover from ext3/ext4 images. "
                "Fedora: sudo dnf install extundelete  |  Ubuntu: sudo apt install extundelete"
            ),
        )

    result = RecoveryResult(success=False, output_directory=str(out_path))
    bad_magic = False

    for line in proc.stdout:
        if cancel_event.is_set():
            proc.terminate()
            result.cancelled = True
            on_log("warn", "Recovery cancelled by user.")
            break

        clean = line.strip()
        if clean:
            on_log("info", clean)
            if "bad magic number" in clean.lower():
                bad_magic = True

    proc.wait()

    if not result.cancelled:
        result.success = proc.returncode == 0
        if not result.success:
            if bad_magic:
                result.error = (
                    "The image does not contain an ext2/ext3/ext4 filesystem. "
                    "extundelete only works with Linux ext filesystem images. "
                    "If this is a full disk image (with a partition table), extundelete "
                    "must be pointed at a partition image, not the whole disk."
                )
            else:
                result.error = f"extundelete exited with code {proc.returncode}"

    result.file_count = count_extundelete_files(out_path)
    on_log("info", f"Recovery complete — {result.file_count} files recovered.")

    from core.prefs import fix_ownership

    fix_ownership(out_path)

    return result


def run_ntfsundelete(
    image_path: str,
    output_dir: str,
    on_log: Callable[[str, str], None],
    cancel_event: Event,
) -> RecoveryResult:
    """
    Recover deleted files from an NTFS filesystem image via ntfsundelete.

    ntfsundelete reads the Master File Table to find deleted file entries and
    recovers them, preserving original filenames where the MFT entry is intact.
    The -p 0 flag recovers files at any percentage of data recoverability
    (including fragmented or partially overwritten files).

    Works on NTFS images only. Running against other filesystem types will
    produce an error from ntfsundelete itself, visible in the log.
    """
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    cmd = [
        "ntfsundelete",
        image_path,
        "-u",  # undelete mode
        "-m",
        "*",  # match all filenames
        "-p",
        "0",  # recover at any recoverability percentage
        "-d",
        str(out_path),
    ]
    on_log("info", f"Command: {' '.join(cmd)}")
    on_log("info", f"Output directory: {out_path}")

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
    except FileNotFoundError:
        return RecoveryResult(
            success=False,
            error=(
                "ntfsundelete not found. Install ntfsprogs to recover from NTFS images. "
                "Fedora: sudo dnf install ntfsprogs  |  Ubuntu: sudo apt install ntfs-3g"
            ),
        )

    result = RecoveryResult(success=False, output_directory=str(out_path))

    for line in proc.stdout:
        if cancel_event.is_set():
            proc.terminate()
            result.cancelled = True
            on_log("warn", "Recovery cancelled by user.")
            break

        clean = line.strip()
        if clean:
            on_log("info", clean)

    proc.wait()

    if not result.cancelled:
        result.success = proc.returncode == 0
        if not result.success:
            result.error = f"ntfsundelete exited with code {proc.returncode}"

    result.file_count = count_ntfsundelete_files(out_path)
    on_log("info", f"Recovery complete — {result.file_count} files recovered.")

    from core.prefs import fix_ownership

    fix_ownership(out_path)

    return result
