"""Streaming Silero VAD plus a silence detector for the automatic mode."""
import os
from typing import Optional

import numpy as np

from core import asr

FRAME = 512          # 32 ms at 16 kHz
CONTEXT = 64


def silero_model_path() -> Optional[str]:
    """Return local silero_vad.onnx path from install dir or offline HF cache, or None."""
    local = os.path.join(asr.silero_dir(), "silero_vad.onnx")
    if os.path.isfile(local):
        return local

    try:
        from huggingface_hub import snapshot_download, try_to_load_from_cache

        cached = try_to_load_from_cache(asr.SILERO_REPO, "silero_vad.onnx")
        if isinstance(cached, str) and os.path.isfile(cached):
            return cached

        snap = snapshot_download(
            asr.SILERO_REPO,
            local_files_only=True,
            allow_patterns=["silero_vad.onnx"],
        )
        candidate = os.path.join(snap, "silero_vad.onnx")
        if os.path.isfile(candidate):
            return candidate
    except Exception:
        pass
    return None


class SileroStream:
    """Frame-by-frame Silero VAD with recurrent state (16 kHz)."""

    def __init__(self, model_path, threads=1):
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        self._sess = ort.InferenceSession(model_path, so, providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self):
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, CONTEXT), dtype=np.float32)
        self._pending = np.zeros(0, dtype=np.float32)

    def probabilities(self, samples):
        """Feed samples, return a list of speech probabilities (one per 32 ms frame)."""
        self._pending = np.concatenate([self._pending, np.asarray(samples, dtype=np.float32)])
        probs = []
        while len(self._pending) >= FRAME:
            frame = self._pending[:FRAME][None, :]
            self._pending = self._pending[FRAME:]
            out, self._state = self._sess.run(
                ["output", "stateN"],
                {
                    "input": np.concatenate([self._context, frame], axis=1),
                    "state": self._state,
                    "sr": np.array([16000], dtype=np.int64),
                },
            )
            self._context = frame[:, -CONTEXT:].copy()
            probs.append(float(out[0][0]))
        return probs


class SilenceDetector:
    """Tracks speech/silence from probabilities (hysteresis) and reports trailing silence."""

    def __init__(self, vad, silence_ms=1500, on_threshold=0.5, off_threshold=0.35):
        self.vad = vad
        self.silence_ms = silence_ms
        self.on = on_threshold
        self.off = off_threshold
        self.reset()

    def reset(self):
        self.vad.reset()
        self.speaking = False
        self.heard_speech = False
        self.silent_ms = 0.0

    def feed(self, samples):
        """Return True once speech was heard and followed by >= silence_ms of silence."""
        fired = False
        for p in self.vad.probabilities(samples):
            if p >= self.on:
                self.speaking = True
                self.heard_speech = True
                self.silent_ms = 0.0
            elif p < self.off:
                self.speaking = False
                if self.heard_speech:
                    self.silent_ms += 32.0
                    if self.silent_ms >= self.silence_ms:
                        fired = True
        return fired
