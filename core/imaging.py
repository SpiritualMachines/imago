"""
Forensic disk imaging via dc3dd, ewfacquire, and aff4imager.

dc3dd wraps GNU dd with forensic features: dual hashing, sector-by-sector
error handling, and a structured log file written alongside the image.

ewfacquire (from libewf / ewftools) produces Expert Witness Format images
(.E01) with embedded metadata, compression, and internal hash verification.
E01 is the standard format for commercial forensic tools (EnCase, FTK, Autopsy).

aff4imager (from c-aff4) produces Advanced Forensic Format 4 images (.aff4),
an open standard with metadata, compression, and encryption support. AFF4 tools
are not available in standard Fedora or Ubuntu repositories; installation requires
building from source or using a third-party package.

All functions accept plain Python callbacks so this module has no Textual
dependency and can be tested independently or called from a CLI.
"""

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Callable, Optional


# ── dc3dd regexes ─────────────────────────────────────────────────────────────

# dc3dd pads both parenthesised groups with spaces, e.g.:
#   33554432 bytes ( 32 M ) copied ( 100% ), 0.402551 s, 79 M/s
_PROGRESS_RE = re.compile(
    r"\s*(\d+)\s+bytes?\s+\([^)]+\)\s+copied\s+\(\s*(\d+)\s*%\s*\),\s+([\d.]+)\s+s,\s+([\d.]+\s+\S+/s)"
)

# dc3dd prints the hex digest first, then the algorithm in parentheses:
#   8f6324e5aaf52fd5dc7427f9435e1298 (md5)
#   854f1b6c... (sha256)
_HASH_RE = re.compile(
    r"^\s*([0-9a-f]{32,})\s+\((md5|sha-?256)\)\s*$",
    re.IGNORECASE,
)

# ── ewfacquire regexes ────────────────────────────────────────────────────────

# Progress line written to stdout by ewfacquire, e.g.:
#   Status: acquired 32.0 MiB (33554432 bytes), in 1 second(s) with 32.0 MiB/s (...)
_EWF_PROGRESS_RE = re.compile(
    r"Status:\s+acquired\s+[\d.]+\s+\S+\s+\((\d+)\s+bytes\),"
    r"\s+in\s+([\d.]+)\s+second.*?with\s+([\d.]+\s+\S+/s)",
    re.IGNORECASE,
)

# Hash summary lines printed after acquisition completes, e.g.:
#   MD5 hash calculated over data:      8f6324e5aaf52fd5dc7427f9435e1298
_EWF_MD5_RE = re.compile(
    r"MD5 hash calculated over data:\s+([0-9a-f]{32})",
    re.IGNORECASE,
)
_EWF_SHA256_RE = re.compile(
    r"SHA256 hash calculated over data:\s+([0-9a-f]{64})",
    re.IGNORECASE,
)


# ── AFF4 regexes ─────────────────────────────────────────────────────────────
# aff4imager progress lines vary by version; this pattern covers the common form.
# Lines are passed to the log regardless so nothing is lost if it does not match.
_AFF4_PROGRESS_RE = re.compile(
    r"(\d+)\s+MiB.*?(\d+)\s*%",
    re.IGNORECASE,
)

# aff4imager prints hashes in "  <ALGO>: <hex>" form after completion.
_AFF4_MD5_RE = re.compile(
    r"^\s*md5:\s*([0-9a-f]{32})\s*$",
    re.IGNORECASE,
)
_AFF4_SHA256_RE = re.compile(
    r"^\s*sha.?256:\s*([0-9a-f]{64})\s*$",
    re.IGNORECASE,
)


# ── Data classes ──────────────────────────────────────────────────────────────


@dataclass
class DiskProgress:
    """Snapshot of imaging progress at a point in time."""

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


# ── Tool availability ─────────────────────────────────────────────────────────


def check_dc3dd_available() -> bool:
    """Return True if dc3dd is available on the system PATH."""
    try:
        result = subprocess.run(["which", "dc3dd"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def check_ewfacquire_available() -> bool:
    """Return True if ewfacquire is available on the system PATH."""
    try:
        result = subprocess.run(["which", "ewfacquire"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def check_aff4_available() -> bool:
    """Return True if aff4imager is available on the system PATH."""
    try:
        result = subprocess.run(["which", "aff4imager"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


# ── Helpers ───────────────────────────────────────────────────────────────────


def _get_source_size(source: str) -> int:
    """
    Return the byte size of a source device or file.

    Block devices report size 0 via stat() on Linux, so we fall back to
    blockdev --getsize64 for those. Returns 0 if the size cannot be determined.
    """
    try:
        path = Path(source)
        if path.is_file():
            return path.stat().st_size
        result = subprocess.run(
            ["blockdev", "--getsize64", source],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            return int(result.stdout.strip())
    except Exception:
        pass
    return 0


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


# ── dc3dd imaging ─────────────────────────────────────────────────────────────


def run_disk_image(
    source: str,
    destination: str,
    on_progress: Callable[[DiskProgress], None],
    on_log: Callable[[str, str], None],
    cancel_event: Event,
    block_size: int = 512,
    split_size: Optional[str] = None,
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

    # dc3dd writes its own structured log alongside the image.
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

    if split_size:
        # dc3dd splits the output into numbered segment files alongside the primary image.
        cmd += [f"split={split_size}", "splitext=seg"]
        on_log(
            "info",
            f"Segment size: {split_size} — output will be written as multiple segment files.",
        )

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
                on_progress(
                    DiskProgress(
                        bytes_copied=int(m.group(1)),
                        percent=int(m.group(2)),
                        elapsed_s=float(m.group(3)),
                        speed=m.group(4),
                    )
                )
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
            if (
                "permission denied" in stderr_text
                or "operation not permitted" in stderr_text
            ):
                result.error = (
                    "Permission denied — reading block devices requires elevated privileges. "
                    "Restart Imago with: sudo venv/bin/python imago.py"
                )
            else:
                result.error = f"dc3dd exited with code {proc.returncode}"

    # Fall back to parsing the log file if hashes were not captured from stderr.
    if log_file.exists() and (not result.md5 or not result.sha256):
        _parse_hashes_from_log(log_file, result)

    from core.prefs import fix_ownership

    fix_ownership(dest_path)
    if log_file.exists():
        fix_ownership(log_file)

    return result


# ── ewfacquire (E01) imaging ──────────────────────────────────────────────────


def run_disk_image_ewf(
    source: str,
    destination: str,
    on_progress: Callable[[DiskProgress], None],
    on_log: Callable[[str, str], None],
    cancel_event: Event,
    split_size: Optional[str] = None,
) -> ImagingResult:
    """
    Run ewfacquire to create an Expert Witness Format (E01) disk image.

    ewfacquire embeds MD5 and SHA-256 hashes inside the E01 container and
    prints them to stdout on completion. Progress is parsed from status lines
    also written to stdout.

    The destination parameter should end in .E01 (as set by DestinationScreen).
    ewfacquire takes a base path without extension via -t and appends .E01 itself,
    so we strip the extension before building the command.

    The source device is opened read-only by ewfacquire. This function never
    opens or writes to the source path itself.
    """
    dest_path = Path(destination)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    # ewfacquire appends .E01 to the -t target path, so pass the stem only.
    base_path = dest_path.with_suffix("")

    cmd = [
        "ewfacquire",
        "-u",  # unattended — suppress all interactive prompts
        "-t",
        str(base_path),
        "-f",
        "encase6",  # EnCase 6 EWF format, widest tool compatibility
        "-c",
        "none",  # no compression — faster, avoids CPU bottleneck
        "-d",
        "md5",
        "-d",
        "sha256",
    ]

    if split_size:
        # ewfacquire names segments .E01, .E02, .E03 etc. automatically.
        cmd += ["-S", split_size]
        on_log(
            "info",
            f"Segment size: {split_size} — output will be split into .E01/.E02/... segments.",
        )

    cmd.append(source)

    on_log("info", f"Command: {' '.join(cmd)}")
    on_log("info", f"Output: {dest_path}")

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # ewfacquire writes progress to stdout
            stdin=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
    except FileNotFoundError:
        return ImagingResult(
            success=False,
            error=(
                "ewfacquire not found. Install ewftools to image in EWF format. "
                "Fedora: sudo dnf install ewftools  |  Ubuntu: sudo apt install ewf-tools"
            ),
        )

    result = ImagingResult(success=False)
    source_size = _get_source_size(source)

    for line in proc.stdout:
        if cancel_event.is_set():
            proc.terminate()
            result.cancelled = True
            on_log("warn", "EWF acquisition cancelled by user.")
            break

        clean = line.rstrip()
        if not clean:
            continue

        result.log_lines.append(clean)
        on_log("info", clean)

        # Parse progress: "Status: acquired N bytes, in T seconds with S/s"
        pm = _EWF_PROGRESS_RE.match(clean)
        if pm:
            bytes_done = int(pm.group(1))
            elapsed = float(pm.group(2))
            speed = pm.group(3)
            percent = int(bytes_done * 100 / source_size) if source_size > 0 else 0
            result.bytes_copied = bytes_done
            on_progress(
                DiskProgress(
                    bytes_copied=bytes_done,
                    percent=min(percent, 100),
                    elapsed_s=elapsed,
                    speed=speed,
                )
            )
            continue

        # Parse hashes printed after acquisition completes.
        md5m = _EWF_MD5_RE.search(clean)
        if md5m and not result.md5:
            result.md5 = md5m.group(1)

        sha256m = _EWF_SHA256_RE.search(clean)
        if sha256m and not result.sha256:
            result.sha256 = sha256m.group(1)

    proc.wait()

    if not result.cancelled:
        result.success = proc.returncode == 0
        if not result.success:
            log_text = "\n".join(result.log_lines).lower()
            if "permission denied" in log_text or "operation not permitted" in log_text:
                result.error = (
                    "Permission denied — reading block devices requires elevated privileges. "
                    "Restart Imago with: sudo venv/bin/python imago.py"
                )
            else:
                result.error = f"ewfacquire exited with code {proc.returncode}"
        else:
            if not dest_path.exists():
                result.success = False
                result.error = "EWF file was not created — check the output directory."

    from core.prefs import fix_ownership

    if dest_path.exists():
        fix_ownership(dest_path)

    return result


def run_disk_image_aff4(
    source: str,
    destination: str,
    on_progress: Callable[[DiskProgress], None],
    on_log: Callable[[str, str], None],
    cancel_event: Event,
) -> ImagingResult:
    """
    Run aff4imager to create an Advanced Forensic Format 4 (AFF4) disk image.

    aff4imager is the imaging tool from the c-aff4 project. It reads the source
    read-only and writes an AFF4 container to the destination path. Progress and
    hash output are parsed from stdout; lines that do not match a known pattern
    are forwarded to the log unchanged so nothing is lost if the output format
    differs between aff4imager versions.

    The destination parameter should end in .aff4 (as set by DestinationScreen).
    The source device is opened read-only by aff4imager; this function never
    opens or writes to the source path itself.
    """
    dest_path = Path(destination)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        "aff4imager",
        "-i",
        source,
        "-o",
        str(dest_path),
    ]

    on_log("info", f"Command: {' '.join(cmd)}")
    on_log("info", f"Output: {dest_path}")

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
        return ImagingResult(
            success=False,
            error=(
                "aff4imager not found. AFF4 imaging requires the c-aff4 package, "
                "which is not available in standard Fedora or Ubuntu repositories. "
                "See the project documentation for build instructions."
            ),
        )

    result = ImagingResult(success=False)

    for line in proc.stdout:
        if cancel_event.is_set():
            proc.terminate()
            result.cancelled = True
            on_log("warn", "AFF4 acquisition cancelled by user.")
            break

        clean = line.rstrip()
        if not clean:
            continue

        result.log_lines.append(clean)
        on_log("info", clean)

        pm = _AFF4_PROGRESS_RE.search(clean)
        if pm:
            try:
                mib_done = int(pm.group(1))
                percent = int(pm.group(2))
                bytes_done = mib_done * 1024 * 1024
                result.bytes_copied = bytes_done
                on_progress(
                    DiskProgress(
                        bytes_copied=bytes_done,
                        percent=min(percent, 100),
                        elapsed_s=0,
                        speed="--",
                    )
                )
                continue
            except (ValueError, IndexError):
                pass

        md5m = _AFF4_MD5_RE.match(clean)
        if md5m and not result.md5:
            result.md5 = md5m.group(1)

        sha256m = _AFF4_SHA256_RE.match(clean)
        if sha256m and not result.sha256:
            result.sha256 = sha256m.group(1)

    proc.wait()

    if not result.cancelled:
        result.success = proc.returncode == 0
        if not result.success:
            log_text = "\n".join(result.log_lines).lower()
            if "permission denied" in log_text or "operation not permitted" in log_text:
                result.error = (
                    "Permission denied — reading block devices requires elevated privileges. "
                    "Restart Imago with: sudo venv/bin/python imago.py"
                )
            else:
                result.error = f"aff4imager exited with code {proc.returncode}"
        elif not dest_path.exists():
            result.success = False
            result.error = "AFF4 file was not created — check the output directory."

    from core.prefs import fix_ownership

    if dest_path.exists():
        fix_ownership(dest_path)

    return result
