import threading
import time
import numpy as np

from core.asr import Token
from core.streaming import StreamingSession, join_tokens


def _speech_chunk(seconds=0.4, sr=16000, amp=0.1):
    t = np.arange(int(seconds * sr), dtype=np.float32) / sr
    return (amp * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)


def test_join_tokens_sentencepiece_subwords_and_punctuation():
    toks = [
        Token(" Ol", 0.0, 0.2),
        Token("á", 0.2, 0.4),
        Token(",", 0.4, 0.5),
        Token(" tudo", 0.5, 0.8),
        Token(" bem", 0.8, 1.1),
        Token("?", 1.1, 1.2),
    ]
    assert join_tokens(toks, "") == "Olá, tudo bem?"
    assert join_tokens(["\u2581Bom", "\u2581dia", " !"], "Olá.") == " Bom dia!"
    assert join_tokens([Token("ou", 0.0, 0.1), Token(" test", 0.1, 0.3)], "Est") == "ou test"
    assert join_tokens([Token(" tudo", 0.0, 0.2)], "Olá ") == "tudo"
    assert join_tokens([], "Olá") == ""


def test_two_pass_agreement_and_stability_margin():
    # Engine outputs grow as audio arrives; pass 1 has provisional end near window_end
    class ScriptedEngine:
        def __init__(self):
            self.calls = 0

        def load(self):
            pass

        def unload(self):
            pass

        def recognize(self, audio):
            self.calls += 1
            dur = len(audio) / 16000.0
            if dur < 1.1:
                # Window ends ~1.0s: "Ol" ends 0.3, "á" ends 0.45, " mundo" ends 0.95 (> 1.0 - 0.5)
                return [
                    Token(" Ol", 0.1, 0.3),
                    Token("á", 0.3, 0.45),
                    Token(" mun", 0.6, 0.95),
                ]
            if dur < 1.6:
                # Window ends ~1.4s: "Ol","á" agreed & <= 0.9, " mundo" agreed but ends 0.95 > 0.9!
                return [
                    Token(" Ol", 0.1, 0.3),
                    Token("á", 0.3, 0.45),
                    Token(" mun", 0.6, 0.95),
                    Token("do", 0.95, 1.25),
                ]
            # Final window ~2.0s
            return [
                Token(" Ol", 0.1, 0.3),
                Token("á", 0.3, 0.45),
                Token(" mundo", 0.6, 1.25),
                Token("!", 1.25, 1.35),
            ]

    committed = []
    partials = []
    finished = []

    sess = StreamingSession(
        engine=ScriptedEngine(),
        vad=None,
        step_ms=40,
        stability_margin_s=0.5,
        on_committed=committed.append,
        on_partial=partials.append,
        on_finished=finished.append,
    )
    sess.start()
    sess.feed(_speech_chunk(1.0))
    time.sleep(0.08)
    # Pass 1: nothing agreed yet (only 1 pass)
    assert "".join(committed) == ""

    sess.feed(_speech_chunk(0.4))
    time.sleep(0.08)
    # Pass 2: "Olá" agreed & <= 1.4 - 0.5 = 0.9; " mun" > 0.9 so stays provisional
    assert "".join(committed) == "Olá"
    assert partials[-1] == " mundo"

    sess.feed(_speech_chunk(0.6))
    result = sess.stop()
    assert result == "Olá mundo!"
    assert "".join(committed) == "Olá mundo!"
    assert partials[-1] == ""
    assert finished == ["Olá mundo!"]


def test_overlap_deduplication_with_context_and_jitter_and_no_retraction():
    # Build a deterministic 4.1s speech signal so ContextJitterEngine knows the exact slice start.
    rng = np.random.default_rng(42)
    full_audio = (0.1 * rng.standard_normal(int(4.1 * 16000))).astype(np.float32)

    ground_truth = [
        Token(" Um", 0.1, 0.5),
        Token(" dois", 0.6, 1.1),
        Token(".", 1.1, 1.2),
        Token(" Três", 1.8, 2.3),
        Token(" quatro", 2.5, 3.0),
    ]

    class ContextJitterEngine:
        def __init__(self):
            self.windows = []

        def load(self):
            pass

        def unload(self):
            pass

        def recognize(self, audio):
            dur = len(audio) / 16000.0
            self.windows.append(round(dur, 2))
            # Locate slice offset inside full_audio
            head = audio[:32]
            idx = 0
            for i in range(0, len(full_audio) - 32 + 1):
                if np.allclose(full_audio[i : i + 32], head, atol=1e-6):
                    idx = i
                    break
            slice_start_s = idx / 16000.0
            slice_end_s = slice_start_s + dur
            jitter = 0.03 if slice_start_s > 0.0 else 0.0
            out = []
            for tok in ground_truth:
                if tok.end > slice_start_s + 0.05 and tok.start < slice_end_s - 0.05:
                    out.append(
                        Token(
                            tok.text,
                            max(0.0, tok.start - slice_start_s + jitter),
                            max(0.0, tok.end - slice_start_s + jitter),
                        )
                    )
            return out

    eng = ContextJitterEngine()
    committed = []
    sess = StreamingSession(
        engine=eng,
        vad=None,
        step_ms=30,
        stability_margin_s=0.5,
        max_window_s=2.5,
        context_s=1.0,
        on_committed=committed.append,
    )
    sess.start()
    sess.feed(full_audio[: int(2.5 * 16000)])
    deadline = time.monotonic() + 1.5
    while len(eng.windows) < 1 and time.monotonic() < deadline:
        time.sleep(0.02)
    sess.feed(full_audio[int(2.5 * 16000) : int(2.6 * 16000)])
    deadline = time.monotonic() + 1.5
    while "".join(committed) != "Um dois." and time.monotonic() < deadline:
        time.sleep(0.03)
    # 2 passes at 2.5s and 2.6s -> cutoff 2.1s commits "Um dois." and trims 0.2s!
    assert "".join(committed) == "Um dois."

    sess.feed(full_audio[int(2.6 * 16000) :])
    prev_passes = len(eng.windows)
    deadline = time.monotonic() + 1.5
    while len(eng.windows) <= prev_passes and time.monotonic() < deadline:
        time.sleep(0.03)
    out = sess.stop()
    assert out == "Um dois. Três quatro"
    assert "".join(committed) == "Um dois. Três quatro"
    # Verify buffer actually trimmed (final window was shorter than full 4.1s)
    assert eng.windows[-1] < 4.05


def test_silent_session_discards_asr_passes_and_returns_empty():
    class CountingEngine:
        def __init__(self):
            self.calls = 0

        def load(self):
            pass

        def unload(self):
            pass

        def recognize(self, audio):
            self.calls += 1
            return [Token(" spurious", 0.1, 0.3)]

    class SilentVad:
        def reset(self):
            pass

        def probabilities(self, samples):
            return [0.02] * max(1, len(samples) // 512)

    eng = CountingEngine()
    finished = []
    committed = []
    sess = StreamingSession(
        engine=eng,
        vad=SilentVad(),
        step_ms=30,
        on_committed=committed.append,
        on_finished=finished.append,
    )
    sess.start()
    sess.feed(np.zeros(16000, dtype=np.float32))
    time.sleep(0.1)
    result = sess.stop()
    assert result == ""
    assert eng.calls == 0
    assert committed == []
    assert finished == [""]


def test_slow_inference_coalesces_ticks_without_backlog():
    call_times = []
    gate = threading.Event()

    class SlowEngine:
        def load(self):
            pass

        def unload(self):
            pass

        def recognize(self, audio):
            call_times.append(time.monotonic())
            if len(call_times) == 1:
                gate.wait(timeout=0.5)
            return [Token(" ok", 0.1, 0.3)]

    sess = StreamingSession(engine=SlowEngine(), vad=None, step_ms=25)
    sess.start()
    sess.feed(_speech_chunk(1.0))
    time.sleep(0.18)  # ~7 ticks elapsed while first pass blocked
    gate.set()
    time.sleep(0.06)
    res = sess.stop()
    assert res == "ok"
    # Coalescing means we did NOT run 7+ backlogged calls
    assert len(call_times) <= 4


def test_large_timestamp_shift_and_midword_subword_do_not_duplicate():
    # Reproduces real Parakeet behavior: +0.32s timestamp drift across windows
    # and mid-word subword splits (" trans" + "cript") at the stability cutoff.
    class DriftEngine:
        def __init__(self):
            self.passes = 0

        def load(self):
            pass

        def unload(self):
            pass

        def recognize(self, audio):
            self.passes += 1
            dur = len(audio) / 16000.0
            if dur < 1.3:
                return [
                    Token(" trans", 0.1, 0.35),
                    Token("cri", 0.35, 0.50),
                    Token("ção", 0.50, 0.60),
                    Token(" inst", 0.70, 0.90),
                ]
            if dur < 1.8:
                # "cri"+"ção" already committed at 0.60, " inst" is subword of " instantânea"
                return [
                    Token(" trans", 0.25, 0.50),
                    Token("cri", 0.50, 0.70),
                    Token("ção", 0.70, 0.92),  # drifted +0.32s!
                    Token(" inst", 0.95, 1.10),
                    Token("ant", 1.10, 1.25),
                    Token("ânea", 1.25, 1.45),
                ]
            return [
                Token(" trans", 0.25, 0.50),
                Token("cri", 0.50, 0.70),
                Token("ção", 0.70, 0.92),
                Token(" inst", 0.95, 1.10),
                Token("ant", 1.10, 1.25),
                Token("ânea", 1.25, 1.45),
            ]

    committed = []
    engine = DriftEngine()
    sess = StreamingSession(
        engine=engine,
        vad=None,
        step_ms=25,
        stability_margin_s=0.5,
        on_committed=committed.append,
    )
    sess.start()
    sess.feed(_speech_chunk(1.15))
    deadline = time.monotonic() + 1.5
    while engine.passes < 1 and time.monotonic() < deadline:
        time.sleep(0.02)
    sess.feed(_speech_chunk(0.05))
    # Wait up to 1.5s for the worker to finish both agreement passes (no extra audio fed).
    deadline = time.monotonic() + 1.5
    while "".join(committed) != "transcrição" and time.monotonic() < deadline:
        time.sleep(0.03)
    # At 1.20s (cutoff 0.70s), "transcrição" commits as whole word; " inst" (> 0.70) waits
    assert "".join(committed) == "transcrição"

    prev_passes = engine.passes
    sess.feed(_speech_chunk(0.5))
    deadline = time.monotonic() + 1.5
    while engine.passes <= prev_passes and time.monotonic() < deadline:
        time.sleep(0.03)
    # Even with +0.32s drift on "ção", must not duplicate "ção"; must not commit " inst" mid-word
    assert "".join(committed) == "transcrição"

    out = sess.stop()
    assert out == "transcrição instantânea"

