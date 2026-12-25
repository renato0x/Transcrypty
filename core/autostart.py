"""Windows startup registry integration (HKCU Run key)."""
import os
import sys
from typing import Optional

try:
    import winreg
except ImportError:
    winreg = None  # type: ignore

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "Transcrypty"


def default_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    candidate = os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "transcrypty.py")
    )
    entry = candidate if os.path.exists(candidate) else os.path.abspath("transcrypty.py")
    return f'"{sys.executable}" "{entry}"'


def is_enabled(reg_mod=None) -> bool:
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
) -> bool:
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
