"""
Image format conversion functions.

Converts between forensic image formats without requiring a case or database:
  - Raw (.img/.dd/.raw/.bin)  -->  EWF (.E01)   via ewfacquire
  - Raw                       -->  AFF4 (.aff4)  via aff4imager
  - EWF (.E01)                -->  Raw (.raw)    via ewfexport
  - AFF4 (.aff4)              -->  Raw (.img)    via aff4imager -e

All functions accept the same progress/log callback signature as core.imaging
so screen-side wiring is identical to the disk imaging workflow.

ewfexport appends .raw to the output stem automatically; the caller should
pass a destination path that ends in .raw and this module derives the stem.
aff4imager export writes directly to the path given via -o, so .img is used.
"""

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Callable, Optional

from core.imaging import (
    DiskProgress,
    _EWF_PROGRESS_RE,
    _EWF_MD5_RE,
    _EWF_SHA256_RE,
    _AFF4_PROGRESS_RE,
    _AFF4_MD5_RE,
    _AFF4_SHA256_RE,
    _get_source_size,
)


@dataclass
class ConversionResult:
    """Result of an image format conversion operation."""

    success: bool
    bytes_written: int = 0
    md5: Optional[str] = None
    sha256: Optional[str] = None
    error: Optional[str] = None
    cancelled: bool = False
    output_path: Optional[str] = None
    log_lines: list[str] = field(default_factory=list)


# ── Tool availability ─────────────────────────────────────────────────────────


def check_ewfexport_available() -> bool:
    """Return True if ewfexport is available on the system PATH."""
    try:
        result = subprocess.run(["which", "ewfexport"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


# ── Format detection ──────────────────────────────────────────────────────────


def detect_format(path: str) -> Optional[str]:
    """
    Detect the image format from a file extension.

    Returns "raw", "ewf", or "aff4", or None if the extension is not recognised.
    All comparisons are case-insensitive.
    """
    ext = Path(path).suffix.lower()
    if ext in (".img", ".dd", ".raw", ".bin"):
        return "raw"
    if ext == ".e01":
        return "ewf"
    if ext == ".aff4":
        return "aff4"
    return None


# ── Shared helper ─────────────────────────────────────────────────────────────


def _read_proc(
    proc: subprocess.Popen,
    result: ConversionResult,
    cancel_event: Event,
    on_log: Callable[[str, str], None],
    on_progress: Callable[[DiskProgress], None],
    source_size: int,
    progress_re,
    md5_re,
    sha256_re,
    use_aff4_progress: bool = False,
    cancel_msg: str = "Conversion cancelled by user.",
) -> None:
    """
    Read subprocess stdout line by line, parse progress and hashes.

    Extracted to avoid duplicating the read loop across four conversion functions.
    Mutates `result` in place.
    """
    for line in proc.stdout:
        if cancel_event.is_set():
            proc.terminate()
            result.cancelled = True
            on_log("warn", cancel_msg)
            break

        clean = line.rstrip()
        if not clean:
            continue

        result.log_lines.append(clean)
        on_log("info", clean)

        pm = (
            progress_re.search(clean) if use_aff4_progress else progress_re.match(clean)
        )
        if pm:
            try:
                if use_aff4_progress:
                    mib_done = int(pm.group(1))
                    percent = int(pm.group(2))
                    bytes_done = mib_done * 1024 * 1024
                    result.bytes_written = bytes_done
                    on_progress(
                        DiskProgress(
                            bytes_copied=bytes_done,
                            percent=min(percent, 100),
                            elapsed_s=0,
                            speed="--",
                        )
                    )
                else:
                    bytes_done = int(pm.group(1))
                    elapsed = float(pm.group(2))
                    speed = pm.group(3)
                    percent = (
                        int(bytes_done * 100 / source_size) if source_size > 0 else 0
                    )
                    result.bytes_written = bytes_done
                    on_progress(
                        DiskProgress(
                            bytes_copied=bytes_done,
                            percent=min(percent, 100),
                            elapsed_s=elapsed,
                            speed=speed,
                        )
                    )
                continue
            except (ValueError, IndexError):
                pass

        if md5_re:
            md5m = md5_re.search(clean)
            if md5m and not result.md5:
                result.md5 = md5m.group(1)

        if sha256_re:
            sha256m = sha256_re.search(clean)
            if sha256m and not result.sha256:
                result.sha256 = sha256m.group(1)

    proc.wait()


# ── Raw → EWF ─────────────────────────────────────────────────────────────────


def run_raw_to_ewf(
    source: str,
    destination: str,
    on_progress: Callable[[DiskProgress], None],
    on_log: Callable[[str, str], None],
    cancel_event: Event,
) -> ConversionResult:
    """
    Convert a raw disk image to EWF (.E01) format using ewfacquire.

    ewfacquire accepts regular files as input and produces a verified EWF
    container with embedded MD5 and SHA-256 hashes. The destination should
    end in .E01; the stem is passed to ewfacquire via -t and the extension
    is added automatically.
    """
    dest_path = Path(destination)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    base_path = dest_path.with_suffix("")

    cmd = [
        "ewfacquire",
        "-u",
        "-t",
        str(base_path),
        "-f",
        "encase6",
        "-c",
        "none",
        "-d",
        "md5",
        "-d",
        "sha256",
        source,
    ]

    on_log("info", f"Command: {' '.join(cmd)}")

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
        return ConversionResult(
            success=False,
            error=(
                "ewfacquire not found. Install ewftools to convert to EWF format. "
                "Fedora: sudo dnf install ewftools  |  Ubuntu: sudo apt install ewf-tools"
            ),
        )

    result = ConversionResult(success=False)
    source_size = _get_source_size(source)

    _read_proc(
        proc,
        result,
        cancel_event,
        on_log,
        on_progress,
        source_size,
        progress_re=_EWF_PROGRESS_RE,
        md5_re=_EWF_MD5_RE,
        sha256_re=_EWF_SHA256_RE,
    )

    if not result.cancelled:
        result.success = proc.returncode == 0
        if not result.success:
            result.error = f"ewfacquire exited with code {proc.returncode}"
        elif not dest_path.exists():
            result.success = False
            result.error = "EWF file was not created — check the output directory."
        else:
            result.output_path = str(dest_path)

    from core.prefs import fix_ownership

    if dest_path.exists():
        fix_ownership(dest_path)

    return result


# ── Raw → AFF4 ────────────────────────────────────────────────────────────────


def run_raw_to_aff4(
    source: str,
    destination: str,
    on_progress: Callable[[DiskProgress], None],
    on_log: Callable[[str, str], None],
    cancel_event: Event,
) -> ConversionResult:
    """
    Convert a raw disk image to AFF4 format using aff4imager.

    aff4imager accepts regular files as well as block devices for the -i input.
    The destination should end in .aff4.
    """
    dest_path = Path(destination)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = ["aff4imager", "-i", source, "-o", str(dest_path)]

    on_log("info", f"Command: {' '.join(cmd)}")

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
        return ConversionResult(
            success=False,
            error=(
                "aff4imager not found. AFF4 support requires the c-aff4 package. "
                "See project documentation for build instructions."
            ),
        )

    result = ConversionResult(success=False)
    source_size = _get_source_size(source)

    _read_proc(
        proc,
        result,
        cancel_event,
        on_log,
        on_progress,
        source_size,
        progress_re=_AFF4_PROGRESS_RE,
        md5_re=_AFF4_MD5_RE,
        sha256_re=_AFF4_SHA256_RE,
        use_aff4_progress=True,
    )

    if not result.cancelled:
        result.success = proc.returncode == 0
        if not result.success:
            result.error = f"aff4imager exited with code {proc.returncode}"
        elif not dest_path.exists():
            result.success = False
            result.error = "AFF4 file was not created — check the output directory."
        else:
            result.output_path = str(dest_path)

    from core.prefs import fix_ownership

    if dest_path.exists():
        fix_ownership(dest_path)

    return result


# ── EWF → Raw ────────────────────────────────────────────────────────────────


def run_ewf_to_raw(
    source: str,
    destination: str,
    on_progress: Callable[[DiskProgress], None],
    on_log: Callable[[str, str], None],
    cancel_event: Event,
) -> ConversionResult:
    """
    Convert an EWF (.E01) image to raw format using ewfexport.

    ewfexport appends .raw to the target stem regardless of the destination
    extension given. The destination parameter should end in .raw; the stem
    is derived by stripping the suffix, and the actual output is stem.raw.
    """
    dest_path = Path(destination)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    base_path = dest_path.with_suffix("")

    # ewfexport always writes to <stem>.raw regardless of the -t value.
    actual_output = base_path.with_suffix(".raw")

    cmd = [
        "ewfexport",
        "-u",
        "-t",
        str(base_path),
        "-f",
        "raw",
        source,
    ]

    on_log("info", f"Command: {' '.join(cmd)}")
    on_log("info", f"Output: {actual_output}")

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
        return ConversionResult(
            success=False,
            error=(
                "ewfexport not found. Install ewftools to convert from EWF format. "
                "Fedora: sudo dnf install ewftools  |  Ubuntu: sudo apt install ewf-tools"
            ),
        )

    result = ConversionResult(success=False)
    source_size = _get_source_size(source)

    _read_proc(
        proc,
        result,
        cancel_event,
        on_log,
        on_progress,
        source_size,
        progress_re=_EWF_PROGRESS_RE,
        md5_re=_EWF_MD5_RE,
        sha256_re=_EWF_SHA256_RE,
    )

    if not result.cancelled:
        result.success = proc.returncode == 0
        if not result.success:
            result.error = f"ewfexport exited with code {proc.returncode}"
        elif not actual_output.exists():
            result.success = False
            result.error = "Export file was not created — check the output directory."
        else:
            result.output_path = str(actual_output)

    from core.prefs import fix_ownership

    if actual_output.exists():
        fix_ownership(actual_output)

    return result


# ── AFF4 → Raw ───────────────────────────────────────────────────────────────


def run_aff4_to_raw(
    source: str,
    destination: str,
    on_progress: Callable[[DiskProgress], None],
    on_log: Callable[[str, str], None],
    cancel_event: Event,
) -> ConversionResult:
    """
    Export an AFF4 image to raw format using aff4imager.

    Uses the -e flag to export the default data stream. aff4imager writes
    the raw output directly to the path given via -o, so the caller controls
    the output extension. The destination should end in .img.
    """
    dest_path = Path(destination)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = ["aff4imager", "-e", "default", "-o", str(dest_path), source]

    on_log("info", f"Command: {' '.join(cmd)}")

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
        return ConversionResult(
            success=False,
            error=(
                "aff4imager not found. AFF4 support requires the c-aff4 package. "
                "See project documentation for build instructions."
            ),
        )

    result = ConversionResult(success=False)
    source_size = _get_source_size(source)

    _read_proc(
        proc,
        result,
        cancel_event,
        on_log,
        on_progress,
        source_size,
        progress_re=_AFF4_PROGRESS_RE,
        md5_re=None,
        sha256_re=None,
        use_aff4_progress=True,
    )

    if not result.cancelled:
        result.success = proc.returncode == 0
        if not result.success:
            result.error = f"aff4imager exited with code {proc.returncode}"
        elif not dest_path.exists():
            result.success = False
            result.error = "Export file was not created — check the output directory."
        else:
            result.output_path = str(dest_path)

    from core.prefs import fix_ownership

    if dest_path.exists():
        fix_ownership(dest_path)

    return result
