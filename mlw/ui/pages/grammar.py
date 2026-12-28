from __future__ import annotations

from urllib.parse import quote, unquote

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QSplitter, QTextBrowser, QVBoxLayout, QWidget

from ...db.database import LANGUAGES
from ...study import grammar
from ..speech import Item
from ..common import button, label, language_combo
from ..theme import Display, span


def quiz_html(d: Display, language: str, number: int, question: str, options: list[str], answer: str, chosen: str | None,
              reason: str, link: str) -> str:
    """객관식 문제 하나. 고른 뒤에만 정답과 해설을 보여 준다. 색뿐 아니라 글자로도 맞고 틀림을 알린다."""
    c = d.colors
    out = [f"<p>{span(f'{number}. ', bold=True)}{span(question, language, bold=True)}</p><p>"]
    for i, option in enumerate(options):
        text = span(f"{i + 1}) ", color=c.muted) + span(option, language, color=c.accent if chosen is None else "")
        if chosen is None:
            text = f'<a href="{link}:{i}" style="text-decoration:none;">{text}</a>'
        elif option == answer:
            text += span("  ← 정답", color=c.good, bold=True)
        elif option == chosen:
            text += span("  ← 내가 고른 답 (틀림)", bold=True)
        out.append(("<br>" if i else "") + text)
    out.append("</p>")
    if chosen is not None:
        out.append(f"<p>{span('맞았습니다. ' if chosen == answer else '틀렸습니다. ', bold=True)}{span(reason)}</p>")
        out.append(f'<p><a href="{link}:again">{span("다시 풀기", color=c.accent)}</a></p>')
    return "".join(out)


class GrammarPage(QWidget):
    message = Signal(str)
    wiki_requested = Signal(int)
    speak = Signal(object)

    def __init__(self, db, display: Display):
        super().__init__()
        self.db, self.display = db, display
        self.item: grammar.Item | None = None
        self.chosen: dict[int, str] = {}  # 이번에 고른 답
        self.search = QLineEdit()
        self.search.setPlaceholderText("한국어 뜻이나 문법 이름으로 찾기 (예: 하면 할수록, ば ほど, so that)")
        self.search.setClearButtonEnabled(True)
        self.search.setMaxLength(100)
        self.search.textChanged.connect(lambda _: self.fill())
        self.language = language_combo()
        self.language.currentIndexChanged.connect(lambda _: self.fill())
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(lambda item, _: item and self._chosen(item))
        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.anchorClicked.connect(self._link)
        self.wiki_button = button("Wiki 문서로 만들기", self.to_wiki)
        left = QWidget()
        box = QVBoxLayout(left)
        box.setContentsMargins(0, 0, 0, 0)
        for w in (self.search, self.language):
            box.addWidget(w)
        box.addWidget(self.list, 1)
        right = QWidget()
        box = QVBoxLayout(right)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.detail, 1)
        row = QHBoxLayout()
        row.addWidget(self.wiki_button)
        row.addStretch(1)
        box.addLayout(row)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([330, 610])
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.addWidget(label("문법 백과사전", "title"))
        layout.addWidget(split, 1)
        self.fill()
        self._show()

    def refresh(self) -> None:
        self._show()

    def fill(self) -> None:
        query, language = self.search.text().strip(), self.language.currentData()
        found = grammar.search(query, language) if query else sorted(
            grammar.search("", language), key=lambda x: (x.language, x.level.replace("초급", "1").replace("중급", "2").replace("고급", "3")
                                                         if x.language != "ja" else str(5 - int(x.level[1]))))
        self.list.blockSignals(True)
        self.list.clear()
        for x in found:
            item = QListWidgetItem(f"{x.title}\n{LANGUAGES[x.language]} {x.level} · {x.texts['뜻']}")
            item.setData(Qt.ItemDataRole.UserRole, x.key)
            self.list.addItem(item)
            if self.item and x.key == self.item.key:
                self.list.setCurrentItem(item)
        if not found:
            item = QListWidgetItem("찾은 문법이 없습니다.\n내장된 항목이 많지 않아 없는 문법도 있습니다.")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(item)
        self.list.blockSignals(False)

    def _chosen(self, item: QListWidgetItem) -> None:
        if key := item.data(Qt.ItemDataRole.UserRole):
            self.open(key)

    def open(self, key: str) -> None:
        if (found := grammar.get(key)) is None:
            return
        if self.item is None or found.key != self.item.key:
            self.chosen = {}
        self.item = found
        self._show()
        self.detail.verticalScrollBar().setValue(0)

    def _show(self) -> None:
        c, d, x = self.display.colors, self.display, self.item
        self.wiki_button.setEnabled(x is not None)
        if x is None:
            self.detail.setHtml(f"<p>{span('왼쪽에서 문법을 고르세요.', color=c.muted)}</p><p>{span(grammar.SOURCE, color=c.muted)}</p>")
            return

        def pair(text: str, korean: str, name: str = "") -> str:
            return (f"<p>{span(name + '  ', color=c.muted) if name else ''}{span(text, x.language, d.font_size + 2)}"
                    + f'  <a href="say:{quote(text, safe="")}" style="text-decoration:none;">{span("듣기", color=c.accent)}</a>'
                    + (f"<br>{span(korean, color=c.muted)}" if d.show_translation else "") + "</p>")

        out = [f"<p>{span(x.title, x.language, d.font_size + 8, bold=True)}</p>",
               f"<p>{span(f'{LANGUAGES[x.language]} · {x.level} 추정', color=c.muted)}</p>"]
        out += [f"<p>{span(k + '  ', color=c.muted)}{span(x.texts[k], x.language if k == '공식' else 'ko')}</p>"
                for k in ("뜻", "공식", "조건", "위치", "상황") if x.texts.get(k)]
        out.append(f"<h4>{span('예문')}</h4>" + "".join(pair(*r) for r in x.rows["예"]))
        forms = [(f, r) for f in grammar.FORMS for r in x.rows.get(f, [])]
        if forms:
            out.append(f"<h4>{span('형태 바꾸기')}</h4>" + "".join(pair(*r, f + "형") for f, r in forms))
        if x.texts.get("예외"):
            out.append(f"<h4>{span('예외와 주의')}</h4><p>{span(x.texts['예외'], x.language)}</p>")
        if x.rows.get("유사"):
            out.append(f"<h4>{span('비슷한 문법과 비교')}</h4>" + "".join(
                f"<p>{span(a, x.language, bold=True)}<br>{span(b, x.language)}</p>" for a, b in x.rows["유사"]))
        if x.rows.get("실수"):
            out.append(f"<h4>{span('자주 틀리는 사례')}</h4>" + "".join(
                f"<p>{span('틀림  ', color=c.muted)}{span(a, x.language)}<br>{span('맞음  ', color=c.good)}{span(b, x.language)}<br>{span(why)}</p>"
                for a, b, why in x.rows["실수"]))
        if others := grammar.related(x):
            out.append(f"<h4>{span('다른 언어의 대응 표현')}</h4>")
            for o in others:
                out.append(f'<p>{span(LANGUAGES[o.language] + "  ", color=c.muted)}<a href="open:{quote(o.key, safe="")}" style="text-decoration:none;">'
                           f'{span(o.title, o.language, color=c.accent)}</a><br>{span(o.rows["예"][0][0], o.language)}'
                           + (f'<br>{span(o.rows["예"][0][1], color=c.muted)}' if d.show_translation else "") + "</p>")
        out.append(f"<h4>{span('연습 문제')}</h4>")
        for i, q in enumerate(x.rows["문제"]):
            out.append(quiz_html(d, x.language, i + 1, q[0], grammar.options(q, x.key), q[1], self.chosen.get(i), q[4], f"pick:{i}"))
        right, total = self.db.study.score("grammar", x.key)
        history = f"지금까지 {total}번 풀어 {right}번 맞았습니다." if total else "아직 풀지 않았습니다."
        out.append(f"<h4>{span('내 학습 기록')}</h4><p>{span(history)}</p><p>{span(grammar.SOURCE, color=c.muted)}</p>")
        position = self.detail.verticalScrollBar().value()
        self.detail.setHtml("".join(out))
        self.detail.verticalScrollBar().setValue(position)

    def _link(self, url: QUrl) -> None:
        kind, _, value = url.toString(QUrl.ComponentFormattingOption.FullyEncoded).partition(":")
        if kind == "say":
            self.speak.emit([Item(unquote(value), self.item.language)])
        elif kind == "open":
            self.open(unquote(value))
            self.fill()
        elif kind == "pick":
            number, _, choice = value.partition(":")
            quiz = self.item.rows["문제"][int(number)]
            if choice == "again":
                self.chosen.pop(int(number), None)
            elif int(number) not in self.chosen:
                picked = grammar.options(quiz, self.item.key)[int(choice)]
                self.chosen[int(number)] = picked
                self.db.study.record("grammar", self.item.key, quiz[0], self.item.language, picked, picked == quiz[1])
            self._show()

    def to_wiki(self) -> None:
        """내 정리를 덧붙일 수 있게 Wiki 문서로 만든다. 이미 있으면 그 문서를 연다."""
        x = self.item
        page = self.db.wiki.by_origin(f"grammar:{x.key}")
        if page is None:
            title = x.title if self.db.wiki.by_title(x.title) is None else f"{x.title} ({LANGUAGES[x.language]} 문법)"
            try:
                page_id = self.db.wiki.create(title, grammar.markdown(x), "grammar", x.language, x.level, author="auto",
                                              origin=f"grammar:{x.key}", source="내장 문법 자료 (AI로 작성, 감수 전)")
            except ValueError:
                self.message.emit("같은 제목의 Wiki 문서가 이미 있습니다.")
                return
            self.message.emit("Wiki 문서를 만들었습니다. '내 정리'에 메모를 덧붙여 보세요.")
        else:
            page_id = page["id"]
        self.wiki_requested.emit(page_id)
