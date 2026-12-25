"""Cross-platform Unicode text injector with foreground focus lock and clipboard fallback."""
from __future__ import annotations

import ctypes
import os
import shutil
import struct
import subprocess
import sys
from typing import Callable, Optional

if sys.platform == "win32":
    from ctypes import wintypes
else:
    wintypes = None  # type: ignore

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_RETURN = 0x0D

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_input",)
    _fields_ = [
        ("type", ctypes.c_ulong),
        ("_input", _INPUT_UNION),
    ]


def _default_user32():
    dll = ctypes.WinDLL("user32", use_last_error=True)
    dll.GetForegroundWindow.argtypes = []
    dll.GetForegroundWindow.restype = wintypes.HWND
    dll.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int]
    dll.SendInput.restype = ctypes.c_uint
    return dll


def _encode_text_to_inputs(text: str) -> list[INPUT]:
    events: list[INPUT] = []
    for ch in text:
        if ch == "\r":
            continue
        if ch == "\n":
            events.append(
                INPUT(
                    type=INPUT_KEYBOARD,
                    ki=KEYBDINPUT(wVk=VK_RETURN, wScan=0, dwFlags=0, time=0, dwExtraInfo=0),
                )
            )
            events.append(
                INPUT(
                    type=INPUT_KEYBOARD,
                    ki=KEYBDINPUT(
                        wVk=VK_RETURN, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0
                    ),
                )
            )
            continue

        utf16 = ch.encode("utf-16-le")
        for (code_unit,) in struct.iter_unpack("<H", utf16):
            events.append(
                INPUT(
                    type=INPUT_KEYBOARD,
                    ki=KEYBDINPUT(
                        wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0
                    ),
                )
            )
            events.append(
                INPUT(
                    type=INPUT_KEYBOARD,
                    ki=KEYBDINPUT(
                        wVk=0,
                        wScan=code_unit,
                        dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                        time=0,
                        dwExtraInfo=0,
                    ),
                )
            )
    return events


class _MacOSInjectorBackend:
    """Quartz CGEvent Unicode injector with frontmost-app PID focus lock."""

    _KVK_RETURN = 36
    _MAX_UTF16_CHUNK = 20

    def _is_trusted(self) -> bool:
        try:
            lib = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
            )
            fn = lib.AXIsProcessTrusted
            fn.restype = ctypes.c_bool
            return bool(fn())
        except Exception:
            return True

    def get_foreground_window(self):
        try:
            from AppKit import NSWorkspace

            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            return int(app.processIdentifier()) if app is not None else None
        except Exception:
            return None

    def send_text(self, text: str) -> int:
        if not text or not self._is_trusted():
            return 0
        try:
            import Quartz

            sent = 0
            lines = text.replace("\r", "").split("\n")
            for idx, line in enumerate(lines):
                if line:
                    utf16_bytes = line.encode("utf-16-le")
                    units = [u for (u,) in struct.iter_unpack("<H", utf16_bytes)]
                    for i in range(0, len(units), self._MAX_UTF16_CHUNK):
                        chunk = units[i : i + self._MAX_UTF16_CHUNK]
                        ev_down = Quartz.CGEventCreateKeyboardEvent(None, 0, True)
                        Quartz.CGEventKeyboardSetUnicodeString(ev_down, len(chunk), chunk)
                        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_down)
                        ev_up = Quartz.CGEventCreateKeyboardEvent(None, 0, False)
                        Quartz.CGEventKeyboardSetUnicodeString(ev_up, len(chunk), chunk)
                        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_up)
                        sent += len(chunk)
                if idx < len(lines) - 1:
                    self.press_enter()
                    sent += 1
            return sent
        except Exception:
            return 0

    def press_enter(self) -> int:
        if not self._is_trusted():
            return 0
        try:
            import Quartz

            ev_down = Quartz.CGEventCreateKeyboardEvent(None, self._KVK_RETURN, True)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_down)
            ev_up = Quartz.CGEventCreateKeyboardEvent(None, self._KVK_RETURN, False)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_up)
            return 2
        except Exception:
            return 0


class _LinuxInjectorBackend:
    """Linux X11/Wayland text injector using wtype, ydotool, xdotool, or pynput fallback."""

    def __init__(self, runner=None, which=None, env=None):
        self._run = runner or subprocess.run
        self._which = which or shutil.which
        self._env = os.environ if env is None else env

    def _is_wayland(self) -> bool:
        return bool(self._env.get("WAYLAND_DISPLAY"))

    def _has_x11(self) -> bool:
        return bool(self._env.get("DISPLAY"))

    def get_foreground_window(self):
        if self._has_x11() and self._which("xdotool"):
            try:
                proc = self._run(
                    ["xdotool", "getactivewindow"],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout.strip()
            except Exception:
                pass
        if self._has_x11():
            try:
                from Xlib import display as xdisplay

                disp = xdisplay.Display()
                try:
                    focus = disp.get_input_focus().focus
                    return int(focus.id) if hasattr(focus, "id") else None
                finally:
                    disp.close()
            except Exception:
                pass
        return None

    def send_text(self, text: str) -> int:
        if not text:
            return 0
        if self._is_wayland():
            if self._which("wtype"):
                try:
                    proc = self._run(["wtype", "--", text], capture_output=True, timeout=5)
                    return len(text) if proc.returncode == 0 else 0
                except Exception:
                    return 0
            if self._which("ydotool"):
                try:
                    proc = self._run(["ydotool", "type", "--", text], capture_output=True, timeout=5)
                    return len(text) if proc.returncode == 0 else 0
                except Exception:
                    return 0
        if self._has_x11():
            if self._which("xdotool"):
                try:
                    proc = self._run(
                        ["xdotool", "type", "--clearmodifiers", "--delay", "0", "--", text],
                        capture_output=True,
                        timeout=5,
                    )
                    return len(text) if proc.returncode == 0 else 0
                except Exception:
                    return 0
            try:
                from pynput.keyboard import Controller

                Controller().type(text)
                return len(text)
            except Exception:
                return 0
        return 0

    def press_enter(self) -> int:
        if self._is_wayland():
            if self._which("wtype"):
                try:
                    proc = self._run(["wtype", "-k", "Return"], capture_output=True, timeout=2)
                    return 1 if proc.returncode == 0 else 0
                except Exception:
                    return 0
            if self._which("ydotool"):
                try:
                    proc = self._run(["ydotool", "key", "28:1", "28:0"], capture_output=True, timeout=2)
                    return 1 if proc.returncode == 0 else 0
                except Exception:
                    return 0
        if self._has_x11():
            if self._which("xdotool"):
                try:
                    proc = self._run(["xdotool", "key", "Return"], capture_output=True, timeout=2)
                    return 1 if proc.returncode == 0 else 0
                except Exception:
                    return 0
            try:
                from pynput.keyboard import Controller, Key

                ctrl = Controller()
                ctrl.press(Key.enter)
                ctrl.release(Key.enter)
                return 1
            except Exception:
                return 0
        return 0


class TextInjector:
    """Types committed deltas into the target foreground window or falls back to clipboard."""

    def __init__(
        self,
        clipboard_set: Callable[[str], None],
        on_copied_notice: Optional[Callable[[], None]] = None,
        user32=None,
        backend=None,
    ):
        self._clipboard_set = clipboard_set
        self._on_copied_notice = on_copied_notice
        self._backend = backend
        if backend is None:
            if user32 is not None or sys.platform == "win32":
                self._user32 = user32 if user32 is not None else _default_user32()
            elif sys.platform == "darwin":
                self._user32 = None
                self._backend = _MacOSInjectorBackend()
            else:
                self._user32 = None
                self._backend = _LinuxInjectorBackend()
        else:
            self._user32 = None

        self._target_hwnd = None
        self._locked_out = False
        self._notice_sent = False
        self._full_text: list[str] = []
        self._fallback_buffer: list[str] = []

    def _get_foreground_window(self):
        if self._backend is not None:
            return self._backend.get_foreground_window()
        return self._user32.GetForegroundWindow()

    def _send_events(self, events: list[INPUT]) -> int:
        if not events:
            return 0
        arr = (INPUT * len(events))(*events)
        return int(self._user32.SendInput(len(events), arr, ctypes.sizeof(INPUT)))

    def _trigger_fallback(self, delta: str) -> None:
        self._locked_out = True
        self._fallback_buffer.append(delta)
        self._clipboard_set("".join(self._fallback_buffer))
        if not self._notice_sent:
            self._notice_sent = True
            if self._on_copied_notice is not None:
                self._on_copied_notice()

    def begin_session(self) -> None:
        self._target_hwnd = self._get_foreground_window()
        self._locked_out = False
        self._notice_sent = False
        self._full_text = []
        self._fallback_buffer = []

    def inject(self, delta: str) -> None:
        if not delta:
            return
        self._full_text.append(delta)

        if self._locked_out:
            self._fallback_buffer.append(delta)
            self._clipboard_set("".join(self._fallback_buffer))
            return

        current_hwnd = self._get_foreground_window()
        if self._target_hwnd and current_hwnd != self._target_hwnd:
            self._trigger_fallback(delta)
            return

        if self._backend is not None:
            sent = int(self._backend.send_text(delta))
            if sent == 0:
                self._trigger_fallback(delta)
            return

        events = _encode_text_to_inputs(delta)
        if not events:
            return

        sent = self._send_events(events)
        if sent == 0:
            self._trigger_fallback(delta)

    def press_enter(self) -> None:
        if self._backend is not None:
            self._backend.press_enter()
            return
        events = [
            INPUT(
                type=INPUT_KEYBOARD,
                ki=KEYBDINPUT(wVk=VK_RETURN, wScan=0, dwFlags=0, time=0, dwExtraInfo=0),
            ),
            INPUT(
                type=INPUT_KEYBOARD,
                ki=KEYBDINPUT(
                    wVk=VK_RETURN, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0
                ),
            ),
        ]
        self._send_events(events)

    def finish(self, auto_send: bool = False) -> str:
        full = "".join(self._full_text)
        if self._locked_out:
            if self._fallback_buffer:
                self._clipboard_set("".join(self._fallback_buffer))
        else:
            if full:
                self._clipboard_set(full)
            if auto_send and full:
                self.press_enter()
        return full
