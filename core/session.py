"""Session controller orchestrating audio capture, VAD, streaming ASR, and text injection."""
import threading
from typing import Callable, Optional

import numpy as np
from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication

from core import asr, config
from core.audio_recorder import AudioRecorder
from core.injector import TextInjector
from core.streaming import StreamingSession
from core.vad import FRAME, SilenceDetector, SileroStream, silero_model_path
import sounds

PROFILE_PARAMS = {
    "economy": (2, 600),
    "balanced": (4, 400),
    "max": (6, 300),
}


class _RmsFallbackVad:
    """Simple RMS-based speech probability fallback when Silero ONNX is unavailable."""

    def __init__(self, threshold: float = 0.015):
        self.threshold = threshold
        self._pending = np.zeros(0, dtype=np.float32)

    def reset(self) -> None:
        self._pending = np.zeros(0, dtype=np.float32)

    def probabilities(self, samples) -> list[float]:
        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return []
        self._pending = np.concatenate([self._pending, arr])
        probs: list[float] = []
        while self._pending.size >= FRAME:
            frame = self._pending[:FRAME]
            self._pending = self._pending[FRAME:]
            rms = float(np.sqrt(np.mean(np.square(frame, dtype=np.float32))))
            probs.append(0.85 if rms >= self.threshold else 0.1)
        return probs


def _default_clipboard_set(text: str) -> None:
    app = QApplication.instance()
    if app is not None:
        app.clipboard().setText(text)


def _default_vad_factory() -> Optional[SileroStream]:
    path = silero_model_path()
    if path:
        return SileroStream(path, threads=1)
    return None


def _default_benchmark(engine_factory, profile: str) -> str:
    try:
        from core.hardware import benchmark_profile

        return benchmark_profile(engine_factory, profile)
    except ImportError:
        return profile


class SessionController(QObject):
    """Coordinates hotkey triggers, audio recording, VAD, streaming ASR, and injection."""

    state_changed = Signal(str)
    level_changed = Signal(float)
    partial_text_changed = Signal(str, str)
    download_progress = Signal(float)
    notification_requested = Signal(str, str)
    error_occurred = Signal(str)
    config_updated = Signal(dict)

    _committed_sig = Signal(int, str)
    _partial_sig = Signal(int, str)
    _finalize_done_sig = Signal(int, str)
    _finalize_error_sig = Signal(int, str)
    _download_progress_sig = Signal(float)
    _prepare_done_sig = Signal(bool, str, object)

    def __init__(
        self,
        cfg: Optional[dict] = None,
        engine_factory: Optional[Callable[[int], asr.ASREngine]] = None,
        recorder_factory: Optional[Callable[..., AudioRecorder]] = None,
        vad_factory: Optional[Callable[[], Optional[SileroStream]]] = None,
        injector: Optional[TextInjector] = None,
        download_fn: Optional[Callable[[Optional[Callable[[float], None]]], None]] = None,
        is_installed_fn: Optional[Callable[[], bool]] = None,
        benchmark_fn: Optional[Callable[[Callable[[int], asr.ASREngine], str], str | dict]] = None,
        cfg_saver: Optional[Callable[[dict], None]] = None,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self._cfg = dict(cfg) if cfg is not None else config.load()

        self._engine_factory = engine_factory or (lambda threads: asr.ParakeetEngine(threads=threads))
        self._recorder_factory = recorder_factory or (
            lambda samplerate=16000, blocksize=512, mic_device=None: AudioRecorder(
                samplerate=samplerate,
                blocksize=blocksize,
                mic_device=mic_device,
            )
        )
        self._vad_factory = vad_factory if vad_factory is not None else _default_vad_factory
        self._download_fn = download_fn or asr.download_models
        self._is_installed_fn = is_installed_fn or asr.is_installed
        self._benchmark_fn = benchmark_fn or _default_benchmark
        self._cfg_saver = cfg_saver or config.save

        if injector is None:
            self._injector = TextInjector(
                clipboard_set=_default_clipboard_set,
                on_copied_notice=self._emit_copied_notice,
            )
        else:
            self._injector = injector
            if hasattr(self._injector, "_on_copied_notice"):
                prev_cb = self._injector._on_copied_notice
                if prev_cb is None:
                    self._injector._on_copied_notice = self._emit_copied_notice
                else:
                    def _chained_notice(_prev=prev_cb):
                        _prev()
                        self._emit_copied_notice()
                    self._injector._on_copied_notice = _chained_notice

        self._state: str = "idle"
        self._mode: str = self._cfg.get("mode", "toggle")
        self._push_held: bool = False
        self._session_seq: int = 0

        self._engine: Optional[asr.ASREngine] = None
        self._engine_threads: int = max(1, int(self._cfg.get("threads", 4)))
        self._pending_engine_rebuild: bool = False
        self._disposed: bool = False
        self._prepare_thread: Optional[threading.Thread] = None
        self._finalize_thread: Optional[threading.Thread] = None

        self._recorder: Optional[AudioRecorder] = self._recorder_factory(
            samplerate=16000,
            blocksize=512,
            mic_device=self._cfg.get("mic_device"),
        )
        self._streaming: Optional[StreamingSession] = None
        self._silence_detector: Optional[SilenceDetector] = None

        self._committed_text: str = ""
        self._provisional_text: str = ""

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(16)
        self._poll_timer.timeout.connect(self._poll_audio)

        self._committed_sig.connect(self._on_committed_qt, Qt.ConnectionType.QueuedConnection)
        self._partial_sig.connect(self._on_partial_qt, Qt.ConnectionType.QueuedConnection)
        self._finalize_done_sig.connect(self._on_finalize_done_qt, Qt.ConnectionType.QueuedConnection)
        self._finalize_error_sig.connect(self._on_finalize_error_qt, Qt.ConnectionType.QueuedConnection)
        self._download_progress_sig.connect(
            self._on_download_progress_qt, Qt.ConnectionType.QueuedConnection
        )
        self._prepare_done_sig.connect(self._on_prepare_done_qt, Qt.ConnectionType.QueuedConnection)

        self._sync_muted()

    @property
    def state(self) -> str:
        return self._state

    def _sync_muted(self) -> None:
        try:
            sounds.set_muted(not bool(self._cfg.get("sounds", True)))
        except Exception:
            pass

    @staticmethod
    def _play_sound(fn) -> None:
        try:
            fn()
        except Exception:
            pass

    def _emit_copied_notice(self) -> None:
        self.notification_requested.emit("Copiado", "Texto enviado para a área de transferência")

    def _set_state(self, new_state: str) -> None:
        if self._state != new_state:
            self._state = new_state
            self.state_changed.emit(new_state)

    def _ensure_engine_loaded(self, threads: Optional[int] = None) -> asr.ASREngine:
        target_threads = max(
            1,
            int(self._cfg.get("threads", 4) if threads is None else threads),
        )
        if self._engine is None or self._engine_threads != target_threads:
            if self._engine is not None:
                try:
                    self._engine.unload()
                except Exception:
                    pass
            self._engine = self._engine_factory(target_threads)
            self._engine_threads = target_threads
        if not getattr(self._engine, "loaded", False):
            self._engine.load()
        return self._engine

    def _rebuild_engine_if_needed(self) -> None:
        if not self._pending_engine_rebuild:
            return
        if self._state not in ("idle", "error"):
            return
        self._pending_engine_rebuild = False
        if self._engine is not None:
            try:
                self._engine.unload()
            except Exception:
                pass
            self._engine = None
        self._engine_threads = max(1, int(self._cfg.get("threads", 4)))

    def apply_config(self, new_cfg: dict) -> None:
        old_threads = max(1, int(self._cfg.get("threads", 4)))
        self._cfg = dict(new_cfg)
        self._mode = self._cfg.get("mode", "toggle")
        self._sync_muted()

        if self._recorder is not None and not self._recorder.recording:
            self._recorder.set_device(self._cfg.get("mic_device"))

        if self._silence_detector is not None:
            self._silence_detector.silence_ms = max(32, int(self._cfg.get("silence_ms", 1500)))

        new_threads = max(1, int(self._cfg.get("threads", 4)))
        if new_threads != old_threads:
            if self._state in ("idle", "error"):
                self._pending_engine_rebuild = True
                self._rebuild_engine_if_needed()
            else:
                self._pending_engine_rebuild = True

    def on_tap(self) -> None:
        if self._state in ("listening", "live"):
            self.stop_recording()
        elif self._state in ("idle", "error"):
            self.start_recording()

    def on_push_start(self) -> None:
        self._push_held = True
        if self._state in ("idle", "error"):
            self.start_recording()

    def on_push_stop(self) -> None:
        self._push_held = False
        if self._state in ("listening", "live"):
            self.stop_recording()

    def start_recording(self) -> None:
        if self._disposed:
            return
        if self._state in ("downloading", "processing", "listening", "live"):
            return

        self._rebuild_engine_if_needed()
        need_download = not self._is_installed_fn()
        if not need_download and self._engine is None:
            threads = max(1, int(self._cfg.get("threads", 4)))
            self._engine_threads = threads
            self._engine = self._engine_factory(threads)

        need_load = self._engine is None or not getattr(self._engine, "loaded", False)
        need_benchmark = not bool(self._cfg.get("benchmarked", False))

        if not need_download and not need_load and not need_benchmark:
            self._begin_recording_qt()
            return

        if need_download:
            self._set_state("downloading")
            self.download_progress.emit(0.0)
        else:
            self._set_state("processing")

        thread = threading.Thread(
            target=self._prepare_worker,
            args=(need_download, need_benchmark),
            daemon=True,
        )
        self._prepare_thread = thread
        thread.start()

    def _prepare_worker(self, need_download: bool, need_benchmark: bool) -> None:
        try:
            if need_download:
                self._download_fn(lambda p: self._download_progress_sig.emit(float(p)))
            if self._disposed:
                return

            self._ensure_engine_loaded()
            if self._disposed:
                return

            bench_updates = None
            if need_benchmark:
                cur_profile = str(self._cfg.get("profile", "balanced"))
                result = self._benchmark_fn(self._engine_factory, cur_profile)
                if self._disposed:
                    return
                bench_updates = {"benchmarked": True}
                if isinstance(result, dict):
                    for key in ("profile", "threads", "step_ms"):
                        if key in result:
                            bench_updates[key] = result[key]
                elif isinstance(result, str) and result:
                    bench_updates["profile"] = result
                    if result in PROFILE_PARAMS:
                        threads, step_ms = PROFILE_PARAMS[result]
                        bench_updates["threads"] = threads
                        bench_updates["step_ms"] = step_ms

                new_threads = max(
                    1, int(bench_updates.get("threads", self._cfg.get("threads", 4)))
                )
                if self._engine_threads != new_threads:
                    self._ensure_engine_loaded(threads=new_threads)
                    if self._disposed:
                        return

            self._prepare_done_sig.emit(True, "", bench_updates)
        except Exception as exc:
            self._prepare_done_sig.emit(False, str(exc), None)

    def _on_download_progress_qt(self, progress: float) -> None:
        if self._disposed:
            return
        clamped = max(0.0, min(1.0, float(progress)))
        self.download_progress.emit(clamped)

    def _on_prepare_done_qt(self, ok: bool, err_msg: str, bench_updates: object = None) -> None:
        if self._disposed:
            return
        if not ok:
            self._play_sound(sounds.error)
            self._set_state("error")
            self._rebuild_engine_if_needed()
            msg = err_msg or "Falha ao preparar modelo"
            self.error_occurred.emit(msg)
            return

        if isinstance(bench_updates, dict):
            for key in ("benchmarked", "profile", "threads", "step_ms"):
                if key in bench_updates:
                    self._cfg[key] = bench_updates[key]
            try:
                self._cfg_saver(dict(self._cfg))
            except Exception:
                pass
            self.config_updated.emit(dict(self._cfg))
            new_threads = max(1, int(self._cfg.get("threads", 4)))
            if self._engine_threads != new_threads:
                self._pending_engine_rebuild = True

        if self._mode == "push" and not self._push_held:
            self._set_state("idle")
            self._rebuild_engine_if_needed()
            return

        self._begin_recording_qt()

    def _begin_recording_qt(self) -> None:
        mic_dev = self._cfg.get("mic_device")
        if self._recorder is None:
            self._recorder = self._recorder_factory(
                samplerate=16000,
                blocksize=512,
                mic_device=mic_dev,
            )
        else:
            self._recorder.set_device(mic_dev)

        if not self._recorder.start():
            errs = self._recorder.read_errors()
            msg = errs[-1] if errs else "Microfone desconectado"
            self._play_sound(sounds.error)
            self._set_state("error")
            self.error_occurred.emit(msg)
            return

        self._session_seq += 1
        seq = self._session_seq
        self._committed_text = ""
        self._provisional_text = ""

        self._injector.begin_session()

        stream_vad = self._vad_factory()
        if self._mode == "auto":
            auto_vad = self._vad_factory()
            if auto_vad is None:
                auto_vad = _RmsFallbackVad()
            silence_ms = max(32, int(self._cfg.get("silence_ms", 1500)))
            self._silence_detector = SilenceDetector(auto_vad, silence_ms=silence_ms)
        else:
            self._silence_detector = None

        step_ms = max(20, int(self._cfg.get("step_ms", 400)))
        self._streaming = StreamingSession(
            engine=self._engine,
            vad=stream_vad,
            step_ms=step_ms,
            on_committed=lambda d, _s=seq: self._committed_sig.emit(_s, d),
            on_partial=lambda p, _s=seq: self._partial_sig.emit(_s, p),
        )
        self._streaming.start()

        self._set_state("listening")
        self.partial_text_changed.emit("", "")
        self._play_sound(sounds.record_start)
        self._poll_timer.start()

    def _poll_audio(self) -> None:
        if self._recorder is None or self._state not in ("listening", "live"):
            self._poll_timer.stop()
            return

        self.level_changed.emit(float(self._recorder.rms_level))
        chunks = self._recorder.read_chunks()
        if not chunks:
            return

        for chunk in chunks:
            if self._streaming is not None:
                self._streaming.feed(chunk)
            if self._mode == "auto" and self._silence_detector is not None:
                if self._silence_detector.feed(chunk):
                    self.stop_recording()
                    return

    def stop_recording(self) -> None:
        if self._state not in ("listening", "live"):
            return

        self._poll_timer.stop()
        self._set_state("processing")
        self._play_sound(sounds.record_stop)

        remaining = None
        if self._recorder is not None:
            remaining = self._recorder.stop()
        if remaining is not None and remaining.size > 0 and self._streaming is not None:
            self._streaming.feed(remaining)

        self.level_changed.emit(0.0)
        seq = self._session_seq
        streaming = self._streaming

        thread = threading.Thread(
            target=self._finalize_worker,
            args=(seq, streaming),
            daemon=True,
        )
        self._finalize_thread = thread
        thread.start()

    def _finalize_worker(self, seq: int, streaming: Optional[StreamingSession]) -> None:
        full_text = ""
        if streaming is not None:
            try:
                full_text = streaming.stop()
            except Exception as exc:
                self._finalize_error_sig.emit(seq, str(exc))
                return
        self._finalize_done_sig.emit(seq, full_text)

    def _on_committed_qt(self, seq: int, delta: str) -> None:
        if self._disposed or seq != self._session_seq or not delta:
            return
        self._committed_text += delta
        self._injector.inject(delta)
        if self._state == "listening" and (self._committed_text or self._provisional_text):
            self._set_state("live")
        if self._state in ("listening", "live", "processing"):
            self.partial_text_changed.emit(self._committed_text, self._provisional_text)

    def _on_partial_qt(self, seq: int, provisional: str) -> None:
        if self._disposed or seq != self._session_seq:
            return
        self._provisional_text = provisional
        if self._state == "listening" and (self._committed_text or self._provisional_text):
            self._set_state("live")
        if self._state in ("listening", "live"):
            self.partial_text_changed.emit(self._committed_text, self._provisional_text)

    def _on_finalize_done_qt(self, seq: int, full_text: str) -> None:
        if self._disposed or seq != self._session_seq:
            return
        self._streaming = None
        self._silence_detector = None
        auto_send = bool(self._cfg.get("auto_send", False))
        self._injector.finish(auto_send=auto_send)
        self._provisional_text = ""
        if full_text:
            self._play_sound(sounds.transcribed)
        self._set_state("idle")
        self._rebuild_engine_if_needed()

    def _on_finalize_error_qt(self, seq: int, err_msg: str) -> None:
        if self._disposed or seq != self._session_seq:
            return
        self._streaming = None
        self._silence_detector = None
        self._provisional_text = ""
        self._play_sound(sounds.error)
        self._set_state("error")
        self.error_occurred.emit(err_msg or "Erro ao finalizar transcrição")
        self._rebuild_engine_if_needed()

    def cleanup(self) -> None:
        self._disposed = True
        self._poll_timer.stop()
        self._session_seq += 1
        self._silence_detector = None
        if self._recorder is not None:
            try:
                self._recorder.stop()
            except Exception:
                pass
        if self._streaming is not None:
            try:
                self._streaming.stop()
            except Exception:
                pass
            self._streaming = None
        cur = threading.current_thread()
        for thread in (self._prepare_thread, self._finalize_thread):
            if thread is not None and thread.is_alive() and thread is not cur:
                thread.join(timeout=2.0)
        self._prepare_thread = None
        self._finalize_thread = None
        if self._engine is not None:
            try:
                self._engine.unload()
            except Exception:
                pass
            self._engine = None
