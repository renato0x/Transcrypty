"""Global low-level keyboard hook and deterministic hotkey state machine."""
import ctypes
import queue
import sys
import threading
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal

if sys.platform == "win32":
    from ctypes import wintypes
else:
    wintypes = None  # type: ignore

WH_KEYBOARD_LL = 13

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012

LLKHF_INJECTED = 0x10

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5

_MOD_NORMALIZE = {
    VK_LCONTROL: VK_CONTROL,
    VK_RCONTROL: VK_CONTROL,
    VK_LSHIFT: VK_SHIFT,
    VK_RSHIFT: VK_SHIFT,
    VK_LMENU: VK_MENU,
    VK_RMENU: VK_MENU,
    VK_LWIN: VK_LWIN,
    VK_RWIN: VK_LWIN,
}

_MOD_TOKENS = {
    "ctrl": VK_CONTROL,
    "control": VK_CONTROL,
    "lctrl": VK_CONTROL,
    "rctrl": VK_CONTROL,
    "shift": VK_SHIFT,
    "lshift": VK_SHIFT,
    "rshift": VK_SHIFT,
    "alt": VK_MENU,
    "menu": VK_MENU,
    "lalt": VK_MENU,
    "ralt": VK_MENU,
    "option": VK_MENU,
    "opt": VK_MENU,
    "win": VK_LWIN,
    "lwin": VK_LWIN,
    "rwin": VK_LWIN,
    "super": VK_LWIN,
    "meta": VK_LWIN,
    "cmd": VK_LWIN,
    "command": VK_LWIN,
}

_NAMED_KEYS = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "insert": 0x2D,
    "ins": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    ";": 0xBA,
    "semicolon": 0xBA,
    "=": 0xBB,
    "equal": 0xBB,
    ",": 0xBC,
    "comma": 0xBC,
    "-": 0xBD,
    "minus": 0xBD,
    ".": 0xBE,
    "period": 0xBE,
    "/": 0xBF,
    "slash": 0xBF,
    "`": 0xC0,
    "grave": 0xC0,
    "[": 0xDB,
    "\\": 0xDC,
    "backslash": 0xDC,
    "]": 0xDD,
    "'": 0xDE,
}

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t

if sys.platform == "win32":
    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("vkCode", wintypes.DWORD),
            ("scanCode", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]
else:
    HOOKPROC = None
    KBDLLHOOKSTRUCT = None


def normalize_vk(vk: int) -> int:
    """Normalize left/right modifier virtual-key codes to generic modifier VKs."""
    return _MOD_NORMALIZE.get(int(vk), int(vk))


def _parse_key_token(token: str) -> Optional[int]:
    t = token.strip().lower()
    if not t:
        return None
    if t in _NAMED_KEYS:
        return _NAMED_KEYS[t]
    if len(t) == 1 and ("a" <= t <= "z" or "0" <= t <= "9"):
        return ord(t.upper())
    if t.startswith("f") and t[1:].isdigit():
        num = int(t[1:])
        if 1 <= num <= 24:
            return 0x70 + (num - 1)
    if t.startswith("numpad") and len(t) == 7 and t[6].isdigit():
        return 0x60 + int(t[6])
    return None


def parse_hotkey(hotkey: str) -> tuple[frozenset[int], Optional[int]]:
    """Parse a combo string like 'ctrl+shift' or 'ctrl+alt+z' into (mods, trigger_vk)."""
    mods: set[int] = set()
    trigger_vk: Optional[int] = None

    parts = [p.strip().lower() for p in (hotkey or "").split("+") if p.strip()]
    for part in parts:
        if part in _MOD_TOKENS:
            mods.add(_MOD_TOKENS[part])
        else:
            vk = _parse_key_token(part)
            if vk is not None:
                trigger_vk = vk

    if not mods and trigger_vk is None:
        return frozenset({VK_CONTROL, VK_SHIFT}), None
    return frozenset(mods), trigger_vk


class HotkeyStateMachine:
    """Pure, deterministic state machine for modifier-only and key+modifier hotkeys."""

    TAP_MAX_MS = 500.0
    PUSH_HOLD_MS = 150.0

    def __init__(
        self,
        hotkey: str = "ctrl+shift",
        mode: str = "toggle",
        on_tap: Optional[Callable[[], None]] = None,
        on_push_start: Optional[Callable[[], None]] = None,
        on_push_stop: Optional[Callable[[], None]] = None,
    ):
        self.on_tap = on_tap
        self.on_push_start = on_push_start
        self.on_push_stop = on_push_stop
        self._required_mods: frozenset[int] = frozenset({VK_CONTROL, VK_SHIFT})
        self._trigger_vk: Optional[int] = None
        self.mode: str = "toggle"
        self.hotkey: str = "ctrl+shift"
        self._down_keys: set[int] = set()
        self._combo_down_at: Optional[float] = None
        self._combo_invalidated: bool = False
        self._push_active: bool = False
        self.set_config(hotkey, mode)

    def set_config(self, hotkey: str, mode: str) -> None:
        self.hotkey = hotkey or "ctrl+shift"
        self.mode = mode if mode in ("toggle", "auto", "push") else "toggle"
        self._required_mods, self._trigger_vk = parse_hotkey(self.hotkey)
        self.reset()

    def reset(self) -> None:
        self._down_keys.clear()
        self._combo_down_at = None
        self._combo_invalidated = False
        self._push_active = False

    def _emit_tap(self) -> None:
        if self.on_tap is not None:
            self.on_tap()

    def _emit_push_start(self) -> None:
        if self.on_push_start is not None:
            self.on_push_start()

    def _emit_push_stop(self) -> None:
        if self.on_push_stop is not None:
            self.on_push_stop()

    def process_event(self, vk: int, is_down: bool, now_ms: float) -> None:
        norm = normalize_vk(vk)
        if is_down:
            if norm in self._down_keys:
                return  # Ignore OS auto-repeat
            self._down_keys.add(norm)
            self._on_key_down(norm, float(now_ms))
        else:
            self._down_keys.discard(norm)
            self._on_key_up(norm, float(now_ms))

    def _on_key_down(self, vk: int, now_ms: float) -> None:
        req = self._required_mods
        trig = self._trigger_vk

        if trig is None:
            # Modifier-only combo (e.g. ctrl+shift)
            if self._push_active:
                return
            if vk not in req:
                self._combo_invalidated = True
                self._combo_down_at = None
                return
            if not self._combo_invalidated and self._down_keys == req:
                self._combo_down_at = now_ms
            return

        # Editable key + modifiers combo (e.g. ctrl+alt+z, f9)
        if self.mode in ("toggle", "auto"):
            if vk == trig and (self._down_keys - {trig}) == req:
                self._emit_tap()
        else:  # push
            if not self._push_active and self._down_keys == (req | {trig}):
                self._push_active = True
                self._emit_push_start()

    def _on_key_up(self, vk: int, now_ms: float) -> None:
        req = self._required_mods
        trig = self._trigger_vk

        if trig is None:
            if self._push_active and vk in req:
                self._push_active = False
                self._combo_down_at = None
                self._emit_push_stop()
            elif self.mode in ("toggle", "auto") and vk in req and self._combo_down_at is not None:
                held_ms = now_ms - self._combo_down_at
                self._combo_down_at = None
                if not self._combo_invalidated and held_ms < self.TAP_MAX_MS:
                    self._emit_tap()
            elif vk in req:
                self._combo_down_at = None

            # Clear contamination only once combo is broken and no extra keys remain held.
            if not (self._down_keys - req) and len(self._down_keys & req) < len(req):
                self._combo_invalidated = False
            return

        if self._push_active and (vk == trig or vk in req):
            self._push_active = False
            self._emit_push_stop()

    def tick(self, now_ms: float) -> None:
        if (
            self._trigger_vk is None
            and self.mode == "push"
            and not self._push_active
            and not self._combo_invalidated
            and self._combo_down_at is not None
        ):
            if (float(now_ms) - self._combo_down_at) >= self.PUSH_HOLD_MS:
                self._push_active = True
                self._combo_down_at = None
                self._emit_push_start()


def _default_user32():
    dll = ctypes.WinDLL("user32", use_last_error=True)
    dll.SetWindowsHookExW.argtypes = [
        ctypes.c_int,
        HOOKPROC,
        wintypes.HINSTANCE,
        wintypes.DWORD,
    ]
    dll.SetWindowsHookExW.restype = wintypes.HANDLE
    dll.CallNextHookEx.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    dll.CallNextHookEx.restype = LRESULT
    dll.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
    dll.UnhookWindowsHookEx.restype = wintypes.BOOL
    dll.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    dll.GetMessageW.restype = wintypes.BOOL
    dll.PostThreadMessageW.argtypes = [
        wintypes.DWORD,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    dll.PostThreadMessageW.restype = wintypes.BOOL
    return dll


def _default_kernel32():
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    dll.GetCurrentThreadId.argtypes = []
    dll.GetCurrentThreadId.restype = wintypes.DWORD
    return dll


def _is_macos_accessibility_trusted() -> bool:
    if sys.platform != "darwin":
        return True
    try:
        lib = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        )
        fn = lib.AXIsProcessTrusted
        fn.restype = ctypes.c_bool
        return bool(fn())
    except Exception:
        return True


def _pynput_key_to_vk(key) -> Optional[int]:
    """Map a pynput Key/KeyCode object to the generic VK code used by HotkeyStateMachine."""
    char = getattr(key, "char", None)
    if isinstance(char, str) and len(char) == 1:
        vk = _parse_key_token(char)
        if vk is not None:
            return vk
    raw_vk = getattr(key, "vk", None)
    if isinstance(raw_vk, int) and not isinstance(raw_vk, bool):
        return normalize_vk(raw_vk)
    name = getattr(key, "name", None)
    if isinstance(name, str):
        low = name.lower()
        aliases = {
            "ctrl": VK_CONTROL,
            "ctrl_l": VK_CONTROL,
            "ctrl_r": VK_CONTROL,
            "shift": VK_SHIFT,
            "shift_l": VK_SHIFT,
            "shift_r": VK_SHIFT,
            "alt": VK_MENU,
            "alt_l": VK_MENU,
            "alt_r": VK_MENU,
            "alt_gr": VK_MENU,
            "cmd": VK_LWIN,
            "cmd_l": VK_LWIN,
            "cmd_r": VK_LWIN,
            "caps_lock": 0x14,
            "page_up": 0x21,
            "page_down": 0x22,
            "print_screen": 0x2C,
        }
        if low in aliases:
            return aliases[low]
        return _parse_key_token(low)
    return None


class GlobalHotkeyService(QObject):
    """Cross-platform global hotkey service feeding a Qt-thread HotkeyStateMachine."""

    tap_triggered = Signal()
    push_started = Signal()
    push_stopped = Signal()
    hook_error = Signal(str)

    def __init__(
        self,
        hotkey: str = "ctrl+shift",
        mode: str = "toggle",
        user32=None,
        kernel32=None,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self._explicit_win32 = user32 is not None or kernel32 is not None
        self._use_win32 = self._explicit_win32 or sys.platform == "win32"
        if self._use_win32:
            self._user32 = user32 if user32 is not None else _default_user32()
            self._kernel32 = kernel32 if kernel32 is not None else _default_kernel32()
        else:
            self._user32 = None
            self._kernel32 = None
        self._posix_listener = None
        self._queue: queue.SimpleQueue = queue.SimpleQueue()
        self._suspended = False

        self._machine = HotkeyStateMachine(
            hotkey=hotkey,
            mode=mode,
            on_tap=self.tap_triggered.emit,
            on_push_start=self.push_started.emit,
            on_push_stop=self.push_stopped.emit,
        )

        self._timer = QTimer(self)
        self._timer.setInterval(25)
        self._timer.timeout.connect(self._on_tick)

        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._hhook = None
        self._hook_proc = None
        self._ready_event = threading.Event()
        self._start_error: Optional[str] = None
        self._running = False

    def start(self) -> bool:
        if self._running:
            return True
        self._drain_queue()
        self._machine.reset()
        self._ready_event.clear()
        self._start_error = None
        self._running = True

        if not self._use_win32:
            return self._start_posix_listener()

        self._thread = threading.Thread(target=self._hook_thread, daemon=True)
        self._thread.start()
        self._ready_event.wait(timeout=1.5)

        if self._start_error is not None:
            err = self._start_error
            self._running = False
            thread = self._thread
            if thread is not None and thread.is_alive():
                thread.join(timeout=0.5)
            self._thread = None
            self._thread_id = None
            self.hook_error.emit(err)
            return False

        self._timer.start()
        return True

    def _start_posix_listener(self) -> bool:
        if sys.platform == "darwin" and not _is_macos_accessibility_trusted():
            self._running = False
            self.hook_error.emit(
                "Ative Acessibilidade nas Configurações do Sistema para atalhos globais"
            )
            return False
        try:
            from pynput import keyboard as pynput_kb

            def _on_press(key):
                vk = _pynput_key_to_vk(key)
                if vk is not None:
                    self._queue.put((vk, True, time.monotonic() * 1000.0))

            def _on_release(key):
                vk = _pynput_key_to_vk(key)
                if vk is not None:
                    self._queue.put((vk, False, time.monotonic() * 1000.0))

            listener = pynput_kb.Listener(on_press=_on_press, on_release=_on_release)
            listener.daemon = True
            listener.start()
            self._posix_listener = listener
            self._timer.start()
            return True
        except Exception:
            self._running = False
            if sys.platform == "darwin":
                msg = "Ative Acessibilidade nas Configurações do Sistema para atalhos globais"
            else:
                msg = "Atalho global indisponível nesta sessão (use X11 ou XWayland)"
            self.hook_error.emit(msg)
            return False

    def stop(self) -> None:
        self._timer.stop()
        self._running = False
        if self._posix_listener is not None:
            try:
                self._posix_listener.stop()
            except Exception:
                pass
            self._posix_listener = None
        tid = self._thread_id
        if tid is not None and self._user32 is not None:
            try:
                self._user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)
        self._thread = None
        self._thread_id = None
        self._hhook = None
        self._hook_proc = None
        self._drain_queue()
        self._machine.reset()

    def update_hotkey(self, hotkey: str, mode: str) -> None:
        was_push = self._machine._push_active
        self._drain_queue()
        self._machine.set_config(hotkey, mode)
        if was_push:
            self.push_stopped.emit()

    def suspend(self, paused: bool) -> None:
        was_push = self._machine._push_active
        self._suspended = bool(paused)
        self._drain_queue()
        self._machine.reset()
        if paused and was_push:
            self.push_stopped.emit()

    def _drain_queue(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def _on_tick(self) -> None:
        if self._suspended:
            self._drain_queue()
            return
        while True:
            try:
                vk, is_down, now_ms = self._queue.get_nowait()
            except queue.Empty:
                break
            self._machine.process_event(vk, is_down, now_ms)
        self._machine.tick(time.monotonic() * 1000.0)

    def _hook_thread(self) -> None:
        self._thread_id = int(self._kernel32.GetCurrentThreadId())

        def _proc(nCode, wParam, lParam):
            if nCode >= 0 and lParam:
                kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not (kb.flags & LLKHF_INJECTED):
                    if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN, WM_KEYUP, WM_SYSKEYUP):
                        is_down = wParam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                        self._queue.put((int(kb.vkCode), is_down, time.monotonic() * 1000.0))
            return self._user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)

        self._hook_proc = HOOKPROC(_proc)
        hhook = self._user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, None, 0)
        self._hhook = hhook
        if not hhook:
            self._start_error = "Falha ao instalar hook global de teclado"
            self._ready_event.set()
            return

        self._ready_event.set()
        msg = wintypes.MSG()
        while self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass

        if self._hhook:
            try:
                self._user32.UnhookWindowsHookEx(self._hhook)
            except Exception:
                pass
            self._hhook = None
