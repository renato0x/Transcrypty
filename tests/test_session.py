import threading
import time
import numpy as np

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from core.asr import Token
from core.injector import TextInjector
from core.session import SessionController


def _ensure_qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _wait_until(pred, timeout=3.0):
    app = _ensure_qapp()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.01)
    app.processEvents()
    return pred()


def _speech_chunk(n=512, amp=0.2):
    t = np.arange(n, dtype=np.float32) / 16000.0
    return (amp * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)


class FakeEngine:
    def __init__(self, threads=4, scripted_fn=None):
        self.threads = threads
        self.loaded = False
        self.load_calls = 0
        self.unload_calls = 0
        self.scripted_fn = scripted_fn

    def load(self):
        self.load_calls += 1
        self.loaded = True

    def unload(self):
        self.unload_calls += 1
        self.loaded = False

    def recognize(self, audio):
        if self.scripted_fn is not None:
            return self.scripted_fn(audio)
        dur = len(audio) / 16000.0
        if dur < 0.05:
            return []
        return [
            Token(" Ol", 0.05, 0.15),
            Token("á", 0.15, 0.25),
            Token(" mun", 0.30, max(0.35, dur - 0.1)),
        ]


class FakeRecorder:
    def __init__(self, samplerate=16000, blocksize=512, mic_device=None, fail_start=False):
        self.samplerate = samplerate
        self.blocksize = blocksize
        self.mic_device = mic_device
        self.fail_start = fail_start
        self.recording = False
        self.rms_level = 0.0
        self._chunks = []
        self._errors = []
        self._lock = threading.Lock()

    def set_device(self, mic_device):
        self.mic_device = mic_device

    def push_chunk(self, chunk, rms=0.25):
        with self._lock:
            self._chunks.append(np.asarray(chunk, dtype=np.float32))
            self.rms_level = float(rms)

    def start(self):
        if self.fail_start:
            self._errors.append("Microfone desconectado")
            return False
        self.recording = True
        return True

    def read_chunks(self):
        with self._lock:
            out = list(self._chunks)
            self._chunks.clear()
            return out

    def read_errors(self):
        with self._lock:
            out = list(self._errors)
            self._errors.clear()
            return out

    def stop(self):
        self.recording = False
        self.rms_level = 0.0
        rem = self.read_chunks()
        if rem:
            return rem[0] if len(rem) == 1 else np.concatenate(rem)
        return None


class FakeVad:
    def __init__(self):
        self.probs_sequence = []
        self.reset_calls = 0

    def reset(self):
        self.reset_calls += 1

    def probabilities(self, samples):
        n_frames = max(1, len(samples) // 512)
        if self.probs_sequence:
            p = self.probs_sequence.pop(0)
            return [p] * n_frames
        rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float32)))) if len(samples) else 0.0
        return [0.9 if rms > 0.05 else 0.05] * n_frames


class ThreadCheckingInjector:
    def __init__(self, expected_thread):
        self.expected_thread = expected_thread
        self.calls = []
        self.wrong_thread_calls = []

    def _check_thread(self, name):
        if QThread.currentThread() is not self.expected_thread:
            self.wrong_thread_calls.append(name)

    def begin_session(self):
        self._check_thread("begin_session")
        self.calls.append(("begin_session", None))

    def inject(self, delta):
        self._check_thread("inject")
        self.calls.append(("inject", delta))

    def finish(self, auto_send=False):
        self._check_thread("finish")
        self.calls.append(("finish", auto_send))
        return "".join(v for k, v in self.calls if k == "inject")


class FakeUser32:
    def __init__(self, hwnd=100, send_result=None):
        self.hwnd = hwnd
        self.send_result = send_result
        self.sent_batches = []

    def GetForegroundWindow(self):
        return self.hwnd

    def SendInput(self, n_inputs, inputs_ptr, cb_size):
        self.sent_batches.append(n_inputs)
        if self.send_result is not None:
            return self.send_result
        return n_inputs


def _base_cfg(**overrides):
    cfg = {
        "version": 2,
        "hotkey": "ctrl+shift",
        "mode": "toggle",
        "language": "auto",
        "auto_send": False,
        "sounds": False,
        "hide_when_idle": False,
        "profile": "balanced",
        "threads": 4,
        "step_ms": 30,
        "device": "cpu",
        "mic_device": None,
        "autostart": False,
        "silence_ms": 500,
        "notch_pos": None,
        "benchmarked": True,
    }
    cfg.update(overrides)
    return cfg


def test_toggle_mode_transitions_and_qt_thread_marshaling():
    app = _ensure_qapp()
    rec = FakeRecorder()
    eng = FakeEngine(threads=4)
    eng.load()
    inj = ThreadCheckingInjector(expected_thread=app.thread())

    ctrl = SessionController(
        cfg=_base_cfg(mode="toggle", step_ms=30, auto_send=True),
        engine_factory=lambda t: eng,
        recorder_factory=lambda **kw: rec,
        vad_factory=lambda: None,
        injector=inj,
        is_installed_fn=lambda: True,
    )
    states = []
    partials = []
    levels = []
    ctrl.state_changed.connect(states.append)
    ctrl.partial_text_changed.connect(lambda c, p: partials.append((c, p)))
    ctrl.level_changed.connect(levels.append)

    # Start recording
    ctrl.on_tap()
    assert states[-1] == "listening"
    assert rec.recording is True

    # Feed enough audio for 2 passes -> transitions to live
    rec.push_chunk(_speech_chunk(16000), rms=0.3)
    assert _wait_until(lambda: "live" in states, timeout=2.0)
    assert any(levels)
    assert any(c or p for c, p in partials)

    # Second tap stops -> processing -> idle
    ctrl.on_tap()
    assert "processing" in states
    assert _wait_until(lambda: states[-1] == "idle", timeout=2.0)

    assert inj.wrong_thread_calls == []
    assert inj.calls[0] == ("begin_session", None)
    assert inj.calls[-1] == ("finish", True)
    typed = "".join(v for k, v in inj.calls if k == "inject")
    assert "Olá" in typed


def test_auto_mode_uses_separate_vad_instances_and_stops_on_silence():
    _ensure_qapp()
    rec = FakeRecorder()
    eng = FakeEngine()
    eng.load()
    created_vads = []

    def make_vad():
        v = FakeVad()
        created_vads.append(v)
        return v

    ctrl = SessionController(
        cfg=_base_cfg(mode="auto", silence_ms=160, step_ms=30),
        engine_factory=lambda t: eng,
        recorder_factory=lambda **kw: rec,
        vad_factory=make_vad,
        injector=ThreadCheckingInjector(_ensure_qapp().thread()),
        is_installed_fn=lambda: True,
    )
    states = []
    ctrl.state_changed.connect(states.append)

    ctrl.on_tap()
    assert states[-1] == "listening"
    # Two separate SileroStream instances created: one for StreamingSession, one for SilenceDetector
    assert len(created_vads) == 2
    assert created_vads[0] is not created_vads[1]

    # Feed speech (loud), then trailing silence (>= 160ms = 5+ frames of 512 samples)
    rec.push_chunk(_speech_chunk(512 * 4, amp=0.3), rms=0.3)
    _wait_until(lambda: len(rec._chunks) == 0, timeout=1.0)
    for _ in range(8):
        rec.push_chunk(np.zeros(512, dtype=np.float32), rms=0.0)
        time.sleep(0.02)
        _ensure_qapp().processEvents()

    assert _wait_until(lambda: "processing" in states and states[-1] == "idle", timeout=2.5)
    assert rec.recording is False


def test_push_mode_start_and_stop():
    _ensure_qapp()
    rec = FakeRecorder()
    eng = FakeEngine()
    eng.load()
    ctrl = SessionController(
        cfg=_base_cfg(mode="push", step_ms=30),
        engine_factory=lambda t: eng,
        recorder_factory=lambda **kw: rec,
        vad_factory=lambda: None,
        injector=ThreadCheckingInjector(_ensure_qapp().thread()),
        is_installed_fn=lambda: True,
    )
    states = []
    ctrl.state_changed.connect(states.append)

    # Stop while idle is no-op
    ctrl.on_push_stop()
    assert states == []

    ctrl.on_push_start()
    assert states[-1] == "listening"
    rec.push_chunk(_speech_chunk(8000), rms=0.25)
    _wait_until(lambda: len(rec._chunks) == 0, timeout=1.0)

    ctrl.on_push_stop()
    assert _wait_until(lambda: states[-1] == "idle", timeout=2.0)


def test_first_run_download_load_benchmark_then_record():
    _ensure_qapp()
    installed = {"flag": False}
    saved_cfgs = []
    created_engines = []
    rec = FakeRecorder()

    def fake_download(progress_cb):
        for p in (0.1, 0.5, 1.0):
            progress_cb(p)
            time.sleep(0.01)
        installed["flag"] = True

    def make_engine(threads):
        e = FakeEngine(threads=threads)
        created_engines.append(e)
        return e

    def fake_benchmark(engine_factory, profile):
        assert profile == "max"
        return "economy"

    ctrl = SessionController(
        cfg=_base_cfg(mode="toggle", profile="max", threads=6, step_ms=300, benchmarked=False),
        engine_factory=make_engine,
        recorder_factory=lambda **kw: rec,
        vad_factory=lambda: None,
        injector=ThreadCheckingInjector(_ensure_qapp().thread()),
        download_fn=fake_download,
        is_installed_fn=lambda: installed["flag"],
        benchmark_fn=fake_benchmark,
        cfg_saver=lambda c: saved_cfgs.append(dict(c)),
    )
    states = []
    progresses = []
    ctrl.state_changed.connect(states.append)
    ctrl.download_progress.connect(progresses.append)

    ctrl.on_tap()
    assert states[0] == "downloading"
    assert _wait_until(lambda: states[-1] == "listening", timeout=3.0)

    assert installed["flag"] is True
    assert 1.0 in progresses
    assert len(saved_cfgs) >= 1
    last_saved = saved_cfgs[-1]
    assert last_saved["benchmarked"] is True
    assert last_saved["profile"] == "economy"
    assert last_saved["threads"] == 2
    assert last_saved["step_ms"] == 600
    assert any(e.load_calls > 0 for e in created_engines)

    ctrl.on_tap()
    assert _wait_until(lambda: states[-1] == "idle", timeout=2.0)


def test_mic_error_transitions_to_error_and_notifies():
    _ensure_qapp()
    rec = FakeRecorder(fail_start=True)
    eng = FakeEngine()
    eng.load()

    ctrl = SessionController(
        cfg=_base_cfg(mode="toggle"),
        engine_factory=lambda t: eng,
        recorder_factory=lambda **kw: rec,
        vad_factory=lambda: None,
        injector=ThreadCheckingInjector(_ensure_qapp().thread()),
        is_installed_fn=lambda: True,
    )
    states = []
    errors = []
    notices = []
    ctrl.state_changed.connect(states.append)
    ctrl.error_occurred.connect(errors.append)
    ctrl.notification_requested.connect(lambda t, s: notices.append((t, s)))

    ctrl.on_tap()
    assert states[-1] == "error"
    assert len(errors) == 1
    assert notices == []

    # Recover once mic works again
    rec.fail_start = False
    ctrl.on_tap()
    assert states[-1] == "listening"
    ctrl.on_tap()
    assert _wait_until(lambda: states[-1] == "idle", timeout=2.0)


def test_late_delta_on_focus_change_copies_to_clipboard_and_emits_notice():
    app = _ensure_qapp()
    rec = FakeRecorder()
    clip = []
    u32 = FakeUser32(hwnd=100)

    def scripted(audio):
        # Only produce final token during stop() (when focus has already switched)
        return [Token(" final", 0.05, 0.20)]

    eng = FakeEngine(scripted_fn=scripted)
    eng.load()
    inj = TextInjector(clipboard_set=clip.append, user32=u32)

    ctrl = SessionController(
        cfg=_base_cfg(mode="toggle", step_ms=500),  # long step so streaming pass hasn't committed yet
        engine_factory=lambda t: eng,
        recorder_factory=lambda **kw: rec,
        vad_factory=lambda: None,
        injector=inj,
        is_installed_fn=lambda: True,
    )
    states = []
    notices = []
    ctrl.state_changed.connect(states.append)
    ctrl.notification_requested.connect(lambda t, s: notices.append((t, s)))

    ctrl.on_tap()
    assert states[-1] == "listening"
    rec.push_chunk(_speech_chunk(8000), rms=0.3)
    _wait_until(lambda: len(rec._chunks) == 0, timeout=1.0)

    # User switches window before stopping -> late delta in final pass must go to clipboard + emit notice
    u32.hwnd = 999
    ctrl.on_tap()
    assert _wait_until(lambda: states[-1] == "idle", timeout=2.0)
    app.processEvents()

    assert clip[-1] == "final"
    assert any("Copiado" in title for title, _ in notices)


def test_apply_config_updates_fields_and_rebuilds_engine_only_when_idle():
    _ensure_qapp()
    rec = FakeRecorder()
    created = []

    def make_engine(threads):
        e = FakeEngine(threads=threads)
        created.append(e)
        return e

    ctrl = SessionController(
        cfg=_base_cfg(threads=4, step_ms=400, silence_ms=1500),
        engine_factory=make_engine,
        recorder_factory=lambda **kw: rec,
        vad_factory=lambda: None,
        injector=ThreadCheckingInjector(_ensure_qapp().thread()),
        is_installed_fn=lambda: True,
    )
    ctrl._ensure_engine_loaded()
    assert len(created) == 1
    assert created[0].threads == 4

    # While idle, changing threads unloads/rebuilds engine cleanly
    ctrl.apply_config(_base_cfg(threads=2, step_ms=600, mode="auto", silence_ms=2000, mic_device="USB"))
    assert created[0].unload_calls == 1
    assert rec.mic_device == "USB"

    # Start recording -> now changing threads defers rebuild until idle
    ctrl.on_tap()
    assert _wait_until(lambda: ctrl.state == "listening", timeout=2.0)
    active_engine = ctrl._engine
    ctrl.apply_config(_base_cfg(threads=6, step_ms=300, mode="auto", silence_ms=1800))
    assert active_engine.unload_calls == 0

    ctrl.on_tap()
    assert _wait_until(lambda: ctrl.state == "idle", timeout=2.0)
    assert active_engine.unload_calls == 1


def test_unloaded_engine_loads_asynchronously_with_processing_state():
    _ensure_qapp()
    rec = FakeRecorder()
    eng = FakeEngine(threads=4)
    assert eng.loaded is False

    ctrl = SessionController(
        cfg=_base_cfg(mode="toggle", step_ms=30),
        engine_factory=lambda t: eng,
        recorder_factory=lambda **kw: rec,
        vad_factory=lambda: None,
        injector=ThreadCheckingInjector(_ensure_qapp().thread()),
        is_installed_fn=lambda: True,
    )
    states = []
    ctrl.state_changed.connect(states.append)

    ctrl.on_tap()
    assert states[0] == "processing"
    assert _wait_until(lambda: states[-1] == "listening", timeout=2.0)
    assert eng.load_calls == 1

    ctrl.on_tap()
    assert _wait_until(lambda: states[-1] == "idle", timeout=2.0)


def test_cleanup_stops_recorder_streaming_and_unloads_engine():
    _ensure_qapp()
    rec = FakeRecorder()
    eng = FakeEngine(threads=4)
    eng.load()

    ctrl = SessionController(
        cfg=_base_cfg(mode="toggle", step_ms=30),
        engine_factory=lambda t: eng,
        recorder_factory=lambda **kw: rec,
        vad_factory=lambda: None,
        injector=ThreadCheckingInjector(_ensure_qapp().thread()),
        is_installed_fn=lambda: True,
    )

    ctrl.on_tap()
    assert ctrl.state == "listening"
    assert rec.recording is True

    ctrl.cleanup()
    assert rec.recording is False
    assert eng.unload_calls == 1
    assert ctrl._streaming is None


def test_first_run_benchmark_emits_config_updated_without_clobbering_apply_config():
    _ensure_qapp()
    installed = {"flag": False}
    saved_cfgs = []
    rec = FakeRecorder()
    prep_entered = threading.Event()
    allow_finish = threading.Event()

    def fake_download(progress_cb):
        progress_cb(0.2)
        prep_entered.set()
        allow_finish.wait(timeout=2.0)
        progress_cb(1.0)
        installed["flag"] = True

    ctrl = SessionController(
        cfg=_base_cfg(mode="toggle", profile="max", threads=6, step_ms=300, benchmarked=False),
        engine_factory=lambda t: FakeEngine(threads=t),
        recorder_factory=lambda **kw: rec,
        vad_factory=lambda: None,
        injector=ThreadCheckingInjector(_ensure_qapp().thread()),
        download_fn=fake_download,
        is_installed_fn=lambda: installed["flag"],
        benchmark_fn=lambda ef, p: "economy",
        cfg_saver=lambda c: saved_cfgs.append(dict(c)),
    )
    updated_cfgs = []
    ctrl.config_updated.connect(updated_cfgs.append)

    ctrl.on_tap()
    assert prep_entered.wait(timeout=2.0)
    # Concurrent apply_config while prep is running must not be clobbered by benchmark merge
    ctrl.apply_config(
        _base_cfg(
            mode="toggle",
            hotkey="ctrl+alt+z",
            auto_send=True,
            profile="max",
            threads=6,
            step_ms=300,
            benchmarked=False,
        )
    )
    allow_finish.set()

    assert _wait_until(lambda: ctrl.state == "listening", timeout=3.0)
    assert len(updated_cfgs) == 1
    assert updated_cfgs[0]["benchmarked"] is True
    assert updated_cfgs[0]["profile"] == "economy"
    assert updated_cfgs[0]["threads"] == 2
    assert updated_cfgs[0]["step_ms"] == 600
    assert updated_cfgs[0]["hotkey"] == "ctrl+alt+z"
    assert updated_cfgs[0]["auto_send"] is True
    assert saved_cfgs[-1] == updated_cfgs[0]

    ctrl.cleanup()


def test_cleanup_waits_for_finalize_worker_before_engine_unload():
    _ensure_qapp()
    rec = FakeRecorder()
    events = []
    recognize_started = threading.Event()

    class SlowFinalizeEngine(FakeEngine):
        def recognize(self, audio):
            events.append("recognize_start")
            recognize_started.set()
            time.sleep(0.08)
            events.append("recognize_end")
            return [Token(" ok", 0.05, 0.15)]

        def unload(self):
            events.append("unload")
            super().unload()

    eng = SlowFinalizeEngine()
    eng.load()

    ctrl = SessionController(
        cfg=_base_cfg(mode="toggle", step_ms=500),
        engine_factory=lambda t: eng,
        recorder_factory=lambda **kw: rec,
        vad_factory=lambda: None,
        injector=ThreadCheckingInjector(_ensure_qapp().thread()),
        is_installed_fn=lambda: True,
    )

    ctrl.on_tap()
    assert ctrl.state == "listening"
    rec.push_chunk(_speech_chunk(8000), rms=0.3)
    _wait_until(lambda: len(rec._chunks) == 0, timeout=1.0)

    ctrl.on_tap()
    assert recognize_started.wait(timeout=2.0)
    ctrl.cleanup()

    assert "recognize_end" in events
    assert "unload" in events
    assert events.index("recognize_end") < events.index("unload")


def test_finalize_worker_exception_marshaled_to_qt_thread_with_error_state():
    app = _ensure_qapp()
    rec = FakeRecorder()
    eng = FakeEngine()
    eng.load()

    ctrl = SessionController(
        cfg=_base_cfg(mode="toggle", step_ms=500),
        engine_factory=lambda t: eng,
        recorder_factory=lambda **kw: rec,
        vad_factory=lambda: None,
        injector=ThreadCheckingInjector(app.thread()),
        is_installed_fn=lambda: True,
    )

    error_threads = []
    state_threads = []
    errors = []
    states = []
    notices = []

    def on_err(msg):
        error_threads.append(QThread.currentThread())
        errors.append(msg)

    def on_state(st):
        state_threads.append(QThread.currentThread())
        states.append(st)

    ctrl.error_occurred.connect(on_err)
    ctrl.state_changed.connect(on_state)
    ctrl.notification_requested.connect(lambda t, s: notices.append((t, s)))

    ctrl.on_tap()
    assert ctrl.state == "listening"

    def broken_stop():
        raise RuntimeError("boom in finalize")

    ctrl._streaming.stop = broken_stop
    ctrl.on_tap()

    assert _wait_until(lambda: ctrl.state == "error", timeout=2.0)
    assert states[-1] == "error"
    assert errors == ["boom in finalize"]
    assert all(t is app.thread() for t in error_threads)
    assert all(t is app.thread() for t in state_threads)
    assert ctrl._streaming is None
    assert ctrl._silence_detector is None
    assert notices == []


