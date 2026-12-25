"""Tests for TrayIcon, SettingsPanel, AboutDialog, sounds, and AppController wiring."""
from __future__ import annotations

import os
import re
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QCheckBox, QSystemTrayIcon

import sounds
import transcrypty
import version as app_version
from core import asr
from core.hardware import PROFILE_SETTINGS
from core.updater import UpdateInfo
from widgets.settings_panel import AboutDialog, SettingsPanel, ToggleSwitch
from widgets.tray import TrayIcon


def _ensure_qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _base_cfg(**overrides):
    cfg = {
        "version": 2,
        "hotkey": "ctrl+shift",
        "mode": "toggle",
        "language": "auto",
        "auto_send": False,
        "sounds": True,
        "idle_minimize": True,
        "profile": "balanced",
        "threads": 4,
        "step_ms": 400,
        "device": "cpu",
        "mic_device": None,
        "autostart": False,
        "silence_ms": 1500,
        "notch_pos": None,
        "benchmarked": True,
    }
    cfg.update(overrides)
    return cfg


def _send_key(widget, ev_type: QEvent.Type, key: Qt.Key, modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier):
    ev = QKeyEvent(ev_type, int(key), modifiers)
    QApplication.sendEvent(widget, ev)


# ---------------------------------------------------------------------------
# TrayIcon tests
# ---------------------------------------------------------------------------


def test_tray_icon_tooltip_fallback_menu_and_signals(tmp_path):
    _ensure_qapp()
    missing_ico = str(tmp_path / "nonexistent.ico")
    tray = TrayIcon(icon_path=missing_ico)
    assert tray.toolTip() == "Transcrypty"
    assert not tray.icon().isNull()

    labels = [act.text() for act in tray.menu.actions() if not act.isSeparator()]
    assert labels == ["Configurações", "Verificar atualizações", "Sobre", "Sair"]

    toggled = []
    updates = []
    about = []
    quits = []
    tray.toggle_panel_requested.connect(lambda: toggled.append(True))
    tray.check_updates_requested.connect(lambda: updates.append(True))
    tray.about_requested.connect(lambda: about.append(True))
    tray.quit_requested.connect(lambda: quits.append(True))

    tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
    tray.action_settings.trigger()
    assert len(toggled) == 2

    tray.action_updates.trigger()
    tray.action_about.trigger()
    tray.action_quit.trigger()
    assert len(updates) == 1
    assert len(about) == 1
    assert len(quits) == 1

    # Also loads real logo.ico without error
    real_tray = TrayIcon()
    assert not real_tray.icon().isNull()


# ---------------------------------------------------------------------------
# SettingsPanel primary controls & persistence
# ---------------------------------------------------------------------------


def test_settings_panel_flags_primary_controls_and_persistence():
    _ensure_qapp()
    saved = []
    emitted = []
    panel = SettingsPanel(
        cfg=_base_cfg(),
        cfg_saver=lambda c: saved.append(dict(c)),
        device_lister=lambda: [],
        autostart_setter=lambda _b: True,
        autostart_getter=lambda: False,
    )
    panel.settings_changed.connect(lambda c: emitted.append(dict(c)))

    flags = panel.windowFlags()
    assert flags & Qt.WindowType.Popup
    assert flags & Qt.WindowType.FramelessWindowHint
    assert panel.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    # No ugly stock QCheckBoxes anywhere
    assert panel.findChildren(QCheckBox) == []
    assert isinstance(panel.auto_send_switch, ToggleSwitch)
    assert isinstance(panel.sounds_switch, ToggleSwitch)
    assert isinstance(panel.idle_minimize_switch, ToggleSwitch)

    # Mode segmented control
    panel.mode_control.button("auto").click()
    assert saved[-1]["mode"] == "auto"
    assert emitted[-1]["mode"] == "auto"

    panel.mode_control.button("push").click()
    assert saved[-1]["mode"] == "push"

    # Language combo includes Auto + all 25 Parakeet languages
    assert panel.language_combo.count() == len(asr.LANGUAGES) == 26
    assert panel.language_combo.itemData(0) == "auto"
    assert "Detecção automática" in panel.language_hint.text()
    pt_idx = panel.language_combo.findData("pt")
    assert pt_idx > 0
    panel.language_combo.setCurrentIndex(pt_idx)
    assert saved[-1]["language"] == "pt"

    # Switches
    panel.auto_send_switch.click()
    assert saved[-1]["auto_send"] is True
    panel.sounds_switch.click()
    assert saved[-1]["sounds"] is False
    panel.idle_minimize_switch.click()
    assert saved[-1]["idle_minimize"] is False

    # Footer dynamic version & signals
    assert panel.version_label.text() == f"v{app_version.VERSION}"

    up_clicks, about_clicks, quit_clicks = [], [], []
    panel.check_updates_requested.connect(lambda: up_clicks.append(True))
    panel.about_requested.connect(lambda: about_clicks.append(True))
    panel.quit_requested.connect(lambda: quit_clicks.append(True))

    panel.updates_button.click()
    panel.about_button.click()
    panel.quit_button.click()
    assert len(up_clicks) == 1
    assert len(about_clicks) == 1
    assert len(quit_clicks) == 1
    panel.close()


# ---------------------------------------------------------------------------
# Collapsible Avançado, custom profile preservation & preset selection
# ---------------------------------------------------------------------------


def test_settings_panel_advanced_collapse_and_custom_profile_preservation():
    _ensure_qapp()
    saved = []
    panel = SettingsPanel(
        cfg=_base_cfg(profile="custom", threads=3, step_ms=450),
        cfg_saver=lambda c: saved.append(dict(c)),
        device_lister=lambda: [
            {"index": 0, "name": "Microfone (Realtek)", "hostapi": 0, "is_default": True},
            {"index": 1, "name": "USB Condenser", "hostapi": 0, "is_default": False},
        ],
        autostart_setter=lambda _b: True,
    )

    # Collapsed by default
    assert not panel.is_advanced_expanded()
    assert panel.advanced_container.isHidden()

    # Expand via header button
    panel.advanced_toggle.click()
    assert panel.is_advanced_expanded()
    assert not panel.advanced_container.isHidden()

    # Custom profile indicator visible and no preset selected
    assert not panel.custom_profile_badge.isHidden()
    assert panel.custom_profile_badge.text() == "Personalizado"
    assert panel.profile_control.current_key() is None
    assert panel.cfg["threads"] == 3
    assert panel.cfg["step_ms"] == 450

    # Changing unrelated setting preserves custom profile + threads + step_ms
    panel.auto_send_switch.click()
    assert saved[-1]["profile"] == "custom"
    assert saved[-1]["threads"] == 3
    assert saved[-1]["step_ms"] == 450
    assert not panel.custom_profile_badge.isHidden()

    # Selecting a preset updates threads and step_ms from PROFILE_SETTINGS
    for key in ("economy", "max", "balanced"):
        panel.profile_control.button(key).click()
        assert saved[-1]["profile"] == key
        assert saved[-1]["threads"] == PROFILE_SETTINGS[key]["threads"]
        assert saved[-1]["step_ms"] == PROFILE_SETTINGS[key]["step_ms"]
        assert panel.custom_profile_badge.isHidden()

    # Collapse again
    panel.set_advanced_expanded(False)
    assert not panel.is_advanced_expanded()
    assert panel.advanced_container.isHidden()
    panel.close()


# ---------------------------------------------------------------------------
# Microphone, Hotkey Capture, Autostart, Silence Slider, About, Clamping
# ---------------------------------------------------------------------------


def test_settings_panel_microphone_autostart_and_silence_slider():
    _ensure_qapp()
    saved = []
    autostart_calls = []

    panel = SettingsPanel(
        cfg=_base_cfg(),
        cfg_saver=lambda c: saved.append(dict(c)),
        device_lister=lambda: [
            {"index": 0, "name": "Microfone (Realtek)", "hostapi": 0, "is_default": True},
            {"index": 2, "name": "Headset USB", "hostapi": 0, "is_default": False},
        ],
        autostart_setter=lambda enabled: autostart_calls.append(enabled) or True,
    )
    panel.set_advanced_expanded(True)

    # Microphone combo
    assert panel.mic_combo.itemText(0) == "Padrão do sistema"
    assert panel.mic_combo.itemData(0) is None
    usb_idx = panel.mic_combo.findData("Headset USB")
    assert usb_idx > 0
    panel.mic_combo.setCurrentIndex(usb_idx)
    assert saved[-1]["mic_device"] == "Headset USB"

    # Disconnected mic preserved in combo on reload
    panel.apply_config(_base_cfg(mic_device="Old Missing Mic"))
    assert panel.mic_combo.currentData() == "Old Missing Mic"

    # Autostart toggle
    panel.autostart_switch.click()
    assert autostart_calls == [True]
    assert saved[-1]["autostart"] is True
    panel.autostart_switch.click()
    assert autostart_calls == [True, False]
    assert saved[-1]["autostart"] is False

    # Silence slider 800-3000 ms, step 100 ms
    assert panel.silence_slider.minimum() == 800
    assert panel.silence_slider.maximum() == 3000
    assert panel.silence_slider.singleStep() == 100
    panel.silence_slider.setValue(2240)  # snaps to 2200
    assert panel.silence_slider.value() == 2200
    assert panel.silence_value_label.text() == "2200 ms"
    assert saved[-1]["silence_ms"] == 2200
    panel.close()


def test_settings_panel_interactive_hotkey_capture_and_suspend_signal():
    _ensure_qapp()
    saved = []
    capture_events = []
    panel = SettingsPanel(
        cfg=_base_cfg(hotkey="ctrl+shift"),
        cfg_saver=lambda c: saved.append(dict(c)),
        device_lister=lambda: [],
        autostart_setter=lambda _b: True,
    )
    panel.set_advanced_expanded(True)
    panel.hotkey_capture_changed.connect(capture_events.append)

    btn = panel.hotkey_button
    assert btn.text() == "Ctrl + Shift"

    # 1. Escape cancels capture cleanly without changing config
    btn.click()
    assert btn.is_capturing is True
    assert capture_events == [True]
    _send_key(btn, QEvent.Type.KeyPress, Qt.Key.Key_Escape)
    assert btn.is_capturing is False
    assert capture_events == [True, False]
    assert btn.text() == "Ctrl + Shift"
    assert saved == []

    # 2. Modifier + key combo: Ctrl + Alt + Z
    btn.click()
    _send_key(btn, QEvent.Type.KeyPress, Qt.Key.Key_Control, Qt.KeyboardModifier.ControlModifier)
    _send_key(
        btn,
        QEvent.Type.KeyPress,
        Qt.Key.Key_Z,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
    )
    assert btn.is_capturing is False
    assert saved[-1]["hotkey"] == "ctrl+alt+z"
    assert btn.text() == "Ctrl + Alt + Z"
    assert capture_events[-2:] == [True, False]

    # 3. Standalone F9
    btn.click()
    _send_key(btn, QEvent.Type.KeyPress, Qt.Key.Key_F9)
    assert saved[-1]["hotkey"] == "f9"
    assert btn.text() == "F9"

    # 4. Modifier-only combo: Ctrl + Shift
    btn.click()
    _send_key(btn, QEvent.Type.KeyPress, Qt.Key.Key_Control, Qt.KeyboardModifier.ControlModifier)
    _send_key(
        btn,
        QEvent.Type.KeyPress,
        Qt.Key.Key_Shift,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    _send_key(btn, QEvent.Type.KeyRelease, Qt.Key.Key_Shift, Qt.KeyboardModifier.ControlModifier)
    assert saved[-1]["hotkey"] == "ctrl+shift"
    assert btn.text() == "Ctrl + Shift"
    assert capture_events[-2:] == [True, False]
    panel.close()


def test_about_dialog_contains_cc_by_attribution_and_show_near_tray_clamps():
    _ensure_qapp()
    panel = SettingsPanel(
        cfg=_base_cfg(),
        cfg_saver=lambda _c: None,
        device_lister=lambda: [],
        autostart_setter=lambda _b: True,
    )
    dlg = AboutDialog()
    texts = " ".join(lbl.text() for lbl in dlg.findChildren(type(panel.version_label)))
    assert asr.MODEL_ATTRIBUTION in texts
    assert "CC-BY-4.0" in texts
    assert app_version.VERSION in texts
    dlg.close()

    # Clamp offscreen tray_geo strictly inside screen availableGeometry
    avail = QApplication.primaryScreen().availableGeometry()
    panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    panel.show_near_tray(QRect(avail.right() + 500, avail.bottom() + 500, 24, 24))
    assert panel.x() >= avail.left()
    assert panel.y() >= avail.top()
    assert panel.x() + panel.width() <= avail.left() + avail.width()
    assert panel.y() + panel.height() <= avail.top() + avail.height()

    panel.show_near_tray(QRect(avail.left() - 500, avail.top() - 500, 24, 24))
    assert panel.x() >= avail.left()
    assert panel.y() >= avail.top()
    panel.close()


# ---------------------------------------------------------------------------
# sounds.py safety tests
# ---------------------------------------------------------------------------


def test_sounds_respects_mute_and_handles_missing_audio_device(monkeypatch):
    played = []
    monkeypatch.setattr(sounds.sd, "play", lambda data, sr, blocking=False: played.append((len(data), sr)))

    sounds.set_muted(True)
    sounds.record_start()
    sounds.record_stop()
    sounds.transcribed()
    sounds.error()
    assert played == []

    sounds.set_muted(False)
    sounds.record_start()
    sounds.record_stop()
    sounds.transcribed()
    sounds.error()
    assert len(played) == 4

    # Missing/disconnected output device must never raise
    def _boom(*_args, **_kwargs):
        raise RuntimeError("No output device")

    monkeypatch.setattr(sounds.sd, "play", _boom)
    sounds.record_start()
    sounds.record_stop()
    sounds.transcribed()
    sounds.error()


# ---------------------------------------------------------------------------
# transcrypty.py AppController wiring tests
# ---------------------------------------------------------------------------


def test_app_controller_wiring_hotkey_settings_and_updates(monkeypatch):
    app = _ensure_qapp()
    cfg = _base_cfg()

    notch = MagicMock()
    panel = SettingsPanel(
        cfg=cfg,
        cfg_saver=lambda _c: None,
        device_lister=lambda: [],
        autostart_setter=lambda _b: True,
    )
    tray = TrayIcon(icon_path="__missing__.ico")

    from PySide6.QtCore import QObject, Signal

    class FakeHotkey(QObject):
        tap_triggered = Signal()
        push_started = Signal()
        push_stopped = Signal()
        hook_error = Signal(str)

        def __init__(self):
            super().__init__()
            self.suspended = []
            self.updated = []
            self.started = False
            self.stopped = False

        def start(self):
            self.started = True
            return True

        def stop(self):
            self.stopped = True

        def suspend(self, paused):
            self.suspended.append(paused)

        def update_hotkey(self, hk, mode):
            self.updated.append((hk, mode))

    class FakeSession(QObject):
        state_changed = Signal(str)
        level_changed = Signal(float)
        partial_text_changed = Signal(str, str)
        download_progress = Signal(float)
        notification_requested = Signal(str, str)
        error_occurred = Signal(str)

        def __init__(self):
            super().__init__()
            self.taps = 0
            self.push_starts = 0
            self.push_stops = 0
            self.configs = []
            self.cleaned = False

        def on_tap(self):
            self.taps += 1

        def on_push_start(self):
            self.push_starts += 1

        def on_push_stop(self):
            self.push_stops += 1

        def apply_config(self, c):
            self.configs.append(dict(c))

        def cleanup(self):
            self.cleaned = True

    hotkey = FakeHotkey()
    session = FakeSession()

    ctrl = transcrypty.AppController(
        app=app,
        cfg=cfg,
        notch=notch,
        panel=panel,
        tray=tray,
        hotkey_service=hotkey,
        session=session,
    )

    # Toggle/auto mode -> tap triggers session.on_tap
    hotkey.tap_triggered.emit()
    assert session.taps == 1

    # Push mode -> tap ignored, push signals forwarded
    panel.mode_control.button("push").click()
    assert hotkey.updated[-1] == ("ctrl+shift", "push")
    assert session.configs[-1]["mode"] == "push"
    hotkey.tap_triggered.emit()
    assert session.taps == 1

    hotkey.push_started.emit()
    hotkey.push_stopped.emit()
    assert session.push_starts == 1
    assert session.push_stops == 1

    # Hotkey capture suspends/resumes GlobalHotkeyService
    panel.hotkey_capture_changed.emit(True)
    panel.hotkey_capture_changed.emit(False)
    assert hotkey.suspended == [True, False]

    # Session signals drive NotchWidget
    session.state_changed.emit("listening")
    notch.set_state.assert_called_with("listening")
    session.level_changed.emit(0.42)
    notch.set_level.assert_called_with(0.42)
    session.partial_text_changed.emit("Olá ", "mundo")
    notch.set_partial_text.assert_called_with("Olá ", "mundo")
    session.download_progress.emit(0.5)
    notch.set_download_progress.assert_called_with(0.5)

    # Update available (silent background check shows notification)
    info = UpdateInfo("9.9.9", "https://example.com/setup.exe", "https://example.com/s.sha256", "https://example.com")
    ctrl._manual_update_check = False
    ctrl._on_update_available(info)
    notch.show_notification.assert_called()

    # Ready to install calls launch_installer
    launched = []
    monkeypatch.setattr(transcrypty, "launch_installer", lambda p: launched.append(p))
    monkeypatch.setattr(app, "quit", lambda: launched.append("QUIT"))
    ctrl._on_update_ready("C:\\temp\\setup.exe")
    assert launched == ["C:\\temp\\setup.exe", "QUIT"]

    ctrl.shutdown()
    assert hotkey.stopped is True
    assert session.cleaned is True
    panel.close()


# ---------------------------------------------------------------------------
# Strict nomenclature check
# ---------------------------------------------------------------------------


def test_no_forbidden_nomenclature_in_m4_files():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    forbidden = "|".join(["".join(["is", "land"]), "".join(["il", "ha"])])
    pattern = re.compile(forbidden, re.IGNORECASE)
    for rel in (
        "widgets/tray.py",
        "widgets/settings_panel.py",
        "sounds.py",
        "style.qss",
        "transcrypty.py",
        "tests/render_screenshots.py",
        "tests/test_tray_panel.py",
    ):
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            content = f.read()
        assert not pattern.search(content), f"Forbidden term found in {rel}"
