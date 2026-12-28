from __future__ import annotations

import difflib
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QPlainTextEdit, QSplitter, QTextBrowser, QVBoxLayout, QWidget

from ...core.textutil import detect_language
from ...db.database import LANGUAGES
from ...study import teacher
from ..ai import OFF, AiRunner
from ..common import button, confirm, label, language_combo
from ..theme import Display, span

MAX_CHARS = 800


def changes(old: str, new: str, language: str, d: Display) -> str:
    """고친 곳을 표시한 글. 지운 말은 취소선, 넣은 말은 굵은 밑줄로 색 없이도 구분된다."""
    def split(text: str) -> list[str]:
        return re.findall(r"\s+|[A-Za-z0-9'’]+|.", text, re.S)
    a, b, out = split(old), split(new), []
    for kind, i, j, k, m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if kind == "equal":
            out.append(span("".join(a[i:j]), language))
            continue
        if j > i:
            out.append(f"<s>{span(''.join(a[i:j]), language, color=d.colors.muted)}</s>")
        if m > k:
            out.append(f"<u>{span(''.join(b[k:m]), language, color=d.colors.good, bold=True)}</u>")
    return "".join(out).replace("\n", "<br>")


class WritingPage(QWidget):
    message = Signal(str)
    analyze_requested = Signal(str)

    def __init__(self, db, ai: AiRunner, display: Display):
        super().__init__()
        self.db, self.ai, self.display = db, ai, display
        self.current: int | None = None
        self.error = ""
        ai.done.connect(self._done)
        ai.changed.connect(self._update)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText(f"영어·일본어·중국어로 글을 써 보세요. ({MAX_CHARS}자까지)")
        self.input.textChanged.connect(self._update)
        self.language = language_combo("언어 자동 감지")
        self.language.currentIndexChanged.connect(lambda _: self._update())
        self.fix_button = button("AI 첨삭", self.correct, "primary")
        self.stop_button = button("AI 중지", lambda: [self.ai.cancel(t) for t in self._running()])
        self.analyze_button = button("AI 없이 단어·문법 분석", lambda: self.analyze_requested.emit(self.input.toPlainText()))
        self.delete_button = button("기록 삭제", self.delete)
        self.status = label("", "muted")
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(self._open)
        self.list.itemActivated.connect(self._open)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)

        def column(*items) -> QWidget:
            w = QWidget()
            box = QVBoxLayout(w)
            box.setContentsMargins(0, 0, 0, 0)
            for item, stretch in items:
                box.addLayout(item, stretch) if isinstance(item, QHBoxLayout) else box.addWidget(item, stretch)
            return w

        def row(*widgets) -> QHBoxLayout:
            r = QHBoxLayout()
            for w in widgets:
                r.addWidget(w)
            r.addStretch(1)
            return r

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(column((label("첨삭 기록", "section"), 0), (self.list, 1), (row(self.delete_button), 0)))
        split.addWidget(column((self.input, 2), (row(self.language, self.fix_button, self.stop_button, self.analyze_button), 0),
                               (self.status, 0), (self.view, 3)))
        split.setSizes([250, 690])
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.addWidget(label("작문 첨삭", "title"))
        layout.addWidget(split, 1)
        self.refresh()

    def _running(self) -> list:
        return [t for t in self.ai.jobs if isinstance(t, tuple) and t[0] == "writing"]

    def _language(self) -> str | None:
        return self.language.currentData() or detect_language(self.input.toPlainText())

    def _update(self) -> None:
        text = self.input.toPlainText().strip()
        ready = bool(text) and self._language() in LANGUAGES
        running = bool(self._running())
        self.fix_button.setEnabled(ready and len(text) <= MAX_CHARS and self.ai.usable and not running)
        self.analyze_button.setEnabled(ready)
        self.stop_button.setEnabled(running)
        self.delete_button.setEnabled(self.current is not None and not running)
        if running:
            note = "AI가 글을 고치는 중입니다. 컴퓨터에 따라 몇 분 걸릴 수 있습니다."
        elif not self.ai.usable:
            note = OFF + " 첨삭에는 AI가 필요합니다. 단어·문법 분석은 AI 없이 됩니다."
        elif len(text) > MAX_CHARS:
            note = f"{len(text)}자입니다. {MAX_CHARS}자까지 고칠 수 있으니 나누어 넣어 주세요."
        else:
            note = self.error
        self.status.setText(note)

    def refresh(self) -> None:
        self.list.clear()
        self.rows = {w["id"]: w for w in self.db.study.writings()}
        if self.current not in self.rows:
            self.current = None
        for w in self.rows.values():
            first = " ".join(w["original"].split())
            item = QListWidgetItem(f"{first[:40]}{'…' if len(first) > 40 else ''}\n{LANGUAGES[w['language']]} · {w['created_at'][:10]}")
            item.setData(Qt.ItemDataRole.UserRole, w["id"])
            self.list.addItem(item)
            if w["id"] == self.current:
                self.list.setCurrentItem(item)
        self._update()
        self._show()

    def correct(self) -> None:
        text, language = self.input.toPlainText().strip(), self._language()
        self.error = ""
        self.ai.start(("writing", text, language), lambda ai: teacher.correct(ai, text, language))

    def _done(self, tag, result, error: str) -> None:
        if not isinstance(tag, tuple) or tag[0] != "writing":
            return
        self.error = error
        if result:
            self.current = self.db.study.add_writing(tag[1], tag[2])
            self.db.study.set_correction(self.current, result)
        self.refresh()

    def _open(self, item: QListWidgetItem) -> None:
        self.current = item.data(Qt.ItemDataRole.UserRole)
        self._update()
        self._show()

    def _show(self) -> None:
        c, w = self.display.colors, self.rows.get(self.current)
        if w is None or not w["correction"]:
            self.view.setHtml(f"<p>{span('글을 쓰고 [AI 첨삭]을 누르면 고친 글과 이유가 여기에 나옵니다.', color=c.muted)}</p>")
            return
        fix, lang = w["correction"], w["language"]
        out = [f"<p>{span('AI 생성 · ' + fix['model'] + ' · 틀릴 수 있으니 확인하세요', color=c.accent)}</p>",
               f"<h4>{span('고친 곳')}</h4><p>{changes(w['original'], fix['corrected'], lang, self.display)}</p>",
               f"<h4>{span('고친 글')}</h4><p>{span(fix['corrected'], lang).replace(chr(10), '<br>')}</p>"]
        if fix["points"]:
            out.append(f"<h4>{span('고친 이유')}</h4>" + "".join(
                f"<p>{span(a, lang)} → {span(b or '(삭제)', lang, bold=True)}<br>{span(why)}</p>" for a, b, why in fix["points"]))
        if fix["comment"]:
            out.append(f"<h4>{span('총평')}</h4><p>{span(fix['comment'])}</p>")
        self.view.setHtml("".join(out) + f"<h4>{span('내가 쓴 글')}</h4><p>{span(w['original'], lang).replace(chr(10), '<br>')}</p>")

    def delete(self) -> None:
        if self.current and confirm(self, "첨삭 기록 삭제", "이 글과 첨삭 결과를 삭제할까요?\n되돌릴 수 없습니다.", "삭제"):
            self.db.study.delete_writing(self.current)
            self.current = None
            self.refresh()
