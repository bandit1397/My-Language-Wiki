"""음성을 글로 바꾼다 (Whisper small, CTranslate2, CPU).

알아들은 글은 발음 점수가 아니다. 틀리게 발음해도 문맥으로 맞게 적을 수 있고, 바르게 발음해도 틀릴 수 있다.
"""

from __future__ import annotations

import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from ..core import hardware
from ..core.lowmemory import LowMemory

RATE = 16000
NEED_GB = 1.0
WINDOW = 30 * RATE
LANGUAGES = ("ko", "en", "ja", "zh")
_engine = None
_lock = threading.Lock()


@dataclass
class Segment:
    start: float  # 초
    end: float
    text: str


def folder() -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2] / "dictdata"
    return base / "whisper"


def available() -> bool:
    return all((folder() / name).exists() for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt"))


def _mel_filters():
    """Whisper 와 같은 80개 멜 필터 (Slaney 방식)."""
    import numpy as np

    def to_hz(m):
        return np.where(m >= 15, 1000 * np.exp(np.log(6.4) / 27 * (m - 15)), 200 / 3 * m)
    top = 15 + np.log(8000 / 1000) / (np.log(6.4) / 27)
    points = to_hz(np.linspace(0, top, 82))
    bins = np.linspace(0, RATE / 2, 201)
    slopes = points[:, None] - bins[None]
    width = np.diff(points)
    weights = np.maximum(0, np.minimum(-slopes[:-2] / width[:-1, None], slopes[2:] / width[1:, None]))
    return (weights * (2 / (points[2:] - points[:-2]))[:, None]).astype(np.float32)


def _features(audio, filters):
    """30초 소리의 로그 멜 스펙트로그램 (1, 80, 3000)."""
    import numpy as np
    padded = np.zeros(WINDOW, np.float32)
    padded[:len(audio)] = audio[:WINDOW]
    padded = np.pad(padded, 200, mode="reflect")
    window = np.hanning(401)[:-1].astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(padded, 400)[::160][:3000]
    power = np.abs(np.fft.rfft(frames * window, axis=1)).astype(np.float32) ** 2
    mel = np.log10(np.maximum(filters @ power.T, 1e-10))
    mel = (np.maximum(mel, mel.max() - 8) + 4) / 4
    return np.ascontiguousarray(mel[None], np.float32)


def _load():
    global _engine
    if _engine is None:
        if hardware.available_ram_gb() < NEED_GB:
            raise LowMemory
        import ctranslate2
        from tokenizers import Tokenizer
        model = ctranslate2.models.Whisper(str(folder()), device="cpu", compute_type="int8",
                                           intra_threads=max(1, min(4, (os.cpu_count() or 2) - 1)))
        _engine = model, Tokenizer.from_file(folder() / "tokenizer.json").compile(), _mel_filters()
    return _engine


def unload() -> None:
    global _engine
    with _lock:
        _engine = None


def transcribe(audio, language: str | None = None, cancelled=lambda: False, progress=lambda done, total: None) -> tuple[str, list[Segment]]:
    """(언어, 구간들). audio 는 16kHz 한 채널 int16 또는 float32. 소리가 없으면 구간이 비어 있다."""
    import ctranslate2
    import numpy as np
    out: list[Segment] = []
    position = 0
    while position < len(audio) and not cancelled():
        with _lock:  # 창마다 잠가서, 긴 소리를 듣는 중에도 다른 작업이 메모리를 비울 수 있게 한다
            model, tokenizer, filters = _load()
            token = tokenizer.token_to_id
            first_time = token("<|notimestamps|>") + 1
            end = token("<|endoftext|>")
            progress(position, len(audio))
            part = np.asarray(audio[position:position + WINDOW])
            part = part.astype(np.float32) / (32768 if part.dtype == np.int16 else 1)
            if len(part) < RATE // 10:
                break
            if np.sqrt(np.mean(part ** 2)) < 1e-4:  # 완전한 침묵에서는 없는 말을 지어내기 쉽다
                position += WINDOW
                continue
            encoded = model.encode(ctranslate2.StorageView.from_array(_features(part, filters)))
            if language is None:
                scores = dict(model.detect_language(encoded)[0])
                language = max(LANGUAGES, key=lambda x: scores.get(f"<|{x}|>", 0))
            before = []
            if language == "zh":  # 간체로 적게 한다
                hint = tokenizer.encode("以下是普通话的句子。", add_special_tokens=False).ids
                before = [token("<|startofprev|>"), *hint]
            prompt = [*before, token("<|startoftranscript|>"), token(f"<|{language}|>"), token("<|transcribe|>")]
            result = model.generate(encoded, [prompt], beam_size=5, max_length=448, return_scores=True, return_no_speech_prob=True,
                                    suppress_blank=True, suppress_tokens=[-1], max_initial_timestamp_index=50,
                                    repetition_penalty=1.0, no_repeat_ngram_size=0)[0]
            ids, seconds = result.sequences_ids[0], len(part) / RATE
            if result.no_speech_prob > 0.6 and result.scores[0] < -1.0:
                position += WINDOW
                continue
            start, words, last, found = 0.0, [], None, []
            for i in ids:
                if i >= first_time:
                    at = min(seconds, (i - first_time) * 0.02)
                    if words:
                        found.append((start, at, words))
                        words, last = [], at
                    start = at
                elif i < end:
                    words.append(i)
            if words:  # 끝 시각이 없는 말은 창의 끝까지로 본다
                if last is None or len(part) < WINDOW:
                    found.append((start, seconds, words))
                    last = seconds
            offset = position / RATE
            for a, b, x in found:
                text = tokenizer.decode(x, skip_special_tokens=True).replace("\ufffd", "").strip()
                if text and not (len(out) > 1 and out[-1].text == out[-2].text == text):  # 세 번째 되풀이부터는 인식 오류로 본다
                    out.append(Segment(round(offset + a, 2), round(offset + b, 2), text))
            # 잘린 마지막 말은 다음 창에서 처음부터 다시 듣는다
            position += WINDOW if len(part) < WINDOW or not last or last < 1 else int(last * RATE)
    progress(len(audio), len(audio))
    return language or "", out
