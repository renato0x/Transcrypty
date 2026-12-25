"""Configuration storage (schema v2) with migration and atomic writes."""
import json
import math
import os
import tempfile

from core import paths

APPDATA = os.environ.get("APPDATA", "")
CONFIG_DIR = paths.config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

SCHEMA_VERSION = 2

MODES = ("toggle", "auto", "push")
PROFILES = ("economy", "balanced", "max", "custom")

_LEGACY_POS_KEY = "".join(["is", "land_pos"])

DEFAULT_CONFIG = {
    "version": SCHEMA_VERSION,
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
    "benchmarked": False,
}


def _normalize_notch_pos(pos):
    if isinstance(pos, dict) and "x_ratio" in pos:
        try:
            ratio = float(pos["x_ratio"])
        except (TypeError, ValueError):
            return None
        if not math.isfinite(ratio):
            return None
        screen = pos.get("screen", "")
        return {
            "screen": "" if screen is None else str(screen),
            "x_ratio": max(0.0, min(1.0, ratio)),
        }
    return None


def _coerce_int(value, minimum, fallback, clamp=False):
    if isinstance(value, bool):
        return fallback
    try:
        num = int(value)
    except (TypeError, ValueError):
        return fallback
    if num < minimum:
        return minimum if clamp else fallback
    return num


def migrate(raw):
    """Turn any stored config (v0.2 or v2) into a complete v2 dict."""
    data = dict(raw) if isinstance(raw, dict) else {}
    version = data.get("version", 1)

    if not isinstance(version, (int, float)) or isinstance(version, bool) or version < 2:
        if data.get("mode") == "vad":
            data["mode"] = "auto"
        if "muted" in data:
            data["sounds"] = not bool(data.pop("muted"))
        if "vad_silence_ms" in data:
            data["silence_ms"] = _coerce_int(
                data.pop("vad_silence_ms"), 500, DEFAULT_CONFIG["silence_ms"], clamp=True
            )
        # Old default hotkey was a lettered combo; the new default is Ctrl+Shift.
        if data.get("hotkey") in ("ctrl+alt+z", "ctrl+shift+z"):
            data.pop("hotkey")
        # Old language values like "pt" stay valid; removed keys are dropped below.
        for legacy in ("auto_paste", "model_size"):
            data.pop(legacy, None)

    data.pop("idle_minimize", None)

    if _LEGACY_POS_KEY in data:
        legacy_pos = data.pop(_LEGACY_POS_KEY)
        if "notch_pos" not in data:
            data["notch_pos"] = legacy_pos

    merged = {**DEFAULT_CONFIG, **{k: v for k, v in data.items() if k in DEFAULT_CONFIG}}
    merged["version"] = SCHEMA_VERSION
    if merged["mode"] not in MODES:
        merged["mode"] = DEFAULT_CONFIG["mode"]
    if merged["profile"] not in PROFILES:
        merged["profile"] = DEFAULT_CONFIG["profile"]
    merged["threads"] = _coerce_int(merged["threads"], 1, DEFAULT_CONFIG["threads"])
    merged["step_ms"] = _coerce_int(merged["step_ms"], 150, DEFAULT_CONFIG["step_ms"])
    merged["silence_ms"] = _coerce_int(
        merged["silence_ms"], 500, DEFAULT_CONFIG["silence_ms"], clamp=True
    )
    merged["notch_pos"] = _normalize_notch_pos(merged["notch_pos"])
    merged["benchmarked"] = bool(merged["benchmarked"])
    merged["auto_send"] = bool(merged["auto_send"])
    merged["sounds"] = bool(merged["sounds"])
    merged["hide_when_idle"] = bool(merged["hide_when_idle"])
    merged["autostart"] = bool(merged["autostart"])
    if not isinstance(merged["hotkey"], str) or not merged["hotkey"].strip():
        merged["hotkey"] = DEFAULT_CONFIG["hotkey"]
    if not isinstance(merged["language"], str) or not merged["language"].strip():
        merged["language"] = DEFAULT_CONFIG["language"]
    return merged


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def load():
    raw = _read(CONFIG_PATH)
    if raw is None:
        old_path = os.path.normpath(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config.json")
        )
        raw = _read(old_path) if os.path.exists(old_path) else None
    cfg = migrate(raw)
    if (
        not isinstance(raw, dict)
        or raw.get("version") != SCHEMA_VERSION
        or _LEGACY_POS_KEY in raw
        or "idle_minimize" in raw
    ):
        save(cfg)
    return cfg


def save(cfg):
    """Atomic write: temp file in the same directory, then replace."""
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=CONFIG_DIR, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp, CONFIG_PATH)
    except Exception:
        pass
