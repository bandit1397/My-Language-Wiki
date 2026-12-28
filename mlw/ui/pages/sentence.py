from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QHBoxLayout, QListWidget, QListWidgetItem, QPlainTextEdit, QSplitter, QTextBrowser,
                               QVBoxLayout, QWidget)

from ...core import textutil
from ...db.database import LANGUAGES
from ..common import button, confirm, label, language_combo
from ..theme import FONTS, Display, span

NAMES = {**LANGUAGES, "ko": "한국어"}


class SentencePage(QWidget):
    message = Signal(str)

    def __init__(self, db, display: Display):
        super().__init__()
        self.db, self.display = db, display
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("분석할 영어·일본어·중국어 문장을 입력하거나 붙여 넣으세요. 여러 문장도 됩니다.")
        self.input.textChanged.connect(self._preview)
        self.language = language_combo("언어 자동 감지", korean=True)
        self.language.currentIndexChanged.connect(self._preview)
        self.preview = QTextBrowser()
        self.saved = QListWidget()
        self.saved.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.saved.currentItemChanged.connect(lambda *_: self._update_buttons())
        self.saved.itemDoubleClicked.connect(lambda _: self.load())
        self.save_button = button("저장", self.save, "primary")
        self.save_button.setToolTip("Ctrl+S")
        self.load_button = button("불러오기", self.load)
        self.delete_button = button("삭제", self.delete)

        left, right = QWidget(), QWidget()
        ll, rl = QVBoxLayout(left), QVBoxLayout(right)
        ll.setContentsMargins(0, 0, 0, 0)
        rl.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        bar.addWidget(self.language)
        bar.addStretch(1)
        bar.addWidget(self.save_button)
        ll.addWidget(self.input, 2)
        ll.addLayout(bar)
        ll.addWidget(label("문장 나누기", "section"))
        ll.addWidget(self.preview, 3)
        rl.addWidget(label("저장한 글", "section"))
        rl.addWidget(self.saved, 1)
        actions = QHBoxLayout()
        actions.addWidget(self.load_button)
        actions.addWidget(self.delete_button)
        rl.addLayout(actions)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([560, 240])
        split.setChildrenCollapsible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.addWidget(label("문장 분석", "title"))
        layout.addWidget(label("현재는 언어 감지, 문장 나누기, 저장이 됩니다. 단어·문법 분석과 해석은 3단계에서 추가됩니다.", "muted"))
        layout.addWidget(split, 1)
        self._preview()

    def current_language(self) -> str | None:
        return self.language.currentData() or textutil.detect_language(self.input.toPlainText())

    def _preview(self) -> None:
        text = self.input.toPlainText()
        self.save_button.setEnabled(bool(text.strip()))
        if not text.strip():
            self.preview.clear()
            return
        lang, c = self.current_language(), self.display.colors
        families = FONTS[lang or "ko"]
        if self.input.font().families() != families:
            font = QFont(self.input.font())
            font.setFamilies(families)
            self.input.setFont(font)
        sentences = textutil.split_sentences(text)
        rows = "".join(f"<p>{span(f'{i}. ', color=c.muted)}{span(s, lang or 'ko', self.display.font_size + 2)}</p>"
                       for i, s in enumerate(sentences, 1))
        name = NAMES.get(lang, "알 수 없음")
        self.preview.setHtml(f"<p>{span(f'언어: {name} · {len(sentences)}문장', color=c.muted)}</p>{rows}")

    def refresh(self) -> None:
        self.saved.clear()
        for t in self.db.saved_texts():
            first = " ".join(t["original"].split())
            item = QListWidgetItem(f"{first[:40]}{'…' if len(first) > 40 else ''}\n"
                                   f"{NAMES.get(t['language'], '알 수 없음')} · {t['created_at'][:10]}")
            item.setData(Qt.ItemDataRole.UserRole, t)
            self.saved.addItem(item)
        self._update_buttons()
        self._preview()

    def _update_buttons(self) -> None:
        for b in (self.load_button, self.delete_button):
            b.setEnabled(self.saved.currentItem() is not None)

    def save(self) -> None:
        text = self.input.toPlainText()
        if text.strip():
            self.db.save_text(text, self.current_language())
            self.refresh()
            self.message.emit("글을 저장했습니다.")

    def load(self) -> None:
        item = self.saved.currentItem()
        if not item:
            return
        t = item.data(Qt.ItemDataRole.UserRole)
        current = self.input.toPlainText()
        stored = {x["original"] for x in self.db.saved_texts()}
        if current.strip() and current not in stored and not confirm(
                self, "불러오기", "입력 중인 글이 저장되지 않았습니다.\n버리고 불러올까요?", "버리고 불러오기"):
            return
        self.input.setPlainText(t["original"])
        self.language.setCurrentIndex(max(0, self.language.findData(t["language"] or "")))

    def delete(self) -> None:
        item = self.saved.currentItem()
        if item and confirm(self, "저장한 글 삭제", "선택한 글을 삭제할까요?\n삭제하면 되돌릴 수 없습니다.", "삭제"):
            self.db.delete_text(item.data(Qt.ItemDataRole.UserRole)["id"])
            self.refresh()
            self.message.emit("글을 삭제했습니다.")
