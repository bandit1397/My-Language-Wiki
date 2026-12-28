"""소리 다루기: 속도 조절, 표본 비율 바꾸기, WAV 저장, 재생, 녹음."""

from __future__ import annotations

import wave
from pathlib import Path


class SoundError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 안내."""


def stretch(audio, speed: float, rate: int):
    """높낮이를 바꾸지 않고 빠르기만 바꾼다 (WSOLA). audio 는 int16 한 채널."""
    import numpy as np
    if abs(speed - 1) < 0.01 or len(audio) < rate // 10:
        return audio
    size, hop, search = rate // 25 // 2 * 2, rate // 50, rate // 100
    window = np.hanning(size + 1)[:-1].astype(np.float32)
    source = np.concatenate([audio.astype(np.float32), np.zeros(size + 2 * search + hop, np.float32)])
    count = int(len(audio) / speed / hop)
    out, weight = np.zeros(count * hop + size, np.float32), np.zeros(count * hop + size, np.float32)
    previous = 0
    for i in range(count):
        center = int(i * hop * speed)
        if i:  # 앞 조각이 자연스럽게 이어질 자리와 가장 비슷한 곳을 찾는다
            target = source[previous + hop:previous + hop + size]
            low = max(0, center - search)
            area = source[low:low + size + 2 * search]
            if len(target) < size or len(area) < size:
                break
            scores = np.correlate(area, target, "valid")
            energy = np.convolve(area ** 2, np.ones(size, np.float32), "valid")
            center = low + int(np.argmax(scores / np.sqrt(energy + 1e3)))
        out[i * hop:i * hop + size] += source[center:center + size] * window
        weight[i * hop:i * hop + size] += window
        previous = center
    return np.clip(out / np.maximum(weight, 0.1), -32768, 32767)[:int(len(audio) / speed)].astype(np.int16)


def resample(audio, rate: int, target: int):
    """한 채널 소리의 표본 비율을 바꾼다. float32 를 돌려준다."""
    import numpy as np
    audio = np.asarray(audio, np.float32)
    if rate == target or not len(audio):
        return audio
    if target < rate:  # 새 비율로 나타낼 수 없는 높은 소리를 먼저 걸러 낸다
        cutoff, taps = 0.46 * target / rate, 63
        n = np.arange(taps) - taps // 2
        kernel = (2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(taps)).astype(np.float32)
        audio = np.convolve(audio, kernel / kernel.sum(), "same")
    positions = np.arange(int(len(audio) * target / rate)) * (rate / target)
    return np.interp(positions, np.arange(len(audio)), audio).astype(np.float32)


def save_wav(path: Path | str, audio, rate: int) -> None:
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(audio.astype("<i2").tobytes())


def _error(action: str) -> SoundError:
    return SoundError("소리를 낼 수 없습니다. 스피커나 이어폰이 연결되어 있는지 확인해 주세요." if action == "play" else
                      "녹음할 수 없습니다. 마이크가 연결되어 있는지, Windows 설정의 '개인 정보 > 마이크'에서 데스크톱 앱의 사용이 허용되어 있는지 확인해 주세요.")


class Player:
    """소리 하나를 튼다. finished 를 가끔 확인해서 다음 소리로 넘어간다."""

    def __init__(self):
        self.stream = None
        self.audio, self.position, self.paused = None, 0, False

    def play(self, audio, rate: int) -> None:
        import sounddevice
        self.stop()
        self.audio, self.position, self.paused = audio, 0, False

        def fill(out, frames, _time, _status) -> None:
            part = self.audio[self.position:self.position + frames] if not self.paused else ()
            out[:len(part), 0] = part
            out[len(part):] = 0
            self.position += len(part)
        try:
            self.stream = sounddevice.OutputStream(samplerate=rate, channels=1, dtype="int16", callback=fill, latency="high")
            self.stream.start()
        except (sounddevice.PortAudioError, ValueError, OSError):
            self.stop()
            raise _error("play") from None

    @property
    def finished(self) -> bool:
        return self.stream is None or self.position >= len(self.audio)

    def stop(self) -> None:
        stream, self.stream = self.stream, None
        if stream is not None:
            stream.close(ignore_errors=True)


class Recorder:
    """마이크 녹음 (16kHz 한 채널). start 를 부른 동안에만 마이크를 쓴다."""

    RATE = 16000

    def __init__(self):
        self.stream, self.blocks, self.level, self.file = None, [], 0.0, None

    def start(self, path: Path | None = None) -> None:
        """path 를 주면 메모리에 쌓지 않고 파일에 바로 쓴다 (긴 녹음)."""
        import numpy as np
        import sounddevice
        self.stop()
        self.blocks, self.level, self.frames = [], 0.0, 0
        if path is not None:
            self.file = wave.open(str(path), "wb")
            self.file.setnchannels(1)
            self.file.setsampwidth(2)
            self.file.setframerate(self.RATE)

        def take(data, frames, _time, _status) -> None:
            block = data[:, 0].copy()
            self.level = float(np.abs(block).max()) / 32768 if frames else 0.0
            self.frames += frames
            if self.file is not None:
                self.file.writeframes(block.astype("<i2").tobytes())
            else:
                self.blocks.append(block)
        try:
            self.stream = sounddevice.InputStream(samplerate=self.RATE, channels=1, dtype="int16", callback=take)
            self.stream.start()
        except (sounddevice.PortAudioError, ValueError, OSError):
            self.stop()
            raise _error("record") from None

    @property
    def seconds(self) -> float:
        return getattr(self, "frames", 0) / self.RATE

    def stop(self):
        """녹음한 소리 (int16)."""
        import numpy as np
        stream, self.stream = self.stream, None
        if stream is not None:
            stream.close(ignore_errors=True)
        file, self.file = self.file, None
        if file is not None:
            file.close()
        blocks, self.blocks = self.blocks, []
        return np.concatenate(blocks) if blocks else np.zeros(0, np.int16)
