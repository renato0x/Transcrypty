"""60 fps capsule wave widget with asymmetric RMS envelope follower."""
import math

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import QWidget


class WaveWidget(QWidget):
    """Animated 24-bar capsule wave supporting idle, active, processing, and download modes."""

    BAR_COUNT = 24
    ATTACK = 0.35
    DECAY = 0.08
    TICK_MS = 16

    VALID_MODES = ("idle", "active", "processing", "download")

    def __init__(self, parent=None, bar_count: int = BAR_COUNT):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self._bar_count = max(20, min(28, int(bar_count)))
        self._mode = "idle"
        self._envelope = 0.0
        self._raw_rms = 0.0
        self._progress = 0.0
        self._phase = 0.0
        self._bar_heights = [0.12] * self._bar_count
        self._compact = False
        self._opacity = 1.0

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(self.TICK_MS)
        self._timer.timeout.connect(self._tick)

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def bar_count(self) -> int:
        return self._bar_count

    @property
    def envelope(self) -> float:
        return self._envelope

    @property
    def progress(self) -> float:
        return self._progress

    @property
    def bar_heights(self) -> list[float]:
        return list(self._bar_heights)

    def set_compact(self, compact: bool) -> None:
        self._compact = bool(compact)
        self.update()

    def set_opacity(self, opacity: float) -> None:
        self._opacity = max(0.0, min(1.0, float(opacity)))
        self.update()

    def set_mode(self, mode: str) -> None:
        alias = {
            "idle_mini": "idle",
            "idle_full": "idle",
            "idle_hidden": "idle",
            "hover": "idle",
            "listening": "active",
            "live": "active",
            "downloading": "download",
        }
        normalized = alias.get(mode, mode)
        if normalized not in self.VALID_MODES:
            normalized = "idle"
        if normalized != self._mode:
            self._mode = normalized
            if normalized == "idle":
                self._raw_rms = 0.0
                self._envelope = 0.0
            self.update()

    def set_level(self, rms: float) -> None:
        """Apply raw chunk RMS through an asymmetric envelope follower (no peak normalization)."""
        try:
            val = float(rms)
        except (TypeError, ValueError):
            val = 0.0
        if not math.isfinite(val) or val < 0.0:
            val = 0.0
        val = min(1.0, val)
        self._raw_rms = val

        coeff = self.ATTACK if val > self._envelope else self.DECAY
        self._envelope += coeff * (val - self._envelope)
        self._envelope = max(0.0, min(1.0, self._envelope))

        if self._mode == "active":
            self._update_bars_for_state()
            self.update()

    def set_progress(self, progress: float) -> None:
        try:
            val = float(progress)
        except (TypeError, ValueError):
            val = 0.0
        if not math.isfinite(val):
            val = 0.0
        self._progress = max(0.0, min(1.0, val))
        self.update()

    def snap_idle(self) -> None:
        """Reset phase/bars deterministically for immediate screenshot capture."""
        self._phase = 0.65
        self._raw_rms = 0.0
        self._envelope = 0.0
        self._bar_heights = self._compute_target_bars()
        self.update()

    def snap_mode_visuals(self) -> None:
        """Settle bar heights immediately to current mode/envelope/progress."""
        self._phase = 0.9
        self._bar_heights = self._compute_target_bars()
        self.update()

    def advance(self, steps: int = 1) -> None:
        for _ in range(max(1, steps)):
            self._tick()

    def showEvent(self, event) -> None:
        if not self._timer.isActive():
            self._timer.start(self.TICK_MS)
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        self._timer.stop()
        super().closeEvent(event)

    def _tick(self) -> None:
        if self._mode == "idle":
            self._phase += 0.082
        elif self._mode == "active":
            self._phase += 0.14
            # Gentle decay if no fresh RMS packet arrived in this frame
            self._envelope += self.DECAY * 0.25 * (self._raw_rms - self._envelope)
        elif self._mode == "processing":
            self._phase += 0.12
        elif self._mode == "download":
            self._phase += 0.08

        if self._phase > math.tau * 100.0:
            self._phase -= math.tau * 100.0

        self._update_bars_for_state()
        self.update()

    def _compute_target_bars(self) -> list[float]:
        n = self._bar_count
        targets = [0.1] * n

        if self._mode == "idle":
            base = 0.14 if self._compact else 0.16
            amp = 0.44 if self._compact else 0.48
            cap = 0.68 if self._compact else 0.72
            for i in range(n):
                t = i / max(1, n - 1)
                bell = 0.34 + 0.66 * (math.sin(t * math.pi) ** 0.85)
                w1 = 0.5 + 0.5 * math.sin(self._phase + i * 0.44)
                w2 = 0.5 + 0.5 * math.sin(self._phase * 1.48 - i * 0.31)
                breath = 0.68 * w1 + 0.32 * w2
                targets[i] = min(cap, base + amp * breath * bell)

        elif self._mode == "active":
            # Fixed static perceptual curve (no per-frame peak normalization)
            scaled = min(1.0, (self._envelope * 4.2) ** 0.72) if self._envelope > 0.0 else 0.0
            for i in range(n):
                t = i / max(1, n - 1)
                bell = 0.32 + 0.68 * (math.sin(t * math.pi) ** 0.75)
                ripple = 0.76 + 0.24 * math.sin(self._phase * 1.3 + i * 0.72)
                ripple2 = 0.85 + 0.15 * math.cos(self._phase * 0.85 - i * 1.15)
                floor = 0.10 + 0.05 * math.sin(self._phase * 0.5 + i * 0.4)
                targets[i] = max(0.08, min(1.0, floor + (1.0 - floor) * scaled * bell * ripple * ripple2))

        elif self._mode == "processing":
            for i in range(n):
                t = i / max(1, n - 1)
                bell = 0.48 + 0.52 * math.sin(t * math.pi)
                travel = 0.5 + 0.5 * math.sin(i * 0.48 - self._phase * 1.8)
                targets[i] = max(0.14, min(0.92, (0.16 + 0.68 * travel) * bell))

        # Spatial neighbor smoothing (3-tap kernel)
        smoothed = list(targets)
        for _ in range(2):
            prev = list(smoothed)
            for i in range(n):
                left = prev[i - 1] if i > 0 else prev[i]
                right = prev[i + 1] if i < n - 1 else prev[i]
                smoothed[i] = 0.22 * left + 0.56 * prev[i] + 0.22 * right
        return smoothed

    def _update_bars_for_state(self) -> None:
        targets = self._compute_target_bars()
        alpha = 0.38 if self._mode == "active" else 0.24
        for i in range(self._bar_count):
            self._bar_heights[i] += alpha * (targets[i] - self._bar_heights[i])

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        if w <= 2.0 or h <= 2.0 or self._opacity <= 0.01:
            return
        painter.setOpacity(self._opacity)

        if self._mode == "download":
            self._paint_download_bar(painter, w, h)
            return

        self._paint_capsule_bars(painter, w, h)

    def _paint_capsule_bars(self, painter: QPainter, w: float, h: float) -> None:
        n = self._bar_count
        pad_x = 1.0
        pad_y = 2.0
        usable_w = max(4.0, w - 2.0 * pad_x)
        usable_h = max(4.0, h - 2.0 * pad_y)

        # Distribute bars evenly with crisp capsule aspect ratio
        pitch = usable_w / n
        bar_w = max(1.6, min(3.2, pitch * 0.52))
        total_span = (n - 1) * pitch + bar_w
        start_x = (w - total_span) / 2.0
        cy = h / 2.0

        min_bar_h = bar_w
        max_bar_h = usable_h

        for i in range(n):
            norm = max(0.0, min(1.0, self._bar_heights[i]))
            bar_h = max(min_bar_h, min_bar_h + norm * (max_bar_h - min_bar_h))
            x = start_x + i * pitch
            y = cy - bar_h / 2.0
            rx = bar_w / 2.0

            rect = QRectF(x, y, bar_w, bar_h)
            grad = QLinearGradient(x, y, x, y + bar_h)
            if self._mode == "idle":
                if self._compact:
                    alpha_top = min(255, int(175 + 65 * norm))
                    alpha_bot = min(230, int(115 + 55 * norm))
                else:
                    alpha_top = min(255, int(190 + 60 * norm))
                    alpha_bot = min(235, int(125 + 60 * norm))
                grad.setColorAt(0.0, QColor(255, 255, 255, alpha_top))
                grad.setColorAt(1.0, QColor(184, 179, 173, alpha_bot))
            elif self._mode == "processing":
                wave_alpha = int(155 + 100 * norm)
                grad.setColorAt(0.0, QColor(255, 255, 255, min(255, wave_alpha)))
                grad.setColorAt(1.0, QColor(184, 179, 173, max(120, wave_alpha - 45)))
            else:
                grad.setColorAt(0.0, QColor(255, 255, 255, 245))
                grad.setColorAt(1.0, QColor(184, 179, 173, 215))

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(grad)
            painter.drawRoundedRect(rect, rx, rx)

    def _paint_download_bar(self, painter: QPainter, w: float, h: float) -> None:
        track_h = max(5.0, min(7.0, h * 0.34))
        track_y = (h - track_h) / 2.0
        track_rect = QRectF(1.0, track_y, max(4.0, w - 2.0), track_h)
        radius = track_h / 2.0

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 34))
        painter.drawRoundedRect(track_rect, radius, radius)

        if self._progress > 0.0:
            fill_w = max(track_h, track_rect.width() * self._progress)
            fill_w = min(track_rect.width(), fill_w)
            fill_rect = QRectF(track_rect.left(), track_y, fill_w, track_h)

            clip_path = QPainterPath()
            clip_path.addRoundedRect(fill_rect, radius, radius)
            painter.save()
            painter.setClipPath(clip_path)

            grad = QLinearGradient(fill_rect.left(), track_y, fill_rect.left(), track_y + track_h)
            grad.setColorAt(0.0, QColor("#FFFFFF"))
            grad.setColorAt(1.0, QColor("#B8B3AD"))
            painter.setBrush(grad)
            painter.drawRoundedRect(fill_rect, radius, radius)

            # Subtle traveling specular shimmer across filled bar
            shimmer_pos = (self._phase * 0.35) % 1.4 - 0.2
            sx = fill_rect.left() + shimmer_pos * fill_rect.width()
            shimmer_w = max(14.0, fill_rect.width() * 0.22)
            shimmer_grad = QLinearGradient(sx - shimmer_w, track_y, sx + shimmer_w, track_y)
            shimmer_grad.setColorAt(0.0, QColor(255, 255, 255, 0))
            shimmer_grad.setColorAt(0.5, QColor(255, 255, 255, 85))
            shimmer_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setBrush(shimmer_grad)
            painter.drawRect(fill_rect)
            painter.restore()
