"""Floating obsidian-dark settings panel and About dialog for Transcrypty."""
from __future__ import annotations

import sys
from typing import Callable, Optional

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSignalBlocker,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core import asr, autostart, config
from core.audio_recorder import list_input_devices
from core.hardware import PROFILE_SETTINGS
import version as app_version

SHADOW_MARGIN = 10
CARD_WIDTH = 352
CARD_RADIUS = 14

_MODIFIER_ORDER = ("ctrl", "alt", "shift", "win")
_DISPLAY_TOKENS = {
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "win": "Win",
    "space": "Space",
    "tab": "Tab",
    "enter": "Enter",
    "backspace": "Backspace",
    "insert": "Insert",
    "delete": "Delete",
    "home": "Home",
    "end": "End",
    "pageup": "PageUp",
    "pagedown": "PageDown",
    "pause": "Pause",
    "printscreen": "PrintScreen",
    "left": "Left",
    "right": "Right",
    "up": "Up",
    "down": "Down",
}

_QT_MODIFIER_KEYS = {
    int(Qt.Key.Key_Control): "ctrl",
    int(Qt.Key.Key_Shift): "shift",
    int(Qt.Key.Key_Alt): "alt",
    int(Qt.Key.Key_AltGr): "alt",
    int(Qt.Key.Key_Meta): "win",
    int(Qt.Key.Key_Super_L): "win",
    int(Qt.Key.Key_Super_R): "win",
}

_QT_SPECIAL_KEYS = {
    int(Qt.Key.Key_Space): "space",
    int(Qt.Key.Key_Tab): "tab",
    int(Qt.Key.Key_Return): "enter",
    int(Qt.Key.Key_Enter): "enter",
    int(Qt.Key.Key_Backspace): "backspace",
    int(Qt.Key.Key_Insert): "insert",
    int(Qt.Key.Key_Delete): "delete",
    int(Qt.Key.Key_Home): "home",
    int(Qt.Key.Key_End): "end",
    int(Qt.Key.Key_PageUp): "pageup",
    int(Qt.Key.Key_PageDown): "pagedown",
    int(Qt.Key.Key_Pause): "pause",
    int(Qt.Key.Key_Print): "printscreen",
    int(Qt.Key.Key_Left): "left",
    int(Qt.Key.Key_Right): "right",
    int(Qt.Key.Key_Up): "up",
    int(Qt.Key.Key_Down): "down",
    int(Qt.Key.Key_Semicolon): ";",
    int(Qt.Key.Key_Equal): "=",
    int(Qt.Key.Key_Comma): ",",
    int(Qt.Key.Key_Minus): "-",
    int(Qt.Key.Key_Period): ".",
    int(Qt.Key.Key_Slash): "/",
    int(Qt.Key.Key_QuoteLeft): "`",
    int(Qt.Key.Key_BracketLeft): "[",
    int(Qt.Key.Key_Backslash): "\\",
    int(Qt.Key.Key_BracketRight): "]",
    int(Qt.Key.Key_Apostrophe): "'",
}

_STANDALONE_KEYS = frozenset(
    {f"f{i}" for i in range(1, 25)} | {"pause", "insert", "printscreen"}
)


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


def _autostart_label() -> str:
    if sys.platform == "win32":
        return "Iniciar com o Windows"
    if sys.platform == "darwin":
        return "Iniciar com o macOS"
    return "Iniciar com o sistema"


def format_hotkey_label(hotkey_str: str) -> str:
    parts = [p.strip().lower() for p in (hotkey_str or "").split("+") if p.strip()]
    if not parts:
        return "Ctrl + Shift"
    tokens = dict(_DISPLAY_TOKENS)
    if sys.platform == "darwin":
        tokens["win"] = "Cmd"
        tokens["meta"] = "Cmd"
        tokens["cmd"] = "Cmd"
        tokens["command"] = "Cmd"
        tokens["alt"] = "Option"
        tokens["option"] = "Option"
    elif sys.platform != "win32":
        tokens["win"] = "Super"
        tokens["meta"] = "Super"
        tokens["super"] = "Super"
    out = []
    for part in parts:
        if part in tokens:
            out.append(tokens[part])
        elif part.startswith("f") and part[1:].isdigit():
            out.append(part.upper())
        elif len(part) == 1:
            out.append(part.upper())
        else:
            out.append(part.capitalize())
    return " + ".join(out)


def _qt_key_to_token(key: int) -> Optional[str]:
    if key in _QT_SPECIAL_KEYS:
        return _QT_SPECIAL_KEYS[key]
    if int(Qt.Key.Key_A) <= key <= int(Qt.Key.Key_Z):
        return chr(key).lower()
    if int(Qt.Key.Key_0) <= key <= int(Qt.Key.Key_9):
        return chr(key)
    if int(Qt.Key.Key_F1) <= key <= int(Qt.Key.Key_F24):
        num = key - int(Qt.Key.Key_F1) + 1
        return f"f{num}"
    return None


class _AppMarkWidget(QWidget):
    """Discreet 5-bar monochrome capsule mark matching NotchWidget."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedSize(20, 20)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        bg_rect = QRectF(0.5, 0.5, 19.0, 19.0)
        painter.setBrush(QColor("#1A1A1E"))
        painter.setPen(QPen(QColor("#2C2C32"), 1.0))
        painter.drawRoundedRect(bg_rect, 5.5, 5.5)

        heights = (4.0, 7.5, 10.5, 7.5, 4.0)
        bar_w = 1.7
        gap = 1.4
        total_w = len(heights) * bar_w + (len(heights) - 1) * gap
        start_x = (self.width() - total_w) / 2.0
        cy = self.height() / 2.0

        painter.setPen(Qt.PenStyle.NoPen)
        for i, bh in enumerate(heights):
            bx = start_x + i * (bar_w + gap)
            by = cy - bh / 2.0
            painter.setBrush(QColor("#FFFFFF") if i in (1, 2, 3) else QColor("#98989D"))
            painter.drawRoundedRect(QRectF(bx, by, bar_w, bh), bar_w / 2.0, bar_w / 2.0)


class ToggleSwitch(QAbstractButton):
    """Crisp monochrome pill toggle switch."""

    def __init__(self, checked: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(38, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

        self._knob_pos = 1.0 if bool(checked) else 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_value)
        self.setChecked(bool(checked))
        self.toggled.connect(self._on_toggled)

    def _on_anim_value(self, value) -> None:
        self._knob_pos = float(value)
        self.update()

    def _on_toggled(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        if self.signalsBlocked() or not self.isVisible():
            self._anim.stop()
            self._knob_pos = target
            self.update()
            return
        self._anim.stop()
        self._anim.setStartValue(self._knob_pos)
        self._anim.setEndValue(target)
        self._anim.start()

    def setChecked(self, checked: bool) -> None:
        super().setChecked(bool(checked))
        if not self.isVisible():
            self._anim.stop()
            self._knob_pos = 1.0 if self.isChecked() else 0.0
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        t = self._knob_pos
        w = float(self.width())
        h = float(self.height())
        track_rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        radius = (h - 1.0) / 2.0

        # Track color blends smoothly from #27272C to #FFFFFF
        r = int(round(39 + t * (255 - 39)))
        g = int(round(39 + t * (255 - 39)))
        b = int(round(44 + t * (255 - 44)))
        track_color = QColor(r, g, b)

        if self.hasFocus():
            border_color = QColor("#FFFFFF")
        else:
            br = int(round(56 + t * (255 - 56)))
            bg = int(round(56 + t * (255 - 56)))
            bb = int(round(64 + t * (255 - 64)))
            border_color = QColor(br, bg, bb)

        painter.setBrush(track_color)
        painter.setPen(QPen(border_color, 1.0))
        painter.drawRoundedRect(track_rect, radius, radius)

        knob_d = 16.0
        left_x = 3.0
        right_x = w - 3.0 - knob_d
        knob_x = left_x + t * (right_x - left_x)
        knob_y = (h - knob_d) / 2.0

        kr = int(round(161 + t * (17 - 161)))
        kg = int(round(161 + t * (17 - 161)))
        kb = int(round(166 + t * (19 - 166)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(kr, kg, kb))
        painter.drawEllipse(QRectF(knob_x, knob_y, knob_d, knob_d))


class SegmentedControl(QWidget):
    """Monochrome segmented pill control with high-contrast #FFFFFF active state."""

    selection_changed = Signal(str)

    def __init__(
        self,
        options: list[tuple[str, str]],
        current: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._options = list(options)
        self._buttons: dict[str, QPushButton] = {}
        self._current_key: Optional[str] = None

        self.setObjectName("segmentedTrack")
        self.setFixedHeight(32)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)

        for key, label in self._options:
            btn = QPushButton(label, self)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            btn.setFont(_make_font(12, QFont.Weight.Medium))
            btn.setFixedHeight(26)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _checked, k=key: self._on_button_clicked(k))
            layout.addWidget(btn)
            self._buttons[key] = btn

        self.set_current(current, emit=False)
        self._apply_styles()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        painter.setBrush(QColor("#1A1A1E"))
        painter.setPen(QPen(QColor("#26262A"), 1.0))
        painter.drawRoundedRect(rect, 8.0, 8.0)

    def _apply_styles(self) -> None:
        for key, btn in self._buttons.items():
            active = key == self._current_key
            if active:
                btn.setFont(_make_font(12, QFont.Weight.DemiBold))
                btn.setStyleSheet(
                    "QPushButton { background-color: #FFFFFF; color: #111113;"
                    " border: none; border-radius: 6px; padding: 0px 8px; }"
                    "QPushButton:hover { background-color: #F2F2F7; }"
                )
            else:
                btn.setFont(_make_font(12, QFont.Weight.Medium))
                btn.setStyleSheet(
                    "QPushButton { background-color: transparent; color: #A1A1A6;"
                    " border: none; border-radius: 6px; padding: 0px 8px; }"
                    "QPushButton:hover { background-color: #242429; color: #F2F2F7; }"
                )

    def current_key(self) -> Optional[str]:
        return self._current_key

    def button(self, key: str) -> QPushButton:
        return self._buttons[key]

    def set_current(self, key: Optional[str], emit: bool = False) -> None:
        valid_key = key if key in self._buttons else None
        self._current_key = valid_key
        for k, btn in self._buttons.items():
            with QSignalBlocker(btn):
                btn.setChecked(k == valid_key)
        self._apply_styles()
        if emit and valid_key is not None:
            self.selection_changed.emit(valid_key)

    def _on_button_clicked(self, key: str) -> None:
        if key == self._current_key:
            with QSignalBlocker(self._buttons[key]):
                self._buttons[key].setChecked(True)
            return
        self.set_current(key, emit=True)


class StyledComboBox(QComboBox):
    """Dark QComboBox with custom crisp QPainter chevron."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(32)
        self.setFont(_make_font(12, QFont.Weight.Normal))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "QComboBox {"
            " background-color: #1A1A1E;"
            " color: #F2F2F7;"
            " border: 1px solid #26262A;"
            " border-radius: 8px;"
            " padding: 0px 28px 0px 10px;"
            "}"
            "QComboBox:hover { border-color: #3A3A42; background-color: #1F1F24; }"
            "QComboBox:focus { border-color: #FFFFFF; }"
            "QComboBox::drop-down { border: none; width: 24px; background: transparent; }"
            "QComboBox::down-arrow { image: none; width: 0px; height: 0px; }"
        )

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#8E8E93"), 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)

        cx = self.width() - 14.0
        cy = self.height() / 2.0
        chevron = QPainterPath()
        chevron.moveTo(cx - 4.0, cy - 1.8)
        chevron.lineTo(cx, cy + 2.2)
        chevron.lineTo(cx + 4.0, cy - 1.8)
        painter.drawPath(chevron)


class _AdvancedHeaderButton(QAbstractButton):
    """Collapsible section trigger with QPainter chevron."""

    def __init__(self, title: str = "Avançado", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._title = title
        self._expanded = False
        self._hovered = False
        self.setFixedHeight(30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.update()

    def is_expanded(self) -> bool:
        return self._expanded

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if self._hovered or self.hasFocus():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#1A1A1E"))
            painter.drawRoundedRect(QRectF(0.0, 1.0, self.width(), self.height() - 2.0), 6.0, 6.0)

        painter.setFont(_make_font(12, QFont.Weight.DemiBold))
        painter.setPen(QColor("#F2F2F7") if self._hovered else QColor("#D1D1D6"))
        painter.drawText(
            QRectF(0.0, 0.0, self.width() - 24.0, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._title,
        )

        pen = QPen(QColor("#A1A1A6"), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)

        cx = self.width() - 12.0
        cy = self.height() / 2.0
        chev = QPainterPath()
        if self._expanded:
            chev.moveTo(cx - 4.0, cy - 2.0)
            chev.lineTo(cx, cy + 2.0)
            chev.lineTo(cx + 4.0, cy - 2.0)
        else:
            chev.moveTo(cx - 2.0, cy - 4.0)
            chev.lineTo(cx + 2.0, cy)
            chev.lineTo(cx - 2.0, cy + 4.0)
        painter.drawPath(chev)


class HotkeyCaptureButton(QPushButton):
    """Interactive hotkey capture button supporting modifier-only and key+modifier combos."""

    capture_changed = Signal(bool)
    hotkey_committed = Signal(str)

    def __init__(self, hotkey: str = "ctrl+shift", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._hotkey = hotkey or "ctrl+shift"
        self._capturing = False
        self._held_mods: set[str] = set()
        self._peak_mods: set[str] = set()

        self.setFixedHeight(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(_make_font(12, QFont.Weight.Medium))
        self.clicked.connect(self._on_clicked)
        self._refresh_visuals()

    @property
    def is_capturing(self) -> bool:
        return self._capturing

    @property
    def hotkey(self) -> str:
        return self._hotkey

    def set_hotkey(self, hotkey: str) -> None:
        self._hotkey = (hotkey or "ctrl+shift").strip().lower()
        if not self._capturing:
            self._refresh_visuals()

    def _refresh_visuals(self) -> None:
        if self._capturing:
            if self._held_mods:
                ordered = [m for m in _MODIFIER_ORDER if m in self._held_mods]
                self.setText(f"{format_hotkey_label('+'.join(ordered))} + …")
            else:
                self.setText("Pressione o atalho… (Esc)")
            self.setStyleSheet(
                "QPushButton {"
                " background-color: #1F1F24;"
                " color: #FFFFFF;"
                " border: 1px solid #FFFFFF;"
                " border-radius: 8px;"
                " padding: 0px 10px;"
                " text-align: center;"
                "}"
            )
        else:
            self.setText(format_hotkey_label(self._hotkey))
            self.setStyleSheet(
                "QPushButton {"
                " background-color: #1A1A1E;"
                " color: #F2F2F7;"
                " border: 1px solid #26262A;"
                " border-radius: 8px;"
                " padding: 0px 64px 0px 12px;"
                " text-align: left;"
                "}"
                "QPushButton:hover { border-color: #3A3A42; background-color: #202026; }"
                "QPushButton:focus { border-color: #FFFFFF; }"
            )

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._capturing:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            painter.setFont(_make_font(11, QFont.Weight.Normal))
            painter.setPen(QColor("#A1A1A6") if self.underMouse() else QColor("#6E6E73"))
            hint_rect = QRectF(0.0, 0.0, max(0.0, float(self.width()) - 12.0), float(self.height()))
            painter.drawText(
                hint_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                "Alterar",
            )

    def _on_clicked(self) -> None:
        if self._capturing:
            self.cancel_capture()
        else:
            self.start_capture()

    def start_capture(self) -> None:
        if self._capturing:
            return
        self._capturing = True
        self._held_mods.clear()
        self._peak_mods.clear()
        self._refresh_visuals()
        self.setFocus()
        if self.isVisible():
            try:
                self.grabKeyboard()
            except Exception:
                pass
        self.capture_changed.emit(True)

    def cancel_capture(self) -> None:
        if not self._capturing:
            return
        self._finish_capture(None)

    def _finish_capture(self, new_hotkey: Optional[str]) -> None:
        if not self._capturing:
            return
        self._capturing = False
        self._held_mods.clear()
        self._peak_mods.clear()
        try:
            self.releaseKeyboard()
        except Exception:
            pass
        if new_hotkey:
            self._hotkey = new_hotkey
            self._refresh_visuals()
            self.hotkey_committed.emit(new_hotkey)
        else:
            self._refresh_visuals()
        self.capture_changed.emit(False)

    @staticmethod
    def _mods_from_qt(modifiers: Qt.KeyboardModifier) -> set[str]:
        out: set[str] = set()
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            out.add("ctrl")
        if modifiers & Qt.KeyboardModifier.AltModifier:
            out.add("alt")
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            out.add("shift")
        if modifiers & Qt.KeyboardModifier.MetaModifier:
            out.add("win")
        return out

    def keyPressEvent(self, event) -> None:
        if not self._capturing:
            super().keyPressEvent(event)
            return

        event.accept()
        if event.isAutoRepeat():
            return

        key = int(event.key())
        if key in _QT_MODIFIER_KEYS:
            mod = _QT_MODIFIER_KEYS[key]
            self._held_mods.add(mod)
            self._peak_mods.add(mod)
            self._refresh_visuals()
            return

        active_mods = set(self._held_mods) | self._mods_from_qt(event.modifiers())
        if key == int(Qt.Key.Key_Escape) and not active_mods:
            self.cancel_capture()
            return

        token = _qt_key_to_token(key)
        if token is None:
            return

        if not active_mods and token not in _STANDALONE_KEYS:
            return

        ordered_mods = [m for m in _MODIFIER_ORDER if m in active_mods]
        combo = "+".join(ordered_mods + [token]) if ordered_mods else token
        self._finish_capture(combo)

    def keyReleaseEvent(self, event) -> None:
        if not self._capturing:
            super().keyReleaseEvent(event)
            return

        event.accept()
        if event.isAutoRepeat():
            return

        key = int(event.key())
        if key in _QT_MODIFIER_KEYS:
            mod = _QT_MODIFIER_KEYS[key]
            if len(self._peak_mods) >= 2:
                ordered = [m for m in _MODIFIER_ORDER if m in self._peak_mods]
                self._finish_capture("+".join(ordered))
                return
            self._held_mods.discard(mod)
            if not self._held_mods:
                self._peak_mods.clear()
            self._refresh_visuals()


class AboutDialog(QDialog):
    """Obsidian dark About dialog showing version, MIT license, and Parakeet CC-BY-4.0 attribution."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Sobre o Transcrypty")
        self.setFixedWidth(380)
        self.setModal(False)
        self.setStyleSheet("QDialog { background-color: #111113; color: #F2F2F7; }")

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(10)
        header.addWidget(_AppMarkWidget(self))

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        title_lbl = QLabel("Transcrypty", self)
        title_lbl.setFont(_make_font(15, QFont.Weight.DemiBold))
        title_lbl.setStyleSheet("color: #FFFFFF;")
        ver_lbl = QLabel(f"Versão {app_version.VERSION}", self)
        ver_lbl.setFont(_make_font(11, QFont.Weight.Normal))
        ver_lbl.setStyleSheet("color: #8E8E93;")
        title_col.addWidget(title_lbl)
        title_col.addWidget(ver_lbl)
        header.addLayout(title_col, 1)
        root.addLayout(header)

        desc = QLabel(
            "Transcrição de voz instantânea e privada no Windows, com digitação ao vivo direto no aplicativo em foco.",
            self,
        )
        desc.setWordWrap(True)
        desc.setFont(_make_font(12, QFont.Weight.Normal))
        desc.setStyleSheet("color: #D1D1D6; line-height: 1.35;")
        root.addWidget(desc)

        div = QFrame(self)
        div.setFrameShape(QFrame.Shape.HLine)
        div.setFixedHeight(1)
        div.setStyleSheet("background-color: #26262A; border: none;")
        root.addWidget(div)

        attr_title = QLabel("Modelo de reconhecimento de fala", self)
        attr_title.setFont(_make_font(11, QFont.Weight.DemiBold))
        attr_title.setStyleSheet("color: #A1A1A6;")
        root.addWidget(attr_title)

        attr_label = QLabel(asr.MODEL_ATTRIBUTION, self)
        attr_label.setWordWrap(True)
        attr_label.setFont(_make_font(12, QFont.Weight.Medium))
        attr_label.setStyleSheet(
            "color: #F2F2F7; background-color: #1A1A1E; border: 1px solid #26262A;"
            " border-radius: 8px; padding: 8px 10px;"
        )
        root.addWidget(attr_label)

        lic_label = QLabel("Software livre sob licença MIT · renato0x/Transcrypty", self)
        lic_label.setFont(_make_font(11, QFont.Weight.Normal))
        lic_label.setStyleSheet("color: #8E8E93;")
        root.addWidget(lic_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        close_btn = QPushButton("Fechar", self)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFont(_make_font(12, QFont.Weight.Medium))
        close_btn.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; color: #111113; border: none;"
            " border-radius: 8px; padding: 6px 18px; font-weight: 600; }"
            "QPushButton:hover { background-color: #E5E5EA; }"
        )
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)


class SettingsPanel(QWidget):
    """Floating obsidian-dark tray settings popup."""

    settings_changed = Signal(dict)
    hotkey_capture_changed = Signal(bool)
    check_updates_requested = Signal()
    about_requested = Signal()
    quit_requested = Signal()

    def __init__(
        self,
        cfg: Optional[dict] = None,
        cfg_saver: Optional[Callable[[dict], None]] = None,
        device_lister: Optional[Callable[[], list[dict]]] = None,
        autostart_setter: Optional[Callable[[bool], bool]] = None,
        autostart_getter: Optional[Callable[[], bool]] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._cfg = dict(cfg) if cfg is not None else config.load()
        self._cfg_saver = cfg_saver or config.save
        self._device_lister = device_lister or list_input_devices
        self._autostart_setter = autostart_setter or autostart.set_enabled
        self._autostart_getter = autostart_getter
        self._about_dialog: Optional[AboutDialog] = None
        self._syncing = False

        if self._autostart_getter is not None:
            try:
                self._cfg["autostart"] = bool(self._autostart_getter())
            except Exception:
                pass

        self.setFixedWidth(CARD_WIDTH + 2 * SHADOW_MARGIN)

        root = QVBoxLayout(self)
        root.setContentsMargins(
            SHADOW_MARGIN + 18,
            SHADOW_MARGIN + 16,
            SHADOW_MARGIN + 18,
            SHADOW_MARGIN + 14,
        )
        root.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(9)
        header.addWidget(_AppMarkWidget(self))
        title = QLabel("Transcrypty", self)
        title.setFont(_make_font(14, QFont.Weight.DemiBold))
        title.setStyleSheet("color: #FFFFFF;")
        header.addWidget(title)
        header.addStretch(1)
        root.addLayout(header)

        # Mode
        mode_block = QVBoxLayout()
        mode_block.setSpacing(6)
        mode_lbl = QLabel("Modo", self)
        mode_lbl.setFont(_make_font(12, QFont.Weight.Medium))
        mode_lbl.setStyleSheet("color: #A1A1A6;")
        mode_block.addWidget(mode_lbl)

        self.mode_control = SegmentedControl(
            [("toggle", "Toggle"), ("auto", "Automático"), ("push", "Push")],
            current=self._cfg.get("mode", "toggle"),
            parent=self,
        )
        self.mode_control.selection_changed.connect(self._on_mode_changed)
        mode_block.addWidget(self.mode_control)
        root.addLayout(mode_block)

        # Language
        lang_block = QVBoxLayout()
        lang_block.setSpacing(4)
        lang_lbl = QLabel("Idioma", self)
        lang_lbl.setFont(_make_font(12, QFont.Weight.Medium))
        lang_lbl.setStyleSheet("color: #A1A1A6;")
        lang_block.addWidget(lang_lbl)

        self.language_combo = StyledComboBox(self)
        for code, name in asr.LANGUAGES.items():
            self.language_combo.addItem(name, code)
        self.language_combo.currentIndexChanged.connect(self._on_language_changed)
        lang_block.addWidget(self.language_combo)

        self.language_hint = QLabel("Detecção automática pelo modelo", self)
        self.language_hint.setFont(_make_font(11, QFont.Weight.Normal))
        self.language_hint.setStyleSheet("color: #7A7A80;")
        lang_block.addWidget(self.language_hint)
        root.addLayout(lang_block)
        root.addSpacing(2)

        # Primary toggles
        toggles_block = QVBoxLayout()
        toggles_block.setSpacing(9)
        self.auto_send_switch = ToggleSwitch(bool(self._cfg.get("auto_send", False)), self)
        self.sounds_switch = ToggleSwitch(bool(self._cfg.get("sounds", True)), self)
        self.hide_when_idle_switch = ToggleSwitch(bool(self._cfg.get("hide_when_idle", False)), self)

        self.auto_send_switch.toggled.connect(lambda v: self._update_bool("auto_send", v))
        self.sounds_switch.toggled.connect(lambda v: self._update_bool("sounds", v))
        self.hide_when_idle_switch.toggled.connect(lambda v: self._update_bool("hide_when_idle", v))

        toggles_block.addLayout(self._make_switch_row("Auto envio", self.auto_send_switch))
        toggles_block.addLayout(self._make_switch_row("Sons", self.sounds_switch))
        toggles_block.addLayout(
            self._make_switch_row("Ocultar quando ocioso", self.hide_when_idle_switch)
        )
        root.addLayout(toggles_block)

        # Divider + Collapsible Advanced section
        root.addWidget(self._make_divider())

        self.advanced_toggle = _AdvancedHeaderButton("Avançado", self)
        self.advanced_toggle.clicked.connect(
            lambda: self.set_advanced_expanded(not self.is_advanced_expanded())
        )
        root.addWidget(self.advanced_toggle)

        self.advanced_container = QWidget(self)
        adv_layout = QVBoxLayout(self.advanced_container)
        adv_layout.setContentsMargins(0, 2, 0, 2)
        adv_layout.setSpacing(11)

        # Performance profile
        prof_block = QVBoxLayout()
        prof_block.setSpacing(6)
        prof_header = QHBoxLayout()
        prof_header.setContentsMargins(0, 0, 0, 0)
        prof_lbl = QLabel("Perfil de desempenho", self)
        prof_lbl.setFont(_make_font(12, QFont.Weight.Medium))
        prof_lbl.setStyleSheet("color: #A1A1A6;")
        prof_header.addWidget(prof_lbl)
        prof_header.addStretch(1)

        self.custom_profile_badge = QLabel("Personalizado", self.advanced_container)
        self.custom_profile_badge.setFont(_make_font(10, QFont.Weight.DemiBold))
        self.custom_profile_badge.setStyleSheet(
            "color: #E5E5EA; background-color: #1F1F24; border: 1px solid #35353C;"
            " border-radius: 6px; padding: 1px 7px;"
        )
        prof_header.addWidget(self.custom_profile_badge)
        prof_block.addLayout(prof_header)

        self.profile_control = SegmentedControl(
            [("economy", "Econômico"), ("balanced", "Equilibrado"), ("max", "Máximo")],
            current=None,
            parent=self.advanced_container,
        )
        self.profile_control.selection_changed.connect(self._on_profile_changed)
        prof_block.addWidget(self.profile_control)
        adv_layout.addLayout(prof_block)

        # Microphone
        mic_block = QVBoxLayout()
        mic_block.setSpacing(5)
        mic_lbl = QLabel("Microfone", self.advanced_container)
        mic_lbl.setFont(_make_font(12, QFont.Weight.Medium))
        mic_lbl.setStyleSheet("color: #A1A1A6;")
        mic_block.addWidget(mic_lbl)

        self.mic_combo = StyledComboBox(self.advanced_container)
        self.mic_combo.currentIndexChanged.connect(self._on_mic_changed)
        mic_block.addWidget(self.mic_combo)
        adv_layout.addLayout(mic_block)

        # Hotkey capture
        hk_block = QVBoxLayout()
        hk_block.setSpacing(5)
        hk_lbl = QLabel("Atalho", self.advanced_container)
        hk_lbl.setFont(_make_font(12, QFont.Weight.Medium))
        hk_lbl.setStyleSheet("color: #A1A1A6;")
        hk_block.addWidget(hk_lbl)

        self.hotkey_button = HotkeyCaptureButton(
            str(self._cfg.get("hotkey", "ctrl+shift")),
            parent=self.advanced_container,
        )
        self.hotkey_button.capture_changed.connect(self.hotkey_capture_changed.emit)
        self.hotkey_button.hotkey_committed.connect(self._on_hotkey_committed)
        hk_block.addWidget(self.hotkey_button)
        adv_layout.addLayout(hk_block)

        # Autostart
        self.autostart_switch = ToggleSwitch(
            bool(self._cfg.get("autostart", False)), self.advanced_container
        )
        self.autostart_switch.toggled.connect(self._on_autostart_toggled)
        adv_layout.addLayout(self._make_switch_row(_autostart_label(), self.autostart_switch))

        # Silence (Auto mode)
        sil_block = QVBoxLayout()
        sil_block.setSpacing(5)
        sil_hdr = QHBoxLayout()
        sil_hdr.setContentsMargins(0, 0, 0, 0)
        sil_lbl = QLabel("Silêncio (Automático)", self.advanced_container)
        sil_lbl.setFont(_make_font(12, QFont.Weight.Medium))
        sil_lbl.setStyleSheet("color: #A1A1A6;")
        self.silence_value_label = QLabel("1500 ms", self.advanced_container)
        self.silence_value_label.setFont(_make_font(11, QFont.Weight.DemiBold))
        self.silence_value_label.setStyleSheet("color: #F2F2F7;")
        sil_hdr.addWidget(sil_lbl)
        sil_hdr.addStretch(1)
        sil_hdr.addWidget(self.silence_value_label)
        sil_block.addLayout(sil_hdr)

        self.silence_slider = QSlider(Qt.Orientation.Horizontal, self.advanced_container)
        self.silence_slider.setRange(800, 3000)
        self.silence_slider.setSingleStep(100)
        self.silence_slider.setPageStep(100)
        self.silence_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.silence_slider.setStyleSheet(
            "QSlider::groove:horizontal {"
            " height: 4px; background: #26262A; border-radius: 2px; }"
            "QSlider::sub-page:horizontal {"
            " height: 4px; background: #FFFFFF; border-radius: 2px; }"
            "QSlider::handle:horizontal {"
            " background: #FFFFFF; border: 1px solid #111113;"
            " width: 14px; height: 14px; margin: -5px 0px; border-radius: 7px; }"
        )
        self.silence_slider.valueChanged.connect(self._on_silence_changed)
        sil_block.addWidget(self.silence_slider)
        adv_layout.addLayout(sil_block)

        root.addWidget(self.advanced_container)

        # Footer
        root.addWidget(self._make_divider())

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(5)

        self.version_label = QLabel(f"v{app_version.VERSION}", self)
        self.version_label.setFont(_make_font(11, QFont.Weight.Normal))
        self.version_label.setStyleSheet("color: #7A7A80;")
        footer.addWidget(self.version_label)
        footer.addStretch(1)

        self.updates_button = self._make_footer_link("Verificar atualizações")
        self.about_button = self._make_footer_link("Sobre")
        self.quit_button = self._make_footer_link("Sair")
        self.quit_button.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #98989D; padding: 2px 3px; }"
            "QPushButton:hover { color: #FF6B60; }"
            "QPushButton:focus { color: #FF6B60; text-decoration: underline; }"
        )

        self.updates_button.clicked.connect(self._on_updates_clicked)
        self.about_button.clicked.connect(self._on_about_clicked)
        self.quit_button.clicked.connect(self._on_quit_clicked)

        footer.addWidget(self.updates_button)
        footer.addWidget(self._make_dot())
        footer.addWidget(self.about_button)
        footer.addWidget(self._make_dot())
        footer.addWidget(self.quit_button)
        root.addLayout(footer)

        self.set_advanced_expanded(False)
        self.refresh_devices()
        self.set_config(self._cfg)

    def _make_divider(self) -> QFrame:
        line = QFrame(self)
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFixedHeight(1)
        line.setStyleSheet("background-color: #202024; border: none;")
        return line

    def _make_dot(self) -> QLabel:
        dot = QLabel("·", self)
        dot.setFont(_make_font(11, QFont.Weight.Normal))
        dot.setStyleSheet("color: #55555B;")
        return dot

    def _make_footer_link(self, text: str) -> QPushButton:
        btn = QPushButton(text, self)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        btn.setFont(_make_font(11, QFont.Weight.Medium))
        btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #98989D; padding: 2px 3px; }"
            "QPushButton:hover { color: #FFFFFF; }"
            "QPushButton:focus { color: #FFFFFF; text-decoration: underline; }"
        )
        return btn

    def _make_switch_row(self, label_text: str, switch: ToggleSwitch) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        lbl = QLabel(label_text, self)
        lbl.setFont(_make_font(12, QFont.Weight.Normal))
        lbl.setStyleSheet("color: #E5E5EA;")
        row.addWidget(lbl)
        row.addStretch(1)
        row.addWidget(switch)
        return row

    @property
    def cfg(self) -> dict:
        return dict(self._cfg)

    def is_advanced_expanded(self) -> bool:
        return self.advanced_toggle.is_expanded()

    def set_advanced_expanded(self, expanded: bool) -> None:
        exp = bool(expanded)
        self.advanced_toggle.set_expanded(exp)
        self.advanced_container.setVisible(exp)
        self.adjustSize()

    def refresh_devices(self) -> None:
        try:
            devices = list(self._device_lister() or [])
        except Exception:
            devices = []

        current_mic = self._cfg.get("mic_device")
        with QSignalBlocker(self.mic_combo):
            self.mic_combo.clear()
            self.mic_combo.addItem("Padrão do sistema", None)
            matched_idx = 0

            for dev in devices:
                name = str(dev.get("name", "")).strip()
                if not name:
                    continue
                self.mic_combo.addItem(name, name)
                idx = self.mic_combo.count() - 1
                if isinstance(current_mic, int) and not isinstance(current_mic, bool):
                    if dev.get("index") == current_mic:
                        matched_idx = idx
                elif isinstance(current_mic, str) and current_mic.strip():
                    if name.lower() == current_mic.strip().lower():
                        matched_idx = idx

            if isinstance(current_mic, str) and current_mic.strip() and matched_idx == 0:
                self.mic_combo.addItem(f"{current_mic} (indisponível)", current_mic)
                matched_idx = self.mic_combo.count() - 1

            self.mic_combo.setCurrentIndex(matched_idx)

    def set_config(self, cfg: dict) -> None:
        if not isinstance(cfg, dict):
            return
        self._syncing = True
        try:
            self._cfg = dict(cfg)

            self.mode_control.set_current(self._cfg.get("mode", "toggle"), emit=False)

            lang_code = str(self._cfg.get("language", "auto"))
            with QSignalBlocker(self.language_combo):
                idx = self.language_combo.findData(lang_code)
                self.language_combo.setCurrentIndex(idx if idx >= 0 else 0)

            with QSignalBlocker(self.auto_send_switch):
                self.auto_send_switch.setChecked(bool(self._cfg.get("auto_send", False)))
            with QSignalBlocker(self.sounds_switch):
                self.sounds_switch.setChecked(bool(self._cfg.get("sounds", True)))
            with QSignalBlocker(self.hide_when_idle_switch):
                self.hide_when_idle_switch.setChecked(bool(self._cfg.get("hide_when_idle", False)))

            profile = str(self._cfg.get("profile", "balanced"))
            if profile == "custom" or profile not in PROFILE_SETTINGS:
                self.profile_control.set_current(None, emit=False)
                self.custom_profile_badge.setVisible(True)
            else:
                self.profile_control.set_current(profile, emit=False)
                self.custom_profile_badge.setVisible(False)

            self.refresh_devices()
            self.hotkey_button.set_hotkey(str(self._cfg.get("hotkey", "ctrl+shift")))

            with QSignalBlocker(self.autostart_switch):
                self.autostart_switch.setChecked(bool(self._cfg.get("autostart", False)))

            silence_val = int(self._cfg.get("silence_ms", 1500))
            snapped = max(800, min(3000, int(round(silence_val / 100.0) * 100)))
            with QSignalBlocker(self.silence_slider):
                self.silence_slider.setValue(snapped)
            self.silence_value_label.setText(f"{snapped} ms")
        finally:
            self._syncing = False

    def apply_config(self, cfg: dict) -> None:
        self.set_config(cfg)

    def _save_and_emit(self) -> None:
        if self._syncing:
            return
        snapshot = dict(self._cfg)
        try:
            self._cfg_saver(snapshot)
        except Exception:
            pass
        self.settings_changed.emit(snapshot)

    def _on_mode_changed(self, mode: str) -> None:
        self._cfg["mode"] = mode
        self._save_and_emit()

    def _on_language_changed(self, idx: int) -> None:
        code = self.language_combo.itemData(idx)
        self._cfg["language"] = str(code or "auto")
        self._save_and_emit()

    def _update_bool(self, key: str, value: bool) -> None:
        self._cfg[key] = bool(value)
        self._save_and_emit()

    def _on_profile_changed(self, profile: str) -> None:
        if profile not in PROFILE_SETTINGS:
            return
        params = PROFILE_SETTINGS[profile]
        self._cfg["profile"] = profile
        self._cfg["threads"] = int(params["threads"])
        self._cfg["step_ms"] = int(params["step_ms"])
        self.custom_profile_badge.setVisible(False)
        self._save_and_emit()

    def _on_mic_changed(self, idx: int) -> None:
        self._cfg["mic_device"] = self.mic_combo.itemData(idx)
        self._save_and_emit()

    def _on_hotkey_committed(self, combo: str) -> None:
        self._cfg["hotkey"] = combo
        self._save_and_emit()

    def _on_autostart_toggled(self, enabled: bool) -> None:
        flag = bool(enabled)
        try:
            self._autostart_setter(flag)
        except Exception:
            pass
        self._cfg["autostart"] = flag
        self._save_and_emit()

    def _on_silence_changed(self, raw_val: int) -> None:
        snapped = max(800, min(3000, int(round(raw_val / 100.0) * 100)))
        if snapped != raw_val:
            with QSignalBlocker(self.silence_slider):
                self.silence_slider.setValue(snapped)
        self.silence_value_label.setText(f"{snapped} ms")
        self._cfg["silence_ms"] = snapped
        self._save_and_emit()

    def _on_updates_clicked(self) -> None:
        self.hide()
        self.check_updates_requested.emit()

    def _on_about_clicked(self) -> None:
        self.hide()
        self.about_requested.emit()

    def _on_quit_clicked(self) -> None:
        self.hide()
        self.quit_requested.emit()

    def show_about_dialog(self) -> AboutDialog:
        if self._about_dialog is None:
            self._about_dialog = AboutDialog()
        self._about_dialog.show()
        self._about_dialog.raise_()
        self._about_dialog.activateWindow()
        return self._about_dialog

    def show_near_tray(self, tray_geo: Optional[QRect] = None) -> None:
        self.refresh_devices()
        self.adjustSize()

        screen = None
        if tray_geo is not None and tray_geo.isValid() and not tray_geo.isEmpty():
            screen = QGuiApplication.screenAt(tray_geo.center())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            self.show()
            return

        avail = screen.availableGeometry()
        pw = self.width()
        ph = self.height()

        if tray_geo is not None and tray_geo.isValid() and not tray_geo.isEmpty():
            x = tray_geo.center().x() - pw // 2
            y = tray_geo.top() - ph - 6
            if y < avail.top():
                y = tray_geo.bottom() + 6
        else:
            x = avail.right() - pw - 10 + SHADOW_MARGIN
            y = avail.bottom() - ph - 10 + SHADOW_MARGIN

        min_x = avail.left()
        max_x = max(min_x, avail.left() + avail.width() - pw)
        min_y = avail.top()
        max_y = max(min_y, avail.top() + avail.height() - ph)
        clamped_x = max(min_x, min(max_x, x))
        clamped_y = max(min_y, min(max_y, y))

        self.move(QPoint(clamped_x, clamped_y))
        self.show()
        self.raise_()
        self.activateWindow()

    def hideEvent(self, event) -> None:
        if self.hotkey_button.is_capturing:
            self.hotkey_button.cancel_capture()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        card_rect = QRectF(
            SHADOW_MARGIN,
            SHADOW_MARGIN,
            self.width() - 2 * SHADOW_MARGIN,
            self.height() - 2 * SHADOW_MARGIN,
        )

        # Soft concentric drop shadow matching NotchWidget depth
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(6, 0, -1):
            t = i / 6.0
            spread = t * 6.0
            alpha = int(round(12 * (1.0 - t * 0.72)))
            s_rect = card_rect.adjusted(-spread * 0.6, -spread * 0.3 + 2.0, spread * 0.6, spread * 0.9 + 2.0)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(s_rect, CARD_RADIUS + spread * 0.4, CARD_RADIUS + spread * 0.4)

        # Obsidian dark card surface (#111113) + 1 px #26262A border
        painter.setBrush(QColor("#111113"))
        painter.setPen(QPen(QColor("#26262A"), 1.0))
        painter.drawRoundedRect(card_rect, CARD_RADIUS, CARD_RADIUS)
