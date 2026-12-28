"""CTranslate2 의 Whisper 모델 파일을 8비트로 줄인다 (용량 절반, 올릴 때 메모리도 줄어든다).

행마다 가장 큰 값을 127 로 맞춘다. CTranslate2 가 int8 로 변환할 때와 같은 방식이다.
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

_TYPES = {0: np.float32, 1: np.int8, 2: np.int16, 3: np.int32, 4: np.float16}


def convert(source: Path, target: Path) -> None:
    data, at = source.read_bytes(), 0

    def take(form: str):
        nonlocal at
        value = struct.unpack_from("<" + form, data, at)[0]
        at += struct.calcsize("<" + form)
        return value

    def string() -> bytes:
        nonlocal at
        size = take("H")
        at += size
        return data[at - size:at]

    def packed(text: bytes) -> bytes:
        return struct.pack("<H", len(text)) + text
    version, name, revision = take("I"), string(), take("I")
    if version != 6:
        raise ValueError("알 수 없는 모델 형식입니다")
    out = []

    def add(key: bytes, value: np.ndarray, kind: int) -> None:
        out.append(packed(key) + struct.pack("<B", value.ndim) + b"".join(struct.pack("<I", n) for n in value.shape)
                   + struct.pack("<BI", kind, value.nbytes) + value.tobytes())
    for _ in range(take("I")):
        key = string()
        shape = [take("I") for _ in range(take("B"))]
        kind, size = take("B"), take("I")
        value = np.frombuffer(data, _TYPES[kind], size // _TYPES[kind]().nbytes, at).reshape(shape)
        at += size
        if value.ndim == 2 and key.endswith(b"/weight\0") and kind in (0, 4):
            full = value.astype(np.float32)
            peak = np.abs(full).max(axis=1)
            scale = np.where(peak == 0, 1, 127 / np.where(peak == 0, 1, peak)).astype(np.float32)
            add(key, np.rint(full * scale[:, None]).astype(np.int8), 1)
            add(key[:-1] + b"_scale\0", scale, 0)
        else:
            add(key, value, kind)
    aliases = [(string(), string()) for _ in range(take("I"))]
    if at != len(data):
        raise ValueError("모델 파일을 끝까지 읽지 못했습니다")
    names = {a.rstrip(b"\0") for a, _ in aliases}
    extra = [(a[:-1] + b"_scale\0", b[:-1] + b"_scale\0") for a, b in aliases
             if a.endswith(b"/weight\0") and a[:-1] + b"_scale" not in names]
    aliases += extra
    target.write_bytes(struct.pack("<I", version) + packed(name) + struct.pack("<II", revision, len(out)) + b"".join(out)
                       + struct.pack("<I", len(aliases)) + b"".join(packed(a) + packed(b) for a, b in aliases))
