"""
File and directory hashing utilities.

Provides multi-algorithm hash computation with chunked reads to avoid
loading large forensic images into memory. Used for both pre-image
file manifests and post-image verification.
"""

import hashlib
from pathlib import Path
from typing import Callable, Optional


CHUNK_SIZE = 1024 * 1024  # 1 MB chunks to limit memory use on large images


def hash_file(
    path: Path | str,
    algorithms: list[str] = ("md5", "sha256"),
    progress_callback: Optional[Callable[[int], None]] = None,
) -> dict[str, str]:
    """
    Compute one or more hashes of a file without loading it fully into memory.

    Returns a dict mapping algorithm name to hex digest string.
    progress_callback receives the running total bytes read, suitable for
    driving a progress bar when hashing large images.
    """
    hashers = {alg: hashlib.new(alg) for alg in algorithms}
    bytes_read = 0

    with open(path, "rb") as f:
        while chunk := f.read(CHUNK_SIZE):
            for h in hashers.values():
                h.update(chunk)
            bytes_read += len(chunk)
            if progress_callback:
                progress_callback(bytes_read)

    return {alg: h.hexdigest() for alg, h in hashers.items()}


def hash_directory_manifest(
    directory: Path | str,
    algorithms: list[str] = ("md5", "sha256"),
    progress_callback: Optional[Callable[[str], None]] = None,
) -> dict[str, dict[str, str]]:
    """
    Walk a directory and compute hashes for every file.

    Returns a dict mapping each file's path relative to the source directory
    to a dict of algorithm->hex_digest. Unreadable files are recorded with
    an "error" key instead of a hash, preserving the manifest's completeness.

    progress_callback receives the relative path of each file as it is hashed,
    suitable for updating a log viewer.
    """
    directory = Path(directory)
    manifest: dict[str, dict[str, str]] = {}

    for file_path in sorted(directory.rglob("*")):
        if not file_path.is_file():
            continue

        relative = str(file_path.relative_to(directory))
        if progress_callback:
            progress_callback(relative)

        try:
            manifest[relative] = hash_file(file_path, algorithms)
        except (PermissionError, OSError) as exc:
            manifest[relative] = {"error": str(exc)}

    return manifest


def write_manifest(
    manifest: dict[str, dict[str, str]],
    output_path: Path | str,
) -> None:
    """
    Write a hash manifest to a plain-text file in a forensically legible format.

    The format is one file per block with labelled hash lines beneath it,
    consistent with common forensic report conventions.
    """
    output_path = Path(output_path)
    lines = ["Imago File Hash Manifest", "=" * 72, ""]

    for file_path, hashes in sorted(manifest.items()):
        lines.append(f"File: {file_path}")
        for alg, value in hashes.items():
            lines.append(f"  {alg.upper()}: {value}")
        lines.append("")

    output_path.write_text("\n".join(lines), encoding="utf-8")
