import ctypes
import sys

import pytest

from core.injector import INPUT, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, VK_RETURN, TextInjector


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 LLP64 INPUT struct size")
def test_win32_input_struct_size_on_x64():
    if sys.maxsize > 2**32:
        assert ctypes.sizeof(INPUT) == 40


class FakeUser32:
    def __init__(self, hwnd=100, send_result=None):
        self.hwnd = hwnd
        self.send_result = send_result
        self.sent_batches = []

    def GetForegroundWindow(self):
        return self.hwnd

    def SendInput(self, n_inputs, inputs_ptr, cb_size):
        assert cb_size == ctypes.sizeof(INPUT)
        items = [inputs_ptr[i] for i in range(n_inputs)]
        self.sent_batches.append(items)
        if self.send_result is not None:
            return self.send_result
        return n_inputs


def test_inject_unicode_and_surrogate_pairs_and_newline():
    clip = []
    u32 = FakeUser32(hwnd=42)
    inj = TextInjector(clipboard_set=clip.append, user32=u32)
    inj.begin_session()
    inj.inject("Olá\n🚀")

    assert len(u32.sent_batches) == 1
    events = u32.sent_batches[0]
    # 'O', 'l', 'á' (3*2), '\n' (1*2), '🚀' surrogate pair (2*2) => 6*2 = 12 events
    assert len(events) == 12
    # Check 'á' (0x00E1)
    assert events[4].ki.dwFlags == KEYEVENTF_UNICODE
    assert events[4].ki.wScan == ord("á")
    assert events[5].ki.dwFlags == (KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
    # Check '\n' uses VK_RETURN
    assert events[6].ki.wVk == VK_RETURN
    assert events[6].ki.dwFlags == 0
    assert events[7].ki.wVk == VK_RETURN
    assert events[7].ki.dwFlags == KEYEVENTF_KEYUP
    # Check surrogate pair for 🚀 (U+1F680 -> 0xD83D, 0xDE80)
    assert events[8].ki.wScan == 0xD83D
    assert events[10].ki.wScan == 0xDE80

    res = inj.finish(auto_send=False)
    assert res == "Olá\n🚀"
    assert clip[-1] == "Olá\n🚀"
    assert len(u32.sent_batches) == 1  # No Enter pressed when auto_send=False


def test_finish_presses_enter_only_when_auto_send_and_unlocked_and_nonempty():
    clip = []
    u32 = FakeUser32(hwnd=10)
    inj = TextInjector(clipboard_set=clip.append, user32=u32)

    # Empty session + auto_send=True -> must NOT press Enter
    inj.begin_session()
    assert inj.finish(auto_send=True) == ""
    assert u32.sent_batches == []

    # Non-empty + auto_send=True -> presses Enter
    inj.begin_session()
    inj.inject("ok")
    assert inj.finish(auto_send=True) == "ok"
    assert len(u32.sent_batches) == 2
    enter_events = u32.sent_batches[1]
    assert len(enter_events) == 2
    assert enter_events[0].ki.wVk == VK_RETURN
    assert enter_events[1].ki.dwFlags == KEYEVENTF_KEYUP


def test_hwnd_focus_change_locks_out_and_syncs_remainder_to_clipboard():
    clip = []
    notices = []
    u32 = FakeUser32(hwnd=100)
    inj = TextInjector(clipboard_set=clip.append, on_copied_notice=lambda: notices.append("copied"), user32=u32)
    inj.begin_session()

    inj.inject("Olá")
    assert len(u32.sent_batches) == 1

    # Focus changes to another window
    u32.hwnd = 999
    inj.inject(" mundo")
    assert len(u32.sent_batches) == 1  # Did not type " mundo"
    assert clip == [" mundo"]
    assert len(notices) == 1

    # Subsequent delta while locked out still updates clipboard immediately, no duplicate notice
    u32.hwnd = 100  # Even if user alt-tabs back, session remains locked out
    inj.inject("!")
    assert len(u32.sent_batches) == 1
    assert clip == [" mundo", " mundo!"]
    assert len(notices) == 1

    full = inj.finish(auto_send=True)
    assert full == "Olá mundo!"
    assert clip[-1] == " mundo!"
    assert len(u32.sent_batches) == 1  # Must NOT press Enter when locked out


def test_uipi_sendinput_zero_triggers_clipboard_fallback_and_notice():
    clip = []
    notices = []
    u32 = FakeUser32(hwnd=55, send_result=0)
    inj = TextInjector(clipboard_set=clip.append, on_copied_notice=lambda: notices.append("copied"), user32=u32)
    inj.begin_session()

    inj.inject("Bloqueado")
    inj.inject("!")
    assert clip == ["Bloqueado", "Bloqueado!"]
    assert len(notices) == 1

    full = inj.finish(auto_send=True)
    assert full == "Bloqueado!"
    assert clip[-1] == "Bloqueado!"
    assert len(u32.sent_batches) == 1  # No more SendInput calls once locked out


def test_linux_injector_backend_wayland_x11_and_fallback():
    from types import SimpleNamespace
    from core.injector import _LinuxInjectorBackend

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[:2] == ["xdotool", "getactivewindow"]:
            return SimpleNamespace(returncode=0, stdout="12345\n")
        return SimpleNamespace(returncode=0, stdout="")

    # Wayland with wtype
    wl = _LinuxInjectorBackend(
        runner=fake_run,
        which=lambda name: "/usr/bin/wtype" if name == "wtype" else None,
        env={"WAYLAND_DISPLAY": "wayland-0"},
    )
    clip = []
    inj = TextInjector(clipboard_set=clip.append, backend=wl)
    inj.begin_session()
    inj.inject("Olá")
    inj.finish(auto_send=True)
    assert ["wtype", "--", "Olá"] in calls
    assert ["wtype", "-k", "Return"] in calls

    # X11 with xdotool
    calls.clear()
    x11 = _LinuxInjectorBackend(
        runner=fake_run,
        which=lambda name: "/usr/bin/xdotool" if name == "xdotool" else None,
        env={"DISPLAY": ":0"},
    )
    inj_x = TextInjector(clipboard_set=clip.append, backend=x11)
    inj_x.begin_session()
    inj_x.inject("Mundo")
    inj_x.finish(auto_send=True)
    assert ["xdotool", "type", "--clearmodifiers", "--delay", "0", "--", "Mundo"] in calls
    assert ["xdotool", "key", "Return"] in calls

    # No display/tools -> falls back cleanly to clipboard + notice
    notices = []
    clip2 = []
    empty_linux = _LinuxInjectorBackend(
        runner=fake_run,
        which=lambda _name: None,
        env={},
    )
    inj_fb = TextInjector(
        clipboard_set=clip2.append,
        on_copied_notice=lambda: notices.append(True),
        backend=empty_linux,
    )
    inj_fb.begin_session()
    inj_fb.inject("Sem backend")
    assert clip2 == ["Sem backend"]
    assert notices == [True]
