"""Standard system tray icon and context menu for Transcrypty."""
from __future__ import annotations

import os
import sys
from typing import Optional

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget


def _default_icon_path() -> Optional[str]:
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "logo.ico"))
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.path.join(repo_root, "logo.ico"))
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def build_fallback_tray_icon() -> QIcon:
    """Paint a crisp monochrome 5-bar capsule icon if logo.ico is unavailable."""
    icon = QIcon()
    for size in (16, 24, 32, 48):
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        margin = max(1.0, size * 0.06)
        rect = QRectF(margin, margin, size - 2.0 * margin, size - 2.0 * margin)
        radius = max(3.0, size * 0.22)

        painter.setBrush(QColor("#0A0A0C"))
        painter.setPen(QPen(QColor("#2C2C32"), max(1.0, size * 0.05)))
        painter.drawRoundedRect(rect, radius, radius)

        bar_ratios = (0.28, 0.48, 0.68, 0.48, 0.28)
        bar_w = max(1.4, size * 0.085)
        gap = max(1.2, size * 0.075)
        total_w = len(bar_ratios) * bar_w + (len(bar_ratios) - 1) * gap
        start_x = (size - total_w) / 2.0
        cy = size / 2.0

        painter.setPen(Qt.PenStyle.NoPen)
        for i, ratio in enumerate(bar_ratios):
            bh = max(2.5, size * 0.72 * ratio)
            bx = start_x + i * (bar_w + gap)
            by = cy - bh / 2.0
            painter.setBrush(QColor("#FFFFFF") if i in (1, 2, 3) else QColor("#A1A1A6"))
            painter.drawRoundedRect(QRectF(bx, by, bar_w, bh), bar_w / 2.0, bar_w / 2.0)

        painter.end()
        icon.addPixmap(pix)
    return icon


def load_tray_icon(icon_path: Optional[str] = None) -> QIcon:
    path = icon_path if icon_path is not None else _default_icon_path()
    if path and os.path.exists(path):
        icon = QIcon(path)
        if not icon.isNull():
            return icon
    return build_fallback_tray_icon()


class TrayIcon(QSystemTrayIcon):
    """Standard QSystemTrayIcon with context menu and click-to-toggle support."""

    toggle_panel_requested = Signal()
    check_updates_requested = Signal()
    about_requested = Signal()
    quit_requested = Signal()

    def __init__(
        self,
        icon_path: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(load_tray_icon(icon_path), parent)
        self.setToolTip("Transcrypty")

        self._menu = QMenu(parent)
        self.action_settings = QAction("Configurações", self._menu)
        self.action_updates = QAction("Verificar atualizações", self._menu)
        self.action_about = QAction("Sobre", self._menu)
        self.action_quit = QAction("Sair", self._menu)

        self._menu.addAction(self.action_settings)
        self._menu.addSeparator()
        self._menu.addAction(self.action_updates)
        self._menu.addAction(self.action_about)
        self._menu.addSeparator()
        self._menu.addAction(self.action_quit)

        self.setContextMenu(self._menu)

        self.action_settings.triggered.connect(self.toggle_panel_requested.emit)
        self.action_updates.triggered.connect(self.check_updates_requested.emit)
        self.action_about.triggered.connect(self.about_requested.emit)
        self.action_quit.triggered.connect(self.quit_requested.emit)
        self.activated.connect(self._on_activated)

    @property
    def menu(self) -> QMenu:
        return self._menu

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_panel_requested.emit()
