"""应用目录与打包资源定位。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_SLUG


def project_root() -> Path:
    """Source checkout root, or PyInstaller temporary bundle root."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def resource_path(*parts: str) -> Path:
    return project_root().joinpath(*parts)


def default_data_dir() -> Path:
    """Per-user writable data directory.

    ``LIRU_WATCHER_DATA`` is useful for portable installs, automated tests and
    running multiple isolated profiles without touching the real account data.
    """
    override = os.environ.get("LIRU_WATCHER_DATA")
    if override:
        return Path(override).expanduser().resolve()
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / APP_SLUG
    return Path.home() / f".{APP_SLUG.lower()}"
