from __future__ import annotations

import datetime as dt
import uuid
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QProgressBar, QSplitter, QTabWidget, QTextBrowser,
                               QVBoxLayout, QWidget)

from ...core import paths, sealed, textutil, vault
from ...db import documents as d
from ...ingest.digest import markdown
from ...ingest.extract import KIND_NAMES, KINDS, clock
from ...speech.decode import MAX_SECONDS
from ...speech.sound import SoundError
from ..common import button, confirm, label
from ..lock import Job
from ..theme import FONTS, Display, span
from .sentence import NAMES

STATUS = {d.WAITING: "대기 중", d.WORKING: "처리 중", d.DONE: "완료", d.ERROR: "오류"}


def digest_html(document: dict, display: Display) -> str:
    c, g = display.colors, document["digest"]

    def muted(text: str) -> str:
        return span(text, color=c.muted)

    out = [f"<p>{span(document['name'], size=display.font_size + 5, bold=True)}</p>"]
    if document["status"] == d.ERROR:
        out.append(f"<p>{span(document['error'], color=c.accent, bold=True)}</p>")
    elif document["status"] != d.DONE:
        out.append(f"<p>{span(STATUS[document['status']], color=c.accent)}</p>")
    facts = [KIND_NAMES.get(document["kind"], ""), f"{document['size'] / 1e6:.1f}MB" if document["size"] else "",
             f"등록 {document['added_at'][:10]}"]
    if g:
        facts += [f"{g['sentences']:,}문장", f"{g['characters']:,}자",
                  ", ".join(f"{NAMES.get(k, k)} {v}문장" for k, v in g["languages"].items())]
    out.append(f"<p>{muted(' · '.join(filter(None, facts)))}<br>{muted('프로그램 안에서 만든 자료' if paths.inside(document['origin']) else '원래 위치: ' + document['origin'])}</p>")
    if not g:
        return "".join(out)
    if g["difficulty"]:
        out.append(f"<h4>{span('난이도 (단어로 추정)')}</h4><p>" + "<br>".join(
            span(f"{NAMES[k]}: {v}") for k, v in g["difficulty"].items()) + "</p>")
    if g["key_sentences"]:
        out.append(f"<h4>{span('자동으로 고른 핵심 문장')}</h4><p>{muted('자주 나오는 말로 고른 것이며 요약문이 아닙니다.')}</p>" + "".join(
            f"<p>{span(s, textutil.detect_language(s) or 'ko')}</p>" for s in g["key_sentences"]))
    if g["words"]:
        out.append(f"<h4>{span('공부할 만한 단어')}</h4>" + '<table cellspacing="0" width="100%">')
        for i, w in enumerate(g["words"]):
            cells = [f'<a href="word:{i}" style="text-decoration:none;">{span(w["headword"], w["language"], color=c.accent)}</a>',
                     *([span(w["reading"], w["language"])] if display.show_reading else []),
                     span(w["meaning"]), muted(w["level"]), muted(f"{w['count']}번")]
            out.append("<tr>" + "".join(f'<td style="padding:3px 8px;">{x}</td>' for x in cells) + "</tr>")
        out.append("</table>")
    if g["grammar"]:
        out.append(f"<h4>{span('나온 문법')}</h4>" + "".join(
            f"<p>{span(p['name'], p['language'], bold=True)} {muted(str(p['count']) + '번')}<br>{span(p['example'], p['language'])}</p>"
            for p in g["grammar"]))
    if g["partial"]:
        out.append(f"<p>{muted('글이 길어 단어와 문법은 언어마다 300문장을 골라 분석했습니다.')}</p>")
    return "".join(out)


class DocumentsPage(QWidget):
    message = Signal(str)
    word_requested = Signal(dict)
    analyze_requested = Signal(str)

    def __init__(self, db, library, speaker, display: Display):
        super().__init__()
        self.db, self.docs, self.library, self.display = db, db.documents, library, display
        self.job: Job | None = None
        self.document: dict | None = None
        self.parts: list[dict] = []
        self.recorder = speaker.recorder
        self.recording: Path | None = None
        self.record_timer = QTimer(self)
        self.record_timer.setInterval(500)
        self.record_timer.timeout.connect(self._record_tick)
        self.speaker = speaker
        self.setAcceptDrops(True)
        library.changed.connect(self.refresh)
        library.progress.connect(self._progress)
        library.message.connect(self.message)

        self.watch_button = button("감시 폴더 정하기", self.choose_folder)
        self.record_button = button("녹음해서 등록", self.record)
        self.pause_button = button("일시 중지", lambda: self.library.set_paused(not self.library.paused))
        self.status = label("", "muted")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setMaximumHeight(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("등록한 자료에서 찾기")
        self.search.setClearButtonEnabled(True)
        self.search.setMaxLength(200)
        self.search.returnPressed.connect(self.fill)
        self.search.textChanged.connect(lambda text: None if text else self.fill())
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(lambda *_: self._selected())
        self.info = QTextBrowser()
        self.info.setOpenLinks(False)
        self.info.anchorClicked.connect(self._clicked)
        self.part = QComboBox()
        self.part.setMinimumHeight(30)
        self.part.currentIndexChanged.connect(lambda _: self._show_part())
        self.body = QPlainTextEdit()
        self.body.textChanged.connect(self._update_buttons)
        self.note = label("", "muted")
        self.save_button = button("고친 내용 저장", self.save_part)
        self.revert_button = button("원래 글로", self.revert_part)
        self.analyze_button = button("문장 분석으로 보내기", self.send_part, "primary")
        self.retry_button = button("다시 시도", lambda: self.document and self.library.retry(self.document["id"]))
        self.export_button = button("Markdown으로 저장", self.export)
        self.folder_button = button("원본 사본 위치", self.open_originals)
        self.delete_button = button("삭제", self.delete)

        def row(*widgets, stretch: bool = True) -> QHBoxLayout:
            box = QHBoxLayout()
            for w in widgets:
                box.addWidget(w)
            if stretch:
                box.addStretch(1)
            return box

        text_tab = QWidget()
        tl = QVBoxLayout(text_tab)
        tl.setContentsMargins(0, 8, 0, 0)
        tl.addWidget(self.part)
        tl.addWidget(self.note)
        tl.addWidget(self.body, 1)
        tl.addLayout(row(self.analyze_button, self.save_button, self.revert_button))
        self.tabs = QTabWidget()
        self.tabs.addTab(self.info, "정보")
        self.tabs.addTab(text_tab, "본문")
        left, right = QWidget(), QWidget()
        ll, rl = QVBoxLayout(left), QVBoxLayout(right)
        for box in (ll, rl):
            box.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.search)
        ll.addWidget(self.list, 1)
        rl.addWidget(self.tabs, 1)
        rl.addLayout(row(self.retry_button, self.export_button, self.folder_button, self.delete_button))
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([300, 640])
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.addWidget(label("자료 등록", "title"))
        layout.addWidget(label("파일을 이 화면에 끌어다 놓아도 됩니다. PDF, Word, Excel, PowerPoint, 한글, 텍스트, Markdown, 그림, 음성·동영상(MP3, WAV, M4A, MP4 등)을 읽습니다.", "muted"))
        layout.addLayout(row(button("파일 등록", self.choose_files, "primary"), button("폴더 전체 등록", self.choose_all),
                             button("붙여넣기", self.paste), self.record_button, self.watch_button, self.pause_button))
        layout.addWidget(self.status)
        layout.addWidget(self.bar)
        layout.addWidget(split, 1)
        self.fill()
        self._progress()

    # ---- 등록 ---------------------------------------------------------
    def _add(self, files: list[str]) -> None:
        if files and self.library.add(files):
            self.message.emit("등록을 시작했습니다. 원본 파일은 바꾸지 않고 사본을 만들어 읽습니다.")

    def choose_files(self) -> None:
        pattern = " ".join(f"*{x}" for x in KINDS)
        self._add(QFileDialog.getOpenFileNames(self, "등록할 파일", "", f"읽을 수 있는 파일 ({pattern});;모든 파일 (*)")[0])

    def choose_all(self) -> None:
        if folder := QFileDialog.getExistingDirectory(self, "안의 파일을 모두 등록할 폴더"):
            self.add_paths([folder])

    def add_paths(self, names: list[str]) -> None:
        files = []
        for name in names:
            path = Path(name)
            if path.is_dir():
                files += sorted(str(p) for p in path.rglob("*") if p.suffix.lower() in KINDS and p.is_file()
                                and not p.name.startswith("~$"))
            else:
                files.append(str(path))
        if not files:
            self.message.emit("읽을 수 있는 파일이 없습니다.")
        elif len(files) <= 50 or confirm(self, "여러 파일 등록", f"파일 {len(files):,}개를 등록할까요?\n사본을 만들므로 그만큼 디스크를 씁니다.", "등록"):
            self._add(files)

    def paste(self) -> None:
        """복사한 글, 파일, 화면 캡처(Windows+Shift+S)를 등록한다."""
        data = QApplication.clipboard().mimeData()
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H%M%S")
        if data.hasUrls() and (files := [u.toLocalFile() for u in data.urls() if u.isLocalFile()]):
            self.add_paths(files)
        elif data.hasImage() and not (image := QApplication.clipboard().image()).isNull():
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            image.save(buffer, "PNG")
            self.library.add_bytes(bytes(buffer.data()), f"화면 캡처 {stamp}.png")
        elif data.hasText() and data.text().strip():
            self.library.add_bytes(data.text().encode("utf-8"), f"붙여 넣은 글 {stamp}.txt")
        else:
            self.message.emit("복사한 글이나 그림이 없습니다. 화면은 Windows+Shift+S로 캡처할 수 있습니다.")

    def record(self) -> None:
        """회의나 강의를 녹음해 자료로 등록한다. 버튼을 다시 누르면 끝난다."""
        if self.recording:
            self.finish_recording()
            return
        self.speaker.stop()
        folder = paths.originals_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{uuid.uuid4().hex}.recording"
        try:
            self.recorder.start(path)
        except (SoundError, OSError) as exc:
            path.unlink(missing_ok=True)
            self.message.emit(str(exc) if isinstance(exc, SoundError) else "녹음 파일을 만들지 못했습니다. 디스크 여유를 확인해 주세요.")
            return
        self.recording = path
        self.record_timer.start()
        self._record_tick()

    def _record_tick(self) -> None:
        self.record_button.setText(f"녹음 끝내기 ({clock(self.recorder.seconds)})")
        if self.recorder.seconds >= MAX_SECONDS - 60 or not self.recorder.stream:
            self.finish_recording()

    def finish_recording(self) -> None:
        path, self.recording = self.recording, None
        self.record_timer.stop()
        self.record_button.setText("녹음해서 등록")
        if path is None:
            return
        seconds = self.recorder.seconds
        self.recorder.stop()
        if seconds < 1:
            path.unlink(missing_ok=True)
            self.message.emit("녹음이 너무 짧아 등록하지 않았습니다.")
        else:
            self.library.add_recording(path)
            self.message.emit("녹음을 등록했습니다. 글로 바꾸는 데 시간이 걸립니다.")

    def shutdown(self) -> None:
        self.finish_recording()
        if self.job:
            self.job.wait()

    def dragEnterEvent(self, event) -> None:
        if any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        event.acceptProposedAction()
        self.add_paths([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])

    def choose_folder(self) -> None:
        if current := self.library.folder():
            if confirm(self, "폴더 감시", f"지금 감시하는 폴더:\n{current}\n\n감시를 그만둘까요? 등록한 자료는 그대로 남습니다.", "그만두기"):
                self.library.set_folder("")
        elif folder := QFileDialog.getExistingDirectory(self, "새 파일을 자동으로 등록할 폴더"):
            if paths.too_wide(Path(folder)):
                self.message.emit("드라이브 전체나 Windows, 프로그램 폴더, 이 프로그램의 자료가 든 폴더는 감시할 수 없습니다. 자료만 모아 둔 폴더를 골라 주세요.")
            else:
                self.library.set_folder(str(Path(folder)))

    # ---- 목록 ---------------------------------------------------------
    def refresh(self) -> None:
        self.fill()
        self._progress()

    def fill(self) -> None:
        old = self.list.currentItem().data(Qt.ItemDataRole.UserRole) if self.list.currentItem() else None
        query = self.search.text().strip()
        self.list.blockSignals(True)
        self.list.clear()
        if query:
            for hit in self.docs.search(query):
                self._item(f"{hit['name']} · {hit['label']}\n{snippet(hit['body'], query)}", (hit["document_id"], hit["position"]))
            if not self.list.count():
                self._item("찾은 자료가 없습니다.", None)
        else:
            for x in self.docs.all():
                detail = x["error"] if x["status"] == d.ERROR else ""
                self._item(f"{x['name']}\n{STATUS[x['status']]}{' · ' + detail if detail else ''}", (x["id"], None))
        select = next((i for i in range(self.list.count()) if self.list.item(i).data(Qt.ItemDataRole.UserRole) == old), 0)
        self.list.setCurrentRow(select)
        self.list.blockSignals(False)
        self._selected()

    def open(self, document_id: int, position: int) -> None:
        """다른 화면에서 자료의 특정 부분을 연다."""
        self.search.clear()
        for i in range(self.list.count()):
            data = self.list.item(i).data(Qt.ItemDataRole.UserRole)
            if data and data[0] == document_id:
                self.list.setCurrentRow(i)
                self.tabs.setCurrentIndex(1)
                if not self._dirty():
                    self.part.setCurrentIndex(position)
                return

    def _item(self, text: str, data) -> None:
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, data)
        self.list.addItem(item)

    def _progress(self) -> None:
        lib, left = self.library, self.docs.remaining()
        text = "남은 작업이 없습니다."
        if left:
            text = f"남은 자료 {left}개"
            if lib.current:
                text += f" · {lib.current['name']}"
                if lib.total_parts:
                    text += f" ({lib.done_parts}/{lib.total_parts})"
            if lib.paused:
                text += " · 일시 중지됨"
        if folder := lib.folder():
            text += f"\n감시 폴더: {folder}" + (" (폴더를 열 수 없음)" if lib.watch_failed else "")
        self.status.setText(text)
        self.bar.setVisible(bool(left))
        self.bar.setRange(0, lib.total_parts if lib.current else 1)
        self.bar.setValue(lib.done_parts if lib.current else 0)
        self.pause_button.setText("계속하기" if lib.paused else "일시 중지")
        self.pause_button.setEnabled(bool(left) or lib.paused)
        self.watch_button.setText("감시 그만두기" if folder else "감시 폴더 정하기")

    # ---- 내용 ---------------------------------------------------------
    def _dirty(self) -> bool:
        part = self._current_part()
        return part is not None and self.body.toPlainText() != part["body"]

    def _current_part(self) -> dict | None:
        i = self.part.currentIndex()
        return self.parts[i] if 0 <= i < len(self.parts) else None

    def _selected(self) -> None:
        item = self.list.currentItem()
        data = item.data(Qt.ItemDataRole.UserRole) if item else None
        document = self.docs.get(data[0]) if data else None
        same = document and self.document and document["id"] == self.document["id"]
        if same and self._dirty() and data[1] in (None, self.part.currentIndex()):
            self.document = document  # 고치는 중인 글을 덮어쓰지 않는다
            self._update_buttons()
            return
        self.document = document
        self.parts = self.docs.parts(document["id"]) if document else []
        keep = self.part.currentIndex() if same else 0
        self.part.blockSignals(True)
        self.part.clear()
        self.part.addItems([p["label"] + {"ocr": " · 글자 인식", "speech": " · 음성 인식"}.get(p["method"], "") for p in self.parts])
        wanted = data[1] if data and data[1] is not None else keep
        self.part.setCurrentIndex(max(0, min(wanted, len(self.parts) - 1)) if self.parts else -1)
        self.part.blockSignals(False)
        self.info.setHtml(digest_html(document, self.display) if document else
                          f"<p>{span('' if self.search.text().strip() else '아직 등록한 자료가 없습니다.', color=self.display.colors.muted)}</p>")
        if data and data[1] is not None:
            self.tabs.setCurrentIndex(1)
        self._show_part()

    def _show_part(self) -> None:
        part = self._current_part()
        text = part["body"] if part else ""
        font = QFont(self.body.font())
        font.setFamilies(FONTS[textutil.detect_language(text) or "ko"])
        self.body.setFont(font)
        self.body.setPlainText(text)
        self.body.setReadOnly(part is None)
        notes = []
        if part and part["method"] == "ocr":
            notes.append("그림에서 읽은 글이라 틀린 글자가 있을 수 있습니다. 직접 고칠 수 있습니다.")
        if part and part["method"] == "speech":
            notes.append("소리를 컴퓨터가 알아들은 글이라 틀린 곳이 있을 수 있습니다. 줄 수를 그대로 두고 고치면 듣기 학습에도 반영됩니다.")
        if part and part["edited"] is not None:
            notes.append("고친 글입니다. 처음에 읽은 글도 남아 있습니다.")
        self.note.setText(" ".join(notes))
        self.note.setVisible(bool(notes))
        self._update_buttons()

    def _update_buttons(self) -> None:
        document, part = self.document, self._current_part()
        busy = bool(document and self.library.current and self.library.current["id"] == document["id"])
        self.save_button.setEnabled(self._dirty())
        self.revert_button.setEnabled(part is not None and part["edited"] is not None)
        self.analyze_button.setEnabled(part is not None and bool(self.body.toPlainText().strip()))
        self.retry_button.setVisible(bool(document and document["status"] == d.ERROR and document["kind"]))
        self.export_button.setEnabled(bool(document and document["status"] == d.DONE))
        self.folder_button.setText("원본 꺼내기" if vault.current else "원본 사본 위치")
        self.folder_button.setEnabled(bool(document and document["stored"]) and self.job is None)
        self.delete_button.setEnabled(document is not None and not busy)

    def save_part(self) -> None:
        if (part := self._current_part()) and self._dirty():
            text = self.body.toPlainText()
            self.docs.edit_part(part["id"], None if text == part["original"] else text)
            self._reload_part("고친 내용을 저장했습니다.")

    def revert_part(self) -> None:
        if (part := self._current_part()) and confirm(self, "원래 글로", "고친 글을 버리고 처음에 읽은 글로 되돌릴까요?", "되돌리기"):
            self.docs.edit_part(part["id"], None)
            self._reload_part("원래 글로 되돌렸습니다.")

    def _reload_part(self, message: str) -> None:
        self.parts = self.docs.parts(self.document["id"])
        self._show_part()
        self.message.emit(message)

    def send_part(self) -> None:
        cursor = self.body.textCursor()
        text = cursor.selectedText().replace("\u2029", "\n") if cursor.hasSelection() else self.body.toPlainText()
        self.analyze_requested.emit(text)

    def _clicked(self, url: QUrl) -> None:
        kind, _, value = url.toString().partition(":")
        items = self.document["digest"].get("words", []) if self.document else []
        if kind == "word" and value.isdigit() and int(value) < len(items):
            self.word_requested.emit(items[int(value)])

    def export(self) -> None:
        if not self.document or not confirm(
                self, "Markdown으로 저장", "Markdown 파일은 암호화되지 않은 평문입니다.\n이 파일을 볼 수 있는 사람은 내용을 읽을 수 있습니다.", "저장할 곳 고르기"):
            return
        name = Path(self.document["name"]).stem
        if target := QFileDialog.getSaveFileName(self, "Markdown으로 저장", f"{name}.md", "Markdown (*.md)")[0]:
            self.write_markdown(Path(target))

    def write_markdown(self, target: Path) -> None:
        try:
            target.write_text(markdown(Path(self.document["name"]).stem, self.document, self.docs.parts(self.document["id"])),
                              encoding="utf-8", newline="\n")
            self.db.log("export", "자료 1개")
            self.message.emit("Markdown 파일을 저장했습니다.")
        except OSError:
            self.message.emit("파일을 저장할 수 없습니다. 다른 위치를 골라 주세요.")

    def open_originals(self) -> None:
        if vault.current:
            self.take_out()
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.originals_dir())))

    def take_out(self) -> None:
        """잠긴 사본을 풀어 사용자가 고른 곳에 저장한다."""
        if not confirm(self, "원본 꺼내기", "원본을 암호화하지 않은 파일로 저장합니다.\n이 파일을 볼 수 있는 사람은 내용을 읽을 수 있습니다.", "저장할 곳 고르기"):
            return
        source = paths.original(self.document["stored"])
        target = QFileDialog.getSaveFileName(self, "원본 꺼내기", self.document["name"])[0]
        if not target:
            return

        def work(_progress) -> None:
            with sealed.reading(source) as f:
                sealed.write_from(f.read, Path(target))
        self.job = Job(work, self)
        self.job.done.connect(self._taken_out)
        self.job.start()
        self._update_buttons()

    def _taken_out(self, _value, error: str) -> None:
        self.job = None
        self._update_buttons()
        if not error:
            self.db.log("export", "원본 1개")
        self.message.emit(error or "원본을 저장했습니다. 이 파일은 암호로 보호되지 않습니다.")

    def delete(self) -> None:
        if self.document and confirm(self, "자료 삭제", "이 자료를 목록에서 지울까요?\n꺼낸 글, 고친 글과 프로그램이 만든 사본이 지워집니다.\n"
                                                    "원래 위치에 있는 내 파일은 지우지 않습니다.", "삭제"):
            number, self.document, self.parts = self.document["id"], None, []
            self.library.delete(number)
            self.message.emit("자료를 삭제했습니다.")


def snippet(body: str, query: str) -> str:
    flat = " ".join(body.split())
    at = max(0, flat.casefold().find(query.casefold()))
    return ("…" if at > 15 else "") + flat[max(0, at - 15):at + 45] + ("…" if at + 45 < len(flat) else "")
