"""
Block device detection and enumeration.

Parses lsblk JSON output to build a structured list of available
block devices. Loop devices are excluded by default as they are not
valid acquisition targets in normal forensic workflows, but can be
included for development and testing via the include_loop parameter.
"""

import json
import subprocess
from dataclasses import dataclass
from typing import Optional


@dataclass
class BlockDevice:
    """Represents a single block device or partition detected on the system."""

    name: str
    path: str
    size_human: str
    size_bytes: int
    device_type: str  # "disk", "part", "rom", etc.
    model: Optional[str]
    serial: Optional[str]
    vendor: Optional[str]
    fstype: Optional[str]
    mountpoint: Optional[str]
    is_mounted: bool


def list_block_devices(include_loop: bool = False) -> list[BlockDevice]:
    """
    Return all block devices detected by lsblk.

    Loop devices are excluded by default. Pass include_loop=True to show
    them — useful when testing with a loopback image via test_image.sh.

    Calls lsblk with JSON output for reliable, locale-independent parsing.
    Returns an empty list if lsblk is unavailable or fails.
    """
    try:
        result = subprocess.run(
            [
                "lsblk",
                "-J",
                "-b",
                "-o",
                "NAME,SIZE,TYPE,MOUNTPOINT,VENDOR,MODEL,SERIAL,FSTYPE",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []

    if result.returncode != 0:
        return []

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return []

    devices: list[BlockDevice] = []
    for entry in data.get("blockdevices", []):
        _flatten_device(entry, devices, include_loop=include_loop)

    return devices


def check_lsblk_available() -> bool:
    """Return True if lsblk is available on the system PATH."""
    try:
        result = subprocess.run(["which", "lsblk"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def get_device_size_bytes(device_path: str) -> Optional[int]:
    """
    Return the size in bytes of a block device using lsblk.

    Avoids opening the device directly, which could affect forensic
    state on some systems.
    """
    try:
        result = subprocess.run(
            ["lsblk", "-b", "-d", "-n", "-o", "SIZE", device_path],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            return int(result.stdout.strip())
    except (ValueError, subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return None


def _flatten_device(
    entry: dict, out: list[BlockDevice], include_loop: bool = False
) -> None:
    """Recursively flatten the nested lsblk device tree into a flat list."""
    name = entry.get("name", "")
    if name.startswith("loop") and not include_loop:
        return

    try:
        size_bytes = int(entry.get("size") or 0)
    except (ValueError, TypeError):
        size_bytes = 0

    mountpoint = entry.get("mountpoint")
    if isinstance(mountpoint, list):
        mountpoint = mountpoint[0] if mountpoint else None

    out.append(
        BlockDevice(
            name=name,
            path=f"/dev/{name}",
            size_human=_format_bytes(size_bytes),
            size_bytes=size_bytes,
            device_type=entry.get("type", ""),
            model=(entry.get("model") or "").strip() or None,
            serial=(entry.get("serial") or "").strip() or None,
            vendor=(entry.get("vendor") or "").strip() or None,
            fstype=entry.get("fstype") or None,
            mountpoint=mountpoint,
            is_mounted=bool(mountpoint),
        )
    )

    for child in entry.get("children", []):
        _flatten_device(child, out, include_loop=include_loop)


def _format_bytes(size: int) -> str:
    """Return a human-readable string for a byte count."""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"
