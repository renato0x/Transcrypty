from types import SimpleNamespace
import numpy as np
import pytest

from core import asr, vad


def test_parakeet_constants_and_languages():
    assert "nemo128.onnx" not in asr.PARAKEET_FILES
    assert asr.PARAKEET_FILES == [
        "config.json",
        "vocab.txt",
        "encoder-model.int8.onnx",
        "decoder_joint-model.int8.onnx",
    ]
    assert asr.PARAKEET_TOTAL_BYTES == 660_024_433
    assert asr.MODEL_ATTRIBUTION == "NVIDIA Parakeet TDT 0.6B v3 (CC-BY-4.0) via onnx-asr"

    expected_codes = {
        "auto",
        "bg", "cs", "da", "de", "el", "en", "es", "et", "fi", "fr",
        "hr", "hu", "it", "lt", "lv", "mt", "nl", "pl", "pt", "ro",
        "ru", "sk", "sl", "sv", "uk",
    }
    assert set(asr.LANGUAGES.keys()) == expected_codes
    assert len(asr.LANGUAGES) == 26


def test_default_ui_language_returns_supported_code():
    lang = asr.default_ui_language()
    assert lang in asr.LANGUAGES
    assert lang != "auto"


def test_is_installed_requires_4_parakeet_files_and_silero(tmp_path, monkeypatch):
    pk_dir = tmp_path / "parakeet"
    sv_dir = tmp_path / "silero"
    pk_dir.mkdir()
    sv_dir.mkdir()
    monkeypatch.setattr(asr, "parakeet_dir", lambda: str(pk_dir))
    monkeypatch.setattr(asr, "silero_dir", lambda: str(sv_dir))

    assert asr.is_installed() is False

    for fname in asr.PARAKEET_FILES:
        (pk_dir / fname).write_bytes(b"x")
    assert asr.is_installed() is False

    (sv_dir / "silero_vad.onnx").write_bytes(b"x")
    assert asr.is_installed() is True


def test_parakeet_engine_load_uses_local_dir_and_warms_up(tmp_path, monkeypatch):
    for fname in asr.PARAKEET_FILES:
        (tmp_path / fname).write_bytes(b"x")

    calls = []

    class FakeWrappedModel:
        def recognize(self, audio):
            calls.append(("recognize", audio.shape, str(audio.dtype)))
            return SimpleNamespace(
                tokens=[" Ol", "á"],
                timestamps=[0.1, 0.3],
                end_timestamps=[0.3, 0.5],
            )

    class FakeModel:
        def with_timestamps(self):
            calls.append(("with_timestamps",))
            return FakeWrappedModel()

    def fake_load_model(name, **kwargs):
        calls.append(("load_model", name, kwargs.get("path"), kwargs.get("quantization")))
        return FakeModel()

    import onnx_asr
    monkeypatch.setattr(onnx_asr, "load_model", fake_load_model)

    eng = asr.ParakeetEngine(threads=3, model_dir=str(tmp_path))
    eng.load()
    assert eng.loaded is True
    assert calls[0] == ("load_model", "nemo-parakeet-tdt-0.6b-v3", str(tmp_path), "int8")
    assert calls[1] == ("with_timestamps",)
    assert calls[2] == ("recognize", (16000,), "float32")

    assert eng.recognize(np.zeros(800, dtype=np.float32)) == []
    toks = eng.recognize(np.ones(3200, dtype=np.float32))
    assert toks == [
        asr.Token(text=" Ol", start=0.1, end=0.3),
        asr.Token(text="á", start=0.3, end=0.5),
    ]
    eng.unload()
    assert eng.loaded is False


def test_parakeet_engine_load_falls_back_to_offline_hf_cache_only(tmp_path, monkeypatch):
    import huggingface_hub
    import onnx_asr

    snap_dir = tmp_path / "hf_snap"
    snap_dir.mkdir()
    for fname in asr.PARAKEET_FILES:
        (snap_dir / fname).write_bytes(b"x")

    seen = {}

    def fake_snapshot(repo_id, **kwargs):
        seen["repo_id"] = repo_id
        seen["kwargs"] = kwargs
        return str(snap_dir)

    class FakeWrappedModel:
        def recognize(self, audio):
            return SimpleNamespace(tokens=[], timestamps=[], end_timestamps=[])

    class FakeModel:
        def with_timestamps(self):
            return FakeWrappedModel()

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake_snapshot)
    monkeypatch.setattr(onnx_asr, "load_model", lambda *a, **kw: (seen.update({"path": kw.get("path")}) or FakeModel()))

    missing_dir = tmp_path / "missing_local"
    eng = asr.ParakeetEngine(model_dir=str(missing_dir))
    eng.load()

    assert seen["repo_id"] == asr.PARAKEET_REPO
    assert seen["kwargs"]["local_files_only"] is True
    assert seen["kwargs"]["allow_patterns"] == asr.PARAKEET_FILES
    assert seen["path"] == str(snap_dir)


def test_parakeet_engine_load_raises_file_not_found_when_absent(tmp_path, monkeypatch):
    import huggingface_hub

    def fail_snapshot(*args, **kwargs):
        raise FileNotFoundError("not cached")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fail_snapshot)
    eng = asr.ParakeetEngine(model_dir=str(tmp_path / "empty"))
    with pytest.raises(FileNotFoundError):
        eng.load()


def test_download_models_clamps_progress_and_ignores_callback_errors(tmp_path, monkeypatch):
    import huggingface_hub

    pk_dir = tmp_path / "pk"
    sv_dir = tmp_path / "sv"
    monkeypatch.setattr(asr, "models_root", lambda: str(tmp_path))
    monkeypatch.setattr(asr, "parakeet_dir", lambda: str(pk_dir))
    monkeypatch.setattr(asr, "silero_dir", lambda: str(sv_dir))

    def fake_snapshot(repo_id, **kwargs):
        tqdm_cls = kwargs.get("tqdm_class")
        if tqdm_cls is not None:
            bar = tqdm_cls(total=asr.PARAKEET_TOTAL_BYTES, unit="B")
            bar.update(asr.PARAKEET_TOTAL_BYTES * 2)
            bar.close()
        return str(pk_dir)

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake_snapshot)

    seen = []

    def flaky_progress(value):
        seen.append(value)
        if len(seen) == 1:
            raise RuntimeError("ui gone")

    asr.download_models(progress=flaky_progress)
    assert all(0.0 <= v <= 1.0 for v in seen)
    assert seen[-1] == 1.0


def test_silero_model_path_local_then_offline_cache_then_none(tmp_path, monkeypatch):
    import huggingface_hub

    sv_dir = tmp_path / "silero"
    sv_dir.mkdir()
    monkeypatch.setattr(asr, "silero_dir", lambda: str(sv_dir))

    local_onnx = sv_dir / "silero_vad.onnx"
    local_onnx.write_bytes(b"vad")
    assert vad.silero_model_path() == str(local_onnx)

    local_onnx.unlink()
    cached_onnx = tmp_path / "cached_silero.onnx"
    cached_onnx.write_bytes(b"vad")
    monkeypatch.setattr(huggingface_hub, "try_to_load_from_cache", lambda repo, fname: str(cached_onnx))
    assert vad.silero_model_path() == str(cached_onnx)

    monkeypatch.setattr(huggingface_hub, "try_to_load_from_cache", lambda repo, fname: None)
    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError()))
    assert vad.silero_model_path() is None


def test_silence_detector_hysteresis():
    class FakeVad:
        def __init__(self, seq):
            self.seq = list(seq)
            self.resets = 0

        def reset(self):
            self.resets += 1

        def probabilities(self, samples):
            out = self.seq[:]
            self.seq.clear()
            return out

    fake_vad = FakeVad([0.1, 0.1])
    det = vad.SilenceDetector(fake_vad, silence_ms=96, on_threshold=0.5, off_threshold=0.35)
    assert det.feed(np.zeros(512, dtype=np.float32)) is False
    assert det.heard_speech is False

    # Speech followed by 2 silent frames (64 ms) < 96 ms -> False
    fake_vad.seq = [0.8, 0.4, 0.2, 0.1]
    assert det.feed(np.zeros(512, dtype=np.float32)) is False
    assert det.heard_speech is True

    # One more silent frame (total 96 ms) -> True
    fake_vad.seq = [0.1]
    assert det.feed(np.zeros(512, dtype=np.float32)) is True
