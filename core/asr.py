"""ASR engine layer: Parakeet TDT 0.6B v3 (ONNX int8) behind a small protocol."""
import ctypes
import locale
import os
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Optional, Protocol

import numpy as np

from core import paths

PARAKEET_REPO = "istupakov/parakeet-tdt-0.6b-v3-onnx"
SILERO_REPO = "istupakov/silero-vad-onnx"
PARAKEET_FILES = [
    "config.json",
    "vocab.txt",
    "encoder-model.int8.onnx",
    "decoder_joint-model.int8.onnx",
]
SILERO_FILES = ["silero_vad.onnx", "config.json"]
PARAKEET_TOTAL_BYTES = 660_024_433
MODEL_ATTRIBUTION = "NVIDIA Parakeet TDT 0.6B v3 (CC-BY-4.0) via onnx-asr"

# Languages Parakeet v3 recognises (it auto-detects; the setting is informative).
LANGUAGES = {
    "auto": "Auto",
    "bg": "Български",
    "cs": "Čeština",
    "da": "Dansk",
    "de": "Deutsch",
    "el": "Ελληνικά",
    "en": "English",
    "es": "Español",
    "et": "Eesti",
    "fi": "Suomi",
    "fr": "Français",
    "hr": "Hrvatski",
    "hu": "Magyar",
    "it": "Italiano",
    "lt": "Lietuvių",
    "lv": "Latviešu",
    "mt": "Malti",
    "nl": "Nederlands",
    "pl": "Polski",
    "pt": "Português",
    "ro": "Română",
    "ru": "Русский",
    "sk": "Slovenčina",
    "sl": "Slovenščina",
    "sv": "Svenska",
    "uk": "Українська",
}


def default_ui_language() -> str:
    """Return informational system language code matching LANGUAGES (fallback 'en')."""
    candidates = []
    try:
        if hasattr(ctypes, "windll") and hasattr(ctypes.windll, "kernel32"):
            lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            win_tag = locale.windows_locale.get(lcid)
            if win_tag:
                candidates.append(win_tag)
    except Exception:
        pass
    if sys.platform == "darwin":
        try:
            proc = subprocess.run(
                ["defaults", "read", "-g", "AppleLocale"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                candidates.append(proc.stdout.strip())
        except Exception:
            pass
    for env_key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(env_key, "").strip()
        if val and val.upper() not in ("C", "POSIX"):
            candidates.append(val.split(".")[0])
    try:
        loc_tag = locale.getlocale()[0]
        if loc_tag:
            candidates.append(loc_tag)
    except Exception:
        pass

    for tag in candidates:
        code = tag.split("_")[0].split("-")[0].lower()
        if code in LANGUAGES and code != "auto":
            return code
    return "en"


@dataclass(frozen=True)
class Token:
    text: str
    start: float
    end: float = 0.0


def models_root():
    return paths.models_dir()


def parakeet_dir():
    return os.path.join(models_root(), "parakeet-tdt-0.6b-v3")


def silero_dir():
    return os.path.join(models_root(), "silero-vad")


def _has_files(folder, names):
    return bool(folder) and all(os.path.exists(os.path.join(folder, n)) for n in names)


def is_installed():
    return _has_files(parakeet_dir(), PARAKEET_FILES) and _has_files(silero_dir(), ["silero_vad.onnx"])


def _progress_tqdm(callback, total_bytes):
    """tqdm subclass that aggregates byte progress across files into one callback."""
    from tqdm.auto import tqdm

    state = {}

    class _Bar(tqdm):
        def update(self, n=1):
            r = super().update(n)
            if self.unit == "B":
                state[id(self)] = self.n
                done = max(0, min(sum(state.values()), total_bytes))
                pct = max(0.0, min(1.0, done / total_bytes))
                try:
                    callback(pct)
                except Exception:
                    pass
            return r

    return _Bar


def download_models(progress: Optional[Callable[[float], None]] = None):
    """Download Parakeet + Silero into the app data folder (blocking)."""
    from huggingface_hub import snapshot_download

    os.makedirs(models_root(), exist_ok=True)
    kwargs = {}
    if progress:
        kwargs["tqdm_class"] = _progress_tqdm(progress, PARAKEET_TOTAL_BYTES)
    snapshot_download(SILERO_REPO, local_dir=silero_dir(), allow_patterns=SILERO_FILES)
    snapshot_download(PARAKEET_REPO, local_dir=parakeet_dir(), allow_patterns=PARAKEET_FILES, **kwargs)
    if progress:
        try:
            progress(1.0)
        except Exception:
            pass


class ASREngine(Protocol):
    def load(self) -> None: ...
    def recognize(self, audio: np.ndarray) -> list[Token]: ...
    def unload(self) -> None: ...


class ParakeetEngine:
    """Parakeet TDT 0.6B v3 int8 on CPU through onnx-asr."""

    def __init__(self, threads=4, model_dir=None):
        self.threads = max(1, int(threads))
        self.model_dir = model_dir or parakeet_dir()
        self._model = None

    @property
    def loaded(self):
        return self._model is not None

    def _resolve_model_path(self) -> str:
        if _has_files(self.model_dir, PARAKEET_FILES):
            return self.model_dir
        from huggingface_hub import snapshot_download

        try:
            snap = snapshot_download(
                PARAKEET_REPO,
                local_files_only=True,
                allow_patterns=PARAKEET_FILES,
            )
        except Exception as exc:
            raise FileNotFoundError(
                f"Parakeet model not found in {self.model_dir} or local Hugging Face cache"
            ) from exc
        if not _has_files(snap, PARAKEET_FILES):
            raise FileNotFoundError(
                f"Incomplete Parakeet model files in local Hugging Face cache: {snap}"
            )
        return snap

    def load(self):
        if self._model is not None:
            return
        import onnxruntime as ort
        import onnx_asr

        model_path = self._resolve_model_path()
        so = ort.SessionOptions()
        so.intra_op_num_threads = self.threads
        so.inter_op_num_threads = 1
        model = onnx_asr.load_model(
            "nemo-parakeet-tdt-0.6b-v3",
            path=model_path,
            quantization="int8",
            sess_options=so,
        ).with_timestamps()
        # Warm-up so the first real pass is not slower than the rest.
        model.recognize(np.zeros(16000, dtype=np.float32))
        self._model = model

    def recognize(self, audio):
        if self._model is None:
            self.load()
        audio = np.ascontiguousarray(audio, dtype=np.float32)
        if audio.size < 1600:  # < 100 ms: nothing to recognise
            return []
        res = self._model.recognize(audio)
        starts = list(res.timestamps or [])
        ends = list(res.end_timestamps or []) if getattr(res, "end_timestamps", None) is not None else []
        out = []
        for i, (text, start) in enumerate(zip(res.tokens or [], starts)):
            end = float(ends[i]) if i < len(ends) else float(start)
            out.append(Token(text=text, start=float(start), end=end))
        return out

    def unload(self):
        self._model = None
