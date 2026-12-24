"""Thread-safe PortAudio microphone capture and input device resolution."""
import queue
import threading
from typing import Callable, Optional

import numpy as np
import sounddevice as sd


def _default_input_index() -> Optional[int]:
    try:
        default_dev = sd.default.device
        idx = (
            default_dev[0]
            if hasattr(default_dev, "__getitem__") and not isinstance(default_dev, (str, bytes))
            else default_dev
        )
        if isinstance(idx, int) and not isinstance(idx, bool) and idx >= 0:
            return idx
    except Exception:
        pass
    return None


def list_input_devices() -> list[dict]:
    """Return all available audio input devices."""
    devices = sd.query_devices()
    default_idx = _default_input_index()
    out: list[dict] = []
    for i, dev in enumerate(devices):
        if dev.get("max_input_channels", 0) > 0:
            out.append(
                {
                    "index": i,
                    "name": str(dev.get("name", f"Device {i}")),
                    "hostapi": int(dev.get("hostapi", 0)),
                    "is_default": i == default_idx,
                }
            )
    return out


def resolve_input_device(mic_device: str | int | None) -> Optional[int]:
    """Resolve a configured device name/index to a valid PortAudio input device index."""
    inputs = list_input_devices()
    if not inputs:
        return None
    valid_indices = {d["index"]: d for d in inputs}

    if isinstance(mic_device, int) and not isinstance(mic_device, bool):
        if mic_device in valid_indices:
            return mic_device

    if isinstance(mic_device, str):
        target = mic_device.strip()
        if target:
            lowered = target.lower()
            for dev in inputs:
                if dev["name"].lower() == lowered:
                    return dev["index"]
            for dev in inputs:
                if lowered in dev["name"].lower():
                    return dev["index"]

    default_idx = _default_input_index()
    if default_idx is not None and default_idx in valid_indices:
        return default_idx

    for dev in inputs:
        if dev["hostapi"] == 0:
            return dev["index"]
    return inputs[0]["index"]


class AudioRecorder:
    """PortAudio microphone recorder pushing chunks into a thread-safe queue."""

    def __init__(
        self,
        samplerate: int = 16000,
        blocksize: int = 512,
        mic_device: str | int | None = None,
        on_error: Optional[Callable[[str], None]] = None,
    ):
        self.samplerate = int(samplerate)
        self.blocksize = int(blocksize)
        self.mic_device = mic_device
        self.on_error = on_error

        self._recording = False
        self._stream = None
        self._chunks: queue.Queue[np.ndarray] = queue.Queue(maxsize=2048)
        self._errors: queue.Queue[str] = queue.Queue(maxsize=64)
        self._rms_lock = threading.Lock()
        self._rms_level = 0.0

    @property
    def recording(self) -> bool:
        return self._recording

    @property
    def rms_level(self) -> float:
        with self._rms_lock:
            return self._rms_level

    def set_device(self, mic_device: str | int | None) -> None:
        self.mic_device = mic_device

    def _push_error(self, message: str) -> None:
        try:
            self._errors.put_nowait(message)
        except queue.Full:
            try:
                self._errors.get_nowait()
                self._errors.put_nowait(message)
            except queue.Empty:
                pass
        if self.on_error is not None:
            try:
                self.on_error(message)
            except Exception:
                pass

    def _clear_queues(self) -> None:
        while True:
            try:
                self._chunks.get_nowait()
            except queue.Empty:
                break
        while True:
            try:
                self._errors.get_nowait()
            except queue.Empty:
                break
        with self._rms_lock:
            self._rms_level = 0.0

    def start(self) -> bool:
        if self._recording:
            return True

        self._clear_queues()
        device = resolve_input_device(self.mic_device)

        def callback(indata, frames, time_info, status):
            if status:
                self._push_error(str(status))
            chunk = np.asarray(indata[:, 0], dtype=np.float32).copy()
            rms = float(np.sqrt(np.mean(np.square(chunk, dtype=np.float32)))) if chunk.size else 0.0
            with self._rms_lock:
                self._rms_level = rms
            try:
                self._chunks.put_nowait(chunk)
            except queue.Full:
                try:
                    self._chunks.get_nowait()
                    self._chunks.put_nowait(chunk)
                except queue.Empty:
                    pass

        try:
            self._stream = sd.InputStream(
                samplerate=self.samplerate,
                channels=1,
                blocksize=self.blocksize,
                dtype="float32",
                device=device,
                callback=callback,
            )
            self._stream.start()
            self._recording = True
            return True
        except Exception:
            self._recording = False
            if self._stream is not None:
                try:
                    self._stream.close()
                except Exception:
                    pass
                self._stream = None
            self._push_error("Microfone desconectado")
            return False

    def read_chunks(self) -> list[np.ndarray]:
        out: list[np.ndarray] = []
        while True:
            try:
                out.append(self._chunks.get_nowait())
            except queue.Empty:
                break
        return out

    def drain(self) -> np.ndarray:
        chunks = self.read_chunks()
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        if len(chunks) == 1:
            return chunks[0]
        return np.concatenate(chunks)

    def read_errors(self) -> list[str]:
        out: list[str] = []
        while True:
            try:
                out.append(self._errors.get_nowait())
            except queue.Empty:
                break
        return out

    def stop(self) -> Optional[np.ndarray]:
        if not self._recording and self._stream is None:
            return None
        self._recording = False
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
            except Exception as exc:
                self._push_error(f"Microfone desconectado: {exc}")
            try:
                stream.close()
            except Exception:
                pass
        with self._rms_lock:
            self._rms_level = 0.0
        rem = self.read_chunks()
        if rem:
            return rem[0] if len(rem) == 1 else np.concatenate(rem)
        return None
