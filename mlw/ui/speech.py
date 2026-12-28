"""소리 재생, 녹음, 음성 인식. 소리 만들기와 인식은 작업 스레드에서 하고 재생은 화면 스레드에서 이어 준다."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from ..core import applog, hardware, sealed
from ..core.lowmemory import LowMemory
from ..speech import decode, recognize, sound, voice
from ..wiki import semantic

IDLE_UNLOAD = 120_000
LOW = "메모리가 부족해 음성 기능을 실행하지 않았습니다. 다른 프로그램을 끄고 다시 해 주세요."
MISSING = "음성 파일이 없는 배포본이라 소리를 낼 수 없습니다."


@dataclass(frozen=True)
class Item:
    text: str
    language: str
    reading: str = ""
    clip: tuple[str, float, float] | None = None  # 음성 자료의 (파일, 시작, 끝)


class _Signals(QObject):
    done = Signal(object, object, str)


class _Task(QRunnable):
    def __init__(self, tag, work, signals):
        super().__init__()
        self.tag, self.work, self.signals = tag, work, signals

    def run(self) -> None:
        try:
            self.signals.done.emit(self.tag, self.work(), "")
        except LowMemory:
            self.signals.done.emit(self.tag, None, LOW)
        except sound.SoundError as exc:
            self.signals.done.emit(self.tag, None, str(exc))
        except Exception as exc:
            applog.log_exception(exc)
            self.signals.done.emit(self.tag, None, "음성을 처리하는 중 오류가 났습니다.")


class Speaker(QObject):
    started = Signal(int)  # 지금 나오는 문장의 번호
    stopped = Signal(bool)  # 재생이 끝남 (끝까지 들었는지)
    message = Signal(str)
    heard = Signal(object, object, str)  # 표시, 인식한 글 또는 None, 안내

    def __init__(self, db, words, parent=None):
        super().__init__(parent)
        self.db, self.words, self.background = db, words, None
        self.player, self.recorder = sound.Player(), sound.Recorder()
        self.items: list[Item] = []
        self.ticket = self.index = self.round = 0
        self.speed, self.gap, self.repeat, self.loop = 1.0, 0, 1, False
        self.ready: dict[int, tuple] = {}  # 번호 → (소리, 비율)
        self.wanted: set[int] = set()
        self.active = self.waiting = self.playing = self.closed = False
        self.clip: tuple[str, object] | None = None  # 마지막으로 연 음성 자료
        self.signals = _Signals(self)
        self.signals.done.connect(self._done)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.poll, self.next_timer, self.idle = QTimer(self), QTimer(self), QTimer(self)
        self.poll.setInterval(30)
        self.poll.timeout.connect(self._poll)
        for timer, action in ((self.next_timer, self._play_current), (self.idle, self._unload)):
            timer.setSingleShot(True)
            timer.timeout.connect(action)

    # ---- 재생 ---------------------------------------------------------
    def play(self, items: list[Item], speed: float = 1.0, gap: float = 0, repeat: int = 1, loop: bool = False) -> bool:
        self.stop()
        items = [x for x in items if x.text.strip() or x.clip]
        if not items or self.closed:
            return False
        if any(not x.clip for x in items) and not voice.available():
            self.message.emit(MISSING)
            return False
        self.items, self.speed, self.gap, self.repeat, self.loop = items, speed, int(gap * 1000), repeat, loop
        self.index = self.round = 0
        self.active = True
        self._play_current()
        return True

    def play_audio(self, audio, rate: int) -> bool:
        """이미 있는 소리(내 녹음)를 튼다."""
        self.stop()
        if not len(audio):
            return False
        self.items, self.speed, self.gap, self.repeat, self.loop = [Item("", "")], 1.0, 0, 1, False
        self.index = self.round = 0
        self.ready, self.active = {0: (audio, rate)}, True
        self._play_current()
        return self.active

    def stop(self) -> None:
        self.ticket += 1  # 만드는 중이던 소리는 버린다
        self.poll.stop()
        self.next_timer.stop()
        self.player.stop()
        self.ready, self.wanted, self.waiting, self.playing = {}, set(), False, False
        if self.active:
            self.active = False
            self.stopped.emit(False)
        self.idle.start(IDLE_UNLOAD)

    def pause(self) -> bool:
        """잠깐 멈추거나 이어서 듣는다. 지금 멈춰 있는지 돌려준다."""
        self.player.paused = self.active and not self.player.paused
        return self.player.paused

    def _prepare(self, index: int) -> None:
        if index >= len(self.items) or index in self.ready or index in self.wanted:
            return
        self.wanted.add(index)
        item, speed = self.items[index], self.speed
        self.pool.start(_Task(("sound", self.ticket, index), self._maker(item, speed), self.signals))

    def _maker(self, item: Item, speed: float):
        name = self.db.settings().get(f"voice_{item.language}", "")
        if self.background is None:
            self.background = self.words.clone()

        def work():
            if item.clip:
                path, start, end = item.clip
                if self.clip is None or self.clip[0] != path:
                    self.clip = None
                    with sealed.opened(Path(path)) as readable:
                        self.clip = path, decode.read(readable)
                rate, guessed = decode.RATE, []
                audio = self.clip[1][int(start * rate):int(end * rate)]
            else:
                rate = voice.RATE
                audio, guessed = voice.synthesize(item.text, item.language, name, item.reading, self.background)
            return sound.stretch(audio, speed, rate), rate, guessed
        return work

    def _play_current(self) -> None:
        if not self.active:
            return
        if self.index not in self.ready:
            self.waiting = True
            self._prepare(self.index)
            return
        self.waiting = False
        audio, rate = self.ready[self.index]
        self.started.emit(self.index)
        if not self.active:
            return
        if len(audio):
            paused = self.player.paused
            try:
                self.player.play(audio, rate)
            except sound.SoundError as exc:
                self.stop()
                self.message.emit(str(exc))
                return
            self.player.paused = paused
        self.playing = True
        self.poll.start()
        self._prepare(self.index + 1)

    def _poll(self) -> None:
        if not self.playing or not self.player.finished:
            return
        self.poll.stop()
        self.playing = False
        self.round += 1
        if self.round >= self.repeat:
            self.round = 0
            self.ready.pop(self.index - 1, None)
            self.index += 1
            if self.index >= len(self.items):
                if not self.loop:
                    self.active = False
                    self.player.stop()
                    self.idle.start(IDLE_UNLOAD)
                    self.stopped.emit(True)
                    return
                self.index = 0
        self.next_timer.start(max(self.gap, 30))

    def _done(self, tag, result, error: str) -> None:
        if self.closed:
            return
        if tag[0] == "heard":
            self.idle.start(IDLE_UNLOAD)
            self.heard.emit(tag[1], result, error)
        elif tag[0] == "saved":
            self.message.emit(error or "WAV 파일로 저장했습니다.")
        elif tag[1] == self.ticket:
            self.wanted.discard(tag[2])
            if result is None:
                if tag[2] == self.index or self.waiting:
                    self.stop()
                    self.message.emit(error)
                return
            audio, rate, guessed = result
            self.ready[tag[2]] = audio, rate
            if guessed:
                self.message.emit("사전에 없어 추측해 읽은 단어: " + ", ".join(guessed[:5]))
            if self.waiting and tag[2] == self.index:
                self._play_current()

    # ---- 저장과 인식 ----------------------------------------------------
    def save(self, items: list[Item], path: str, speed: float, gap: float) -> bool:
        if any(not x.clip for x in items) and not voice.available():
            self.message.emit(MISSING)
            return False
        makers = [self._maker(x, speed) for x in items]

        def work():
            import numpy as np
            out = []
            for make in makers:
                if self.closed:
                    raise sound.SoundError("저장을 그만두었습니다.")
                audio, rate, _ = make()
                if rate != voice.RATE:
                    audio = sound.resample(audio, rate, voice.RATE).astype(np.int16)
                out += [audio, np.zeros(int(max(gap, 0.4) * voice.RATE), np.int16)]
            try:
                sound.save_wav(path, np.concatenate(out), voice.RATE)
            except OSError:
                raise sound.SoundError("파일을 저장하지 못했습니다. 다른 위치에 저장해 보세요.") from None
            return True
        self.message.emit("음성 파일을 만드는 중입니다. 그동안 다른 화면을 써도 됩니다.")
        self.pool.start(_Task(("saved",), work, self.signals))
        return True

    def recognize(self, tag, audio, language: str) -> None:
        def work():
            if hardware.available_ram_gb() < recognize.NEED_GB + 0.3:
                voice.unload()
                semantic.unload()
            _, segments = recognize.transcribe(audio, language, lambda: self.closed)
            return " ".join(s.text for s in segments)
        self.idle.stop()
        self.pool.start(_Task(("heard", tag), work, self.signals), 1)

    def _unload(self) -> None:
        self.clip = None
        self.pool.start(voice.unload)
        self.pool.start(recognize.unload)

    def shutdown(self) -> None:
        self.stop()
        self.closed = True
        self.idle.stop()
        self.recorder.stop()
        self.pool.clear()
        self.pool.waitForDone(30_000)
        if self.background is not None:
            self.background.close()
            self.background = None
