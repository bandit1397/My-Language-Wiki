from __future__ import annotations

from urllib.parse import quote, unquote

from PySide6.QtCore import QUrl, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QTextBrowser, QVBoxLayout, QWidget

from ...study import teacher
from ..ai import OFF, AiRunner
from ..common import button, confirm, label
from ..theme import Display, span

TAG = "teacher"
EXAMPLES = ("ば~ほど와 につれて의 차이점을 알려주세요.", "put off는 어떤 상황에서 사용하나요?", "제가 자주 틀리는 문법을 알려주세요.")


class TeacherPage(QWidget):
    message = Signal(str)
    link_requested = Signal(str, str)  # 종류, 값

    def __init__(self, db, words, finder, ai: AiRunner, display: Display):
        super().__init__()
        self.db, self.words, self.finder, self.ai, self.display = db, words, finder, ai, display
        self.asking: tuple[int, str] | None = None  # (의미 검색 번호, 질문)
        self.answering: int | None = None
        self.errors: dict[int, str] = {}
        finder.found.connect(self._found)
        ai.done.connect(self._answered)
        ai.changed.connect(self._update)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self._link)
        self.input = QLineEdit()
        self.input.setPlaceholderText("한국어로 질문하세요. 궁금한 단어나 표현은 원어로 쓰면 더 잘 찾습니다.")
        self.input.setMaxLength(500)
        self.input.returnPressed.connect(self.ask)
        self.ask_button = button("질문", self.ask, "primary")
        self.stop_button = button("AI 중지", lambda: self.ai.cancel(TAG))
        self.clear_button = button("대화 지우기", self.clear)
        self.status = label("", "muted")
        row = QHBoxLayout()
        for w in (self.input, self.ask_button, self.stop_button, self.clear_button):
            row.addWidget(w, 1 if w is self.input else 0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.addWidget(label("AI 개인 선생님", "title"))
        layout.addWidget(self.status)
        layout.addWidget(self.view, 1)
        layout.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        self._update()
        self._show()

    def _update(self) -> None:
        busy = self.asking is not None or TAG in self.ai.jobs
        self.ask_button.setEnabled(not busy)
        self.stop_button.setEnabled(TAG in self.ai.jobs)
        self.clear_button.setEnabled(not busy)
        self.status.setText("사전, 문법, 내 자료를 먼저 찾고 그것을 근거로 이 컴퓨터 안의 AI가 답합니다." if self.ai.usable else
                            OFF + " 지금은 질문과 관련된 자료만 찾아 보여 줍니다.")

    def ask(self) -> None:
        question = self.input.text().strip()
        if not question or not self.ask_button.isEnabled():
            return
        self.input.clear()
        if self.finder.available:
            self.asking = (self.finder.query(question), question)
            self._update()
        else:
            self._gathered(question, [])

    def _found(self, number: int, near) -> None:
        if self.asking and self.asking[0] == number:
            question, self.asking = self.asking[1], None
            passages = [self.db.vectors.passage(*row[:4]) for row in (near or [])[:3]]
            self._gathered(question, [p for p in passages if p])

    def _gathered(self, question: str, near: list[dict]) -> None:
        last = next((c for c in reversed(self.db.study.chats(1)) if c["answer"]), None)
        sources = teacher.gather(question, self.db, self.words, near)
        chat = self.db.study.add_chat(question, sources)
        if self.ai.usable:
            previous = None
            if last:
                a = last["answer"]
                previous = (last["question"], " ".join([x["text"] for x in a["grounded"]] + [a["extra"]]))
            self.answering = chat
            self.ai.start(TAG, lambda ai: teacher.answer(ai, question, sources, previous))
        self.refresh()

    def _answered(self, tag, result, error: str) -> None:
        if tag != TAG or self.answering is None:
            return
        chat, self.answering = self.answering, None
        if result:
            self.db.study.set_answer(chat, result)
        else:
            self.errors[chat] = error
        self.refresh()

    def _show(self) -> None:
        c, d, out = self.display.colors, self.display, []
        for chat in self.db.study.chats():
            out.append(f"<h4>{span('질문  ', color=c.accent)}{span(chat['question'])}</h4>")
            a, sources = chat["answer"], chat["sources"]
            if a:
                out.append(f"<p>{span('AI 생성 · ' + a['model'] + ' · 틀릴 수 있으니 근거를 확인하세요', color=c.accent)}</p>")
                if a["grounded"]:
                    out.append(f"<p>{span('자료에 근거한 설명', bold=True)}</p>")
                    out += [f"<p>{span(x['text'])} {span(' '.join(f'[{n}]' for n in x['sources']), color=c.muted)}</p>" for x in a["grounded"]]
                if a["extra"]:
                    out.append(f"<p>{span('AI의 추가 설명 (자료에 없는 내용)', bold=True)}<br>{span(a['extra']).replace(chr(10), '<br>')}</p>")
                if not a["enough"]:
                    out.append(f"<p>{span('찾은 자료만으로는 충분히 답하기 어려운 질문입니다.', color=c.muted)}</p>")
            elif chat["id"] == self.answering:
                out.append(f"<p>{span('AI가 답하는 중입니다. 컴퓨터에 따라 몇 분 걸릴 수 있습니다.', color=c.accent)}</p>")
            elif chat["id"] in self.errors:
                out.append(f"<p>{span(self.errors[chat['id']], color=c.accent)}</p>")
            if sources:
                out.append(f"<p>{span('찾은 자료', bold=True)}</p>")
            for i, s in enumerate(sources, 1):
                title = span(f"[{i}] {s['title']}", "ja", color=c.accent if s["link"] else "")
                if s["link"]:
                    kind, _, value = s["link"].partition(":")
                    title = f'<a href="{kind}:{quote(value, safe="")}" style="text-decoration:none;">{title}</a>'
                text = s["text"] if len(s["text"]) <= 220 else s["text"][:220] + "…"
                out.append(f"<p>{title} {span(teacher.KINDS[s['kind']] + ' · ' + s['where'], color=c.muted)}<br>"
                           + "<br>".join(span(line, "ja", max(8, d.font_size - 1)) for line in text.splitlines()) + "</p>")
            if not sources:
                out.append(f"<p>{span('관련된 자료를 찾지 못했습니다. 궁금한 단어나 표현을 원어로 적어 보세요.', color=c.muted)}</p>")
        if not out:
            out = [f"<p>{span('이렇게 물어보세요', bold=True)}</p>"] + [
                f'<p><a href="ask:{quote(x, safe="")}" style="text-decoration:none;">{span(x, "ja", color=c.accent)}</a></p>' for x in EXAMPLES]
        self.view.setHtml("".join(out))
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum())
        if self.db.study.chats(1):  # 마지막 질문이 위에 오게 한다
            self.view.find(self.db.study.chats(1)[0]["question"][:40], self.view.document().FindFlag.FindBackward)
            cursor = self.view.textCursor()
            cursor.clearSelection()
            self.view.setTextCursor(cursor)
            bar.setValue(bar.value() + self.view.cursorRect().top())

    def _link(self, url: QUrl) -> None:
        kind, _, value = url.toString(QUrl.ComponentFormattingOption.FullyEncoded).partition(":")
        if kind == "ask":
            self.input.setText(unquote(value))
            self.ask()
        else:
            self.link_requested.emit(kind, unquote(value))

    def clear(self) -> None:
        if confirm(self, "대화 지우기", "AI 선생님과의 대화를 모두 지울까요?\n되돌릴 수 없습니다.", "지우기"):
            self.db.study.clear_chats()
            self.errors.clear()
            self.refresh()
