"""로컬 AI 작업을 화면 밖 스레드에서 하나씩 실행한다."""

from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from ..core import applog, llm, ollama
from ..speech import recognize, voice
from ..wiki import semantic
from .theme import clamp

OFF = "로컬 AI가 꺼져 있거나 모델이 없습니다. 환경설정의 '로컬 AI'를 확인해 주세요."


class _Signals(QObject):
    done = Signal(object, object, str)  # 표시, 결과 또는 None, 안내


class _Task(QRunnable):
    def __init__(self, tag, work, signals):
        super().__init__()
        self.tag, self.work, self.signals = tag, work, signals

    def run(self) -> None:
        try:
            self.signals.done.emit(self.tag, self.work(), "")
        except llm.ExplainError as exc:
            self.signals.done.emit(self.tag, None, str(exc))
        except Exception as exc:
            applog.log_exception(exc)
            self.signals.done.emit(self.tag, None, "AI 작업 중 오류가 났습니다.")


class AiRunner(QObject):
    done = Signal(object, object, str)
    changed = Signal()

    def __init__(self, db, finder, parent=None):
        super().__init__(parent)
        self.db, self.finder = db, finder
        self.status = ollama.OllamaStatus(False)
        self.jobs: dict[object, llm.LocalAI] = {}
        self.closed = False
        self.signals = _Signals(self)
        self.signals.done.connect(self._done)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)

    @property
    def usable(self) -> bool:
        return self.status.running and bool(self.status.models)

    def set_status(self, status: ollama.OllamaStatus) -> None:
        self.status = status
        self.changed.emit()

    def start(self, tag, work) -> bool:
        """work(ai) 를 실행한다. 같은 tag 가 실행 중이거나 AI 를 쓸 수 없으면 False."""
        if self.closed or not self.usable or tag in self.jobs:
            return False
        settings = self.db.settings()
        ai = llm.LocalAI(clamp(settings.get("ollama_port"), 1024, 65535, ollama.DEFAULT_PORT),
                         llm.choose_model(self.status.models, settings.get("ai_model", "")))
        self.jobs[tag] = ai
        self.finder.pause()

        def run():
            voice.unload()
            recognize.unload()
            semantic.unload()  # 의미 검색 모델이 쓰던 메모리를 비운다. 기다릴 수 있어 화면 스레드에서 하지 않는다
            return work(ai)
        self.pool.start(_Task(tag, run, self.signals))
        self.changed.emit()
        return True

    def cancel(self, tag) -> None:
        if tag in self.jobs:
            self.jobs[tag].cancel()

    def _done(self, tag, result, error: str) -> None:
        self.jobs.pop(tag, None)
        if not self.closed:
            if not self.jobs:
                self.finder.resume()
            self.done.emit(tag, result, error)
            self.changed.emit()

    def shutdown(self) -> None:
        self.closed = True
        for ai in self.jobs.values():
            ai.cancel()
        self.pool.waitForDone(5_000)
