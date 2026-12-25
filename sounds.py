"""Soft, low-latency audio feedback cues guarded against missing output devices."""
from __future__ import annotations

import threading

import numpy as np
import sounddevice as sd

_SAMPLE_RATE = 22050
_lock = threading.Lock()
_muted = False


def set_muted(muted: bool) -> None:
    global _muted
    with _lock:
        _muted = bool(muted)


def is_muted() -> bool:
    with _lock:
        return _muted


def _envelope(length: int, sr: int, attack_s: float = 0.004, decay_rate: float = 14.0) -> np.ndarray:
    t = np.linspace(0.0, length / float(sr), length, endpoint=False, dtype=np.float32)
    attack_n = max(1, min(length, int(sr * attack_s)))
    env = np.exp(-t * decay_rate)
    env[:attack_n] *= np.linspace(0.0, 1.0, attack_n, dtype=np.float32)
    fade_out = min(length, max(1, int(sr * 0.006)))
    env[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)
    return env


def _safe_play(samples: np.ndarray, sr: int = _SAMPLE_RATE) -> None:
    if is_muted():
        return
    try:
        sd.play(np.ascontiguousarray(samples, dtype=np.float32), sr, blocking=False)
    except Exception:
        pass


def _play_tone(freq: float, duration: float, volume: float = 0.09, decay_rate: float = 16.0) -> None:
    if is_muted():
        return
    n = max(1, int(_SAMPLE_RATE * duration))
    t = np.linspace(0.0, duration, n, endpoint=False, dtype=np.float32)
    wave = np.sin(2.0 * np.pi * freq * t) + 0.15 * np.sin(4.0 * np.pi * freq * t)
    samples = wave * _envelope(n, _SAMPLE_RATE, decay_rate=decay_rate) * float(volume)
    _safe_play(samples)


def _play_chord(notes: list[float], note_duration: float, gap: float = 0.032, volume: float = 0.075) -> None:
    if is_muted() or not notes:
        return
    step = int(_SAMPLE_RATE * (note_duration + gap))
    note_n = max(1, int(_SAMPLE_RATE * note_duration))
    total_n = step * (len(notes) - 1) + note_n
    buf = np.zeros(total_n, dtype=np.float32)
    for idx, freq in enumerate(notes):
        start = idx * step
        t = np.linspace(0.0, note_duration, note_n, endpoint=False, dtype=np.float32)
        tone = np.sin(2.0 * np.pi * freq * t) * _envelope(note_n, _SAMPLE_RATE, decay_rate=10.0) * float(volume)
        buf[start : start + note_n] += tone
    _safe_play(buf)


def record_start() -> None:
    _play_tone(740.0, 0.045, volume=0.085, decay_rate=18.0)


def record_stop() -> None:
    _play_tone(440.0, 0.055, volume=0.08, decay_rate=16.0)


def transcribed() -> None:
    _play_chord([523.25, 659.25, 783.99], 0.075, gap=0.028, volume=0.07)


def error() -> None:
    _play_tone(220.0, 0.14, volume=0.085, decay_rate=11.0)
