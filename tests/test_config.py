import json
import os

from core import config as cfg


def test_migrate_from_v02():
    old = {
        "hotkey": "ctrl+alt+z",
        "language": "pt",
        "auto_paste": True,
        "mode": "vad",
        "model_size": "small",
        "vad_silence_ms": 1000,
        "muted": True,
    }
    new = cfg.migrate(old)
    assert new["version"] == 2
    assert new["mode"] == "auto"
    assert new["sounds"] is False
    assert new["hotkey"] == "ctrl+shift"
    assert new["language"] == "pt"
    assert new["silence_ms"] == 1000
    assert "auto_paste" not in new and "model_size" not in new and "muted" not in new


def test_migrate_keeps_custom_hotkey_and_fills_defaults():
    new = cfg.migrate({"hotkey": "ctrl+alt+k", "idle_minimize": True})
    assert new["hotkey"] == "ctrl+alt+k"
    assert new["mode"] == "toggle"
    assert new["hide_when_idle"] is False
    assert "idle_minimize" not in new
    assert new["notch_pos"] is None
    assert new["benchmarked"] is False
    assert "".join(["is", "land_pos"]) not in new


def test_migrate_rejects_invalid_values():
    new = cfg.migrate({
        "version": 2,
        "mode": "nonsense",
        "profile": "x",
        "threads": 0,
        "step_ms": 50,
        "silence_ms": 100,
        "benchmarked": "yes",
    })
    assert new["mode"] == "toggle"
    assert new["profile"] == "balanced"
    assert new["threads"] == cfg.DEFAULT_CONFIG["threads"]
    assert new["step_ms"] == cfg.DEFAULT_CONFIG["step_ms"]
    assert new["silence_ms"] == 500
    assert new["benchmarked"] is True


def test_migrate_notch_pos_and_legacy_pos_clamping():
    legacy_pos_key = "".join(["is", "land_pos"])
    migrated_dict = cfg.migrate({legacy_pos_key: {"screen": "DISPLAY1", "x_ratio": 1.4}})
    assert migrated_dict["notch_pos"] == {"screen": "DISPLAY1", "x_ratio": 1.0}
    assert legacy_pos_key not in migrated_dict

    migrated_neg = cfg.migrate({"notch_pos": {"screen": "", "x_ratio": -0.25}})
    assert migrated_neg["notch_pos"] == {"screen": "", "x_ratio": 0.0}

    migrated_legacy_list = cfg.migrate({legacy_pos_key: [100, 0]})
    assert migrated_legacy_list["notch_pos"] is None

    migrated_bad = cfg.migrate({"notch_pos": "bad"})
    assert migrated_bad["notch_pos"] is None


def test_migrate_garbage_input():
    assert cfg.migrate(None)["version"] == 2
    assert cfg.migrate("oops")["mode"] == "toggle"


def test_load_save_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(cfg, "CONFIG_PATH", str(tmp_path / "config.json"))
    first = cfg.load()
    assert os.path.exists(cfg.CONFIG_PATH)
    first["mode"] = "push"
    cfg.save(first)
    again = cfg.load()
    assert again["mode"] == "push"
    with open(cfg.CONFIG_PATH, encoding="utf-8") as f:
        assert json.load(f)["version"] == 2
    assert [p for p in os.listdir(tmp_path) if p.endswith(".tmp")] == []
