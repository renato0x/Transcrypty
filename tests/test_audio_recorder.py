import numpy as np
import sounddevice as sd

from core import audio_recorder as ar


def _fake_devices():
    return [
        {"name": "Speakers", "max_input_channels": 0, "max_output_channels": 2, "hostapi": 0},
        {"name": "Built-in Mic", "max_input_channels": 2, "max_output_channels": 0, "hostapi": 0},
        {"name": "USB Headset Mic", "max_input_channels": 1, "max_output_channels": 0, "hostapi": 1},
    ]


def test_list_and_resolve_input_devices(monkeypatch):
    monkeypatch.setattr(sd, "query_devices", _fake_devices)
    monkeypatch.setattr(sd.default, "device", [1, 0])

    devs = ar.list_input_devices()
    assert len(devs) == 2
    assert devs[0]["index"] == 1
    assert devs[0]["name"] == "Built-in Mic"
    assert devs[0]["is_default"] is True
    assert devs[1]["index"] == 2
    assert devs[1]["is_default"] is False

    assert ar.resolve_input_device(None) == 1
    assert ar.resolve_input_device(2) == 2
    assert ar.resolve_input_device(0) == 1  # Output-only index falls back to default
    assert ar.resolve_input_device("USB Headset") == 2
    assert ar.resolve_input_device("Nonexistent Mic") == 1


def test_audio_recorder_queue_drain_rms_and_no_qt_signal_in_callback(monkeypatch):
    monkeypatch.setattr(sd, "query_devices", _fake_devices)
    monkeypatch.setattr(sd.default, "device", [1, 0])

    captured = {}

    class FakeStream:
        def __init__(self, **kwargs):
            captured["kwargs"] = kwargs
            self.active = False

        def start(self):
            self.active = True

        def stop(self):
            self.active = False

        def close(self):
            pass

    monkeypatch.setattr(sd, "InputStream", FakeStream)

    rec = ar.AudioRecorder(samplerate=16000, blocksize=512, mic_device="USB Headset")
    assert rec.start() is True
    assert rec.recording is True
    assert captured["kwargs"]["device"] == 2
    assert captured["kwargs"]["blocksize"] == 512

    cb = captured["kwargs"]["callback"]
    chunk1 = np.full((512, 1), 0.25, dtype=np.float32)
    chunk2 = np.full((512, 1), 0.50, dtype=np.float32)
    cb(chunk1, 512, None, None)
    cb(chunk2, 512, None, None)

    assert abs(rec.rms_level - 0.50) < 1e-5
    chunks = rec.read_chunks()
    assert len(chunks) == 2
    assert chunks[0].shape == (512,)
    assert rec.read_chunks() == []

    cb(chunk1, 512, None, None)
    drained = rec.drain()
    assert drained.shape == (512,)
    assert rec.stop() is None


def test_audio_recorder_reports_callback_status_and_portaudio_error(monkeypatch):
    monkeypatch.setattr(sd, "query_devices", _fake_devices)
    monkeypatch.setattr(sd.default, "device", [1, 0])

    class FakeStream:
        def __init__(self, **kwargs):
            self.cb = kwargs["callback"]

        def start(self):
            pass

        def stop(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(sd, "InputStream", FakeStream)

    rec = ar.AudioRecorder()
    assert rec.start() is True

    # Simulate PortAudio status overflow in callback
    class FakeStatus:
        input_overflow = True

        def __bool__(self):
            return True

        def __str__(self):
            return "input overflow"

    rec._stream.cb(np.zeros((512, 1), dtype=np.float32), 512, None, FakeStatus())
    errs = rec.read_errors()
    assert len(errs) == 1
    assert "overflow" in errs[0].lower()
    rec.stop()

    # Simulate PortAudioError when opening/starting device
    def fail_stream(**kwargs):
        raise sd.PortAudioError("Device unavailable")

    monkeypatch.setattr(sd, "InputStream", fail_stream)
    assert rec.start() is False
    assert rec.recording is False
    errs2 = rec.read_errors()
    assert errs2 and "desconectado" in errs2[-1].lower()
