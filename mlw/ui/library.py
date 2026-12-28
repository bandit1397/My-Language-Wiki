"""등록 대기열. 한 번에 한 자료씩 작업 스레드에서 처리하고, 결과는 화면 스레드에서 저장한다."""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import os
import threading
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from ..core import applog, paths, sealed
from ..db import documents as d
from ..ingest import digest, ocr
from ..speech import recognize
from ..ingest.extract import KINDS, MAX_FILE, ExtractError, kind_of, parts

WATCH_INTERVAL = 30_000
MAX_WATCHED = 5000
RECORDING = ".recording"
BROKEN_COPY = "프로그램이 보관한 사본이 손상되어 읽을 수 없습니다. 원래 파일이 있으면 다시 등록해 주세요."


class _Signals(QObject):
    stored = Signal(int, str, str, int)  # 자료, 해시, 사본 이름, 크기
    part = Signal(int, object)
    finished = Signal(int, object, str)  # 자료, 요약 정보 또는 None, 오류
    stopped = Signal(int)
    scanned = Signal(object, bool)  # [(경로, 크기, 수정 시각)], 폴더를 읽었는지


def store_copy(origin: str, stop: threading.Event) -> tuple[str, str, int]:
    """원본을 읽기만 하고 데이터 폴더에 사본을 만든다. 암호화한 저장소면 잠근다. (내용의 해시, 사본 이름, 크기)"""
    try:
        own = paths.inside(origin)
        source = own or Path(origin)
        if source.stat().st_size > MAX_FILE:
            raise ExtractError("파일이 너무 큽니다. (최대 500MB)")
        suffix = Path(source.stem if own and source.suffix == sealed.SUFFIX else source.name).suffix.lower()
        sha, size = hashlib.sha256(), 0
        with sealed.reading(source) if own else source.open("rb") as src:
            def read(count: int) -> bytes:
                nonlocal size
                block = src.read(count)
                sha.update(block)
                size += len(block)
                return block
            if own and suffix != RECORDING:  # 붙여 넣은 글은 이미 사본 폴더에 있다
                while read(sealed.CHUNK):
                    if stop.is_set():
                        raise InterruptedError
                return sha.hexdigest(), source.name, size
            suffix = ".wav" if own else suffix
            folder = paths.originals_dir()
            made = folder / sealed.name_for(uuid.uuid4().hex, suffix)  # 내용을 다 읽어야 해시를 알 수 있어 나중에 이름을 바꾼다
            sealed.write_from(read, made, stop.is_set)
        name = sealed.name_for(sha.hexdigest(), suffix)
        made.replace(folder / name)
        return sha.hexdigest(), name, size
    except (InterruptedError, ExtractError):
        raise
    except sealed.Damaged:
        raise ExtractError(BROKEN_COPY) from None
    except FileNotFoundError:
        raise ExtractError("파일이 없습니다. 옮겼거나 이름이 바뀌었는지 확인해 주세요.") from None
    except OSError:
        raise ExtractError("파일을 읽거나 복사할 수 없습니다. 다른 프로그램에서 열려 있는지, 디스크 여유가 있는지 확인해 주세요.") from None


class _StoreTask(QRunnable):
    def __init__(self, document: dict, stop, signals):
        super().__init__()
        self.document, self.stop, self.signals = document, stop, signals

    def run(self) -> None:
        number = self.document["id"]
        try:
            self.signals.stored.emit(number, *store_copy(self.document["origin"], self.stop))
        except InterruptedError:
            self.signals.stopped.emit(number)
        except ExtractError as exc:
            self.signals.finished.emit(number, None, str(exc))
        except Exception as exc:
            applog.log_exception(exc)
            self.signals.finished.emit(number, None, "처리하는 중 오류가 났습니다.")


class _ExtractTask(QRunnable):
    def __init__(self, document: dict, texts: list[str], words, stop, signals):
        super().__init__()
        self.document, self.texts, self.words, self.stop, self.signals = document, texts, words, stop, signals

    def run(self) -> None:
        number, kind = self.document["id"], self.document["kind"]
        try:
            path = paths.original(self.document["stored"])

            def recognize(image) -> str:
                return ocr.recognize(image, self.stop.is_set)

            # 그만둘 때 읽다 만 부분은 버리고 다음에 그 부분부터 다시 한다
            with sealed.opened(path) as readable:
                for part in parts(readable, kind, recognize, start=len(self.texts), cancelled=self.stop.is_set):
                    if self.stop.is_set():
                        break
                    self.texts.append(part.text)
                    self.signals.part.emit(number, part)
            result = None if self.stop.is_set() else digest.make(self.texts, self.words, self.stop.is_set)
            if self.stop.is_set():
                self.signals.stopped.emit(number)
            elif not any(t.strip() for t in self.texts):
                self.signals.finished.emit(number, None, "말소리를 찾지 못했습니다." if kind == "audio" else "글자를 찾지 못했습니다.")
            else:
                self.signals.finished.emit(number, result, "")
        except ExtractError as exc:
            self.signals.finished.emit(number, None, str(exc))
        except OSError:
            self.signals.finished.emit(number, None, BROKEN_COPY)
        except Exception as exc:  # 한 파일의 실패가 나머지를 막지 않게 한다
            applog.log_exception(exc)
            self.signals.finished.emit(number, None, "처리하는 중 오류가 났습니다.")


class _ScanTask(QRunnable):
    """감시 폴더에서 읽을 수 있는 파일 목록을 만든다. 링크는 따라가지 않는다."""

    def __init__(self, folder: str, signals):
        super().__init__()
        self.folder, self.signals = folder, signals

    def run(self) -> None:
        found = []
        ok = os.path.isdir(self.folder)
        for root, _, names in os.walk(self.folder) if ok else ():
            for name in names:
                if os.path.splitext(name)[1].lower() in KINDS and not name.startswith(("~$", ".")):
                    path = os.path.join(root, name)
                    try:
                        info = os.stat(path)
                        found.append((path, info.st_size, info.st_mtime_ns))
                    except OSError:
                        continue
            if len(found) >= MAX_WATCHED:
                break
        self.signals.scanned.emit(found[:MAX_WATCHED], ok)


class Library(QObject):
    changed = Signal()  # 목록이 바뀜
    progress = Signal()  # 진행 상황만 바뀜
    message = Signal(str)

    def __init__(self, db, words, parent=None):
        super().__init__(parent)
        self.db, self.docs, self.words = db, db.documents, words
        self.background = None
        self.current: dict | None = None
        self.done_parts = self.total_parts = 0
        self.stop = threading.Event()
        self.closed = False
        self.paused = db.settings().get("library_paused") == "1"
        self.watch_failed = False
        self._pending: dict[str, tuple[int, int]] = {}  # 저장 중일 수 있어 한 번 더 확인할 파일
        self.signals = _Signals(self)
        self.signals.stored.connect(self._stored)
        self.signals.part.connect(self._part)
        self.signals.finished.connect(self._finished)
        self.signals.stopped.connect(self._stopped)
        self.signals.scanned.connect(self._scanned)
        self.pool, self.scan_pool = QThreadPool(self), QThreadPool(self)
        for pool in (self.pool, self.scan_pool):
            pool.setMaxThreadCount(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.scan)

    # ---- 등록 ---------------------------------------------------------
    def add(self, files: list[str]) -> int:
        added = 0
        for name in files:
            path = Path(name)
            if self.docs.is_queued(str(path)):
                continue
            if path.resolve().is_relative_to(paths.data_dir().resolve()):
                self.message.emit("프로그램의 자료 폴더 안에 있는 파일은 등록하지 않습니다.")
                continue
            try:
                self.docs.add(path.name, str(path), kind_of(path))
                added += 1
            except ExtractError as exc:
                self.docs.add_failed(path.name, str(path), str(exc))
        self.changed.emit()
        self._next()
        return added

    def add_bytes(self, data: bytes, name: str) -> None:
        """붙여 넣은 글과 화면 캡처. 데이터 폴더에 파일로 만든 뒤 등록한다."""
        path = paths.original(sealed.name_for(hashlib.sha256(data).hexdigest(), Path(name).suffix))
        sealed.write_from(io.BytesIO(data).read, path)
        self.docs.add(name, path.name, kind_of(Path(name)))
        self.changed.emit()
        self._next()

    def add_recording(self, recorded: Path) -> None:
        """데이터 폴더 안에 녹음한 파일을 등록한다. 사본을 만든 뒤에 녹음 파일을 지운다."""
        self.docs.add(f"녹음 {dt.datetime.now():%Y-%m-%d %H%M%S}.wav", recorded.name, "audio")
        self.changed.emit()
        self._next()

    def retry(self, document_id: int) -> None:
        document = self.docs.get(document_id)
        if document and document["status"] == d.ERROR and document["kind"]:
            self.docs.set_status(document_id, d.WAITING)
            self.changed.emit()
            self._next()

    def delete(self, document_id: int) -> None:
        """등록한 내용과 데이터 폴더의 사본을 지운다. 사용자의 원래 파일은 건드리지 않는다."""
        document = self.docs.get(document_id)
        if document is None or (self.current and self.current["id"] == document_id):
            return
        self.docs.delete(document_id)
        if not self._drop(document["stored"], document["origin"]):
            self.message.emit("목록에서는 지웠지만 데이터 폴더의 사본은 지우지 못했습니다.")
        self.changed.emit()

    def _drop(self, stored: str, origin: str) -> bool:
        """사본 폴더에서 더 쓰지 않는 파일을 지운다. 사용자의 파일은 건드리지 않는다."""
        ok = True
        for path in (paths.original(stored) if stored else None, paths.inside(origin)):
            if path and not self.docs.uses(path.name):
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    applog.log_exception(exc)
                    ok = False
        return ok

    # ---- 처리 ---------------------------------------------------------
    def resume_later(self) -> None:
        """창이 먼저 나타나도록 잠시 뒤에 남은 작업과 폴더 감시를 시작한다."""
        QTimer.singleShot(1500, self, self._next)
        QTimer.singleShot(3000, self, self.watch)

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self.db.set_setting("library_paused", "1" if paused else "0")
        if paused:
            self.stop.set()
        else:
            self._next()
        self.progress.emit()

    def _next(self) -> None:
        if self.closed or self.paused or self.current:
            return
        self.current = document = self.docs.next_waiting()
        if document is None:
            ocr.unload()
            self.pool.start(recognize.unload)
            self.progress.emit()
            return
        self.stop = threading.Event()
        self.done_parts, self.total_parts = 0, document["total"]
        self.docs.set_status(document["id"], d.WORKING)
        if document["stored"]:
            self._extract()
        else:
            self.pool.start(_StoreTask(document, self.stop, self.signals))
        self.changed.emit()

    def _extract(self) -> None:
        if self.background is None:
            self.background = self.words.clone()
        texts = [p["original"] for p in self.docs.parts(self.current["id"])]
        self.done_parts = len(texts)
        self.pool.start(_ExtractTask(self.current, texts, self.background, self.stop, self.signals))

    def _stored(self, number: int, sha: str, stored: str, size: int) -> None:
        if self.closed:
            return
        origin = (self.docs.get(number) or {}).get("origin", "")
        other = self.docs.set_stored(number, sha, stored, size)
        if other or (own := paths.inside(origin)) and own.name != stored:
            if not other:
                self.docs.set_origin(number, stored)
            self._drop(stored, origin)
        if other:
            self.message.emit(f"이미 등록한 자료와 내용이 같아 건너뛰었습니다: {other['name']}")
            self.current = None
            self.changed.emit()
            self._next()
            return
        if self.stop.is_set():
            self._stopped(number)
            return
        self.current = self.docs.get(number)
        self._extract()

    def _part(self, number: int, part) -> None:
        if self.closed:
            return
        self.docs.save_part(number, part.position, part.total, part.label, part.text, part.method, part.segments)
        self.done_parts, self.total_parts = part.position + 1, part.total
        self.progress.emit()

    def _finished(self, number: int, result, error: str) -> None:
        if self.closed:
            return
        if error:
            self.docs.set_status(number, d.ERROR, error)
        else:
            self.docs.finish(number, result)
        self.current = None
        self.changed.emit()
        self._next()

    def _stopped(self, number: int) -> None:
        if self.closed:
            return
        self.docs.set_status(number, d.WAITING)
        self.current = None
        self.changed.emit()
        self._next()

    # ---- 감시 폴더 ----------------------------------------------------
    def folder(self) -> str:
        return self.db.settings().get("watch_folder", "")

    def set_folder(self, folder: str) -> None:
        self.db.set_setting("watch_folder", folder)
        self._pending = {}
        self.watch_failed = False
        self.watch()
        self.progress.emit()

    def watch(self) -> None:
        if self.closed or not self.folder():
            self.timer.stop()
            return
        self.timer.start(WATCH_INTERVAL)
        self.scan()

    def scan(self) -> None:
        if self.folder() and self.scan_pool.activeThreadCount() == 0:
            self.scan_pool.start(_ScanTask(self.folder(), self.signals))

    def _scanned(self, files, ok: bool) -> None:
        if self.closed or not self.folder():
            return
        if self.watch_failed == ok:
            self.watch_failed = not ok
            self.progress.emit()
        seen, new, pending = self.docs.seen_files(), [], {}
        for path, size, modified in files:
            if seen.get(path) == (size, modified):
                continue
            if self._pending.get(path) == (size, modified):  # 두 번 연속 같으면 저장이 끝난 것으로 본다
                self.docs.mark_seen(path, size, modified)
                new.append(path)
            else:
                pending[path] = (size, modified)
        self._pending = pending
        if new:
            self.add(new)
            self.message.emit(f"감시 폴더에서 새 파일 {len(new)}개를 찾았습니다.")
        elif pending:
            QTimer.singleShot(3000, self, self.scan)

    def shutdown(self) -> None:
        self.closed = True
        self.timer.stop()
        self.stop.set()
        self.pool.waitForDone(30_000)
        self.scan_pool.waitForDone(3_000)
        if self.background is not None:
            self.background.close()
            self.background = None
