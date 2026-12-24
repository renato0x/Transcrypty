"""Unicode SendInput text injector with foreground HWND lock and clipboard fallback."""
import ctypes
from ctypes import wintypes
import struct
from typing import Callable, Optional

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


class TextInjector:
    """Types committed deltas into the target foreground window or falls back to clipboard."""

    def __init__(
        self,
        clipboard_set: Callable[[str], None],
        on_copied_notice: Optional[Callable[[], None]] = None,
        user32=None,
    ):
        self._clipboard_set = clipboard_set
        self._on_copied_notice = on_copied_notice
        self._user32 = user32 if user32 is not None else _default_user32()

        self._target_hwnd = None
        self._locked_out = False
        self._notice_sent = False
        self._full_text: list[str] = []
        self._fallback_buffer: list[str] = []

    def _get_foreground_window(self):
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

        events = _encode_text_to_inputs(delta)
        if not events:
            return

        sent = self._send_events(events)
        if sent == 0:
            self._trigger_fallback(delta)

    def press_enter(self) -> None:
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
