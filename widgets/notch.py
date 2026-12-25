"""Top-anchored notch widget with concave shoulders, 9 states, spring motion, and Win32 hit-testing."""
from __future__ import annotations

import ctypes
import math
import sys
from typing import Optional

if sys.platform == "win32":
    import ctypes.wintypes

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
    QRegion,
    QScreen,
    QTextCharFormat,
    QTextLayout,
    QTextOption,
)
from PySide6.QtWidgets import QWidget

from widgets.wave import WaveWidget


MAX_BODY_W = 360
MAX_BODY_H = 120
SHOULDER_R = 10.0
BOTTOM_R = 20.0
SHADOW_MARGIN = 28

WINDOW_W = MAX_BODY_W + int(2 * SHOULDER_R) + 2 * SHADOW_MARGIN  # 436
WINDOW_H = MAX_BODY_H + SHADOW_MARGIN  # 148
CENTER_X = WINDOW_W / 2.0  # 218.0

HOVER_OPEN_DELAY_MS = 120
HOVER_CLOSE_DELAY_MS = 600
IDLE_HIDE_DELAY_MS = 1800
NOTIFICATION_DURATION_MS = 2500
ERROR_DURATION_MS = 4500

HIDDEN_HOTZONE_W = 144.0
HIDDEN_HOTZONE_H = 6.0

OPEN_OMEGA = 23.0   # ~260 ms critically-damped settling
CLOSE_OMEGA = 33.0  # ~180 ms critically-damped settling
FADE_DURATION_S = 0.16

WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1
HTCLIENT = 1

STATE_SPECS = {
    "idle_mini": (96, 26),
    "idle_hidden": (96, 0),
    "hover": (222, 46),
    "listening": (240, 44),
    "live": (360, 44),
    "processing": (240, 44),
    "notification": (244, 46),
    "download": (260, 46),
    "error": (240, 46),
}

MODE_LABELS = {
    "toggle": "Toggle",
    "auto": "Automático",
    "push": "Push",
}

_WAVE_STATES = frozenset({"idle_mini", "hover", "listening", "live", "processing", "download"})
_SESSION_STATES = frozenset({"idle_mini", "idle_hidden", "listening", "live", "processing", "download"})
_NON_COLLAPSIBLE_STATES = frozenset({"listening", "live", "processing", "download"})


class _SpringValue:
    """Analytical critically-damped spring scalar for smooth interruptible motion."""

    def __init__(self, initial: float):
        self.value = float(initial)
        self.target = float(initial)
        self.velocity = 0.0

    def snap(self, target: float) -> None:
        self.value = float(target)
        self.target = float(target)
        self.velocity = 0.0

    def set_target(self, target: float) -> None:
        self.target = float(target)

    def step(self, dt: float, omega: float) -> bool:
        disp = self.value - self.target
        if abs(disp) < 0.05 and abs(self.velocity) < 0.35:
            self.value = self.target
            self.velocity = 0.0
            return False
        decay = math.exp(-omega * dt)
        new_disp = (disp + (self.velocity + omega * disp) * dt) * decay
        new_vel = (self.velocity - omega * (self.velocity + omega * disp) * dt) * decay
        self.value = self.target + new_disp
        self.velocity = new_vel
        return True


def _effective_radii(body_h: float, bottom_r: float, shoulder_r: float) -> tuple[float, float]:
    h = max(12.0, float(body_h))
    br = max(2.0, min(float(bottom_r), h * 0.48))
    sr = max(0.0, min(float(shoulder_r), max(0.0, h - br - 1.0)))
    return br, sr


def build_notch_path(
    center_x: float,
    body_w: float,
    body_h: float,
    bottom_r: float = BOTTOM_R,
    shoulder_r: float = SHOULDER_R,
) -> QPainterPath:
    """Build the single top-flush notch contour with concave shoulders and rounded bottom."""
    w = max(24.0, float(body_w))
    h = max(12.0, float(body_h))
    br, sr = _effective_radii(h, bottom_r, shoulder_r)
    left = center_x - w / 2.0
    right = center_x + w / 2.0

    path = QPainterPath()
    path.moveTo(left - sr, 0.0)
    if sr > 0.2:
        path.arcTo(QRectF(left - 2.0 * sr, 0.0, 2.0 * sr, 2.0 * sr), 90.0, -90.0)
    path.lineTo(left, h - br)
    if br > 0.2:
        path.arcTo(QRectF(left, h - 2.0 * br, 2.0 * br, 2.0 * br), 180.0, 90.0)
    path.lineTo(right - br, h)
    if br > 0.2:
        path.arcTo(QRectF(right - 2.0 * br, h - 2.0 * br, 2.0 * br, 2.0 * br), 270.0, 90.0)
    path.lineTo(right, sr)
    if sr > 0.2:
        path.arcTo(QRectF(right, 0.0, 2.0 * sr, 2.0 * sr), 180.0, -90.0)
    path.closeSubpath()
    return path


def build_contour_path(
    center_x: float,
    body_w: float,
    body_h: float,
    bottom_r: float = BOTTOM_R,
    shoulder_r: float = SHOULDER_R,
) -> QPainterPath:
    """Open contour along concave shoulders, sides, and bottom (excludes flat y=0 top edge)."""
    w = max(24.0, float(body_w))
    h = max(12.0, float(body_h))
    br, sr = _effective_radii(h, bottom_r, shoulder_r)
    left = center_x - w / 2.0
    right = center_x + w / 2.0

    path = QPainterPath()
    path.moveTo(left - sr, 0.0)
    if sr > 0.2:
        path.arcTo(QRectF(left - 2.0 * sr, 0.0, 2.0 * sr, 2.0 * sr), 90.0, -90.0)
    path.lineTo(left, h - br)
    if br > 0.2:
        path.arcTo(QRectF(left, h - 2.0 * br, 2.0 * br, 2.0 * br), 180.0, 90.0)
    path.lineTo(right - br, h)
    if br > 0.2:
        path.arcTo(QRectF(right - 2.0 * br, h - 2.0 * br, 2.0 * br, 2.0 * br), 270.0, 90.0)
    path.lineTo(right, sr)
    if sr > 0.2:
        path.arcTo(QRectF(right, 0.0, 2.0 * sr, 2.0 * sr), 180.0, -90.0)
    return path


def _make_font(pixel_size: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    if sys.platform == "darwin":
        families = [".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue", "sans-serif"]
    elif sys.platform == "win32":
        families = ["Segoe UI Variable Text", "Segoe UI", "sans-serif"]
    else:
        families = ["Inter", "Ubuntu", "Cantarell", "Noto Sans", "DejaVu Sans", "sans-serif"]
    font = QFont(families[0])
    font.setStyleHint(QFont.StyleHint.SansSerif)
    font.setFamilies(families)
    font.setPixelSize(pixel_size)
    font.setWeight(weight)
    font.setStyleStrategy(
        QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.NoSubpixelAntialias
    )
    return font


def _format_hotkey(hotkey_str: str) -> str:
    if not hotkey_str:
        return "Ctrl + Shift"
    parts = [p.strip() for p in hotkey_str.split("+") if p.strip()]
    if sys.platform == "darwin":
        mapping = {
            "ctrl": "Ctrl",
            "control": "Ctrl",
            "shift": "Shift",
            "alt": "Option",
            "option": "Option",
            "opt": "Option",
            "win": "Cmd",
            "meta": "Cmd",
            "cmd": "Cmd",
            "command": "Cmd",
            "super": "Cmd",
        }
    elif sys.platform == "win32":
        mapping = {
            "ctrl": "Ctrl",
            "control": "Ctrl",
            "shift": "Shift",
            "alt": "Alt",
            "win": "Win",
            "meta": "Win",
            "cmd": "Win",
            "super": "Win",
        }
    else:
        mapping = {
            "ctrl": "Ctrl",
            "control": "Ctrl",
            "shift": "Shift",
            "alt": "Alt",
            "option": "Alt",
            "win": "Super",
            "meta": "Super",
            "cmd": "Super",
            "super": "Super",
        }
    formatted = [mapping.get(p.lower(), p.upper() if len(p) == 1 else p.capitalize()) for p in parts]
    return " + ".join(formatted) if formatted else "Ctrl + Shift"


class NotchWidget(QWidget):
    """Top-flush notch UI showing idle, hover, live transcription, progress, and notices."""

    position_changed = Signal(object)

    def __init__(self, cfg: Optional[dict] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setFixedSize(WINDOW_W, WINDOW_H)

        cfg = dict(cfg) if cfg is not None else {}
        self._hide_when_idle = bool(cfg.get("hide_when_idle", False))
        self._hotkey_label = _format_hotkey(str(cfg.get("hotkey", "ctrl+shift")))
        self._mode_label = MODE_LABELS.get(str(cfg.get("mode", "toggle")), "Toggle")
        self._notch_pos = cfg.get("notch_pos")

        initial_state = "idle_hidden" if self._hide_when_idle else "idle_mini"
        init_w, init_h = STATE_SPECS[initial_state]
        self._state = initial_state
        self._session_state = initial_state
        self._prev_state = initial_state
        self._fade = 1.0

        self._w_spring = _SpringValue(init_w)
        self._h_spring = _SpringValue(init_h)
        self._br_spring = _SpringValue(BOTTOM_R)
        self._sr_spring = _SpringValue(SHOULDER_R)
        self._opening_motion = False

        self._committed_text = ""
        self._provisional_text = ""
        self._live_layout = None
        self._live_target_h = 44
        self._download_progress = 0.0
        self._download_label = "Baixando modelo"
        self._notif_title = ""
        self._notif_subtitle = ""
        self._notif_icon = "info"
        self._error_message = ""
        self._pulse_phase = 0.0

        self._pointer_inside = False
        self._drag_active = False
        self._drag_moved = False
        self._drag_press_global = QPointF()
        self._drag_offset_x = 0.0

        self.wave = WaveWidget(self)
        self.wave.set_mode("idle")
        self.wave.set_compact(True)
        if initial_state == "idle_hidden":
            self.wave.setVisible(False)

        self._anim_timer = QTimer(self)
        self._anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._on_anim_tick)

        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(33)
        self._pulse_timer.timeout.connect(self._on_pulse_tick)

        self._hover_open_timer = QTimer(self)
        self._hover_open_timer.setSingleShot(True)
        self._hover_open_timer.timeout.connect(self._on_hover_open_timeout)

        self._hover_close_timer = QTimer(self)
        self._hover_close_timer.setSingleShot(True)
        self._hover_close_timer.timeout.connect(self._on_hover_close_timeout)

        self._idle_hide_timer = QTimer(self)
        self._idle_hide_timer.setSingleShot(True)
        self._idle_hide_timer.timeout.connect(self._on_idle_hide_timeout)

        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self._on_dismiss_timeout)

        self._layout_wave()
        self.reposition()

    @property
    def state(self) -> str:
        return self._state

    @property
    def is_idle(self) -> bool:
        return self._state in ("idle_mini", "idle_hidden")

    @property
    def notch_pos(self) -> Optional[dict]:
        return dict(self._notch_pos) if isinstance(self._notch_pos, dict) else None

    def current_size(self) -> tuple[float, float]:
        return (self._w_spring.value, self._h_spring.value)

    def target_size(self) -> tuple[float, float]:
        return (self._w_spring.target, self._h_spring.target)

    def current_path(self) -> QPainterPath:
        return build_notch_path(
            CENTER_X,
            self._w_spring.value,
            self._h_spring.value,
            self._br_spring.value,
            self._sr_spring.value,
        )

    def _idle_state_name(self) -> str:
        return "idle_hidden" if self._hide_when_idle else "idle_mini"

    def _hit_contains(self, local_pt: QPointF) -> bool:
        if self._state == "idle_hidden" or (
            self._h_spring.value <= 2.0 and self._w_spring.target <= 96.0 and self._h_spring.target == 0.0
        ):
            hotzone = QRectF(CENTER_X - HIDDEN_HOTZONE_W / 2.0, 0.0, HIDDEN_HOTZONE_W, HIDDEN_HOTZONE_H)
            return hotzone.contains(local_pt)
        return self.current_path().contains(local_pt)

    def _normalize_state_name(self, state: str) -> str:
        if state == "idle":
            return self._idle_state_name()
        if state == "downloading":
            return "download"
        if state in STATE_SPECS:
            return state
        return self._idle_state_name()

    def _target_dims_for(self, state: str) -> tuple[int, int]:
        if state == "live":
            return (360, self._live_target_h)
        return STATE_SPECS[state]

    def _apply_state_kwargs(self, state: str, kwargs: dict) -> None:
        if "committed" in kwargs or "provisional" in kwargs:
            self._committed_text = str(kwargs.get("committed", self._committed_text))
            self._provisional_text = str(kwargs.get("provisional", self._provisional_text))
            self._live_target_h = self._compute_live_height()
        if "progress" in kwargs:
            self.set_download_progress(kwargs["progress"], kwargs.get("label"))
        if "title" in kwargs or "subtitle" in kwargs:
            self._notif_title = str(kwargs.get("title", self._notif_title))
            self._notif_subtitle = str(kwargs.get("subtitle", self._notif_subtitle))
            self._notif_icon = str(kwargs.get("icon", "info"))
        if "message" in kwargs:
            self._error_message = str(kwargs["message"])
        if state == "live" and "committed" not in kwargs and "provisional" not in kwargs:
            self._live_target_h = self._compute_live_height()

    def _sync_wave_for_state(self, state: str, immediate: bool = False) -> None:
        if state == "idle_mini":
            self.wave.set_mode("idle")
            self.wave.set_compact(True)
            self.wave.setVisible(True)
            self.wave.set_opacity(1.0)
            if immediate:
                self.wave.snap_idle()
        elif state == "hover":
            self.wave.set_mode("idle")
            self.wave.set_compact(False)
            self.wave.setVisible(True)
            self.wave.set_opacity(1.0)
            if immediate:
                self.wave.snap_idle()
        elif state == "idle_hidden":
            self.wave.setVisible(False)
        elif state in ("listening", "live"):
            self.wave.set_compact(False)
            self.wave.set_mode("active")
            self.wave.setVisible(True)
            self.wave.set_opacity(1.0)
            if immediate:
                self.wave.snap_mode_visuals()
        elif state == "processing":
            self.wave.set_compact(False)
            self.wave.set_mode("processing")
            self.wave.setVisible(True)
            self.wave.set_opacity(1.0)
            if immediate:
                self.wave.snap_mode_visuals()
        elif state == "download":
            self.wave.set_compact(False)
            self.wave.set_mode("download")
            self.wave.set_progress(self._download_progress)
            self.wave.setVisible(True)
            self.wave.set_opacity(1.0)
            if immediate:
                self.wave.snap_mode_visuals()
        else:
            self.wave.setVisible(False)

    def set_state(self, state: str, **kwargs) -> None:
        raw_state = state
        resolved = self._normalize_state_name(state)
        self._apply_state_kwargs(resolved, kwargs)

        # Defer hiding after an active state so the notch visibly settles in idle_mini first.
        schedule_idle_hide = False
        if (
            raw_state == "idle"
            and self._hide_when_idle
            and self._state in ("listening", "live", "processing", "notification", "error", "download")
        ):
            resolved = "idle_mini"
            schedule_idle_hide = True

        if resolved in _SESSION_STATES:
            self._session_state = resolved

        if self._state in ("notification", "error") and self._dismiss_timer.isActive():
            if resolved in ("idle_mini", "idle_hidden"):
                return
            if resolved == "live" and self._state == "notification":
                return

        if resolved != "idle_mini" or not schedule_idle_hide:
            self._idle_hide_timer.stop()

        if resolved in _NON_COLLAPSIBLE_STATES:
            self._hover_open_timer.stop()
            self._hover_close_timer.stop()
        elif resolved != "hover":
            self._hover_open_timer.stop()
            self._hover_close_timer.stop()

        if resolved not in ("notification", "error"):
            self._dismiss_timer.stop()

        if resolved in ("listening", "live"):
            if not self._pulse_timer.isActive():
                self._pulse_timer.start()
        else:
            self._pulse_timer.stop()

        if resolved != self._state:
            self._prev_state = self._state
            self._state = resolved
            self._fade = 0.0

        tw, th = self._target_dims_for(resolved)
        cur_area = self._w_spring.value * self._h_spring.value
        tgt_area = tw * th
        self._opening_motion = tgt_area >= cur_area

        self._w_spring.set_target(tw)
        self._h_spring.set_target(th)
        self._br_spring.set_target(BOTTOM_R)
        self._sr_spring.set_target(SHOULDER_R)

        self._sync_wave_for_state(resolved, immediate=False)
        self._layout_wave()

        if schedule_idle_hide and not self._pointer_inside and not self._drag_active:
            self._idle_hide_timer.start(IDLE_HIDE_DELAY_MS)

        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    def set_state_immediate(self, state: str, **kwargs) -> None:
        """Snap geometry, springs, wave, and cross-fade immediately for deterministic grabs."""
        resolved = self._normalize_state_name(state)
        self._apply_state_kwargs(resolved, kwargs)

        self._hover_open_timer.stop()
        self._hover_close_timer.stop()
        self._idle_hide_timer.stop()
        self._dismiss_timer.stop()
        self._anim_timer.stop()
        self._pulse_timer.stop()

        if resolved in _SESSION_STATES:
            self._session_state = resolved

        self._prev_state = resolved
        self._state = resolved
        self._fade = 1.0
        self._pulse_phase = 0.45

        tw, th = self._target_dims_for(resolved)
        self._w_spring.snap(tw)
        self._h_spring.snap(th)
        self._br_spring.snap(BOTTOM_R)
        self._sr_spring.snap(SHOULDER_R)

        self._sync_wave_for_state(resolved, immediate=True)
        self._layout_wave()
        self.update()

    def set_level(self, rms: float) -> None:
        self.wave.set_level(rms)

    def set_partial_text(self, committed: str, provisional: str = "") -> None:
        self._committed_text = str(committed or "")
        self._provisional_text = str(provisional or "")
        self._live_target_h = self._compute_live_height()

        if self._state == "live":
            tw, th = self._target_dims_for("live")
            self._opening_motion = th >= self._h_spring.value
            self._w_spring.set_target(tw)
            self._h_spring.set_target(th)
            if not self._anim_timer.isActive():
                self._anim_timer.start()
            self.update()
        elif self._state == "listening" and (self._committed_text or self._provisional_text):
            self.set_state("live")
        elif self._state in ("notification", "error") and self._session_state in ("listening", "live"):
            if self._committed_text or self._provisional_text:
                self._session_state = "live"

    def set_download_progress(self, progress: float, label: Optional[str] = None) -> None:
        try:
            val = float(progress)
        except (TypeError, ValueError):
            val = 0.0
        if not math.isfinite(val):
            val = 0.0
        self._download_progress = max(0.0, min(1.0, val))
        if label is not None:
            self._download_label = str(label)
        self.wave.set_progress(self._download_progress)
        if self._state == "download":
            self.update()

    def show_notification(
        self,
        title: str,
        subtitle: str = "",
        icon: str = "info",
        duration_ms: int = NOTIFICATION_DURATION_MS,
    ) -> None:
        self._notif_title = str(title or "")
        self._notif_subtitle = str(subtitle or "")
        self._notif_icon = str(icon or "info")
        self.set_state("notification")
        self._dismiss_timer.start(max(200, int(duration_ms)))

    def show_error(self, message: str, duration_ms: int = ERROR_DURATION_MS) -> None:
        self._error_message = str(message or "Erro inesperado")
        self.set_state("error")
        if duration_ms > 0:
            self._dismiss_timer.start(int(duration_ms))

    def apply_config(self, cfg: dict) -> None:
        if not isinstance(cfg, dict):
            return
        if "hide_when_idle" in cfg:
            self._hide_when_idle = bool(cfg["hide_when_idle"])
        if "hotkey" in cfg:
            self._hotkey_label = _format_hotkey(str(cfg.get("hotkey", "ctrl+shift")))
        if "mode" in cfg:
            self._mode_label = MODE_LABELS.get(str(cfg.get("mode", "toggle")), "Toggle")
        if "notch_pos" in cfg and not self._drag_active:
            self._notch_pos = cfg["notch_pos"]
            self.reposition()

        if self._state in ("idle_mini", "idle_hidden"):
            target_idle = self._idle_state_name()
            if target_idle != self._state:
                self._idle_hide_timer.stop()
                self.set_state(target_idle)
            else:
                self.update()
        elif self._state == "hover":
            self.update()

    def _compute_live_text_layout(self) -> tuple[QTextLayout, list, str, int]:
        committed = self._committed_text
        provisional = self._provisional_text
        if (
            committed
            and provisional
            and not committed[-1].isspace()
            and not provisional[0].isspace()
            and provisional[0] not in ".,!?;:"
        ):
            sep = " "
        else:
            sep = ""
        full = committed + sep + provisional

        font = _make_font(13, QFont.Weight.Normal)
        layout = QTextLayout(full, font)
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(opt)

        formats = []
        if committed:
            c_fmt = QTextCharFormat()
            c_fmt.setForeground(QColor("#F5F5F7"))
            fr_c = QTextLayout.FormatRange()
            fr_c.start = 0
            fr_c.length = len(committed)
            fr_c.format = c_fmt
            formats.append(fr_c)
        if sep or provisional:
            p_fmt = QTextCharFormat()
            p_fmt.setForeground(QColor("#8E8E93"))
            fr_p = QTextLayout.FormatRange()
            fr_p.start = len(committed)
            fr_p.length = len(full) - len(committed)
            fr_p.format = p_fmt
            formats.append(fr_p)
        if formats:
            layout.setFormats(formats)

        text_w = float(STATE_SPECS["live"][0] - 32)
        line_step = 19.5
        y = 0.0
        lines = []
        layout.beginLayout()
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(text_w)
            line.setPosition(QPointF(0.0, y))
            lines.append(line)
            y += line_step
        layout.endLayout()
        # Keep the QTextLayout alive so returned QTextLine objects never dangle.
        self._live_layout = layout
        return layout, lines, full, len(committed)

    def _compute_live_height(self) -> int:
        _, lines, full, _ = self._compute_live_text_layout()
        if not full.strip() or not lines:
            return 44
        visible_count = min(3, len(lines))
        # Header (33 px) + visible lines (20 px each) + bottom breathing room (13 px)
        height = 33 + visible_count * 20 + 13
        return max(44, min(MAX_BODY_H, int(height)))

    def _layout_wave(self) -> None:
        w = self._w_spring.value
        h = self._h_spring.value
        left = CENTER_X - w / 2.0
        right = CENTER_X + w / 2.0

        if self._state in ("idle_mini", "hover"):
            mini_w = float(STATE_SPECS["idle_mini"][0])
            hover_w = float(STATE_SPECS["hover"][0])
            p = max(0.0, min(1.0, (w - mini_w) / (hover_w - mini_w)))
            ww = int(round(52.0 + 6.0 * p))
            wh = int(round(16.0 + 2.0 * p))
            cx_start = CENTER_X
            cx_end = right - 16.0 - ww / 2.0
            wave_cx = cx_start + (cx_end - cx_start) * p
            wx = int(round(wave_cx - ww / 2.0))
            wy = int(round((h - wh) / 2.0))
        elif self._state == "idle_hidden":
            return
        elif self._state == "listening":
            ww = 114
            wh = 22
            wx = int(round(right - 16 - ww))
            wy = int(round((h - wh) / 2.0))
        elif self._state == "live":
            ww = 88
            wh = 16
            wx = int(round(right - 16 - ww))
            wy = 8
        elif self._state == "processing":
            ww = 96
            wh = 20
            wx = int(round(right - 16 - ww))
            wy = int(round((h - wh) / 2.0))
        elif self._state == "download":
            ww = max(80, int(round(w - 36)))
            wh = 8
            wx = int(round(left + 18))
            wy = int(round(h - 17))
        else:
            return

        self._sync_non_win32_mask()
        self.wave.setGeometry(wx, wy, ww, wh)

    def _sync_non_win32_mask(self) -> None:
        if sys.platform == "win32":
            return
        if self._state == "idle_hidden" and self._h_spring.value <= 2.0:
            hot = QRectF(CENTER_X - HIDDEN_HOTZONE_W / 2.0, 0.0, HIDDEN_HOTZONE_W, HIDDEN_HOTZONE_H)
            self.setMask(QRegion(hot.toAlignedRect()))
            return
        poly = self.current_path().toFillPolygon().toPolygon()
        if not poly.isEmpty():
            self.setMask(QRegion(poly))
        else:
            self.clearMask()

    def _on_anim_tick(self) -> None:
        dt = 0.016
        omega = OPEN_OMEGA if self._opening_motion else CLOSE_OMEGA
        moving = False
        moving |= self._w_spring.step(dt, omega)
        moving |= self._h_spring.step(dt, omega)
        moving |= self._br_spring.step(dt, omega)
        moving |= self._sr_spring.step(dt, omega)

        if self._fade < 1.0:
            self._fade = min(1.0, self._fade + dt / FADE_DURATION_S)
            moving = True

        self._layout_wave()
        self.update()

        if not moving:
            self._prev_state = self._state
            self._anim_timer.stop()

    def _on_pulse_tick(self) -> None:
        self._pulse_phase = (self._pulse_phase + 0.14) % math.tau
        if self._state in ("listening", "live"):
            self.update()
        else:
            self._pulse_timer.stop()

    def _on_hover_open_timeout(self) -> None:
        if self._pointer_inside and self.is_idle and not self._drag_active:
            self._idle_hide_timer.stop()
            self.set_state("hover")

    def _on_hover_close_timeout(self) -> None:
        if not self._pointer_inside and self._state == "hover" and not self._drag_active:
            self._idle_hide_timer.stop()
            self.set_state(self._idle_state_name())

    def _on_idle_hide_timeout(self) -> None:
        if self._hide_when_idle and self._state == "idle_mini" and not self._pointer_inside and not self._drag_active:
            self.set_state("idle_hidden")

    def _on_dismiss_timeout(self) -> None:
        if self._state in ("notification", "error"):
            if self._session_state in ("listening", "live", "processing", "download"):
                self.set_state(self._session_state)
            else:
                self.set_state("idle")

    # ------------------------------------------------------------------
    # Multi-monitor positioning & drag along top edge
    # ------------------------------------------------------------------
    def _resolve_target_screen(self) -> Optional[QScreen]:
        screens = QGuiApplication.screens()
        if not screens:
            return QGuiApplication.primaryScreen()
        if isinstance(self._notch_pos, dict):
            name = self._notch_pos.get("screen", "")
            for scr in screens:
                if scr.name() == name:
                    return scr
        return QGuiApplication.primaryScreen() or screens[0]

    @staticmethod
    def _screen_x_bounds(geo) -> tuple[float, float]:
        half_span = MAX_BODY_W / 2.0 + SHOULDER_R
        min_cx = geo.left() + half_span
        max_cx = geo.left() + geo.width() - half_span
        if max_cx < min_cx:
            mid = geo.left() + geo.width() / 2.0
            return mid, mid
        return min_cx, max_cx

    @staticmethod
    def _screen_anchor_geo(scr: QScreen):
        if sys.platform != "win32" and hasattr(scr, "availableGeometry"):
            return scr.availableGeometry()
        return scr.geometry()

    def reposition(self) -> None:
        scr = self._resolve_target_screen()
        if scr is None:
            return
        geo = self._screen_anchor_geo(scr)
        min_cx, max_cx = self._screen_x_bounds(geo)

        x_ratio = 0.5
        if isinstance(self._notch_pos, dict) and "x_ratio" in self._notch_pos:
            try:
                val = float(self._notch_pos["x_ratio"])
                if math.isfinite(val):
                    x_ratio = max(0.0, min(1.0, val))
            except (TypeError, ValueError):
                x_ratio = 0.5

        center_x = min_cx + x_ratio * (max_cx - min_cx)
        wx = int(round(center_x - WINDOW_W / 2.0))
        wy = int(geo.top())
        self.move(wx, wy)

    def _screen_for_cursor(self, global_pt: QPoint) -> Optional[QScreen]:
        scr = QGuiApplication.screenAt(global_pt)
        if scr is not None:
            return scr
        screens = QGuiApplication.screens()
        if not screens:
            return QGuiApplication.primaryScreen()
        # Pick screen whose geometry is closest horizontally/vertically
        best = screens[0]
        best_dist = float("inf")
        for candidate in screens:
            g = candidate.geometry()
            cx = max(g.left(), min(global_pt.x(), g.left() + g.width()))
            cy = max(g.top(), min(global_pt.y(), g.top() + g.height()))
            d = (global_pt.x() - cx) ** 2 + (global_pt.y() - cy) ** 2
            if d < best_dist:
                best_dist = d
                best = candidate
        return best

    # ------------------------------------------------------------------
    # Win32 hit-testing & pointer events
    # ------------------------------------------------------------------
    def nativeEvent(self, eventType, message):
        if sys.platform == "win32" and eventType in (b"windows_generic_MSG", "windows_generic_MSG"):
            try:
                msg = ctypes.wintypes.MSG.from_address(int(message))
            except Exception:
                return super().nativeEvent(eventType, message)
            if msg.message == WM_NCHITTEST:
                l_param = int(msg.lParam)
                x_phys = ctypes.c_int16(l_param & 0xFFFF).value
                y_phys = ctypes.c_int16((l_param >> 16) & 0xFFFF).value
                dpr = float(self.devicePixelRatioF())
                if not math.isfinite(dpr) or dpr <= 0.0:
                    dpr = 1.0
                local_pt = self.mapFromGlobal(QPointF(x_phys / dpr, y_phys / dpr))
                if self._hit_contains(QPointF(local_pt)):
                    return True, HTCLIENT
                return True, HTTRANSPARENT
        return super().nativeEvent(eventType, message)

    def _update_hover_state(self, inside: bool) -> None:
        self._pointer_inside = inside
        if inside:
            self._hover_close_timer.stop()
            self._idle_hide_timer.stop()
            if self.is_idle and not self._drag_active and not self._hover_open_timer.isActive():
                self._hover_open_timer.start(HOVER_OPEN_DELAY_MS)
        else:
            self._hover_open_timer.stop()
            if self._state == "hover" and not self._drag_active:
                self._hover_close_timer.start(HOVER_CLOSE_DELAY_MS)

    def enterEvent(self, event) -> None:
        pos = event.position()
        self._update_hover_state(self._hit_contains(pos))
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._update_hover_state(False)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._state != "idle_hidden"
            and self._hit_contains(event.position())
        ):
            self._drag_active = True
            self._drag_moved = False
            self._drag_press_global = event.globalPosition()
            self._drag_offset_x = event.globalPosition().x() - float(self.x())
            self._hover_open_timer.stop()
            self._hover_close_timer.stop()
            self._idle_hide_timer.stop()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_active:
            gp = event.globalPosition()
            if not self._drag_moved:
                if abs(gp.x() - self._drag_press_global.x()) >= 4.0 or abs(gp.y() - self._drag_press_global.y()) >= 4.0:
                    self._drag_moved = True
            if self._drag_moved:
                scr = self._screen_for_cursor(gp.toPoint())
                if scr is not None:
                    geo = self._screen_anchor_geo(scr)
                    min_cx, max_cx = self._screen_x_bounds(geo)
                    desired_cx = gp.x() - self._drag_offset_x + WINDOW_W / 2.0
                    clamped_cx = max(min_cx, min(max_cx, desired_cx))
                    self.move(int(round(clamped_cx - WINDOW_W / 2.0)), int(geo.top()))
            event.accept()
            return

        inside = self._hit_contains(event.position())
        self._update_hover_state(inside)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_active:
            was_moved = self._drag_moved
            self._drag_active = False
            self._drag_moved = False
            if was_moved:
                scr = self._screen_for_cursor(event.globalPosition().toPoint()) or self.screen()
                if scr is not None:
                    geo = self._screen_anchor_geo(scr)
                    min_cx, max_cx = self._screen_x_bounds(geo)
                    center_x = float(self.x()) + WINDOW_W / 2.0
                    span = max_cx - min_cx
                    x_ratio = (center_x - min_cx) / span if span > 1e-3 else 0.5
                    x_ratio = round(max(0.0, min(1.0, x_ratio)), 4)
                    self._notch_pos = {"screen": scr.name(), "x_ratio": x_ratio}
                    self.position_changed.emit(dict(self._notch_pos))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._state != "idle_hidden"
            and self._hit_contains(event.position())
        ):
            self._drag_active = False
            self._drag_moved = False
            self._notch_pos = None
            self.reposition()
            self.position_changed.emit(None)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def closeEvent(self, event) -> None:
        self._anim_timer.stop()
        self._pulse_timer.stop()
        self._hover_open_timer.stop()
        self._hover_close_timer.stop()
        self._idle_hide_timer.stop()
        self._dismiss_timer.stop()
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        w = self._w_spring.value
        h = self._h_spring.value
        if h <= 1.2:
            return
        br = self._br_spring.value
        sr = self._sr_spring.value

        if h < 14.0:
            painter.setOpacity(max(0.0, min(1.0, (h - 1.0) / 13.0)))

        notch_path = build_notch_path(CENTER_X, w, h, br, sr)
        contour_path = build_contour_path(CENTER_X, w, h, br, sr)

        # 1. Soft drop shadow (~24 px blur, ~35% peak black opacity), clipped below y=0
        self._paint_shadow(painter, w, h, br, sr)

        # 2. Solid pure black notch body
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#000000"))
        painter.drawPath(notch_path)

        # 3. 1 px translucent inner border along side/bottom contour only
        painter.save()
        painter.setClipPath(notch_path)
        border_pen = QPen(QColor(255, 255, 255, 24), 2.0)
        border_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        border_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(border_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(contour_path)

        # 4. Content with cross-fade
        if self._fade < 0.99 and self._prev_state != self._state:
            painter.save()
            painter.setOpacity(max(0.0, 1.0 - self._fade))
            self._paint_state_content(painter, self._prev_state, w, h)
            painter.restore()

            painter.save()
            painter.setOpacity(max(0.0, min(1.0, self._fade)))
            self._paint_state_content(painter, self._state, w, h)
            painter.restore()
        else:
            self._paint_state_content(painter, self._state, w, h)

        painter.restore()

    def _paint_shadow(
        self,
        painter: QPainter,
        body_w: float,
        body_h: float,
        bottom_r: float,
        shoulder_r: float,
    ) -> None:
        painter.save()
        painter.setClipRect(QRectF(0.0, 0.0, float(WINDOW_W), float(WINDOW_H)))
        painter.setPen(Qt.PenStyle.NoPen)

        layers = 16
        max_blur = 24.0
        for i in range(layers, 0, -1):
            t = i / float(layers)
            spread = t * max_blur
            y_drop = 2.0 + t * 4.5
            # Concentric Gaussian falloff summing to ~35% black opacity near contour,
            # tapering shoulder flare so top wing tips remain razor-sharp.
            alpha = max(1, int(round(8.2 * math.exp(-2.8 * t * t))))
            shadow_sr = max(0.0, shoulder_r * max(0.0, 1.0 - 1.6 * t))
            shadow_path = build_notch_path(
                CENTER_X,
                body_w + spread * 0.78,
                body_h + spread * 0.92,
                bottom_r + spread * 0.55,
                shadow_sr,
            )
            painter.save()
            painter.translate(0.0, y_drop)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawPath(shadow_path)
            painter.restore()

        painter.restore()

    def _paint_state_content(self, painter: QPainter, state: str, w: float, h: float) -> None:
        left = CENTER_X - w / 2.0
        right = CENTER_X + w / 2.0

        if state in ("idle_mini", "idle_hidden"):
            return

        if state == "hover":
            text_x = left + 16.0
            max_text_right = right - 16.0 - 58.0 - 12.0

            # Row 1: compact status dot + "Pronto · Modo" inline
            dot_r = 2.5
            dot_cx = text_x + dot_r
            dot_cy = 17.0
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#30D158"))
            painter.drawEllipse(QPointF(dot_cx, dot_cy), dot_r, dot_r)

            label_x = text_x + 11.5
            status_font = _make_font(11, QFont.Weight.DemiBold)
            meta_font = _make_font(11, QFont.Weight.Normal)
            status_fm = QFontMetricsF(status_font)
            meta_fm = QFontMetricsF(meta_font)

            status_text = "Pronto"
            status_w = status_fm.horizontalAdvance(status_text)
            painter.setFont(status_font)
            painter.setPen(QColor("#EBEBF0"))
            painter.drawText(
                QRectF(label_x, 9.0, status_w + 2.0, 15.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                status_text,
            )

            sep_x = label_x + status_w
            sep_text = " · "
            sep_w = meta_fm.horizontalAdvance(sep_text)
            painter.setFont(meta_font)
            painter.setPen(QColor("#525258"))
            painter.drawText(
                QRectF(sep_x, 9.0, sep_w + 2.0, 15.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                sep_text,
            )

            mode_x = sep_x + sep_w
            mode_max_w = max(12.0, max_text_right - mode_x)
            mode_text = meta_fm.elidedText(self._mode_label, Qt.TextElideMode.ElideRight, mode_max_w)
            painter.setPen(QColor("#8E8E93"))
            painter.drawText(
                QRectF(mode_x, 9.0, mode_max_w, 15.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                mode_text,
            )

            # Row 2: quiet hotkey hint aligned under status label (no box, no prefix)
            hk_font = _make_font(10, QFont.Weight.Normal)
            hk_fm = QFontMetricsF(hk_font)
            hk_max_w = max(20.0, max_text_right - label_x)
            hk_text = hk_fm.elidedText(self._hotkey_label, Qt.TextElideMode.ElideRight, hk_max_w)
            painter.setFont(hk_font)
            painter.setPen(QColor("#7A7A80"))
            painter.drawText(
                QRectF(label_x, 24.5, hk_max_w, 14.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                hk_text,
            )
            return

        if state == "listening":
            dot_cx = left + 21.0
            dot_cy = h / 2.0
            self._paint_pulsing_coral_dot(painter, dot_cx, dot_cy, 3.8)
            painter.setFont(_make_font(12, QFont.Weight.Medium))
            painter.setPen(QColor("#E5E5EA"))
            painter.drawText(
                QRectF(left + 33.0, 0.0, 74.0, h),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                "Ouvindo",
            )
            return

        if state == "live":
            dot_cx = left + 20.0
            dot_cy = 16.0
            self._paint_pulsing_coral_dot(painter, dot_cx, dot_cy, 3.4)
            painter.setFont(_make_font(11, QFont.Weight.Medium))
            painter.setPen(QColor("#A1A1A6"))
            painter.drawText(
                QRectF(left + 31.0, 6.0, 90.0, 20.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                "Ao vivo",
            )

            layout, lines, full, _ = self._compute_live_text_layout()
            if full.strip() and lines:
                visible = lines[-3:]
                first_y = visible[0].y()
                text_top = 33.0
                text_x = left + 16.0
                text_w = max(40.0, w - 32.0)
                text_h = max(19.0, h - text_top - 12.0)
                painter.save()
                painter.setClipRect(QRectF(text_x, text_top, text_w, text_h))
                layout.draw(painter, QPointF(text_x, text_top - first_y))
                painter.restore()
            return

        if state == "processing":
            painter.setFont(_make_font(12, QFont.Weight.Medium))
            painter.setPen(QColor("#D1D1D6"))
            painter.drawText(
                QRectF(left + 18.0, 0.0, 108.0, h),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                "Finalizando...",
            )
            return

        if state == "download":
            pct = int(round(self._download_progress * 100.0))
            painter.setFont(_make_font(11, QFont.Weight.Medium))
            painter.setPen(QColor("#D1D1D6"))
            painter.drawText(
                QRectF(left + 18.0, 7.5, w - 80.0, 17.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self._download_label,
            )
            painter.setFont(_make_font(11, QFont.Weight.Medium))
            painter.setPen(QColor("#EBEBF0"))
            painter.drawText(
                QRectF(right - 60.0, 7.5, 42.0, 17.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                f"{pct}%",
            )
            return

        if state == "notification":
            badge_x = left + 15.0
            badge_y = (h - 24.0) / 2.0
            self._paint_notif_icon(painter, badge_x, badge_y)

            tx = badge_x + 32.0
            tw = max(40.0, right - 18.0 - tx)
            title_font = _make_font(12, QFont.Weight.DemiBold)
            sub_font = _make_font(11, QFont.Weight.Normal)

            title = QFontMetricsF(title_font).elidedText(
                self._notif_title or "Aviso",
                Qt.TextElideMode.ElideRight,
                tw,
            )
            subtitle = QFontMetricsF(sub_font).elidedText(
                self._notif_subtitle,
                Qt.TextElideMode.ElideRight,
                tw,
            )

            if subtitle:
                painter.setFont(title_font)
                painter.setPen(QColor("#FFFFFF"))
                painter.drawText(
                    QRectF(tx, 7.5, tw, 15.5),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    title,
                )
                painter.setFont(sub_font)
                painter.setPen(QColor("#8E8E93"))
                painter.drawText(
                    QRectF(tx, 24.0, tw, 15.0),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    subtitle,
                )
            else:
                painter.setFont(title_font)
                painter.setPen(QColor("#FFFFFF"))
                painter.drawText(
                    QRectF(tx, 0.0, tw, h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    title,
                )
            return

        if state == "error":
            badge_x = left + 15.0
            badge_y = (h - 24.0) / 2.0
            self._paint_error_icon(painter, badge_x, badge_y)

            tx = badge_x + 32.0
            tw = max(40.0, right - 14.0 - tx)
            err_font = _make_font(12, QFont.Weight.Medium)
            msg = QFontMetricsF(err_font).elidedText(
                self._error_message or "Erro",
                Qt.TextElideMode.ElideRight,
                tw,
            )
            painter.setFont(err_font)
            painter.setPen(QColor("#F2F2F7"))
            painter.drawText(
                QRectF(tx, 0.0, tw, h),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                msg,
            )

    def _paint_pulsing_coral_dot(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        pulse = 0.5 + 0.5 * math.sin(self._pulse_phase)
        halo_r = radius + 2.2 + 2.0 * pulse
        halo_alpha = int(38 + 46 * (1.0 - pulse))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 90, 78, halo_alpha))
        painter.drawEllipse(QPointF(cx, cy), halo_r, halo_r)
        painter.setBrush(QColor("#FF5A4E"))
        painter.drawEllipse(QPointF(cx, cy), radius, radius)

    def _paint_notif_icon(self, painter: QPainter, x: float, y: float) -> None:
        rect = QRectF(x, y, 24.0, 24.0)
        is_copied = "copiad" in self._notif_title.lower() or self._notif_icon == "check"
        bg = QColor(52, 199, 89, 36) if is_copied else QColor(255, 255, 255, 24)
        fg = QColor("#34C759") if is_copied else QColor("#E5E5EA")

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 7.0, 7.0)

        pen = QPen(fg, 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        if is_copied:
            check = QPainterPath()
            check.moveTo(x + 7.2, y + 12.3)
            check.lineTo(x + 10.6, y + 15.6)
            check.lineTo(x + 17.0, y + 8.8)
            painter.drawPath(check)
        else:
            cx = x + 12.0
            painter.drawEllipse(QPointF(cx, y + 8.0), 0.9, 0.9)
            painter.drawLine(QPointF(cx, y + 11.2), QPointF(cx, y + 16.5))

    @staticmethod
    def _paint_error_icon(painter: QPainter, x: float, y: float) -> None:
        rect = QRectF(x, y, 24.0, 24.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 90, 78, 38))
        painter.drawRoundedRect(rect, 7.0, 7.0)

        pen = QPen(QColor("#FF5A4E"), 1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        tri = QPainterPath()
        tri.moveTo(x + 12.0, y + 6.2)
        tri.lineTo(x + 18.0, y + 17.2)
        tri.lineTo(x + 6.0, y + 17.2)
        tri.closeSubpath()
        painter.drawPath(tri)
        painter.drawLine(QPointF(x + 12.0, y + 10.2), QPointF(x + 12.0, y + 13.5))
        painter.drawPoint(QPointF(x + 12.0, y + 15.4))
