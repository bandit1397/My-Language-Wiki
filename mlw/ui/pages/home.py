from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout,
                               QWidget)

from ...db.database import LANGUAGES
from .. import icons
from ..common import button, label
from ..theme import Display

SHORTCUTS = (("통합사전", "단어, 뜻, 초성, 병음으로 찾기"), ("문장 분석", "문장을 넣어 단어와 문법 보기"),
             ("독해 학습", "오늘의 지문 읽고 문제 풀기"), ("듣기 학습", "소리로 듣고 받아쓰기"))


class Tile(QPushButton):
    """아이콘, 이름, 설명이 있는 큰 단추."""

    def __init__(self, name: str, note: str, display: Display, slot):
        super().__init__()
        self.name, self.display = name, display
        self.setObjectName("tile")
        self.setAccessibleName(name)
        self.setAccessibleDescription(note)
        self.clicked.connect(lambda: slot())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(62, 13, 12, 13)
        layout.setSpacing(3)
        for text, kind in ((name, "section"), (note, "muted")):
            w = label(text, kind)
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(w)
        layout.addStretch(1)

    def sizeHint(self) -> QSize:
        return self.layout().sizeHint()

    def minimumSizeHint(self) -> QSize:
        return QSize(150, self.layout().heightForWidth(max(150, self.width())))

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        c = self.display.colors
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c.selected))
        p.drawRoundedRect(QRectF(14, 15, 36, 36), 9, 9)
        icons.paint(p, self.name, c.accent, QRectF(22, 23, 20, 20))
        p.end()


class HomePage(QWidget):
    search_requested = Signal(str)
    word_requested = Signal(object)
    review_requested = Signal()
    menu_requested = Signal(str)

    def __init__(self, db, dictionary, notice: str, display: Display):
        super().__init__()
        self.db = db
        counts = dictionary.counts()
        self.total = sum(counts.values())
        self.by_language = " · ".join(f"{LANGUAGES[c]} {counts.get(c, 0):,}" for c in LANGUAGES)
        self.notice = label(notice, "warning")
        self.notice.setVisible(bool(notice))
        self.headline, self.summary = label("", "heroTitle"), label("")
        self.review_button = button("", self.review_requested.emit)
        self.recent, self.words = QListWidget(), QListWidget()
        for w, signal in ((self.recent, self.search_requested), (self.words, self.word_requested)):
            w.itemActivated.connect(lambda i, signal=signal: self._open(i, signal))
            w.itemClicked.connect(lambda i, signal=signal: self._open(i, signal))

        hero = QFrame()
        hero.setObjectName("hero")
        box = QHBoxLayout(hero)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(20)
        text = QVBoxLayout()
        text.setSpacing(6)
        text.addWidget(self.headline)
        text.addWidget(self.summary)
        box.addLayout(text, 1)
        box.addWidget(self.review_button, 0, Qt.AlignmentFlag.AlignVCenter)

        tiles = QGridLayout()
        tiles.setSpacing(12)
        for i, (name, note) in enumerate(SHORTCUTS):
            tiles.addWidget(Tile(name, note, display, lambda name=name: self.menu_requested.emit(name)), 0, i)
            tiles.setColumnStretch(i, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(14)
        layout.addWidget(self.notice)
        layout.addWidget(hero)
        layout.addLayout(tiles)
        row = QHBoxLayout()
        row.setSpacing(16)
        for title, widget, part in (("최근 검색", self.recent, 2), ("최근 등록한 단어", self.words, 3)):
            column = QVBoxLayout()
            column.setSpacing(8)
            column.addWidget(label(title, "section"))
            column.addWidget(widget)
            row.addLayout(column, part)
        layout.addLayout(row, 1)
        layout.addWidget(label("검색창에서 초성(ㅎㄱ), 병음(xuexi), 일본어 발음(べんきょう, benkyou), 활용형(食べました, went)으로도 찾을 수 있습니다.", "muted"))

    @staticmethod
    def _open(item: QListWidgetItem, signal) -> None:
        value = item.data(Qt.ItemDataRole.UserRole)
        if value is not None:
            signal.emit(value)

    def refresh(self) -> None:
        n, due = self.db.counts(), len(self.db.reviews.due())
        self.headline.setText(f"오늘 복습할 단어가 {due}개 있습니다" if due else "오늘은 무엇을 공부할까요?")
        self.review_button.setVisible(due > 0)
        self.review_button.setText(f"{due}개 복습 시작하기")
        self.summary.setText(f"내 단어 {n['vocabulary']:,}개 · 저장한 글 {n['texts']:,}개\n"
                             f"사전 표제어 {self.total:,}개 ({self.by_language})")
        self._fill(self.recent, [(h["query"], h["query"]) for h in self.db.search_history(15)],
                   "아직 검색한 단어가 없습니다.")
        self._fill(self.words, [(f"{v['headword']}\n{LANGUAGES.get(v['language'], '')} · {v['meaning_ko']}", v)
                                for v in self.db.vocabulary()[:15]], "사전에서 [단어장에 추가]를 눌러 보세요.")

    @staticmethod
    def _fill(widget: QListWidget, rows: list, empty: str) -> None:
        widget.clear()
        for text, value in rows:
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, value)
            widget.addItem(item)
        if not rows:
            item = QListWidgetItem(empty)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            widget.addItem(item)
