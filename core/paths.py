"""Cross-platform application directories for config, models, logs, and lock files."""
from __future__ import annotations

import os
import sys
import tempfile
from typing import Mapping, Optional


def _platform(platform_name: Optional[str] = None) -> str:
    return (platform_name or sys.platform).lower()


def _home(home_dir: Optional[str] = None) -> str:
    return home_dir if home_dir is not None else os.path.expanduser("~")


def config_dir(
    platform_name: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home_dir: Optional[str] = None,
) -> str:
    plat = _platform(platform_name)
    environ = env if env is not None else os.environ
    home = _home(home_dir)
    if plat == "win32":
        base = environ.get("APPDATA", "")
        return os.path.join(base, "Transcrypty") if base else os.path.join(home, "Transcrypty")
    if plat == "darwin":
        return os.path.join(home, "Library", "Application Support", "Transcrypty")
    xdg = environ.get("XDG_CONFIG_HOME", "")
    base = xdg if xdg else os.path.join(home, ".config")
    return os.path.join(base, "transcrypty")


def models_dir(
    platform_name: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home_dir: Optional[str] = None,
) -> str:
    plat = _platform(platform_name)
    environ = env if env is not None else os.environ
    home = _home(home_dir)
    if plat == "win32":
        base = environ.get("LOCALAPPDATA") or home
        return os.path.join(base, "Transcrypty", "models")
    if plat == "darwin":
        return os.path.join(home, "Library", "Application Support", "Transcrypty", "models")
    xdg = environ.get("XDG_DATA_HOME", "")
    base = xdg if xdg else os.path.join(home, ".local", "share")
    return os.path.join(base, "transcrypty", "models")


def logs_dir(
    platform_name: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home_dir: Optional[str] = None,
) -> str:
    plat = _platform(platform_name)
    environ = env if env is not None else os.environ
    home = _home(home_dir)
    if plat == "win32":
        base = environ.get("APPDATA", "")
        return os.path.join(base, "Transcrypty", "logs") if base else os.path.join(home, "Transcrypty", "logs")
    if plat == "darwin":
        return os.path.join(home, "Library", "Logs", "Transcrypty")
    xdg = environ.get("XDG_STATE_HOME", "")
    base = xdg if xdg else os.path.join(home, ".local", "state")
    return os.path.join(base, "transcrypty", "logs")


def lock_file_path() -> str:
    return os.path.join(tempfile.gettempdir(), "transcrypty.lock")
