"""음성·동영상 파일에서 소리를 꺼낸다 (Windows 에 들어 있는 Media Foundation 사용).

파일을 직접 열어 넘기므로 재생 목록처럼 다른 주소를 부르는 형식은 읽지 않는다.
"""

from __future__ import annotations

import ctypes
import wave
from ctypes import POINTER, byref, c_long, c_longlong, c_ulong, c_void_p, c_wchar_p
from pathlib import Path
from uuid import UUID

from .sound import SoundError, resample

RATE = 16000
MAX_SECONDS = 3 * 3600
SUFFIXES = (".mp3", ".wav", ".m4a", ".aac", ".wma", ".flac", ".mp4", ".m4v", ".mov", ".wmv", ".avi")
_AUDIO_STREAM = 0xFFFFFFFD
_ALL_STREAMS = 0xFFFFFFFE


def _guid(text: str):
    return (ctypes.c_ubyte * 16)(*UUID(text).bytes_le)


_MAJOR, _SUBTYPE = _guid("48eba18e-f8c9-4687-bf11-0a74c9f96a8f"), _guid("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
_AUDIO, _PCM = _guid("73647561-0000-0010-8000-00aa00389b71"), _guid("00000001-0000-0010-8000-00aa00389b71")
_RATE, _CHANNELS = _guid("5faeeae7-0290-4c31-9e8a-c534f68d9dba"), _guid("37e48bf5-645e-4c5b-89de-ada9e29b696a")
_BITS = _guid("f2deb57f-40fa-4764-aa33-ed4f2d1ff669")


def _call(pointer: c_void_p, index: int, *args) -> None:
    """COM 객체의 index 번째 함수를 부른다."""
    table = ctypes.cast(pointer, POINTER(POINTER(c_void_p))).contents
    kinds = [type(a) if not hasattr(a, "_obj") else c_void_p for a in args]
    result = ctypes.WINFUNCTYPE(c_long, c_void_p, *kinds)(table[index])(pointer, *args)
    if result < 0:
        raise OSError(result)


def _release(*pointers) -> None:
    for p in pointers:
        if p:
            table = ctypes.cast(p, POINTER(POINTER(c_void_p))).contents
            ctypes.WINFUNCTYPE(c_ulong, c_void_p)(table[2])(p)


def _check(result: int) -> None:
    if ctypes.c_long(result).value < 0:
        raise OSError(result)


def _media_foundation(path: Path, cancelled):
    import numpy as np
    platform, reader_dll, ole = ctypes.WinDLL("mfplat"), ctypes.WinDLL("mfreadwrite"), ctypes.WinDLL("ole32")
    initialized = ole.CoInitializeEx(None, 0) >= 0
    stream, reader, wanted, actual = c_void_p(), c_void_p(), c_void_p(), c_void_p()
    out, waiting, total = [], [], 0
    started = False
    try:
        _check(platform.MFStartup(0x00020070, 0))
        started = True
        _check(platform.MFCreateFile(1, 0, 0, c_wchar_p(str(path)), byref(stream)))
        _check(reader_dll.MFCreateSourceReaderFromByteStream(stream, None, byref(reader)))
        _call(reader, 4, c_ulong(_ALL_STREAMS), c_long(0))
        _call(reader, 4, c_ulong(_AUDIO_STREAM), c_long(1))
        _check(platform.MFCreateMediaType(byref(wanted)))
        for key, value in ((_MAJOR, _AUDIO), (_SUBTYPE, _PCM)):
            _call(wanted, 24, byref(key), byref(value))
        _call(wanted, 21, byref(_BITS), c_ulong(16))
        _call(reader, 7, c_ulong(_AUDIO_STREAM), c_void_p(), wanted)
        rate = channels = 0

        def flush(everything: bool) -> None:
            nonlocal waiting
            if not waiting:
                return
            data = np.concatenate(waiting)
            size = len(data) if everything else len(data) // (30 * rate * channels) * (30 * rate * channels)
            if size:
                mono = data[:size // channels * channels].reshape(-1, channels).astype(np.float32).mean(axis=1)
                out.append(np.clip(resample(mono, rate, RATE), -32768, 32767).astype(np.int16))
            waiting = [data[size:]]
        while True:
            if cancelled():
                raise InterruptedError
            index, flags, at, sample, buffer = c_ulong(), c_ulong(), c_longlong(), c_void_p(), c_void_p()
            _call(reader, 9, c_ulong(_AUDIO_STREAM), c_ulong(0), byref(index), byref(flags), byref(at), byref(sample))
            if flags.value & 0x20 or not rate:  # 형식이 정해졌거나 바뀌었다
                if rate:
                    flush(True)
                    waiting = []
                _release(actual)
                actual = c_void_p()
                _call(reader, 6, c_ulong(_AUDIO_STREAM), byref(actual))
                r, n = c_ulong(), c_ulong()
                _call(actual, 7, byref(_RATE), byref(r))
                _call(actual, 7, byref(_CHANNELS), byref(n))
                rate, channels = r.value, n.value
                if not 4000 <= rate <= 400_000 or not 1 <= channels <= 16:
                    raise OSError("format")
            if sample:
                try:
                    _call(sample, 41, byref(buffer))
                    data, length = c_void_p(), c_ulong()
                    _call(buffer, 3, byref(data), None_pointer, byref(length))
                    waiting.append(np.frombuffer(ctypes.string_at(data, length.value // 2 * 2), "<i2"))
                    total += len(waiting[-1]) / rate / channels
                    _call(buffer, 4)
                finally:
                    _release(buffer, sample)
                if total > MAX_SECONDS:
                    raise SoundError("소리가 너무 깁니다. 3시간까지 읽을 수 있으니 나누어 등록해 주세요.")
                if sum(map(len, waiting)) >= 30 * rate * channels:
                    flush(False)
            if flags.value & 3:  # 끝 또는 오류
                if flags.value & 1:
                    raise OSError("stream")
                break
        flush(True)
        return np.concatenate(out) if out else np.zeros(0, np.int16)
    finally:
        _release(actual, wanted, reader, stream)
        if started:
            platform.MFShutdown()
        if initialized:
            ole.CoUninitialize()


None_pointer = c_void_p()


def _wav(path: Path):
    import numpy as np
    with wave.open(str(path), "rb") as f:
        if f.getsampwidth() != 2:
            raise wave.Error
        if f.getnframes() > MAX_SECONDS * f.getframerate():
            raise SoundError("소리가 너무 깁니다. 3시간까지 읽을 수 있으니 나누어 등록해 주세요.")
        rate, channels, out = f.getframerate(), f.getnchannels(), []
        while data := f.readframes(30 * rate):
            block = np.frombuffer(data[:len(data) // (2 * channels) * 2 * channels], "<i2").reshape(-1, channels)
            out.append(np.clip(resample(block.astype(np.float32).mean(axis=1), rate, RATE), -32768, 32767).astype(np.int16))
    return np.concatenate(out) if out else np.zeros(0, np.int16)


def read(path: Path, cancelled=lambda: False):
    """16kHz 한 채널 int16. 그만두면 InterruptedError, 읽지 못하면 SoundError."""
    if path.suffix.lower() == ".wav":
        try:
            return _wav(path)
        except (wave.Error, EOFError):
            pass  # 압축된 WAV 는 Windows 의 기능으로 읽는다
    try:
        return _media_foundation(path, cancelled)
    except InterruptedError:
        raise
    except (OSError, AttributeError):
        raise SoundError("소리를 꺼내지 못했습니다. 파일이 손상되었거나, 소리가 없거나, 이 Windows에서 읽을 수 없는 형식입니다.") from None
