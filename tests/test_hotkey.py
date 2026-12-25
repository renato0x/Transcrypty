import ctypes
import time

from PySide6.QtWidgets import QApplication

from core.hotkey import (
    GlobalHotkeyService,
    HotkeyStateMachine,
    KBDLLHOOKSTRUCT,
    LLKHF_INJECTED,
    VK_CONTROL,
    VK_LCONTROL,
    VK_LMENU,
    VK_LSHIFT,
    VK_LWIN,
    VK_MENU,
    VK_RCONTROL,
    VK_RMENU,
    VK_RSHIFT,
    VK_RWIN,
    VK_SHIFT,
    WM_KEYDOWN,
    WM_KEYUP,
    WM_SYSKEYDOWN,
    WM_SYSKEYUP,
    normalize_vk,
    parse_hotkey,
)


def _ensure_qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_normalize_vk_and_parse_hotkey():
    assert normalize_vk(VK_LCONTROL) == VK_CONTROL
    assert normalize_vk(VK_RCONTROL) == VK_CONTROL
    assert normalize_vk(VK_LSHIFT) == VK_SHIFT
    assert normalize_vk(VK_RSHIFT) == VK_SHIFT
    assert normalize_vk(VK_LMENU) == VK_MENU
    assert normalize_vk(VK_RMENU) == VK_MENU
    assert normalize_vk(VK_LWIN) == VK_LWIN
    assert normalize_vk(VK_RWIN) == VK_LWIN
    assert normalize_vk(ord("Z")) == ord("Z")

    mods, trig = parse_hotkey("ctrl+shift")
    assert mods == frozenset({VK_CONTROL, VK_SHIFT})
    assert trig is None

    mods, trig = parse_hotkey("Ctrl+Alt+Z")
    assert mods == frozenset({VK_CONTROL, VK_MENU})
    assert trig == ord("Z")

    mods, trig = parse_hotkey("ctrl+shift+k")
    assert mods == frozenset({VK_CONTROL, VK_SHIFT})
    assert trig == ord("K")

    mods, trig = parse_hotkey("win+space")
    assert mods == frozenset({VK_LWIN})
    assert trig == 0x20

    mods, trig = parse_hotkey("f9")
    assert mods == frozenset()
    assert trig == 0x78


def test_modifier_only_toggle_and_auto_tap_on_release_under_500ms():
    for mode in ("toggle", "auto"):
        taps = []
        sm = HotkeyStateMachine("ctrl+shift", mode=mode, on_tap=lambda: taps.append(1))

        # Mix left Ctrl and right Shift, include auto-repeat events
        sm.process_event(VK_LCONTROL, True, 100.0)
        sm.process_event(VK_LCONTROL, True, 130.0)  # auto-repeat ignored
        sm.process_event(VK_RSHIFT, True, 140.0)
        sm.process_event(VK_RSHIFT, True, 170.0)  # auto-repeat ignored
        assert taps == []  # must not fire on key down

        sm.process_event(VK_RSHIFT, False, 300.0)  # held 160ms < 500ms
        assert len(taps) == 1

        # Releasing the second modifier must not fire a second tap
        sm.process_event(VK_LCONTROL, False, 320.0)
        assert len(taps) == 1


def test_modifier_only_toggle_ignores_long_hold_single_mod_and_other_keys():
    taps = []
    sm = HotkeyStateMachine("ctrl+shift", mode="toggle", on_tap=lambda: taps.append(1))

    # 1. Held >= 500ms -> no tap
    sm.process_event(VK_LCONTROL, True, 0.0)
    sm.process_event(VK_LSHIFT, True, 10.0)
    sm.process_event(VK_LSHIFT, False, 510.0)
    sm.process_event(VK_LCONTROL, False, 530.0)
    assert taps == []

    # 2. Only Ctrl pressed -> no tap
    sm.process_event(VK_LCONTROL, True, 600.0)
    sm.process_event(VK_LCONTROL, False, 650.0)
    assert taps == []

    # 3. Ctrl+Shift+T (non-modifier key pressed during hold) -> no tap
    sm.process_event(VK_LCONTROL, True, 700.0)
    sm.process_event(VK_LSHIFT, True, 710.0)
    sm.process_event(ord("T"), True, 750.0)
    sm.process_event(ord("T"), False, 780.0)
    sm.process_event(VK_LSHIFT, False, 820.0)
    sm.process_event(VK_LCONTROL, False, 840.0)
    assert taps == []

    # 4. Ctrl+Shift+Esc -> no tap
    sm.process_event(VK_LCONTROL, True, 900.0)
    sm.process_event(VK_LSHIFT, True, 910.0)
    sm.process_event(0x1B, True, 930.0)
    sm.process_event(0x1B, False, 960.0)
    sm.process_event(VK_LSHIFT, False, 990.0)
    sm.process_event(VK_LCONTROL, False, 1000.0)
    assert taps == []

    # 5. Extra modifier Alt+Ctrl+Shift -> no tap even if Alt released first
    sm.process_event(VK_LMENU, True, 1100.0)
    sm.process_event(VK_LCONTROL, True, 1110.0)
    sm.process_event(VK_LSHIFT, True, 1120.0)
    sm.process_event(VK_LMENU, False, 1130.0)
    sm.process_event(VK_LSHIFT, False, 1150.0)
    sm.process_event(VK_LCONTROL, False, 1160.0)
    assert taps == []


def test_modifier_only_push_150ms_hold_cancel_and_stop():
    events = []
    sm = HotkeyStateMachine(
        "ctrl+shift",
        mode="push",
        on_push_start=lambda: events.append("start"),
        on_push_stop=lambda: events.append("stop"),
    )

    sm.process_event(VK_LCONTROL, True, 0.0)
    sm.process_event(VK_RSHIFT, True, 20.0)
    sm.tick(100.0)
    sm.tick(169.0)  # 149ms since both held
    assert events == []

    sm.tick(170.0)  # 150ms reached
    assert events == ["start"]

    # Auto-repeat while active does not re-trigger
    sm.process_event(VK_RSHIFT, True, 200.0)
    sm.tick(250.0)
    assert events == ["start"]

    # Release either key stops push
    sm.process_event(VK_LCONTROL, False, 300.0)
    assert events == ["start", "stop"]
    sm.process_event(VK_RSHIFT, False, 320.0)
    assert events == ["start", "stop"]

    # Another key entering before 150ms cancels pending push
    events.clear()
    sm.process_event(VK_LCONTROL, True, 1000.0)
    sm.process_event(VK_LSHIFT, True, 1010.0)
    sm.tick(1080.0)
    sm.process_event(ord("C"), True, 1100.0)
    sm.process_event(ord("C"), False, 1120.0)
    sm.tick(1300.0)
    sm.process_event(VK_LSHIFT, False, 1350.0)
    sm.process_event(VK_LCONTROL, False, 1360.0)
    assert events == []


def test_letter_combo_toggle_and_push_with_exact_modifiers():
    taps = []
    sm = HotkeyStateMachine("ctrl+alt+z", mode="toggle", on_tap=lambda: taps.append(1))

    # Alt triggers WM_SYSKEYDOWN/WM_SYSKEYUP in real Windows; state machine takes bool is_down
    sm.process_event(VK_LCONTROL, True, 0.0)
    sm.process_event(VK_LMENU, True, 10.0)
    sm.process_event(ord("Z"), True, 20.0)
    assert len(taps) == 1

    # Auto-repeat of Z must not re-fire
    sm.process_event(ord("Z"), True, 50.0)
    assert len(taps) == 1

    sm.process_event(ord("Z"), False, 80.0)
    sm.process_event(VK_LMENU, False, 90.0)
    sm.process_event(VK_LCONTROL, False, 100.0)

    # Extra Shift modifier held -> must NOT trigger ctrl+alt+z
    sm.process_event(VK_LCONTROL, True, 200.0)
    sm.process_event(VK_LMENU, True, 205.0)
    sm.process_event(VK_LSHIFT, True, 210.0)
    sm.process_event(ord("Z"), True, 220.0)
    assert len(taps) == 1
    sm.reset()

    # Push mode for letter combo: starts immediately, stops when trigger OR modifier released
    push_events = []
    sm_push = HotkeyStateMachine(
        "ctrl+shift+k",
        mode="push",
        on_push_start=lambda: push_events.append("start"),
        on_push_stop=lambda: push_events.append("stop"),
    )
    sm_push.process_event(VK_LCONTROL, True, 0.0)
    sm_push.process_event(VK_LSHIFT, True, 10.0)
    sm_push.process_event(ord("K"), True, 20.0)
    assert push_events == ["start"]

    sm_push.process_event(ord("K"), False, 80.0)
    assert push_events == ["start", "stop"]
    sm_push.process_event(VK_LSHIFT, False, 90.0)
    sm_push.process_event(VK_LCONTROL, False, 100.0)

    # Releasing modifier before trigger key also stops push
    push_events.clear()
    sm_push.process_event(VK_LCONTROL, True, 200.0)
    sm_push.process_event(VK_LSHIFT, True, 210.0)
    sm_push.process_event(ord("K"), True, 220.0)
    assert push_events == ["start"]
    sm_push.process_event(VK_LCONTROL, False, 260.0)
    assert push_events == ["start", "stop"]


import sys
import pytest

@pytest.mark.skipif(sys.platform != "win32", reason="Win32 WH_KEYBOARD_LL hook only")
def test_global_hotkey_service_filters_injected_dispatches_signals_and_suspends(monkeypatch):
    app = _ensure_qapp()

    hook_state = {"proc": None, "quit_posted": False}

    class FakeUser32:
        def SetWindowsHookExW(self, idHook, lpfn, hmod, dwThreadId):
            hook_state["proc"] = lpfn
            return 12345

        def CallNextHookEx(self, hhk, nCode, wParam, lParam):
            return 0

        def UnhookWindowsHookEx(self, hhk):
            return 1

        def GetMessageW(self, lpMsg, hwnd, min_f, max_f):
            while not hook_state["quit_posted"]:
                time.sleep(0.01)
            return 0

        def PostThreadMessageW(self, tid, msg, wparam, lparam):
            hook_state["quit_posted"] = True
            return 1

    class FakeKernel32:
        def GetCurrentThreadId(self):
            return 999

    svc = GlobalHotkeyService(
        hotkey="ctrl+shift",
        mode="toggle",
        user32=FakeUser32(),
        kernel32=FakeKernel32(),
    )
    taps = []
    starts = []
    stops = []
    svc.tap_triggered.connect(lambda: taps.append(1))
    svc.push_started.connect(lambda: starts.append(1))
    svc.push_stopped.connect(lambda: stops.append(1))

    svc.start()
    assert hook_state["proc"] is not None

    def send_ll(vk, msg, flags=0):
        st = KBDLLHOOKSTRUCT(vkCode=vk, scanCode=0, flags=flags, time=0, dwExtraInfo=0)
        hook_state["proc"](0, msg, ctypes.addressof(st))

    # Injected events (from SendInput) must be ignored
    send_ll(VK_LCONTROL, WM_KEYDOWN, flags=LLKHF_INJECTED)
    send_ll(VK_LSHIFT, WM_KEYDOWN, flags=LLKHF_INJECTED)
    send_ll(VK_LSHIFT, WM_KEYUP, flags=LLKHF_INJECTED)
    send_ll(VK_LCONTROL, WM_KEYUP, flags=LLKHF_INJECTED)
    svc._on_tick()
    app.processEvents()
    assert taps == []

    # Real events via WM_KEYDOWN / WM_KEYUP
    send_ll(VK_LCONTROL, WM_KEYDOWN)
    send_ll(VK_RSHIFT, WM_KEYDOWN)
    send_ll(VK_RSHIFT, WM_KEYUP)
    send_ll(VK_LCONTROL, WM_KEYUP)
    svc._on_tick()
    app.processEvents()
    assert len(taps) == 1

    # Suspend blocks triggers while capturing a new shortcut
    svc.suspend(True)
    send_ll(VK_LCONTROL, WM_KEYDOWN)
    send_ll(VK_LSHIFT, WM_KEYDOWN)
    send_ll(VK_LSHIFT, WM_KEYUP)
    send_ll(VK_LCONTROL, WM_KEYUP)
    svc._on_tick()
    app.processEvents()
    assert len(taps) == 1

    svc.suspend(False)
    svc.update_hotkey("ctrl+alt+z", "push")
    send_ll(VK_LCONTROL, WM_SYSKEYDOWN)
    send_ll(VK_LMENU, WM_SYSKEYDOWN)
    send_ll(ord("Z"), WM_SYSKEYDOWN)
    svc._on_tick()
    app.processEvents()
    assert len(starts) == 1

    send_ll(VK_LMENU, WM_SYSKEYUP)
    svc._on_tick()
    app.processEvents()
    assert len(stops) == 1

    # Suspending mid-push emits push_stopped and resets state
    send_ll(VK_LCONTROL, WM_SYSKEYDOWN)
    send_ll(VK_LMENU, WM_SYSKEYDOWN)
    send_ll(ord("Z"), WM_SYSKEYDOWN)
    svc._on_tick()
    app.processEvents()
    assert len(starts) == 2

    svc.suspend(True)
    app.processEvents()
    assert len(stops) == 2

    svc.stop()


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 WH_KEYBOARD_LL hook only")
def test_global_hotkey_service_hook_error_emits_signal():
    app = _ensure_qapp()

    class FailingUser32:
        def SetWindowsHookExW(self, idHook, lpfn, hmod, dwThreadId):
            return 0

        def CallNextHookEx(self, hhk, nCode, wParam, lParam):
            return 0

        def UnhookWindowsHookEx(self, hhk):
            return 1

        def GetMessageW(self, lpMsg, hwnd, min_f, max_f):
            return 0

        def PostThreadMessageW(self, tid, msg, wparam, lparam):
            return 1

    class FakeKernel32:
        def GetCurrentThreadId(self):
            return 999

    svc = GlobalHotkeyService(
        hotkey="ctrl+shift",
        mode="toggle",
        user32=FailingUser32(),
        kernel32=FakeKernel32(),
    )
    errors = []
    svc.hook_error.connect(errors.append)

    assert svc.start() is False
    app.processEvents()
    assert len(errors) == 1

