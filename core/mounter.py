"""
Disk image mounting for forensic analysis.

Supports multiple image formats using loop devices, FUSE mounts, and NBD.
All mounts are strictly read-only to preserve forensic integrity of source images.

Supported formats and the strategy used for each:
  Raw (.img .dd .raw .bin)  — losetup with partition scanning (-P)
  SquashFS (.sqfs .sfs)     — mount -t squashfs
  ISO (.iso)                — mount -t iso9660
  EWF (.e01)                — ewfmount (libewf FUSE) then inner loop mount
  AFF (.aff)                — affuse (afflib FUSE) then inner loop mount
  VMDK/VHD/VHDX/QCOW2      — qemu-nbd then partition scan

Active mounts are tracked in a module-level dict for the lifetime of the
Imago process. Closing Imago without unmounting leaves the mounts in place —
the user must unmount manually via the OS if they do not use the unmount screen.
"""

import glob
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

# Session-level registry: primary_mount_point -> MountRecord
_active_mounts: dict[str, "MountRecord"] = {}

LogCallback = Callable[[str, str], None]


@dataclass
class MountRecord:
    """Tracks all state needed to cleanly reverse a mount operation."""

    image_path: str
    image_type: str
    mount_point: str  # primary mount point for keying/display
    all_mount_points: list[str] = field(
        default_factory=list
    )  # includes partition sub-mounts
    loop_device: Optional[str] = None  # set when losetup was used
    nbd_device: Optional[str] = None  # set when qemu-nbd was used
    fuse_dir: Optional[str] = None  # intermediate FUSE mount point
    read_only: bool = True


@dataclass
class MountResult:
    """Result of a mount attempt."""

    success: bool
    mount_point: str = ""  # comma-separated if multiple partitions were mounted
    error: Optional[str] = None


# Maps lowercase file extension to (human-readable name, strategy key)
_IMAGE_TYPES: dict[str, tuple[str, str]] = {
    ".img": ("Raw Disk Image", "loop"),
    ".dd": ("Raw Disk Image", "loop"),
    ".raw": ("Raw Disk Image", "loop"),
    ".bin": ("Raw Disk Image", "loop"),
    ".sqfs": ("SquashFS", "squashfs"),
    ".sfs": ("SquashFS", "squashfs"),
    ".iso": ("ISO 9660", "iso"),
    ".e01": ("Expert Witness Format (EWF)", "ewf"),
    ".vmdk": ("VMware Disk Image", "nbd"),
    ".vhd": ("Virtual Hard Disk", "nbd"),
    ".vhdx": ("Virtual Hard Disk (VHDX)", "nbd"),
    ".qcow2": ("QCOW2", "nbd"),
    ".qcow": ("QCOW", "nbd"),
    ".aff": ("Advanced Forensic Format", "aff"),
}


def detect_image_type(path: Path) -> tuple[str, str] | None:
    """Return (display_name, strategy) for the image extension, or None if unrecognised."""
    return _IMAGE_TYPES.get(path.suffix.lower())


def list_active_mounts() -> list[MountRecord]:
    """Return all mounts currently tracked by this Imago session."""
    return list(_active_mounts.values())


# ── Internal helpers ──────────────────────────────────────────────────────────


def _run(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _make_mount_dir(label: str) -> Path:
    """Create a unique directory under /tmp/imago_mounts/ and return its Path."""
    base = Path("/tmp/imago_mounts")
    base.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-zA-Z0-9_-]", "_", label)[:40]
    mp = base / safe
    counter = 1
    while mp.exists():
        mp = base / f"{safe}_{counter}"
        counter += 1
    mp.mkdir(parents=True, exist_ok=True)
    return mp


def _try_remove_dir(path: str) -> None:
    try:
        Path(path).rmdir()
    except OSError:
        pass


# ── Public API ────────────────────────────────────────────────────────────────


def mount_image(
    image_path: str, on_log: LogCallback, read_only: bool = True
) -> MountResult:
    """
    Mount a disk image.

    The strategy is chosen by file extension. Unknown extensions fall through
    to the raw loop strategy, which covers any single-filesystem image file.

    SquashFS and ISO 9660 are inherently read-only filesystems — read_only=False
    is silently ignored for those formats. EWF and AFF expose their content via
    a read-only FUSE layer, so read-write is not possible for those formats either.
    """
    path = Path(image_path)
    if not path.exists():
        return MountResult(success=False, error=f"File not found: {image_path}")

    info = detect_image_type(path)
    if info:
        display_name, strategy = info
    else:
        display_name, strategy = "Unknown (attempting raw loop mount)", "loop"

    on_log("info", f"Detected type: {display_name}")
    on_log("info", f"Mode: {'read-only' if read_only else 'read-write'}")

    try:
        if strategy == "squashfs":
            return _mount_squashfs(path, on_log)
        elif strategy == "iso":
            return _mount_iso(path, on_log)
        elif strategy == "ewf":
            return _mount_ewf(path, on_log)
        elif strategy == "nbd":
            return _mount_nbd(path, on_log, read_only)
        elif strategy == "aff":
            return _mount_aff(path, on_log)
        else:
            return _mount_raw(path, on_log, read_only)
    except Exception as exc:
        return MountResult(success=False, error=str(exc))


def unmount_image(mount_point: str, on_log: LogCallback) -> bool:
    """
    Reverse everything done by mount_image for the given mount point.

    Unmounts all partition sub-mounts, releases any loop or NBD device, and
    unmounts any intermediate FUSE mount. Returns True if fully successful.
    """
    record = _active_mounts.get(mount_point)
    if not record:
        on_log("warn", f"No active mount found for: {mount_point}")
        return False

    success = True

    for mp in record.all_mount_points:
        on_log("info", f"Unmounting {mp}")
        r = _run(["umount", mp])
        if r.returncode != 0:
            on_log(
                "warn",
                f"umount failed: {r.stderr.strip()} — retrying with lazy unmount",
            )
            _run(["umount", "-l", mp])
        _try_remove_dir(mp)

    if record.loop_device:
        on_log("info", f"Releasing loop device {record.loop_device}")
        r = _run(["losetup", "-d", record.loop_device])
        if r.returncode != 0:
            on_log("warn", f"losetup -d failed: {r.stderr.strip()}")
            success = False

    if record.nbd_device:
        on_log("info", f"Disconnecting NBD device {record.nbd_device}")
        _run(["qemu-nbd", "--disconnect", record.nbd_device])

    if record.fuse_dir:
        on_log("info", f"Unmounting FUSE layer at {record.fuse_dir}")
        r = _run(["fusermount", "-u", record.fuse_dir])
        if r.returncode != 0:
            _run(["umount", record.fuse_dir])
        _try_remove_dir(record.fuse_dir)

    del _active_mounts[mount_point]
    on_log("info", "Unmount complete.")
    return success


# ── Mount strategies ──────────────────────────────────────────────────────────


def _mount_squashfs(path: Path, on_log: LogCallback) -> MountResult:
    # SquashFS is a read-only filesystem by design; the rw option is ignored.
    mp = _make_mount_dir(path.stem)
    on_log(
        "info",
        f"Mounting SquashFS at {mp} (read-only — SquashFS does not support writes)",
    )
    r = _run(["mount", "-t", "squashfs", "-o", "loop,ro", str(path), str(mp)])
    if r.returncode != 0:
        _try_remove_dir(str(mp))
        return MountResult(success=False, error=r.stderr.strip() or "mount failed")
    record = MountRecord(
        image_path=str(path),
        image_type="squashfs",
        mount_point=str(mp),
        all_mount_points=[str(mp)],
        read_only=True,
    )
    _active_mounts[str(mp)] = record
    return MountResult(success=True, mount_point=str(mp))


def _mount_iso(path: Path, on_log: LogCallback) -> MountResult:
    # ISO 9660 is a read-only filesystem by design; the rw option is ignored.
    mp = _make_mount_dir(path.stem)
    on_log(
        "info",
        f"Mounting ISO 9660 at {mp} (read-only — ISO 9660 does not support writes)",
    )
    r = _run(["mount", "-t", "iso9660", "-o", "loop,ro", str(path), str(mp)])
    if r.returncode != 0:
        _try_remove_dir(str(mp))
        return MountResult(success=False, error=r.stderr.strip() or "mount failed")
    record = MountRecord(
        image_path=str(path),
        image_type="iso9660",
        mount_point=str(mp),
        all_mount_points=[str(mp)],
        read_only=True,
    )
    _active_mounts[str(mp)] = record
    return MountResult(success=True, mount_point=str(mp))


def _mount_raw(path: Path, on_log: LogCallback, read_only: bool = True) -> MountResult:
    """
    Attach a raw disk image as a loop device with partition scanning.

    losetup -P creates a separate /dev/loopXpN device for each partition.
    If the image has no partition table it is mounted directly as a single
    filesystem. The read_only flag controls the losetup and mount options.
    """
    on_log("info", "Attaching image as loop device with partition scanning...")
    losetup_cmd = ["losetup", "-f", "--show", "-P"]
    if read_only:
        losetup_cmd.append("--read-only")
    losetup_cmd.append(str(path))

    r = _run(losetup_cmd)
    if r.returncode != 0:
        return MountResult(success=False, error=r.stderr.strip() or "losetup failed")

    loop_dev = r.stdout.strip()
    on_log("info", f"Loop device: {loop_dev}")

    # Kernel may take a moment to expose partition nodes after losetup returns.
    time.sleep(0.5)
    partitions = sorted(glob.glob(f"{loop_dev}p*"))

    mount_opt = "ro" if read_only else "rw"
    all_mps: list[str] = []

    if partitions:
        on_log("info", f"Found {len(partitions)} partition(s)")
        for part in partitions:
            pname = Path(part).name
            mp = _make_mount_dir(f"{path.stem}_{pname}")
            on_log("info", f"Mounting {part} at {mp}")
            r = _run(["mount", "-o", mount_opt, part, str(mp)])
            if r.returncode == 0:
                all_mps.append(str(mp))
                on_log("info", f"Mounted: {pname} -> {mp}")
            else:
                on_log("warn", f"Could not mount {pname}: {r.stderr.strip()}")
                _try_remove_dir(str(mp))
    else:
        # No partition table — treat as a single filesystem image.
        mp = _make_mount_dir(path.stem)
        on_log(
            "info", f"No partition table found — mounting as single filesystem at {mp}"
        )
        r = _run(["mount", "-o", mount_opt, loop_dev, str(mp)])
        if r.returncode == 0:
            all_mps.append(str(mp))
        else:
            _run(["losetup", "-d", loop_dev])
            _try_remove_dir(str(mp))
            return MountResult(success=False, error=r.stderr.strip() or "mount failed")

    if not all_mps:
        _run(["losetup", "-d", loop_dev])
        return MountResult(
            success=False,
            error="No partitions could be mounted (unsupported filesystem?)",
        )

    primary = all_mps[0]
    record = MountRecord(
        image_path=str(path),
        image_type="raw",
        mount_point=primary,
        all_mount_points=all_mps,
        loop_device=loop_dev,
        read_only=read_only,
    )
    _active_mounts[primary] = record
    return MountResult(success=True, mount_point=", ".join(all_mps))


def _mount_inner_loop(
    device: Path, image_path: str, label: str, on_log: LogCallback
) -> MountResult:
    """
    Attach a FUSE-exposed inner image file as a loop device and mount its partitions.

    EWF and AFF FUSE layers always expose the inner image read-only, so this
    function always uses --read-only on losetup and ro on mount regardless of
    any caller preference. image_path is the original source path for display.
    """
    r = _run(["losetup", "-f", "--show", "-P", "--read-only", str(device)])
    if r.returncode != 0:
        return MountResult(
            success=False, error=r.stderr.strip() or "losetup failed on inner image"
        )

    loop_dev = r.stdout.strip()
    on_log("info", f"Loop device: {loop_dev}")
    time.sleep(0.5)
    partitions = sorted(glob.glob(f"{loop_dev}p*"))

    all_mps: list[str] = []

    if partitions:
        for part in partitions:
            pname = Path(part).name
            mp = _make_mount_dir(f"{label}_{pname}")
            r = _run(["mount", "-o", "ro", part, str(mp)])
            if r.returncode == 0:
                all_mps.append(str(mp))
                on_log("info", f"Mounted: {pname} -> {mp}")
            else:
                on_log("warn", f"Could not mount {pname}: {r.stderr.strip()}")
                _try_remove_dir(str(mp))
    else:
        mp = _make_mount_dir(label)
        r = _run(["mount", "-o", "ro", loop_dev, str(mp)])
        if r.returncode == 0:
            all_mps.append(str(mp))
        else:
            _run(["losetup", "-d", loop_dev])
            _try_remove_dir(str(mp))
            return MountResult(success=False, error=r.stderr.strip() or "mount failed")

    if not all_mps:
        _run(["losetup", "-d", loop_dev])
        return MountResult(success=False, error="No partitions could be mounted")

    primary = all_mps[0]
    record = MountRecord(
        image_path=image_path,
        image_type="raw",
        mount_point=primary,
        all_mount_points=all_mps,
        loop_device=loop_dev,
        read_only=True,
    )
    _active_mounts[primary] = record
    return MountResult(success=True, mount_point=", ".join(all_mps))


def _mount_ewf(path: Path, on_log: LogCallback) -> MountResult:
    """
    Mount an Expert Witness Format image via ewfmount.

    ewfmount creates a FUSE mount exposing the image content as a file named
    ewf1. That file is then mounted as a loop device using the standard raw
    strategy. The fuse_dir is stored in the record so unmount can clean it up.
    """
    r = _run(["which", "ewfmount"])
    if r.returncode != 0:
        return MountResult(
            success=False,
            error=(
                "ewfmount not found. "
                "Fedora: sudo dnf install libewf  |  Ubuntu: sudo apt install ewf-tools"
            ),
        )

    fuse_dir = _make_mount_dir(f"{path.stem}_ewf_fuse")
    on_log("info", f"Mounting EWF via ewfmount at {fuse_dir}")
    r = _run(["ewfmount", str(path), str(fuse_dir)], timeout=60)
    if r.returncode != 0:
        _try_remove_dir(str(fuse_dir))
        return MountResult(success=False, error=r.stderr.strip() or "ewfmount failed")

    ewf1 = fuse_dir / "ewf1"
    if not ewf1.exists():
        _run(["fusermount", "-u", str(fuse_dir)])
        _try_remove_dir(str(fuse_dir))
        return MountResult(success=False, error="ewfmount did not expose ewf1")

    on_log(
        "info",
        "EWF FUSE layer ready — mounting inner image (read-only; EWF FUSE is always RO)...",
    )
    result = _mount_inner_loop(ewf1, str(path), path.stem, on_log)

    if not result.success:
        _run(["fusermount", "-u", str(fuse_dir)])
        _try_remove_dir(str(fuse_dir))
        return result

    # Patch the record to include the FUSE directory so unmount can tear it down.
    primary = result.mount_point.split(", ")[0]
    if primary in _active_mounts:
        _active_mounts[primary].fuse_dir = str(fuse_dir)
        _active_mounts[primary].image_type = "ewf"

    return result


def _mount_aff(path: Path, on_log: LogCallback) -> MountResult:
    """
    Mount an Advanced Forensic Format image via affuse.

    affuse exposes the raw image content as a file inside a FUSE mount directory.
    That file is then attached as a loop device and its partitions are mounted.
    """
    r = _run(["which", "affuse"])
    if r.returncode != 0:
        return MountResult(
            success=False,
            error=(
                "affuse not found. "
                "Fedora: sudo dnf install afflib-tools  |  Ubuntu: sudo apt install afflib-tools"
            ),
        )

    fuse_dir = _make_mount_dir(f"{path.stem}_aff_fuse")
    on_log("info", f"Mounting AFF via affuse at {fuse_dir}")
    r = _run(["affuse", str(path), str(fuse_dir)], timeout=60)
    if r.returncode != 0:
        _try_remove_dir(str(fuse_dir))
        return MountResult(success=False, error=r.stderr.strip() or "affuse failed")

    inner_files = list(fuse_dir.iterdir())
    if not inner_files:
        _run(["fusermount", "-u", str(fuse_dir)])
        _try_remove_dir(str(fuse_dir))
        return MountResult(success=False, error="affuse did not expose any files")

    inner = inner_files[0]
    on_log(
        "info",
        f"AFF FUSE layer ready — inner file: {inner.name} (read-only; AFF FUSE is always RO)",
    )
    result = _mount_inner_loop(inner, str(path), path.stem, on_log)

    if not result.success:
        _run(["fusermount", "-u", str(fuse_dir)])
        _try_remove_dir(str(fuse_dir))
        return result

    primary = result.mount_point.split(", ")[0]
    if primary in _active_mounts:
        _active_mounts[primary].fuse_dir = str(fuse_dir)
        _active_mounts[primary].image_type = "aff"

    return result


def _find_free_nbd() -> str | None:
    """
    Find a free /dev/nbd* device by checking the block size reported in /sys.

    A size of 0 means the NBD device is not connected to anything. The kernel
    must have loaded the nbd module before this is called.
    """
    for i in range(16):
        dev = f"/dev/nbd{i}"
        if not Path(dev).exists():
            continue
        size_file = Path(f"/sys/block/nbd{i}/size")
        if size_file.exists():
            try:
                if int(size_file.read_text().strip()) == 0:
                    return dev
            except (OSError, ValueError):
                continue
    return None


def _mount_nbd(path: Path, on_log: LogCallback, read_only: bool = True) -> MountResult:
    """
    Mount a VMDK, VHD, VHDX, or QCOW2 image via qemu-nbd.

    qemu-nbd connects the image to a /dev/nbdX device. The kernel then
    exposes any partitions as /dev/nbdXpN devices. The read_only flag controls
    both the qemu-nbd connection mode and the mount options.
    """
    r = _run(["which", "qemu-nbd"])
    if r.returncode != 0:
        return MountResult(
            success=False,
            error=(
                "qemu-nbd not found. "
                "Fedora: sudo dnf install qemu-img  |  Ubuntu: sudo apt install qemu-utils"
            ),
        )

    # Ensure the nbd kernel module is loaded (max_part=8 allows up to 8 partitions per device).
    _run(["modprobe", "nbd", "max_part=8"])
    time.sleep(0.5)

    nbd_dev = _find_free_nbd()
    if not nbd_dev:
        return MountResult(
            success=False,
            error="No free NBD device available (/dev/nbd0 through /dev/nbd15)",
        )

    on_log("info", f"Connecting {path.name} to {nbd_dev}")
    nbd_cmd = ["qemu-nbd"]
    if read_only:
        nbd_cmd.append("--read-only")
    nbd_cmd += [f"--connect={nbd_dev}", str(path)]

    r = _run(nbd_cmd, timeout=60)
    if r.returncode != 0:
        return MountResult(
            success=False, error=r.stderr.strip() or "qemu-nbd connect failed"
        )

    # Allow the kernel time to detect and expose partition nodes.
    time.sleep(1)
    partitions = sorted(glob.glob(f"{nbd_dev}p*"))

    mount_opt = "ro" if read_only else "rw"
    all_mps: list[str] = []

    if partitions:
        on_log("info", f"Found {len(partitions)} partition(s)")
        for part in partitions:
            pname = Path(part).name
            mp = _make_mount_dir(f"{path.stem}_{pname}")
            on_log("info", f"Mounting {part} at {mp}")
            r = _run(["mount", "-o", mount_opt, part, str(mp)])
            if r.returncode == 0:
                all_mps.append(str(mp))
                on_log("info", f"Mounted: {pname} -> {mp}")
            else:
                on_log("warn", f"Could not mount {pname}: {r.stderr.strip()}")
                _try_remove_dir(str(mp))
    else:
        mp = _make_mount_dir(path.stem)
        on_log("info", f"No partitions found — mounting {nbd_dev} directly at {mp}")
        r = _run(["mount", "-o", mount_opt, nbd_dev, str(mp)])
        if r.returncode == 0:
            all_mps.append(str(mp))
        else:
            _run(["qemu-nbd", "--disconnect", nbd_dev])
            _try_remove_dir(str(mp))
            return MountResult(success=False, error=r.stderr.strip() or "mount failed")

    if not all_mps:
        _run(["qemu-nbd", "--disconnect", nbd_dev])
        return MountResult(success=False, error="No partitions could be mounted")

    primary = all_mps[0]
    record = MountRecord(
        image_path=str(path),
        image_type=path.suffix.lstrip(".").lower(),
        mount_point=primary,
        all_mount_points=all_mps,
        nbd_device=nbd_dev,
        read_only=read_only,
    )
    _active_mounts[primary] = record
    return MountResult(success=True, mount_point=", ".join(all_mps))
