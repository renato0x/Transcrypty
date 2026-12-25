"""Streaming ASR session with 2-pass agreement confirmer, VAD gate, and buffer trimming."""
import threading
import time
from typing import Callable, Optional

import numpy as np

from core.asr import ASREngine, Token
from core.vad import SileroStream

SAMPLE_RATE = 16000
_PUNCTUATION = set(".,!?;:")
_RMS_SPEECH_THRESHOLD = 0.005
_VAD_SPEECH_THRESHOLD = 0.35
_TIMESTAMP_JITTER_S = 0.05
_BOUNDARY_LOOKBACK_S = 0.60
_BOUNDARY_LOOKAHEAD_S = 0.45


def join_tokens(tokens: list[Token] | list[str], committed_tail: str = "") -> str:
    """Join SentencePiece tokens cleanly onto ``committed_tail`` without double spaces."""
    if not tokens:
        return ""

    out: list[str] = []
    for tok in tokens:
        raw = tok.text if hasattr(tok, "text") else str(tok)
        piece = raw.replace("\u2581", " ")
        if not piece:
            continue

        stripped = piece.lstrip(" ")
        # Attach standalone punctuation (e.g. ",", " ?", "...") directly to previous text.
        if stripped and all(ch in _PUNCTUATION for ch in stripped.rstrip(" ")):
            piece = stripped
            while out and out[-1] == " ":
                out.pop()

        current_tail = "".join(out) if out else committed_tail
        if not current_tail or current_tail[-1].isspace():
            piece = piece.lstrip(" ")
        elif piece.startswith("  "):
            piece = " " + piece.lstrip(" ")

        if piece:
            out.append(piece)

    return "".join(out)


def _norm_tok(text: str) -> str:
    return text.replace("\u2581", " ").strip().lower()


def _is_word_start_or_punct(text: str) -> bool:
    norm = text.replace("\u2581", " ")
    if not norm:
        return True
    if norm.startswith(" "):
        return True
    stripped = norm.strip()
    return bool(stripped) and all(ch in _PUNCTUATION for ch in stripped)


def _filter_uncommitted(
    curr_tokens: list[Token],
    committed_tokens: list[Token],
    committed_end_s: float,
) -> list[Token]:
    """Drop tokens overlapping already-committed audio/tokens under left context + jitter."""
    if not committed_tokens or not curr_tokens:
        return list(curr_tokens)

    # 1. Token-sequence suffix/prefix alignment near the commit boundary.
    # Parakeet TDT timestamps can shift +/-0.35s across window extensions or trims,
    # so we match committed tail tokens against curr_tokens within a bounded window
    # around committed_end_s rather than relying on tight timestamps alone.
    recent = committed_tokens[-24:]
    max_search_end = committed_end_s + _BOUNDARY_LOOKAHEAD_S
    best_drop = 0

    for j in range(len(curr_tokens)):
        if curr_tokens[j].start > max_search_end:
            break
        # Try matching a suffix of recent[-k:] ending at curr_tokens[j] (inclusive).
        max_k = min(len(recent), j + 1)
        for k in range(max_k, 0, -1):
            sub = curr_tokens[j + 1 - k : j + 1]
            if (
                sub[-1].end >= committed_end_s - _BOUNDARY_LOOKBACK_S
                and all(_norm_tok(c.text) == _norm_tok(f.text) for c, f in zip(recent[-k:], sub))
            ):
                # Prefer longer k, or further boundary advance within lookahead.
                if j + 1 > best_drop:
                    best_drop = j + 1
                break

    if best_drop > 0:
        filtered = list(curr_tokens[best_drop:])
    else:
        cutoff = committed_end_s - _TIMESTAMP_JITTER_S
        filtered = [t for t in curr_tokens if t.start >= cutoff]

    # 2. Normalized string suffix alignment for re-tokenized subwords at the boundary
    # (e.g. " trans"+"cri"+"ção" vs " T"+"ran"+"s"+"cri"+"ção", or " Olá" -> " Ol"+"á").
    tail_str = join_tokens(recent[-10:]).strip().lower()
    if tail_str and filtered:
        accum = ""
        str_drop = 0
        for idx, tok in enumerate(filtered):
            if tok.start > max_search_end:
                break
            piece = tok.text.replace("\u2581", " ").lower()
            accum = (accum + piece).strip()
            if accum and len(accum) <= len(tail_str) and tail_str.endswith(accum):
                if tok.end <= committed_end_s + _BOUNDARY_LOOKAHEAD_S:
                    str_drop = idx + 1
        if str_drop > 0:
            filtered = filtered[str_drop:]

    # 3. Single-token / subword suffix cleanup right on the commit boundary.
    while filtered:
        f0 = filtered[0]
        if f0.end <= committed_end_s - _TIMESTAMP_JITTER_S:
            filtered.pop(0)
            continue
        if (
            f0.start <= committed_end_s + _TIMESTAMP_JITTER_S
            and f0.end <= committed_end_s + 0.12
            and _norm_tok(f0.text) == _norm_tok(recent[-1].text)
        ):
            filtered.pop(0)
            continue
        if (
            f0.start <= committed_end_s + 0.15
            and f0.end <= committed_end_s + 0.25
            and not _is_word_start_or_punct(f0.text)
            and _norm_tok(recent[-1].text).endswith(_norm_tok(f0.text))
            and _norm_tok(f0.text) != ""
        ):
            filtered.pop(0)
            continue
        break

    return filtered


class StreamingSession:
    """Sliding-window streaming ASR session with 2-pass prefix agreement."""

    def __init__(
        self,
        engine: ASREngine,
        vad: Optional[SileroStream] = None,
        step_ms: int = 400,
        stability_margin_s: float = 0.5,
        max_window_s: float = 11.0,
        context_s: float = 1.0,
        on_committed: Optional[Callable[[str], None]] = None,
        on_partial: Optional[Callable[[str], None]] = None,
        on_finished: Optional[Callable[[str], None]] = None,
    ):
        self.engine = engine
        self._vad = vad
        self.step_ms = max(5, int(step_ms))
        self.stability_margin_s = float(stability_margin_s)
        self.max_window_s = float(max_window_s)
        self.context_s = float(context_s)
        self.on_committed = on_committed
        self.on_partial = on_partial
        self.on_finished = on_finished

        self._lock = threading.Lock()
        self._pending_chunks: list[np.ndarray] = []
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._running = False

        self._reset_state()

    def _reset_state(self) -> None:
        self._buffer = np.zeros(0, dtype=np.float32)
        self._buffer_start_s = 0.0
        self._committed_tokens: list[Token] = []
        self._committed_end_s = 0.0
        self._committed_text = ""
        self._prev_uncommitted: list[Token] = []
        self._last_partial_text = ""
        self._last_speech_s = -1.0
        self._dirty = False
        with self._lock:
            self._pending_chunks.clear()
        if self._vad is not None:
            self._vad.reset()

    def start(self) -> None:
        if self._running:
            return
        self._reset_state()
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._thread.start()

    def feed(self, samples: np.ndarray) -> None:
        if not self._running:
            return
        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return
        with self._lock:
            if self._running:
                self._pending_chunks.append(arr.copy())

    def stop(self) -> str:
        if not self._running and self._thread is None:
            return self._committed_text

        self._running = False
        self._stop_event.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join()

        self._drain_pending()
        if self._buffer.size >= 1600 and self._last_speech_s >= 0.0:
            abs_tokens = self._recognize_buffer()
            curr_uncommitted = _filter_uncommitted(
                abs_tokens,
                self._committed_tokens,
                self._committed_end_s,
            )
            if curr_uncommitted:
                self._commit_tokens(curr_uncommitted)

        self._prev_uncommitted = []
        if self._last_partial_text or self.on_partial is not None:
            self._emit_partial("")
        if self.on_finished is not None:
            self.on_finished(self._committed_text)
        return self._committed_text

    def _drain_pending(self) -> np.ndarray:
        with self._lock:
            if not self._pending_chunks:
                return np.zeros(0, dtype=np.float32)
            new_audio = (
                self._pending_chunks[0]
                if len(self._pending_chunks) == 1
                else np.concatenate(self._pending_chunks)
            )
            self._pending_chunks.clear()

        if new_audio.size > 0:
            self._buffer = (
                new_audio
                if self._buffer.size == 0
                else np.concatenate([self._buffer, new_audio])
            )
            self._update_speech_activity(new_audio)
            self._dirty = True
        return new_audio

    def _update_speech_activity(self, new_audio: np.ndarray) -> None:
        window_end_s = self._buffer_start_s + self._buffer.size / SAMPLE_RATE
        if self._vad is not None:
            probs = self._vad.probabilities(new_audio)
            if probs and max(probs) >= _VAD_SPEECH_THRESHOLD:
                self._last_speech_s = window_end_s
        else:
            rms = float(np.sqrt(np.mean(np.square(new_audio, dtype=np.float32))))
            if rms >= _RMS_SPEECH_THRESHOLD:
                self._last_speech_s = window_end_s

    def _should_skip_pass(self, window_end_s: float) -> bool:
        if self._buffer.size < 1600:
            return True
        if self._last_speech_s < 0.0:
            return True
        silent_tail_s = window_end_s - self._last_speech_s
        if silent_tail_s > (self.stability_margin_s + 0.6) and not self._prev_uncommitted:
            return True
        return False

    def _recognize_buffer(self) -> list[Token]:
        raw = self.engine.recognize(self._buffer)
        offset = self._buffer_start_s
        return [
            Token(text=t.text, start=offset + float(t.start), end=offset + float(t.end))
            for t in raw
        ]

    def _commit_tokens(self, tokens: list[Token]) -> None:
        if not tokens:
            return
        delta = join_tokens(tokens, self._committed_text)
        self._committed_tokens.extend(tokens)
        self._committed_end_s = max(self._committed_end_s, max(t.end for t in tokens))
        if delta:
            self._committed_text += delta
            if self.on_committed is not None:
                self.on_committed(delta)

    def _emit_partial(self, text: str) -> None:
        self._last_partial_text = text
        if self.on_partial is not None:
            self.on_partial(text)

    def _maybe_trim_buffer(self) -> None:
        if not self._committed_tokens:
            return
        window_duration = self._buffer.size / SAMPLE_RATE
        trim_target_s = max(0.0, self._committed_end_s - self.context_s)
        if trim_target_s <= self._buffer_start_s:
            return

        at_sentence_end = (
            self._committed_tokens[-1].text.rstrip().endswith((".", "!", "?"))
            and (trim_target_s - self._buffer_start_s) >= 0.2
        )
        exceeded_window = (
            window_duration > self.max_window_s
            and (trim_target_s - self._buffer_start_s) >= 0.5
        )
        if not (exceeded_window or at_sentence_end):
            return

        trim_samples = int(round((trim_target_s - self._buffer_start_s) * SAMPLE_RATE))
        if 0 < trim_samples < self._buffer.size:
            self._buffer = self._buffer[trim_samples:]
            self._buffer_start_s += trim_samples / SAMPLE_RATE

    def _run_pass(self) -> None:
        new_audio = self._drain_pending()
        if not self._dirty:
            return

        window_end_s = self._buffer_start_s + self._buffer.size / SAMPLE_RATE
        if self._should_skip_pass(window_end_s):
            self._dirty = False
            return

        abs_tokens = self._recognize_buffer()
        curr_uncommitted = _filter_uncommitted(
            abs_tokens,
            self._committed_tokens,
            self._committed_end_s,
        )

        prev = self._prev_uncommitted
        cutoff = window_end_s - self.stability_margin_s
        agree_len = 0
        for p_tok, c_tok in zip(prev, curr_uncommitted):
            if p_tok.text == c_tok.text and c_tok.end <= cutoff:
                agree_len += 1
            else:
                break

        # Never commit mid-word (wait until the full word's subwords are stable).
        if 0 < agree_len < len(curr_uncommitted) and not _is_word_start_or_punct(
            curr_uncommitted[agree_len].text
        ):
            while agree_len > 0 and not _is_word_start_or_punct(
                curr_uncommitted[agree_len - 1].text
            ):
                agree_len -= 1
            if agree_len > 0:
                agree_len -= 1

        # Hold back trailing sentence-ending punctuation if nothing follows it yet,
        # unless it sits well behind the stability margin (prevents ". ," artifacts).
        if (
            agree_len > 0
            and agree_len == len(curr_uncommitted)
            and curr_uncommitted[agree_len - 1].text.strip() in (".", "?", "!")
            and curr_uncommitted[agree_len - 1].end > window_end_s - max(self.stability_margin_s, 0.9)
        ):
            agree_len -= 1

        committed_now = curr_uncommitted[:agree_len]
        remaining = curr_uncommitted[agree_len:]

        if committed_now:
            self._commit_tokens(committed_now)

        self._prev_uncommitted = remaining
        self._emit_partial(join_tokens(remaining, self._committed_text))
        self._maybe_trim_buffer()

        # Require fresh audio before running another streaming pass so 2-pass
        # agreement always compares across distinct window states.
        self._dirty = False

    def _worker_loop(self) -> None:
        step_s = self.step_ms / 1000.0
        while not self._stop_event.wait(timeout=step_s):
            t0 = time.monotonic()
            while not self._stop_event.is_set():
                self._run_pass()
                elapsed = time.monotonic() - t0
                remaining = step_s - elapsed
                if remaining > 0:
                    if self._stop_event.wait(timeout=remaining):
                        return
                    t0 = time.monotonic()
                else:
                    # Coalesce missed ticks: immediately run next pass without backlog.
                    t0 = time.monotonic()
                    break
