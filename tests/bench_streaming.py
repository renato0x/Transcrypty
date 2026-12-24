"""Real-time streaming benchmark & divergence check on pt.wav using ParakeetEngine."""
import argparse
import os
import re
import sys
import time
import wave

import numpy as np

# Ensure repository root is importable when invoked as `python tests/bench_streaming.py`.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core.asr import ParakeetEngine
from core.streaming import SAMPLE_RATE, StreamingSession, join_tokens
from core.vad import SileroStream, silero_model_path

DEFAULT_AUDIO = (
    r"C:\Users\Renato\.gemini\antigravity\brain\5d499ff3-1abf-41c9-adcf-f939adfb7a6b\scratch\pt.wav"
)

PROFILES = (
    ("economy", 2, 600),
    ("balanced", 4, 400),
    ("max", 6, 300),
)


def load_wav_16k(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sampwidth = w.getsampwidth()
        raw = w.readframes(w.getnframes())

    if sampwidth == 2:
        audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 4:
        audio = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported sample width: {sampwidth}")

    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1)

    if sr != SAMPLE_RATE:
        target_len = int(round(len(audio) * SAMPLE_RATE / sr))
        idx = np.linspace(0, len(audio) - 1, target_len)
        audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)

    return np.ascontiguousarray(audio, dtype=np.float32)


def _normalize_words(text: str) -> list[str]:
    cleaned = re.sub(r"[^\w\s]", "", text.lower(), flags=re.UNICODE)
    return [w for w in cleaned.split() if w]


def word_error_rate(ref_text: str, hyp_text: str) -> tuple[float, float]:
    """Return (wer, similarity) between reference and hypothesis word sequences."""
    ref = _normalize_words(ref_text)
    hyp = _normalize_words(hyp_text)
    if not ref and not hyp:
        return 0.0, 1.0
    if not ref:
        return 1.0, 0.0

    dp = [[0] * (len(hyp) + 1) for _ in range(len(ref) + 1)]
    for i in range(len(ref) + 1):
        dp[i][0] = i
    for j in range(len(hyp) + 1):
        dp[0][j] = j

    for i in range(1, len(ref) + 1):
        for j in range(1, len(hyp) + 1):
            cost = 0 if ref[i - 1] == hyp[j - 1] else 1
            dp[i][j] = min(
                dp[i - 1][j] + 1,
                dp[i][j - 1] + 1,
                dp[i - 1][j - 1] + cost,
            )

    edits = dp[-1][-1]
    wer = edits / max(1, len(ref))
    sim = max(0.0, 1.0 - edits / max(len(ref), len(hyp), 1))
    return wer, sim


def _has_adjacent_word_duplication(text: str) -> list[str]:
    words = _normalize_words(text)
    dups = []
    for i in range(1, len(words)):
        if words[i] == words[i - 1]:
            dups.append(words[i])
    return dups


class TimedEngineWrapper:
    """Measures cumulative ASR inference time without altering ParakeetEngine behavior."""

    def __init__(self, inner: ParakeetEngine):
        self.inner = inner
        self.total_infer_s = 0.0
        self.calls = 0

    def load(self) -> None:
        self.inner.load()

    def unload(self) -> None:
        self.inner.unload()

    def recognize(self, audio: np.ndarray):
        t0 = time.perf_counter()
        res = self.inner.recognize(audio)
        self.total_infer_s += time.perf_counter() - t0
        self.calls += 1
        return res


def run_profile(
    audio: np.ndarray,
    profile_name: str,
    threads: int,
    step_ms: int,
    vad_path: str | None,
    chunk_ms: int = 32,
) -> dict:
    engine = ParakeetEngine(threads=threads)
    engine.load()
    timed_engine = TimedEngineWrapper(engine)

    t_full0 = time.perf_counter()
    full_tokens = engine.recognize(audio)
    full_infer_s = time.perf_counter() - t_full0
    full_text = join_tokens(full_tokens)

    vad = SileroStream(vad_path) if vad_path else None
    committed_deltas: list[str] = []
    committed_snapshots: list[str] = []
    first_word_latency_s: float | None = None
    t_start = 0.0

    def on_committed(delta: str):
        nonlocal first_word_latency_s
        if delta and first_word_latency_s is None:
            first_word_latency_s = time.perf_counter() - t_start
        # Verify strict append-only invariant
        prev = committed_snapshots[-1] if committed_snapshots else ""
        nxt = prev + delta
        assert nxt.startswith(prev), "Committed text retracted!"
        committed_deltas.append(delta)
        committed_snapshots.append(nxt)

    session = StreamingSession(
        engine=timed_engine,
        vad=vad,
        step_ms=step_ms,
        on_committed=on_committed,
    )

    chunk_samples = int(round(SAMPLE_RATE * chunk_ms / 1000.0))
    t_start = time.perf_counter()
    session.start()
    idx = 0
    while idx < len(audio):
        end_idx = min(len(audio), idx + chunk_samples)
        session.feed(audio[idx:end_idx])
        idx = end_idx
        target_elapsed = idx / SAMPLE_RATE
        actual_elapsed = time.perf_counter() - t_start
        if target_elapsed > actual_elapsed:
            time.sleep(target_elapsed - actual_elapsed)

    streamed_text = session.stop()
    total_wall_s = time.perf_counter() - t_start
    if first_word_latency_s is None and streamed_text:
        first_word_latency_s = total_wall_s

    audio_dur_s = len(audio) / SAMPLE_RATE
    wer, sim = word_error_rate(full_text, streamed_text)
    adjacent_dups = _has_adjacent_word_duplication(streamed_text)

    engine.unload()
    return {
        "profile": profile_name,
        "threads": threads,
        "step_ms": step_ms,
        "audio_dur_s": audio_dur_s,
        "full_rtf": full_infer_s / audio_dur_s,
        "stream_infer_s": timed_engine.total_infer_s,
        "stream_rtf": timed_engine.total_infer_s / audio_dur_s,
        "passes": timed_engine.calls,
        "wall_s": total_wall_s,
        "first_word_s": first_word_latency_s or 0.0,
        "wer": wer,
        "similarity": sim,
        "full_text": full_text,
        "streamed_text": streamed_text,
        "adjacent_dups": adjacent_dups,
        "vad_mode": "silero" if vad_path else "rms_fallback",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark Parakeet streaming on a WAV file.")
    parser.add_argument("--audio", default=DEFAULT_AUDIO, help="Path to 16 kHz / WAV audio file")
    parser.add_argument(
        "--profiles",
        nargs="+",
        choices=[p[0] for p in PROFILES],
        default=[p[0] for p in PROFILES],
        help="Profiles to run",
    )
    args = parser.parse_args(argv)

    if not os.path.isfile(args.audio):
        print(f"[SKIP] Audio file not found: {args.audio}")
        return 0

    audio = load_wav_16k(args.audio)
    vad_path = silero_model_path()
    print(
        f"Audio: {args.audio} ({len(audio) / SAMPLE_RATE:.2f}s) | "
        f"VAD: {'Silero (' + vad_path + ')' if vad_path else 'RMS fallback (silero_vad.onnx not cached)'}"
    )

    selected = [p for p in PROFILES if p[0] in args.profiles]
    any_divergence = False
    for name, threads, step_ms in selected:
        try:
            res = run_profile(audio, name, threads, step_ms, vad_path)
        except FileNotFoundError as exc:
            print(f"[SKIP] {exc}")
            return 0

        print(
            f"\n[{res['profile']}] threads={res['threads']} step={res['step_ms']}ms | "
            f"passes={res['passes']} | first_word={res['first_word_s']:.2f}s | "
            f"stream_rtf={res['stream_rtf']:.3f} (full_rtf={res['full_rtf']:.3f}) | "
            f"similarity={res['similarity']*100:.1f}% WER={res['wer']*100:.1f}%"
        )
        print(f"  Full    : {res['full_text']}")
        print(f"  Streamed: {res['streamed_text']}")
        if res["adjacent_dups"]:
            print(f"  [WARN] Adjacent duplicated words detected: {res['adjacent_dups']}")
            any_divergence = True
        if res["wer"] > 0.15:
            print(
                f"  [WARN] Divergence above 15% WER ({res['wer']*100:.1f}%) "
                f"between full decode and streamed output!"
            )
            any_divergence = True

    return 1 if any_divergence else 0


if __name__ == "__main__":
    raise SystemExit(main())
