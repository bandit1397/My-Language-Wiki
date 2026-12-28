"""글을 읽는 소리를 만든다 (Kokoro-82M, ONNX, CPU). 기계가 만든 소리이다."""

from __future__ import annotations

import json
import os
import re
import sys
import threading
from collections import OrderedDict
from pathlib import Path

from ..core import hardware
from ..core.lowmemory import LowMemory

RATE = 24000
NEED_GB = 1.1  # 측정한 최대 사용량은 글 분석을 포함해 약 0.75GB
MODEL = "model.onnx"
VOICES = {
    "en": (("af_heart", "여성 (미국)"), ("am_michael", "남성 (미국)")),
    "ja": (("jf_alpha", "여성"), ("jm_kumo", "남성")),
    "zh": (("zf_xiaoxiao", "여성"), ("zm_yunxi", "남성")),
}
MAX_TOKENS = 380  # 모델의 한도는 510. 너무 길면 끝이 빨라지거나 뭉개진다
_CACHE_BYTES = 40_000_000
_engine = None
_cache: OrderedDict = OrderedDict()
_lock = threading.Lock()


def folder() -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2] / "dictdata"
    return base / "voice"


def available() -> bool:
    return all((folder() / name).exists() for name in (MODEL, "tokenizer.json", "english.json",
                                                      *(f"{v}.bin" for vs in VOICES.values() for v, _ in vs)))


def _load():
    global _engine
    if _engine is None:
        if hardware.available_ram_gb() < NEED_GB:
            raise LowMemory
        import onnxruntime
        onnxruntime.disable_telemetry_events()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) - 1))
        options.enable_cpu_mem_arena = False
        vocab = json.loads((folder() / "tokenizer.json").read_text(encoding="utf-8"))["model"]["vocab"]
        _engine = onnxruntime.InferenceSession(str(folder() / MODEL), options, providers=["CPUExecutionProvider"]), vocab
    return _engine


def unload() -> None:
    global _engine
    with _lock:
        _engine = None


def pieces(sounds: str) -> list[str]:
    """긴 발음 기호를 쉼표나 띄어쓰기에서 나눈다."""
    out = []
    while len(sounds) > MAX_TOKENS:
        window = sounds[:MAX_TOKENS]
        cut = max((m.end() for m in re.finditer(r"[,.;:!?—] ?", window)), default=0)
        if cut < MAX_TOKENS // 3:
            cut = window.rfind(" ") + 1 or MAX_TOKENS
        out.append(sounds[:cut].strip())
        sounds = sounds[cut:]
    return [*out, sounds.strip()] if sounds.strip() else out


def synthesize(text: str, language: str, name: str = "", reading: str = "", words=None):
    """(24kHz int16 소리, 추측해 읽은 단어들). 읽을 것이 없으면 길이가 0이다."""
    import numpy as np

    from .g2p import phonemes
    names = [v for v, _ in VOICES[language]]
    name = name if name in names else names[0]
    key = (text, language, name, reading)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
        sounds, guessed = phonemes(text, language, reading, words)
        out = []
        for part in pieces(sounds):
            session, vocab = _load()
            ids = [vocab[c] for c in part if c in vocab]
            if not any(c.isalpha() for c in part) or not ids:
                continue
            style = np.fromfile(folder() / f"{name}.bin", np.float32).reshape(-1, 1, 256)[min(len(ids), 509)]
            audio = session.run(None, {"input_ids": np.array([[0, *ids, 0]], np.int64), "style": style,
                                       "speed": np.ones(1, np.float32)})[0].ravel()
            if not np.isfinite(audio).all():
                raise ValueError("audio")  # 무음을 정상인 것처럼 돌려주지 않는다
            out.append((np.clip(audio, -1, 1) * 32767).astype(np.int16))
        result = (np.concatenate(out) if out else np.zeros(0, np.int16)), guessed
        _cache[key] = result
        while sum(a.nbytes for a, _ in _cache.values()) > _CACHE_BYTES and len(_cache) > 1:
            _cache.popitem(last=False)
        return result
