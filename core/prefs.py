"""
User preferences for Imago.

Persists lightweight settings (such as the last active library path) to a
JSON file under the platform config directory. Uses XDG_CONFIG_HOME on Linux
and macOS, falling back to ~/.config if unset.

Preferences are read-tolerant: a missing or corrupt file returns safe defaults
rather than raising, so a first launch or a damaged file never blocks startup.
"""

import json
import os
import pwd
from pathlib import Path


def real_home() -> Path:
    """
    Return the home directory of the invoking user, not the effective (sudo) user.

    When Imago runs under sudo, Path.home() resolves to /root. SUDO_USER holds
    the original username, whose passwd entry gives the correct home directory.
    Falls back to Path.home() when not running under sudo.
    """
    sudo_user = os.environ.get("SUDO_USER")
    if sudo_user:
        try:
            return Path(pwd.getpwnam(sudo_user).pw_dir)
        except KeyError:
            pass
    return Path.home()


def _real_uid_gid() -> tuple[int, int] | None:
    """
    Return the (uid, gid) of the invoking user when running under sudo.

    Returns None when not running under sudo, indicating no ownership fix is needed.
    """
    sudo_user = os.environ.get("SUDO_USER")
    if not sudo_user:
        return None
    try:
        entry = pwd.getpwnam(sudo_user)
        return entry.pw_uid, entry.pw_gid
    except KeyError:
        return None


def fix_ownership(path: Path) -> None:
    """
    Recursively chown a path back to the real (non-root) user when running under sudo.

    Files created by a sudo process are owned by root. This restores ownership to
    the invoking user so they can manage output files without elevated privileges.
    Does nothing when not running under sudo or if the uid/gid cannot be resolved.
    """
    ids = _real_uid_gid()
    if ids is None:
        return
    uid, gid = ids
    try:
        os.chown(path, uid, gid)
        if path.is_dir():
            for child in path.rglob("*"):
                try:
                    os.chown(child, uid, gid)
                except OSError:
                    pass
    except OSError:
        pass


def _prefs_path() -> Path:
    """Return the path to the Imago preferences file."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else real_home() / ".config"
    return base / "imago" / "prefs.json"


def _load() -> dict:
    """Load and return the preferences dict, returning an empty dict on any error."""
    path = _prefs_path()
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(data: dict) -> None:
    """Write the preferences dict to disk, creating parent directories as needed."""
    path = _prefs_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def get_last_library() -> Path | None:
    """Return the last active library path, or None if none has been recorded."""
    raw = _load().get("last_library")
    if not raw:
        return None
    path = Path(raw)
    # Only return the path if the directory still exists; stale entries are ignored.
    return path if path.is_dir() else None


def set_last_library(library_path: Path) -> None:
    """Persist the given library path as the most recently used library."""
    data = _load()
    data["last_library"] = str(library_path.resolve())
    _save(data)
