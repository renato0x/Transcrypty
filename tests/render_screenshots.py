"""Render deterministic widget.grab() PNG screenshots for all 9 NotchWidget states."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from widgets.notch import NotchWidget, WINDOW_H, WINDOW_W
from widgets.settings_panel import SettingsPanel

DEFAULT_OUT_DIR = (
    r"C:\Users\Renato\.gemini\antigravity\brain\5d499ff3-1abf-41c9-adcf-f939adfb7a6b\screenshots"
)


def _setup_states(notch: NotchWidget) -> list[tuple[str, str, dict]]:
    return [
        ("01_idle_mini.png", "idle_mini", {}),
        ("02_idle_hidden.png", "idle_hidden", {}),
        ("03_hover.png", "hover", {}),
        ("04_listening.png", "listening", {"rms": 0.42}),
        (
            "05_live.png",
            "live",
            {
                "committed": "Olá, tudo bem? Estou testando a transcrição instantânea ",
                "provisional": "enquanto eu falo agora",
                "rms": 0.55,
            },
        ),
        ("06_processing.png", "processing", {}),
        (
            "07_notification.png",
            "notification",
            {"title": "Copiado", "subtitle": "Salvo na área de transferência", "icon": "check"},
        ),
        ("08_download.png", "download", {"progress": 0.62, "label": "Baixando modelo"}),
        ("09_error.png", "error", {"message": "Microfone desconectado"}),
    ]


def render_all(out_dir: str = DEFAULT_OUT_DIR) -> list[str]:
    app = QApplication.instance() or QApplication([])
    os.makedirs(out_dir, exist_ok=True)

    notch = NotchWidget(
        cfg={
            "hide_when_idle": False,
            "hotkey": "ctrl+shift",
            "mode": "toggle",
        }
    )
    notch.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    notch.show()

    saved: list[str] = []
    grabs: list[tuple[str, QPixmap]] = []

    for filename, state, params in _setup_states(notch):
        kwargs = {k: v for k, v in params.items() if k != "rms"}
        notch.set_state_immediate(state, **kwargs)
        if "rms" in params:
            for _ in range(8):
                notch.set_level(params["rms"])
            notch.wave.snap_mode_visuals()
        app.processEvents()

        pixmap = notch.grab()
        out_path = os.path.join(out_dir, filename)
        pixmap.save(out_path, "PNG")
        saved.append(out_path)
        grabs.append((state, pixmap))

    # Build a dual-backdrop preview sheet (light top-bar + dark top-bar) to inspect shadow & inner border
    cols = 3
    rows = 3
    cell_w = WINDOW_W + 32
    cell_h = WINDOW_H + 40
    sheet_w = cols * cell_w + 32
    sheet_h = rows * cell_h + 32

    sheet = QImage(sheet_w, sheet_h * 2, QImage.Format.Format_ARGB32)
    painter = QPainter(sheet)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Top half: airy light sky desktop backdrop (like reference 1)
    light_grad = QLinearGradient(0, 0, sheet_w, sheet_h)
    light_grad.setColorAt(0.0, QColor("#E9EEF9"))
    light_grad.setColorAt(1.0, QColor("#DCE8FA"))
    painter.fillRect(0, 0, sheet_w, sheet_h, light_grad)

    # Bottom half: deep dark desktop backdrop (like reference 2)
    dark_grad = QLinearGradient(0, sheet_h, sheet_w, sheet_h * 2)
    dark_grad.setColorAt(0.0, QColor("#12151C"))
    dark_grad.setColorAt(1.0, QColor("#1A1F2B"))
    painter.fillRect(0, sheet_h, sheet_w, sheet_h, dark_grad)

    label_font = QFont("Segoe UI", 9)
    for half_idx, y_offset in enumerate((0, sheet_h)):
        for idx, (state_name, pix) in enumerate(grabs):
            r = idx // cols
            c = idx % cols
            x = 16 + c * cell_w + 16
            y = y_offset + 16 + r * cell_h
            # Subtle monitor top-edge line so flush y=0 alignment is clearly visible
            painter.setPen(QColor(0, 0, 0, 30) if half_idx == 0 else QColor(255, 255, 255, 28))
            painter.drawLine(x, y, x + WINDOW_W, y)
            painter.drawPixmap(x, y, pix)

            painter.setFont(label_font)
            painter.setPen(QColor("#3A3F4B") if half_idx == 0 else QColor("#98A0B0"))
            painter.drawText(
                QRectF(x, y + WINDOW_H + 2, WINDOW_W, 20),
                Qt.AlignmentFlag.AlignCenter,
                state_name,
            )

    painter.end()
    preview_path = os.path.join(out_dir, "00_preview_light_dark.png")
    sheet.save(preview_path, "PNG")
    saved.append(preview_path)

    notch.close()

    panel = SettingsPanel(
        cfg={
            "version": 2,
            "hotkey": "ctrl+shift",
            "mode": "toggle",
            "language": "auto",
            "auto_send": False,
            "sounds": True,
            "hide_when_idle": False,
            "profile": "balanced",
            "threads": 4,
            "step_ms": 400,
            "device": "cpu",
            "mic_device": None,
            "autostart": False,
            "silence_ms": 1500,
            "notch_pos": None,
        },
        cfg_saver=lambda _c: None,
        device_lister=lambda: [
            {"index": 0, "name": "Microfone (Realtek Audio)", "hostapi": 0, "is_default": True},
            {"index": 1, "name": "Headset USB", "hostapi": 0, "is_default": False},
        ],
        autostart_setter=lambda _b: True,
        autostart_getter=lambda: False,
    )
    panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    panel.set_advanced_expanded(False)
    panel.show()
    app.processEvents()
    collapsed_path = os.path.join(out_dir, "10_settings_collapsed.png")
    panel.grab().save(collapsed_path, "PNG")
    saved.append(collapsed_path)

    panel.set_advanced_expanded(True)
    app.processEvents()
    expanded_path = os.path.join(out_dir, "11_settings_expanded.png")
    panel.grab().save(expanded_path, "PNG")
    saved.append(expanded_path)
    panel.close()

    return saved


if __name__ == "__main__":
    paths = render_all()
    for p in paths:
        print(p)
