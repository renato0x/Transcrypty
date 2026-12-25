"""Tests for WaveWidget and NotchWidget (states, geometry, hit-test, drag, and animations)."""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import math
import os
import re
import sys
import time

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QEnterEvent, QMouseEvent
from PySide6.QtWidgets import QAbstractButton, QApplication, QCheckBox, QComboBox, QLineEdit, QSlider

from widgets.notch import (
    BOTTOM_R,
    CENTER_X,
    HOVER_CLOSE_DELAY_MS,
    HOVER_OPEN_DELAY_MS,
    HTCLIENT,
    HTTRANSPARENT,
    MAX_BODY_H,
    MAX_BODY_W,
    NOTIFICATION_DURATION_MS,
    SHOULDER_R,
    STATE_SPECS,
    WINDOW_H,
    WINDOW_W,
    WM_NCHITTEST,
    NotchWidget,
    _effective_radii,
    build_notch_path,
)
from widgets.wave import WaveWidget


def _ensure_qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _pump(ms: int):
    app = _ensure_qapp()
    deadline = time.monotonic() + ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def _pack_lparam(x: int, y: int) -> int:
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def _send_mouse(widget: NotchWidget, ev_type: QEvent.Type, local_pos: QPointF, global_pos: QPointF, btn=Qt.MouseButton.LeftButton, buttons=Qt.MouseButton.NoButton):
    ev = QMouseEvent(ev_type, local_pos, global_pos, btn, buttons, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, ev)


# ---------------------------------------------------------------------------
# WaveWidget tests
# ---------------------------------------------------------------------------

def test_wave_bar_count_bounds_and_modes():
    _ensure_qapp()
    assert WaveWidget(bar_count=10).bar_count == 20
    assert WaveWidget(bar_count=40).bar_count == 28

    wave = WaveWidget(bar_count=24)
    assert wave.bar_count == 24
    assert wave.mode == "idle"

    for raw, expected in [
        ("idle_mini", "idle"),
        ("idle_full", "idle"),
        ("idle_hidden", "idle"),
        ("hover", "idle"),
        ("listening", "active"),
        ("live", "active"),
        ("processing", "processing"),
        ("download", "download"),
        ("downloading", "download"),
        ("unknown", "idle"),
    ]:
        wave.set_mode(raw)
        assert wave.mode == expected


def test_wave_asymmetric_rms_envelope_and_no_peak_normalization():
    _ensure_qapp()
    wave = WaveWidget()
    wave.set_mode("active")

    # Asymmetric attack (0.35) vs decay (0.08)
    wave.set_level(0.5)
    after_attack = wave.envelope
    assert after_attack == pytest.approx(0.35 * 0.5, abs=1e-6)

    wave.set_level(0.0)
    after_decay = wave.envelope
    assert after_decay == pytest.approx(after_attack * (1.0 - 0.08), abs=1e-6)
    assert (after_attack - 0.0) > (after_attack - after_decay) * 2.0

    # Invalid / out-of-range inputs are sanitized cleanly
    wave.set_level(float("nan"))
    assert math.isfinite(wave.envelope)
    wave.set_level(-2.0)
    assert wave.envelope >= 0.0
    wave.set_level(5.0)
    assert wave.envelope <= 1.0

    # No per-frame peak normalization: quiet RMS stays much lower than loud RMS
    quiet = WaveWidget()
    quiet.set_mode("active")
    for _ in range(25):
        quiet.set_level(0.01)
    quiet.snap_mode_visuals()

    loud = WaveWidget()
    loud.set_mode("active")
    for _ in range(25):
        loud.set_level(0.65)
    loud.snap_mode_visuals()

    assert max(quiet.bar_heights) < 0.40
    assert max(loud.bar_heights) > 0.75
    assert max(loud.bar_heights) > max(quiet.bar_heights) + 0.35


def test_wave_download_progress_and_painting():
    _ensure_qapp()
    wave = WaveWidget()
    wave.resize(200, 20)
    wave.set_mode("download")
    wave.set_progress(1.5)
    assert wave.progress == 1.0
    wave.set_progress(-0.2)
    assert wave.progress == 0.0
    wave.set_progress(0.62)
    assert wave.progress == pytest.approx(0.62)

    for mode in ("idle", "active", "processing", "download"):
        wave.set_mode(mode)
        wave.advance(3)
        pix = wave.grab()
        assert not pix.isNull()


# ---------------------------------------------------------------------------
# NotchWidget geometry & states
# ---------------------------------------------------------------------------

def test_notch_window_flags_dimensions_and_all_9_states():
    _ensure_qapp()
    notch = NotchWidget({"hide_when_idle": False, "hotkey": "ctrl+shift", "mode": "toggle"})
    assert notch.width() == WINDOW_W == 436
    assert notch.height() == WINDOW_H == 148

    flags = notch.windowFlags()
    assert flags & Qt.WindowType.FramelessWindowHint
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    assert flags & Qt.WindowType.Tool
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
    assert notch.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert notch.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

    expected_states = [
        ("idle_mini", {}, (96, 26)),
        ("idle_hidden", {}, (96, 0)),
        ("hover", {}, (222, 46)),
        ("listening", {}, (240, 44)),
        ("live", {"committed": "Olá ", "provisional": "mundo"}, (360, 61)),
        ("processing", {}, (240, 44)),
        ("notification", {"title": "Copiado", "subtitle": "Clipboard"}, (244, 46)),
        ("download", {"progress": 0.62}, (260, 46)),
        ("error", {"message": "Microfone desconectado"}, (240, 46)),
    ]

    for state, kwargs, (exp_w, exp_h) in expected_states:
        notch.set_state_immediate(state, **kwargs)
        assert notch.state == state
        cw, ch = notch.current_size()
        assert cw == pytest.approx(exp_w)
        if state == "live":
            assert 44 <= ch <= MAX_BODY_H
        else:
            assert ch == pytest.approx(exp_h)
        pix = notch.grab()
        assert pix.size().width() == WINDOW_W
        assert pix.size().height() == WINDOW_H

    # Aliases from SessionController
    notch.set_state_immediate("downloading", progress=0.35)
    assert notch.state == "download"
    notch.set_state_immediate("idle")
    assert notch.state == "idle_mini"

    notch.apply_config({"hide_when_idle": True})
    assert notch.state == "idle_hidden"
    notch.close()


def test_notch_path_geometry_concave_shoulders_and_compact_radius_scaling():
    # Standard height >= 42 preserves full SHOULDER_R and BOTTOM_R
    br, sr = _effective_radii(44.0, BOTTOM_R, SHOULDER_R)
    assert br == pytest.approx(BOTTOM_R)
    assert sr == pytest.approx(SHOULDER_R)

    path = build_notch_path(CENTER_X, 240.0, 44.0, BOTTOM_R, SHOULDER_R)
    rect = path.boundingRect()
    assert rect.top() == pytest.approx(0.0, abs=0.1)
    assert rect.left() == pytest.approx(CENTER_X - 120.0 - SHOULDER_R, abs=0.2)
    assert rect.right() == pytest.approx(CENTER_X + 120.0 + SHOULDER_R, abs=0.2)
    assert rect.bottom() == pytest.approx(44.0, abs=0.2)

    left = CENTER_X - 120.0
    # Center of body is inside
    assert path.contains(QPointF(CENTER_X, 22.0))
    # Inside top flared wing
    assert path.contains(QPointF(left - 0.2 * SHOULDER_R, 0.2 * SHOULDER_R))
    # Inside external concave fillet cutout circle -> outside path
    assert not path.contains(QPointF(left - 0.7 * SHOULDER_R, 0.85 * SHOULDER_R))
    # Below notch -> outside path
    assert not path.contains(QPointF(CENTER_X, 46.0))

    # At idle_mini (26 px height), bottom_r scales gracefully so sr + br < h
    br_mini, sr_mini = _effective_radii(26.0, BOTTOM_R, SHOULDER_R)
    assert br_mini <= 26.0 * 0.48 + 1e-6
    assert sr_mini + br_mini < 26.0
    mini_path = build_notch_path(CENTER_X, 96.0, 26.0, br_mini, sr_mini)
    assert mini_path.boundingRect().height() == pytest.approx(26.0, abs=0.2)


def test_notch_live_height_grows_up_to_3_lines_and_keeps_latest_visible():
    _ensure_qapp()
    notch = NotchWidget()
    notch.set_state_immediate("listening")
    notch.set_partial_text("Olá", "mundo")
    assert notch.state == "live"
    _, h1 = notch.target_size()
    assert 44 < h1 < 80

    # Long text spanning >= 4 lines must clamp height <= MAX_BODY_H (120) and display last 3
    long_committed = (
        "Esta é uma frase longa em português do Brasil para testar a quebra de linhas "
        "automática dentro da área de texto ao vivo mantendo sempre a última linha visível "
    )
    notch.set_state_immediate("live", committed=long_committed, provisional="agora mesmo")
    _, h_many = notch.target_size()
    assert 80 < h_many <= MAX_BODY_H
    layout, lines, _, _ = notch._compute_live_text_layout()
    assert len(lines) >= 4
    visible = lines[-3:]
    # Latest line includes the end of the text
    last_line = visible[-1]
    assert last_line.textStart() + last_line.textLength() == len(long_committed + "agora mesmo")
    del layout
    notch.close()


# ---------------------------------------------------------------------------
# Hover intent timers, zero controls, non-collapsible recording, notifications
# ---------------------------------------------------------------------------

def test_notch_hover_intent_delays_zero_controls_and_non_collapsible_while_recording():
    _ensure_qapp()
    notch = NotchWidget({"hide_when_idle": False, "hotkey": "ctrl+shift"})
    assert HOVER_OPEN_DELAY_MS == 120
    assert HOVER_CLOSE_DELAY_MS == 600
    assert NOTIFICATION_DURATION_MS == 2500

    # Zero interactive controls
    assert notch.findChildren(QAbstractButton) == []
    assert notch.findChildren(QComboBox) == []
    assert notch.findChildren(QSlider) == []
    assert notch.findChildren(QCheckBox) == []
    assert notch.findChildren(QLineEdit) == []

    notch.set_state_immediate("idle_mini")
    inside_pt = QPointF(CENTER_X, 12.0)
    outside_pt = QPointF(10.0, 10.0)

    # Enter -> does not immediately open before 120 ms
    enter_ev = QEnterEvent(inside_pt, inside_pt, inside_pt)
    QApplication.sendEvent(notch, enter_ev)
    assert notch.state == "idle_mini"
    _pump(50)
    assert notch.state == "idle_mini"

    # Opens after 120 ms
    _pump(130)
    assert notch.state == "hover"

    # Leaving starts 600 ms close timer; re-entering before 600 ms cancels it
    _send_mouse(notch, QEvent.Type.MouseMove, outside_pt, outside_pt)
    _pump(220)
    assert notch.state == "hover"
    _send_mouse(notch, QEvent.Type.MouseMove, inside_pt, inside_pt)
    _pump(450)
    assert notch.state == "hover"

    # Leaving permanently closes after 600 ms
    _send_mouse(notch, QEvent.Type.MouseMove, outside_pt, outside_pt)
    _pump(200)
    assert notch.state == "hover"
    _pump(500)
    assert notch.state == "idle_mini"

    # Recording state never collapses on leave
    notch.set_state_immediate("listening")
    QApplication.sendEvent(notch, QEvent(QEvent.Type.Leave))
    _pump(700)
    assert notch.state == "listening"
    notch.close()


def test_notch_notification_auto_dismiss_and_spring_motion():
    _ensure_qapp()
    notch = NotchWidget({"hide_when_idle": False})
    notch.set_state_immediate("idle_mini")

    # Opening spring animation smoothly moves toward hover size
    notch.set_state("hover")
    _pump(110)
    w_mid, h_mid = notch.current_size()
    assert 96.0 < w_mid < 222.0
    assert 26.0 < h_mid < 46.0
    deadline = time.monotonic() + 2.5
    while notch._anim_timer.isActive() and time.monotonic() < deadline:
        _pump(25)
    w_end, h_end = notch.current_size()
    assert w_end == pytest.approx(222.0, abs=1.0)
    assert h_end == pytest.approx(46.0, abs=1.0)

    # Notification auto-dismisses back to idle
    notch.show_notification("Copiado", "Pronto", duration_ms=220)
    assert notch.state == "notification"
    _pump(320)
    assert notch.state == "idle_mini"
    notch.close()


def test_notch_notification_and_error_preserved_over_idle_and_returns_to_live():
    _ensure_qapp()
    notch = NotchWidget({"hide_when_idle": False})
    notch.set_state_immediate("processing")

    # Late "Copiado" notification right before stop_recording emits "idle"
    notch.show_notification("Copiado", "Área de transferência", duration_ms=220)
    notch.set_state("idle")
    assert notch.state == "notification"
    assert notch._dismiss_timer.isActive()
    _pump(80)
    assert notch.state == "notification"

    # Once dismiss timer fires, settles cleanly to idle_mini (or defers hide if hide_when_idle=True)
    _pump(220)
    assert notch.state == "idle_mini"

    notch.apply_config({"hide_when_idle": True})
    notch.show_error("Microfone desconectado", duration_ms=220)
    notch.set_state("idle")
    assert notch.state == "error"
    _pump(300)
    assert notch.state == "idle_mini"
    assert notch._idle_hide_timer.isActive()
    notch.apply_config({"hide_when_idle": False})

    # Notification during active "live" recording preserves notice over live updates & returns to live
    notch.set_state_immediate("live", committed="Olá", provisional="")
    notch.show_notification("Copiado", "Foco alterado", duration_ms=240)
    assert notch.state == "notification"
    notch.set_state("live")
    notch.set_partial_text("Olá mundo", "agora")
    assert notch.state == "notification"
    _pump(320)
    assert notch.state == "live"
    assert notch._committed_text == "Olá mundo"
    assert notch._provisional_text == "agora"

    # Starting a new recording interrupts an active notification immediately
    notch.set_state_immediate("listening")
    notch.show_notification("Copiado", "Aviso", duration_ms=500)
    assert notch.state == "notification"
    notch.set_state("listening")
    assert notch.state == "listening"
    assert not notch._dismiss_timer.isActive()
    notch.close()


def test_wave_timer_pauses_when_hidden_and_resumes_when_shown():
    _ensure_qapp()
    notch = NotchWidget({"hide_when_idle": False})
    notch.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)

    assert not notch.wave._timer.isActive()
    notch.show()
    _ensure_qapp().processEvents()
    assert notch.wave._timer.isActive()

    # Wave remains visible & active in hover for visual continuity
    notch.set_state_immediate("hover")
    _ensure_qapp().processEvents()
    assert notch.wave.isVisible()
    assert notch.wave._timer.isActive()

    # Switching to notification or idle_hidden hides WaveWidget and stops its 60 fps timer
    notch.set_state_immediate("notification", title="Copiado")
    _ensure_qapp().processEvents()
    assert not notch.wave.isVisible()
    assert not notch.wave._timer.isActive()

    notch.set_state_immediate("idle_hidden")
    _ensure_qapp().processEvents()
    assert not notch.wave.isVisible()
    assert not notch.wave._timer.isActive()

    # Switching back to listening shows WaveWidget and resumes its timer
    notch.set_state_immediate("listening")
    _ensure_qapp().processEvents()
    assert notch.wave.isVisible()
    assert notch.wave._timer.isActive()
    notch.close()


def test_wave_idle_mini_amplitude_is_lively():
    _ensure_qapp()
    wave = WaveWidget()
    wave.set_mode("idle")
    wave.set_compact(True)
    wave.snap_idle()
    heights = wave.bar_heights
    assert 0.22 <= max(heights) <= 0.45
    assert (max(heights) - min(heights)) >= 0.08


def test_notch_hide_when_idle_hotzone_and_hover_reveal():
    _ensure_qapp()
    notch = NotchWidget({"hide_when_idle": True, "hotkey": "ctrl+shift"})
    notch.move(100, 0)
    assert notch.state == "idle_hidden"
    assert notch.current_size()[1] == pytest.approx(0.0)

    if sys.platform == "win32":
        msg = ctypes.wintypes.MSG()
        msg.message = WM_NCHITTEST
        # Top-edge hotzone returns HTCLIENT
        msg.lParam = _pack_lparam(100 + int(CENTER_X), 2)
        handled, res = notch.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
        assert handled is True
        assert res == HTCLIENT

        # Below hotzone returns HTTRANSPARENT
        msg.lParam = _pack_lparam(100 + int(CENTER_X), 20)
        handled, res = notch.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
        assert handled is True
        assert res == HTTRANSPARENT
    else:
        assert notch._hit_contains(QPointF(CENTER_X, 2.0)) is True
        assert notch._hit_contains(QPointF(CENTER_X, 20.0)) is False

    # Touching hotzone opens hover
    hot_pt = QPointF(CENTER_X, 2.0)
    QApplication.sendEvent(notch, QEnterEvent(hot_pt, hot_pt, hot_pt))
    _pump(180)
    assert notch.state == "hover"
    notch.close()


# ---------------------------------------------------------------------------
# Drag, clamping, double-click reset & multi-monitor positioning
# ---------------------------------------------------------------------------

def test_notch_drag_clamping_and_double_click_reset(monkeypatch):
    _ensure_qapp()
    primary = QApplication.primaryScreen()
    geo = primary.geometry()

    notch = NotchWidget({"hide_when_idle": False})
    notch.set_state_immediate("idle_mini")
    emitted = []
    notch.position_changed.connect(emitted.append)

    start_x = notch.x()
    assert notch.y() == geo.top()

    local_press = QPointF(CENTER_X, 12.0)
    global_press = QPointF(start_x + CENTER_X, geo.top() + 12.0)
    _send_mouse(
        notch,
        QEvent.Type.MouseButtonPress,
        local_press,
        global_press,
        btn=Qt.MouseButton.LeftButton,
        buttons=Qt.MouseButton.LeftButton,
    )

    # Drag far past left edge -> must clamp inside screen and stay flush at geo.top()
    _send_mouse(
        notch,
        QEvent.Type.MouseMove,
        local_press,
        QPointF(geo.left() - 5000.0, geo.top() + 45.0),
        btn=Qt.MouseButton.NoButton,
        buttons=Qt.MouseButton.LeftButton,
    )
    _send_mouse(
        notch,
        QEvent.Type.MouseButtonRelease,
        local_press,
        QPointF(geo.left() - 5000.0, geo.top() + 45.0),
        btn=Qt.MouseButton.LeftButton,
        buttons=Qt.MouseButton.NoButton,
    )

    assert notch.y() == geo.top()
    # Leftmost max body + shoulder edge >= geo.left()
    notch_center_x = notch.x() + WINDOW_W / 2.0
    assert notch_center_x - (MAX_BODY_W / 2.0 + SHOULDER_R) >= geo.left() - 1
    assert len(emitted) == 1
    assert emitted[-1]["screen"] == primary.name()
    assert emitted[-1]["x_ratio"] == pytest.approx(0.0, abs=1e-3)

    # Double-click resets notch_pos to None and recenters
    _send_mouse(
        notch,
        QEvent.Type.MouseButtonDblClick,
        local_press,
        QPointF(notch.x() + CENTER_X, geo.top() + 12.0),
        btn=Qt.MouseButton.LeftButton,
        buttons=Qt.MouseButton.LeftButton,
    )
    assert notch.notch_pos is None
    assert emitted[-1] is None
    expected_center_wx = round(geo.left() + geo.width() / 2.0 - WINDOW_W / 2.0)
    assert abs(notch.x() - expected_center_wx) <= 1
    assert notch.y() == geo.top()
    notch.close()


def test_notch_secondary_monitor_positioning(monkeypatch):
    _ensure_qapp()

    class FakeScreen:
        def __init__(self, name, rect):
            self._name = name
            self._rect = rect

        def name(self):
            return self._name

        def geometry(self):
            return self._rect

    sec = FakeScreen("DISPLAY2", QRect(-1920, -120, 1920, 1080))
    pri = FakeScreen("DISPLAY1", QRect(0, 0, 1920, 1080))

    monkeypatch.setattr("widgets.notch.QGuiApplication.screens", staticmethod(lambda: [pri, sec]))
    monkeypatch.setattr("widgets.notch.QGuiApplication.primaryScreen", staticmethod(lambda: pri))

    notch = NotchWidget({"notch_pos": {"screen": "DISPLAY2", "x_ratio": 0.5}})
    assert notch.y() == -120
    expected_x = round(-1920 + 1920 / 2.0 - WINDOW_W / 2.0)
    assert abs(notch.x() - expected_x) <= 1
    notch.close()


# ---------------------------------------------------------------------------
# Win32 WM_NCHITTEST hit-testing & DPI / negative coordinates
# ---------------------------------------------------------------------------

@pytest.mark.skipif(sys.platform != "win32", reason="Win32 WM_NCHITTEST only")
def test_win32_wm_nchittest_inside_outside_negative_and_dpi(monkeypatch):
    _ensure_qapp()
    notch = NotchWidget({"hide_when_idle": False})
    notch.set_state_immediate("idle_mini")
    notch.move(100, 0)

    # Inside notch path -> HTCLIENT (1)
    msg = ctypes.wintypes.MSG()
    msg.message = WM_NCHITTEST
    msg.lParam = _pack_lparam(100 + int(CENTER_X), 12)
    handled, res = notch.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
    assert handled is True
    assert res == HTCLIENT

    # Outside notch path (shadow margin area) -> HTTRANSPARENT (-1)
    msg.lParam = _pack_lparam(100 + 8, 12)
    handled, res = notch.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
    assert handled is True
    assert res == HTTRANSPARENT

    # Below notch body -> HTTRANSPARENT (-1)
    msg.lParam = _pack_lparam(100 + int(CENTER_X), 60)
    handled, res = notch.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
    assert handled is True
    assert res == HTTRANSPARENT

    # Negative secondary monitor coordinates + 150% DPI scaling
    # Simulate window at logical (-1000, -40) with 1.5x DPI
    monkeypatch.setattr(notch, "devicePixelRatioF", lambda: 1.5)
    monkeypatch.setattr(
        notch,
        "mapFromGlobal",
        lambda pt: QPointF(pt.x() - (-1000.0), pt.y() - (-40.0)),
    )
    # Physical coords corresponding to logical (-1000 + CENTER_X, -40 + 12) at 1.5x
    phys_x = round((-1000.0 + CENTER_X) * 1.5)
    phys_y = round((-40.0 + 12.0) * 1.5)
    assert phys_x < 0 and phys_y < 0
    msg.lParam = _pack_lparam(phys_x, phys_y)
    handled, res = notch.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
    assert handled is True
    assert res == HTCLIENT

    # Physical coords outside path on negative monitor
    phys_out_x = round((-1000.0 + 5.0) * 1.5)
    msg.lParam = _pack_lparam(phys_out_x, phys_y)
    handled, res = notch.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
    assert handled is True
    assert res == HTTRANSPARENT
    notch.close()


# ---------------------------------------------------------------------------
# Strict nomenclature check
# ---------------------------------------------------------------------------

def test_no_forbidden_nomenclature_in_notch_and_wave():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    forbidden = "|".join(["".join(["is", "land"]), "".join(["il", "ha"])])
    pattern = re.compile(forbidden, re.IGNORECASE)
    for rel in ("widgets/notch.py", "widgets/wave.py"):
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            content = f.read()
        assert not pattern.search(content), f"Forbidden term found in {rel}"
