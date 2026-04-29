"""
Forensic disk imaging via dc3dd.

Wraps the dc3dd subprocess, parses real-time stderr progress output,
and returns hash values on completion. All UI callbacks are plain Python
callables so this module has no Textual dependency and can be tested
independently or called from a CLI.
"""

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Callable, Optional


# Matches dc3dd progress lines. dc3dd pads both parenthesised groups with spaces, e.g.:
#     33554432 bytes ( 32 M ) copied ( 100% ), 0.402551 s, 79 M/s
_PROGRESS_RE = re.compile(
    r"\s*(\d+)\s+bytes?\s+\([^)]+\)\s+copied\s+\(\s*(\d+)\s*%\s*\),\s+([\d.]+)\s+s,\s+([\d.]+\s+\S+/s)"
)

# Matches dc3dd hash output lines. dc3dd prints the hex digest first, then the
# algorithm name in parentheses — the opposite of the header format we originally
# assumed. Both input and output hash lines use this format, e.g.:
#   8f6324e5aaf52fd5dc7427f9435e1298 (md5)
#   854f1b6c830842d47382996a02ad6592fb322b7c1200e05b244ca84439fdba32 (sha256)
_HASH_RE = re.compile(
    r"^\s*([0-9a-f]{32,})\s+\((md5|sha-?256)\)\s*$",
    re.IGNORECASE,
)


@dataclass
class DiskProgress:
    """Snapshot of dc3dd progress at a point in time."""

    bytes_copied: int
    percent: int
    elapsed_s: float
    speed: str


@dataclass
class ImagingResult:
    """Final result of a disk imaging operation."""

    success: bool
    bytes_copied: int = 0
    md5: Optional[str] = None
    sha256: Optional[str] = None
    error: Optional[str] = None
    cancelled: bool = False
    log_lines: list[str] = field(default_factory=list)


def check_dc3dd_available() -> bool:
    """Return True if dc3dd is available on the system PATH."""
    try:
        result = subprocess.run(["which", "dc3dd"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def run_disk_image(
    source: str,
    destination: str,
    on_progress: Callable[[DiskProgress], None],
    on_log: Callable[[str, str], None],
    cancel_event: Event,
    block_size: int = 512,
) -> ImagingResult:
    """
    Run dc3dd to create a forensic disk image with hash verification.

    Streams stderr line by line, calling on_progress for progress updates
    and on_log for informational/error lines. The caller is responsible
    for routing these callbacks to the UI via call_from_thread if needed.

    The source device is opened read-only by dc3dd. This function never
    opens or writes to the source path itself.

    cancel_event: set this Event to request graceful cancellation. The
    subprocess is terminated and the partial output file is left in place.
    """
    dest_path = Path(destination)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    # dc3dd writes its own structured log alongside the image
    log_file = dest_path.with_suffix(".dc3dd.log")

    cmd = [
        "dc3dd",
        f"if={source}",
        f"of={destination}",
        "hash=md5",
        "hash=sha256",
        f"ssz={block_size}",
        f"log={log_file}",
        "verb=on",
    ]

    on_log("info", f"Command: {' '.join(cmd)}")

    try:
        proc = subprocess.Popen(
            cmd,
            stderr=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
    except FileNotFoundError:
        return ImagingResult(
            success=False,
            error="dc3dd not found. Install dc3dd to image block devices.",
        )

    result = ImagingResult(success=False)

    for raw_line in proc.stderr:
        if cancel_event.is_set():
            proc.terminate()
            result.cancelled = True
            on_log("warn", "Acquisition cancelled by user.")
            break

        # dc3dd overwrites its progress line using \r. Python's line iterator
        # splits on \n, so one "line" may contain many \r-separated progress
        # snapshots concatenated. Split and process each segment individually
        # so the progress bar receives every update and the final state is captured.
        for segment in raw_line.rstrip("\n").split("\r"):
            line = segment.rstrip()
            if not line:
                continue

            result.log_lines.append(line)

            m = _PROGRESS_RE.match(line)
            if m:
                on_progress(DiskProgress(
                    bytes_copied=int(m.group(1)),
                    percent=int(m.group(2)),
                    elapsed_s=float(m.group(3)),
                    speed=m.group(4),
                ))
                result.bytes_copied = int(m.group(1))
                continue

            hm = _HASH_RE.match(line)
            if hm:
                digest = hm.group(1)
                alg = hm.group(2).lower().replace("-", "")
                if alg == "md5" and not result.md5:
                    result.md5 = digest
                elif alg == "sha256" and not result.sha256:
                    result.sha256 = digest

            on_log("info", line)

    proc.wait()

    if not result.cancelled:
        result.success = proc.returncode == 0
        if not result.success:
            stderr_text = "\n".join(result.log_lines).lower()
            if "permission denied" in stderr_text or "operation not permitted" in stderr_text:
                result.error = (
                    "Permission denied — reading block devices requires elevated privileges. "
                    "Restart Imago with: sudo venv/bin/python imago.py"
                )
            else:
                result.error = f"dc3dd exited with code {proc.returncode}"

    # Fall back to parsing the log file if hashes were not captured from stderr
    if log_file.exists() and (not result.md5 or not result.sha256):
        _parse_hashes_from_log(log_file, result)

    from core.prefs import fix_ownership
    fix_ownership(dest_path)
    if log_file.exists():
        fix_ownership(log_file)

    return result


def _parse_hashes_from_log(log_file: Path, result: ImagingResult) -> None:
    """Extract MD5 and SHA-256 hash values from the dc3dd log file."""
    try:
        for line in log_file.read_text(encoding="utf-8", errors="replace").splitlines():
            hm = _HASH_RE.match(line)
            if hm:
                digest = hm.group(1)
                alg = hm.group(2).lower().replace("-", "")
                if alg == "md5" and not result.md5:
                    result.md5 = digest
                elif alg == "sha256" and not result.sha256:
                    result.sha256 = digest
    except OSError:
        pass
