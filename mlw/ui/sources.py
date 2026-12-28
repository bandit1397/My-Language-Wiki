"""듣기와 말하기 연습에 쓸 글을 고르는 목록."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QPlainTextEdit, QVBoxLayout, QWidget

from ..core import paths, textutil
from ..db.database import LANGUAGES
from .common import button, label, language_combo
from .speech import Item

NAMES = {**LANGUAGES, "ko": "한국어"}


@dataclass
class Line:
    text: str
    korean: str
    language: str
    clip: tuple[str, float, float] | None = None

    @property
    def item(self) -> Item:
        return Item(self.text, self.language, clip=self.clip)


@dataclass
class Source:
    key: str
    title: str
    lines: list[Line]


class SourceList(QWidget):
    chosen = Signal(object)

    def __init__(self, db):
        super().__init__()
        self.db = db
        self.current: Source | None = None
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(lambda item, _: item and self.open(item.data(Qt.ItemDataRole.UserRole)))
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("영어·일본어·중국어 글을 직접 넣어도 됩니다.")
        self.input.setTabChangesFocus(True)
        self.input.setMaximumHeight(110)
        self.language = language_combo("언어 자동 감지")
        self.use_button = button("이 글로 연습", self.use_input)
        self.input.textChanged.connect(self._update)
        self.language.currentIndexChanged.connect(lambda _: self._update())
        row = QHBoxLayout()
        row.addWidget(self.language)
        row.addWidget(self.use_button)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.list, 1)
        box.addWidget(self.input)
        box.addLayout(row)
        self.note = label("독해 지문, 저장한 글, 등록한 음성 자료가 목록에 나옵니다.", "muted")
        box.addWidget(self.note)
        self._update()

    def _language(self) -> str | None:
        return self.language.currentData() or textutil.detect_language(self.input.toPlainText())

    def _update(self) -> None:
        self.use_button.setEnabled(self._language() in LANGUAGES and bool(self.input.toPlainText().strip()))

    def refresh(self) -> None:
        keep = self.current.key if self.current else ""
        self.list.blockSignals(True)
        self.list.clear()
        rows = [(f"passage:{p['id']}", f"{p['title']}\n독해 지문 · {LANGUAGES[p['language']]}") for p in self.db.study.passages()]
        rows += [(f"document:{x['id']}", f"{x['name']}\n음성 자료") for x in self.db.documents.all() if x["kind"] == "audio" and x["status"] == "done"]
        for t in self.db.saved_texts():
            if t["language"] in LANGUAGES:
                first = " ".join(t["original"].split())
                rows.append((f"text:{t['id']}", f"{first[:40]}{'…' if len(first) > 40 else ''}\n저장한 글 · {LANGUAGES[t['language']]}"))
        for key, text in rows:
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.list.addItem(item)
            if key == keep:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)

    def open(self, key: str) -> None:
        kind, _, number = key.partition(":")
        if kind == "passage" and (p := self.db.study.passage(int(number))):
            self._use(Source(key, p["title"], [Line(t, k, p["language"]) for t, k in p["sentences"]]))
        elif kind == "text" and (t := next((x for x in self.db.saved_texts() if x["id"] == int(number)), None)):
            self._use(Source(key, "저장한 글", [Line(s, "", t["language"]) for s in textutil.split_sentences(t["original"])]))
        elif kind == "document" and (x := self.db.documents.get(int(number))):
            path = str(paths.originals_dir() / x["stored"])
            self._use(Source(key, x["name"], [Line(text, "", textutil.detect_language(text) or "ko", (path, a, b))
                                              for a, b, text in self.db.documents.segments(x["id"])]))

    def use_input(self) -> None:
        text, language = self.input.toPlainText(), self._language()
        self.list.blockSignals(True)
        self.list.setCurrentItem(None)
        self.list.blockSignals(False)
        self._use(Source("input", "직접 넣은 글", [Line(s, "", language) for s in textutil.split_sentences(text)]))

    def _use(self, source: Source) -> None:
        if self.current != source:
            self.current = source
            self.chosen.emit(source)
