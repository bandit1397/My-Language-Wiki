"""뜻이 가까운 글 찾기 (multilingual-e5-small, CPU). 글을 만들어 내지 않고 비교만 한다."""

from __future__ import annotations

import os
import re
import sys
import threading
from pathlib import Path

from ..core import hardware
from ..core.lowmemory import LowMemory

MODEL = "multilingual-e5-small-int8-1"  # 모델이나 글 나누는 방식을 바꾸면 이 이름도 바꾼다
NEED_GB = 0.9  # 측정한 최대 사용량은 약 0.55GB
CHUNK = 350
_engine = None
_lock = threading.Lock()


def folder() -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2] / "dictdata"
    return base / "embedding"


def available() -> bool:
    return (folder() / "model.onnx").exists() and (folder() / "tokenizer.json").exists()


def chunks(text: str) -> list[tuple[int, int]]:
    """문장 경계에서 약 350자씩 나눈 (시작, 길이)."""
    out, start = [], 0
    while start < len(text):
        end = min(len(text), start + CHUNK)
        if end < len(text):
            window = text[start + CHUNK // 2:end]
            cut = max((m.end() for m in re.finditer(r"[.!?。！？]\s*|\n+", window)), default=0) or window.rfind(" ") + 1
            if cut:
                end = start + CHUNK // 2 + cut
        if re.search(r"\w", text[start:end]):
            out.append((start, end - start))
        start = end
    return out


def _load():
    global _engine
    if _engine is None:
        if hardware.available_ram_gb() < NEED_GB:
            raise LowMemory
        import onnxruntime
        from tokenizers import Padding, Tokenizer, Truncation
        onnxruntime.disable_telemetry_events()
        tokenizer = Tokenizer.from_file(folder() / "tokenizer.json")
        tokenizer.truncation = Truncation(320)
        tokenizer.padding = Padding(pad_id=1, pad_token="<pad>")
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) - 1))
        options.enable_cpu_mem_arena = False
        session = onnxruntime.InferenceSession(str(folder() / "model.onnx"), options, providers=["CPUExecutionProvider"])
        _engine = tokenizer.compile(), session
    return _engine


def unload() -> None:
    global _engine
    with _lock:
        _engine = None


def embed(texts: list[str], query: bool = False):
    """길이 1인 벡터들 (numpy, 글 × 384)."""
    import numpy as np
    prefix = "query: " if query else "passage: "
    with _lock:
        tokenizer, session = _load()
        out = []
        for i in range(0, len(texts), 8):
            batch = tokenizer.encode_batch([prefix + x for x in texts[i:i + 8]])
            ids = np.array([b.ids for b in batch], np.int64)
            mask = np.array([b.attention_mask for b in batch], np.int64)
            feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
            hidden = session.run(None, {x.name: feed[x.name] for x in session.get_inputs()})[0]
            vectors = (hidden * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
            out.append(vectors / np.linalg.norm(vectors, axis=1, keepdims=True))
    return np.concatenate(out).astype(np.float32)


def embed_text(text: str) -> list[tuple[int, int, bytes]]:
    import numpy as np
    spans = chunks(text)
    if not spans:
        return []
    vectors = embed([text[s:s + n] for s, n in spans])
    return [(s, n, v.astype(np.float16).tobytes()) for (s, n), v in zip(spans, vectors)]


def nearest(rows: list[tuple], vector, limit: int, skip=lambda kind, ref: False) -> list[tuple[str, int, int, int, float]]:
    """문서마다 가장 가까운 부분 하나씩, 가까운 순서로."""
    import numpy as np
    rows = [r for r in rows if not skip(r[0], r[1])]
    if not rows:
        return []
    matrix = np.frombuffer(b"".join(r[4] for r in rows), np.float16).reshape(len(rows), -1).astype(np.float32)
    scores = matrix @ np.asarray(vector, np.float32)
    best: dict[tuple[str, int], tuple] = {}
    for i in np.argsort(-scores):
        kind, ref, start, length, _ = rows[i]
        if (kind, ref) not in best:
            best[kind, ref] = (kind, ref, start, length, float(scores[i]))
            if len(best) >= limit:
                break
    return list(best.values())
