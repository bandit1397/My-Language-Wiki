"""뜻으로 찾기. 벡터 만들기와 질문 처리는 작업 스레드에서, 저장은 화면 스레드에서 한다."""

from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from ..core import applog
from ..wiki import compare, semantic

IDLE_UNLOAD = 120_000


class _Signals(QObject):
    embedded = Signal(object, object)  # 원본 행, 벡터들
    queried = Signal(int, object)  # 번호, 벡터 또는 None
    failed = Signal(bool)  # 메모리 부족인지
    computed = Signal(object)
    interrupted = Signal()


class _EmbedTask(QRunnable):
    def __init__(self, rows, owner):
        super().__init__()
        self.rows, self.owner, self.signals = rows, owner, owner.signals

    def run(self) -> None:
        try:
            for row in self.rows:
                if self.owner.closed:
                    return
                if self.owner.paused:
                    self.signals.interrupted.emit()
                    return
                self.signals.embedded.emit(row, semantic.embed_text(row["text"]))
        except semantic.LowMemory:
            self.signals.failed.emit(True)
        except Exception as exc:
            applog.log_exception(exc)
            self.signals.failed.emit(False)


class _QueryTask(QRunnable):
    def __init__(self, number, text, signals):
        super().__init__()
        self.number, self.text, self.signals = number, text, signals

    def run(self) -> None:
        try:
            self.signals.queried.emit(self.number, semantic.embed([self.text], query=True)[0])
        except semantic.LowMemory:
            self.signals.queried.emit(self.number, None)
        except Exception as exc:
            applog.log_exception(exc)
            self.signals.queried.emit(self.number, None)


class _CallTask(QRunnable):
    """오래 걸리는 계산을 화면 스레드 밖에서 한다."""

    def __init__(self, work, signals):
        super().__init__()
        self.work, self.signals = work, signals

    def run(self) -> None:
        try:
            self.signals.computed.emit(self.work())
        except Exception as exc:
            applog.log_exception(exc)
            self.signals.computed.emit(None)


class Finder(QObject):
    progress = Signal()
    compared = Signal(object)  # compare.report 의 결과 또는 None
    found = Signal(int, object)  # 번호, 가까운 부분들 또는 None

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db, self.vectors = db, db.vectors
        self.available = semantic.available()
        self.closed = self.stopped = self.paused = False
        self.waiting = 0
        self.number = 0
        self.note = ""
        self.signals = _Signals(self)
        self.signals.embedded.connect(self._embedded)
        self.signals.queried.connect(self._queried)
        self.signals.failed.connect(self._failed)
        self.signals.interrupted.connect(self._interrupted)
        self.signals.computed.connect(lambda result: self.closed or self.compared.emit(result))
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.start_timer, self.unload_timer = QTimer(self), QTimer(self)
        for timer, action in ((self.start_timer, self._work), (self.unload_timer, self._unload)):
            timer.setSingleShot(True)
            timer.timeout.connect(action)
        if self.available:
            self.vectors.use_model(semantic.MODEL)

    def update_later(self, delay: int = 1500) -> None:
        """문서나 자료가 바뀐 뒤 부른다. 잠시 모았다가 처리한다."""
        if self.available and not self.closed and not self.paused:
            self.stopped = False
            self.start_timer.start(delay)

    def _work(self) -> None:
        if self.closed or self.stopped or self.paused or self.waiting:
            return
        rows = self.vectors.pending(8)
        if rows:
            self.waiting = len(rows)
            self.pool.start(_EmbedTask(rows, self))
        else:
            self.unload_timer.start(IDLE_UNLOAD)
        self.progress.emit()

    def _embedded(self, row, chunks) -> None:
        if self.closed:
            return
        self.note = ""
        self.vectors.store(row["kind"], row["id"], row["text"], chunks)
        self.waiting -= 1
        if not self.waiting:
            self._work()

    def _failed(self, low_memory: bool) -> None:
        self.waiting = 0
        self.stopped = True
        self.note = "메모리가 부족해 뜻으로 찾기 준비를 멈췄습니다." if low_memory else "뜻으로 찾기를 준비하지 못했습니다."
        self.progress.emit()

    def compare(self) -> None:
        pages = self.db.wiki.for_compare()
        self.pool.start(_CallTask(lambda: compare.report(pages), self.signals), 1)

    def query(self, text: str) -> int:
        self.number += 1
        if self.available:
            self.unload_timer.stop()
            self.pool.start(_QueryTask(self.number, text, self.signals), 1)  # 벡터 만들기보다 먼저
        return self.number

    def _queried(self, number: int, vector) -> None:
        if self.closed:
            return
        self.unload_timer.start(IDLE_UNLOAD)
        self.found.emit(number, None if vector is None else self.near(vector, 12))

    def near(self, vector, limit: int, exclude: int = 0, pages_only: bool = False) -> list[tuple]:
        # 한자 문서는 내용이 모두 비슷해 뜻으로 비교하면 엉뚱하게 자주 나온다
        hidden = {p["id"] for p in self.db.wiki.listing("hanja")} | {exclude}
        return semantic.nearest(self.vectors.all(), vector, limit,
                                lambda kind, ref: ref in hidden if kind == "page" else pages_only)

    def related(self, page_id: int, limit: int = 5) -> list[dict]:
        """저장된 벡터만 쓰므로 모델을 올리지 않는다."""
        import numpy as np
        mine = [r for r in self.vectors.all() if r[0] == "page" and r[1] == page_id]
        if not mine:
            return []
        vector = np.mean([np.frombuffer(r[4], np.float16).astype(np.float32) for r in mine], axis=0)
        near = self.near(vector / np.linalg.norm(vector), limit, page_id, pages_only=True)
        return [p for kind, ref, *_ in near if (p := self.db.wiki.get(ref))]

    def pause(self) -> None:
        """AI 가 일하는 동안 벡터 만들기를 멈춘다. 모델은 AI 작업 스레드가 semantic.unload 로 내린다."""
        self.paused = True

    def resume(self) -> None:
        self.paused = False
        self.update_later()

    def _interrupted(self) -> None:
        self.waiting = 0
        self.progress.emit()

    def _unload(self) -> None:
        if not self.waiting:
            self.pool.start(semantic.unload)

    def shutdown(self) -> None:
        self.closed = True
        self.start_timer.stop()
        self.unload_timer.stop()
        self.pool.clear()
        self.pool.waitForDone(20_000)
        semantic.unload()
