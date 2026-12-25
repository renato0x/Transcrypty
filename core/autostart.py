"""Cross-platform startup integration (Windows Registry, macOS LaunchAgent, Linux XDG autostart)."""
from __future__ import annotations

import os
import plistlib
import shlex
import sys
from typing import Mapping, Optional

try:
    import winreg
except ImportError:
    winreg = None  # type: ignore

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "Transcrypty"
MACOS_LABEL = "com.renato0x.transcrypty"


def _platform(platform_name: Optional[str] = None) -> str:
    return (platform_name or sys.platform).lower()


def _home(home_dir: Optional[str] = None) -> str:
    return home_dir if home_dir is not None else os.path.expanduser("~")


def default_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    candidate = os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "transcrypty.py")
    )
    entry = candidate if os.path.exists(candidate) else os.path.abspath("transcrypty.py")
    return f'"{sys.executable}" "{entry}"'


def default_args() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable]
    candidate = os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "transcrypty.py")
    )
    entry = candidate if os.path.exists(candidate) else os.path.abspath("transcrypty.py")
    return [sys.executable, entry]


def macos_plist_path(home_dir: Optional[str] = None) -> str:
    return os.path.join(_home(home_dir), "Library", "LaunchAgents", f"{MACOS_LABEL}.plist")


def linux_desktop_path(
    env: Optional[Mapping[str, str]] = None,
    home_dir: Optional[str] = None,
) -> str:
    environ = env if env is not None else os.environ
    xdg = environ.get("XDG_CONFIG_HOME", "")
    base = xdg if xdg else os.path.join(_home(home_dir), ".config")
    return os.path.join(base, "autostart", "transcrypty.desktop")


def _command_to_args(command: Optional[str]) -> list[str]:
    if command is None:
        return default_args()
    try:
        parts = shlex.split(command, posix=True)
        return parts if parts else [command]
    except ValueError:
        return [command]


def is_enabled(
    reg_mod=None,
    platform_name: Optional[str] = None,
    home_dir: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> bool:
    plat = "win32" if (platform_name is None and reg_mod is not None) else _platform(platform_name)
    if plat == "darwin":
        return os.path.exists(macos_plist_path(home_dir=home_dir))
    if plat != "win32":
        return os.path.exists(linux_desktop_path(env=env, home_dir=home_dir))

    reg = reg_mod if reg_mod is not None else winreg
    if reg is None:
        return False
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_READ) as key:
            value, _ = reg.QueryValueEx(key, APP_NAME)
            return isinstance(value, str) and bool(value.strip())
    except OSError:
        return False


def set_enabled(
    enabled: bool,
    command: Optional[str] = None,
    reg_mod=None,
    platform_name: Optional[str] = None,
    home_dir: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> bool:
    plat = "win32" if (platform_name is None and reg_mod is not None) else _platform(platform_name)

    if plat == "darwin":
        plist_path = macos_plist_path(home_dir=home_dir)
        try:
            if enabled:
                os.makedirs(os.path.dirname(plist_path), exist_ok=True)
                payload = {
                    "Label": MACOS_LABEL,
                    "ProgramArguments": _command_to_args(command),
                    "RunAtLoad": True,
                }
                with open(plist_path, "wb") as f:
                    plistlib.dump(payload, f)
                return True
            if os.path.exists(plist_path):
                os.remove(plist_path)
            return True
        except OSError:
            return False

    if plat != "win32":
        desktop_path = linux_desktop_path(env=env, home_dir=home_dir)
        try:
            if enabled:
                os.makedirs(os.path.dirname(desktop_path), exist_ok=True)
                exec_cmd = command if command is not None else " ".join(shlex.quote(a) for a in default_args())
                content = (
                    "[Desktop Entry]\n"
                    "Type=Application\n"
                    "Name=Transcrypty\n"
                    "Comment=Private, instant voice typing\n"
                    f"Exec={exec_cmd}\n"
                    "Icon=transcrypty\n"
                    "Terminal=false\n"
                    "X-GNOME-Autostart-enabled=true\n"
                )
                with open(desktop_path, "w", encoding="utf-8") as f:
                    f.write(content)
                return True
            if os.path.exists(desktop_path):
                os.remove(desktop_path)
            return True
        except OSError:
            return False

    reg = reg_mod if reg_mod is not None else winreg
    if reg is None:
        return False
    try:
        if enabled:
            cmd = command if command is not None else default_command()
            with reg.CreateKey(reg.HKEY_CURRENT_USER, RUN_KEY) as key:
                reg.SetValueEx(key, APP_NAME, 0, reg.REG_SZ, cmd)
            return True

        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
                try:
                    reg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        except FileNotFoundError:
            pass
        return True
    except OSError:
        return False
