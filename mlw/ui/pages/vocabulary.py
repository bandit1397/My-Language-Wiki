from __future__ import annotations

import datetime as dt

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from ...db.database import LANGUAGES
from ...study import srs
from ..speech import Item
from ..common import button, confirm, label, language_combo
from ..theme import FONTS, Display

MEMO = 4


class VocabularyPage(QWidget):
    word_requested = Signal(object)
    message = Signal(str)
    speak = Signal(object)

    def __init__(self, db, display: Display):
        super().__init__()
        self.db, self.display, self._loading = db, display, False
        self.filter = language_combo()
        self.filter.currentIndexChanged.connect(self.refresh)
        self.count = label("", "muted")
        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(["단어", "발음", "뜻", "언어", "메모 (눌러서 입력)", "등록일", "숙련도", "정답률", "다음 복습"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        for column in (2, MEMO):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        header.setResizeContentsPrecision(100)  # 폭은 보이는 줄 근처 100줄만 보고 정한다
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self.table.itemChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.open_button = button("사전에서 보기", self.open_entry)
        self.listen_button = button("발음 듣기", self.say)
        self.delete_button = button("선택한 단어 삭제", self.delete)

        bar = QHBoxLayout()
        bar.addWidget(self.filter)
        bar.addWidget(self.count, 1)
        bar.addWidget(self.listen_button)
        bar.addWidget(self.open_button)
        bar.addWidget(self.delete_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.addWidget(label("개인 단어장", "title"))
        layout.addLayout(bar)
        layout.addWidget(self.table, 1)
        self.history = label("", "muted")
        self.history.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.history)

    def refresh(self) -> None:
        rows, learned = self.db.reviews.everything(self.filter.currentData()), self.db.reviews.words()
        today = dt.date.today()
        self._loading = True
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(0)
        self.table.verticalHeader().setDefaultSectionSize(self.display.font_size * 2 + 14)
        self.table.setRowCount(len(rows))
        colors = self.display.colors.languages
        for r, v in enumerate(rows):
            reading = v["reading"] if self.display.show_reading else ""
            values = (v["headword"], reading, v["meaning_ko"], LANGUAGES.get(v["language"], ""), v["memo"],
                      v["created_at"][:10], srs.LEVELS[srs.level(v)], "", "")
            if one := learned.get(v["id"]):
                values = (*values[:7], f"{round(100 * one['right'] / one['total'])}%", "")
            if v["due"]:
                due = dt.datetime.fromisoformat(v["due"]).astimezone().date()
                values = (*values[:8], due.isoformat() if due > today else "오늘")
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 0:
                    font = QFont()
                    font.setFamilies(FONTS[v["language"]])
                    item.setFont(font)
                    item.setData(Qt.ItemDataRole.UserRole, v)
                if col == 3 and value in colors:
                    item.setForeground(QColor(colors[value][0]))
                if col != MEMO:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r, col, item)
        # 자동 폭 조절을 켜 두면 칸을 넣을 때마다 모든 줄을 다시 재서 단어가 많을 때 멈춘다
        for column in range(self.table.columnCount()):
            if column not in (2, MEMO):
                self.table.resizeColumnToContents(column)
        self.table.setUpdatesEnabled(True)
        self.learned = learned
        self._loading = False
        self.count.setText(f"{len(rows)}개" if rows else "등록한 단어가 없습니다. 사전에서 '단어장에 추가'를 누르세요.")
        self._update_buttons()

    def selected(self) -> list[dict]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in rows]

    def _update_buttons(self) -> None:
        if self._loading:
            return
        chosen = self.selected()
        self.delete_button.setEnabled(bool(chosen))
        self.listen_button.setEnabled(bool(chosen))
        self.open_button.setEnabled(len(chosen) == 1)
        self.history.setText(self._history(chosen[0]) if len(chosen) == 1 else "단어 하나를 고르면 학습 기록이 나옵니다.")

    def _history(self, v: dict) -> str:
        one = self.learned.get(v["id"])
        text = f"찾아본 횟수 {v['lookups']}번"
        if one:
            text += (f" · 처음 학습 {one['first'][:10]} · 최근 학습 {one['last'][:10]} · 학습 {one['total']}번"
                     f" (정답 {one['right']}번, 오답 {one['total'] - one['right']}번)")
        else:
            text += " · 아직 복습하지 않은 단어"
        return text + (f"\n만난 문장: {v['source']}" if v["source"] else "")

    def _edited(self, item: QTableWidgetItem) -> None:
        if not self._loading and item.column() == MEMO:
            self.db.set_memo(self.table.item(item.row(), 0).data(Qt.ItemDataRole.UserRole)["id"], item.text())
            self.message.emit("메모를 저장했습니다.")

    def say(self) -> None:
        self.speak.emit([Item(v["headword"], v["language"], v["reading"] if v["language"] != "en" else "") for v in self.selected()])

    def open_entry(self) -> None:
        if chosen := self.selected():
            self.word_requested.emit(chosen[0])

    def delete(self) -> None:
        chosen = self.selected()
        if chosen and confirm(self, "단어 삭제", f"단어 {len(chosen)}개를 단어장에서 삭제할까요?\n메모도 함께 삭제됩니다.", "삭제"):
            for v in chosen:
                self.db.delete_vocabulary(v["id"])
            self.refresh()
            self.message.emit(f"단어 {len(chosen)}개를 삭제했습니다.")
