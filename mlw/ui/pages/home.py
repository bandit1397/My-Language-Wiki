from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from ...db.database import LANGUAGES
from ..common import button, label


class HomePage(QWidget):
    search_requested = Signal(str)
    word_requested = Signal(object)
    review_requested = Signal()

    def __init__(self, db, dictionary, notice: str):
        super().__init__()
        self.db = db
        counts = dictionary.counts()
        self.total = sum(counts.values())
        self.by_language = " · ".join(f"{LANGUAGES[c]} {counts.get(c, 0):,}" for c in LANGUAGES)
        self.notice = label(notice, "warning")
        self.notice.setVisible(bool(notice))
        self.summary = label("", "muted")
        self.review_button = button("", self.review_requested.emit, "primary")
        self.recent = QListWidget()
        self.words = QListWidget()
        self.recent.itemActivated.connect(lambda i: self._open(i, self.search_requested))
        self.recent.itemClicked.connect(lambda i: self._open(i, self.search_requested))
        self.words.itemActivated.connect(lambda i: self._open(i, self.word_requested))
        self.words.itemClicked.connect(lambda i: self._open(i, self.word_requested))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(12)
        layout.addWidget(label("홈", "title"))
        layout.addWidget(self.notice)
        layout.addWidget(self.summary)
        layout.addWidget(self.review_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(label(
            "위 검색창에 영어·일본어·중국어 단어나 한국어 뜻을 입력하세요. "
            "초성(ㅎㄱ), 병음(xuexi), 히라가나(べんきょう), 활용형(食べました, went)으로도 찾을 수 있습니다."))
        row = QHBoxLayout()
        row.setSpacing(16)
        for title, widget in (("최근 검색", self.recent), ("최근 등록한 단어", self.words)):
            column = QVBoxLayout()
            column.addWidget(label(title, "section"))
            column.addWidget(widget)
            row.addLayout(column)
        layout.addLayout(row, 1)

    @staticmethod
    def _open(item: QListWidgetItem, signal) -> None:
        value = item.data(Qt.ItemDataRole.UserRole)
        if value is not None:
            signal.emit(value)

    def refresh(self) -> None:
        n, due = self.db.counts(), len(self.db.reviews.due())
        self.review_button.setVisible(due > 0)
        self.review_button.setText(f"오늘 복습할 단어 {due}개 시작하기")
        self.summary.setText(
            f"사전 표제어 {self.total:,}개 ({self.by_language})   |   내 단어 {n['vocabulary']:,}개   |   저장한 글 {n['texts']:,}개")
        self._fill(self.recent, [(h["query"], h["query"]) for h in self.db.search_history(15)],
                   "아직 검색한 단어가 없습니다.")
        self._fill(self.words, [(f"{v['headword']}   {v['meaning_ko']}", v)
                                for v in self.db.vocabulary()[:15]], "사전에서 단어장에 추가해 보세요.")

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
