from __future__ import annotations

import re
from urllib.parse import quote, unquote

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QSplitter, QTextBrowser, QVBoxLayout, QWidget

from ...core import japanese
from ...core.search import EXACT, FUZZY, search
from ...db.database import LANGUAGES
from ...nlp import compound
from ..common import button, confirm, label
from ..speech import Item
from ..theme import Display, span

HAN = re.compile(r"[\u3400-\u9fff]")


def link(target: str, text: str, lang: str, color: str) -> str:
    return f'<a style="text-decoration:none" href="{target}">{span(text, lang, color=color)}</a>'


def entry_html(e: dict, d: Display, speak: bool = False) -> str:
    c, lang = d.colors, e["language"]
    muted = lambda text, language="ko": span(text, language, color=c.muted)
    big = d.cjk_size if lang in ("ja", "zh") else max(d.font_size + 9, 18)
    out = ["<p>" + span(e["headword"], lang, big, bold=True)]
    if e["alt_form"]:
        out.append("&nbsp;&nbsp;" + span(f"번체 {e['alt_form']}", lang, d.font_size + 3, c.muted))
    out.append("</p>")
    line = muted(" · ".join([LANGUAGES[lang]] + ([e["level"]] if e["level"] else [])))
    if e["reading"] and d.show_reading:
        line = span(e["reading"], lang, d.font_size + 2, c.accent) + "&nbsp;&nbsp;&nbsp;" + line
    out.append(f"<p>{line}</p>")
    if e["forms"]:
        out.append("<p>" + muted("다른 표기: ") + span(e["forms"], lang) + "</p>")

    main = [k for k in e["korean"] if k["kind"] != "cognate"]
    cognates = [k for k in e["korean"] if k["kind"] == "cognate"]
    if main:
        out.append("<h3>한국어 뜻</h3>")
        if main[0]["kind"] == "ambiguous":
            out.append("<p>" + muted("발음이 여러 개인 글자입니다. 아래 뜻 중 일부는 다른 발음일 때의 뜻일 수 있으니 영어 뜻과 함께 확인하세요.") + "</p>")
        out.append("<ol>")
        for k in main:
            out.append("<li>" + span(k["word"], bold=True) + (muted(f"  [{k['pos']}]") if k["pos"] else ""))
            if k["definition"]:
                out.append("<br>" + muted(k["definition"]))
            out.append("</li>")
        out.append("</ol>")
    elif verb := e["base_verb"]:
        out.append(f"<h3>동사 {link('entry:%d' % verb['id'], verb['headword'], lang, c.accent)}의 뜻</h3>")
        out.append("<p>" + muted("이 단어 자체의 한국어 뜻 자료는 없어, 모양이 이어지는 동사의 뜻을 보여 줍니다. "
                                 "보통 '~하기'나 '~한 것'으로 바꾸어 이해하면 되지만, 이 단어만의 뜻이 따로 있을 수 있으니 "
                                 "아래 뜻풀이와 함께 확인하세요.") + "</p><ol>")
        for k in verb["korean"]:
            out.append("<li>" + span(k["word"], bold=True) + (muted(f"  [{k['pos']}]") if k["pos"] else "")
                       + ("<br>" + muted(k["definition"]) if k["definition"] else "") + "</li>")
        out.append("</ol>")
    else:
        out.append("<p>" + muted("이 단어는 한국어 뜻 자료가 없습니다. 아래 원어 사전의 뜻풀이를 참고하세요.") + "</p>")
    if cognates:
        out.append("<h3>같은 한자를 쓰는 한국어 단어</h3><p>")
        out.append("<br>".join(span(k["word"], bold=True) + "  " + muted(k["definition"]) for k in cognates))
        out.append("<br>" + muted("한자만 같고 실제 뜻은 다를 수 있습니다.") + "</p>")
    if e["senses"]:
        out.append(f"<h3>{'뜻풀이' if e['source_kind'] == 'sample' else '영어 뜻풀이'}</h3><ol>")
        previous = None
        language = lang if e["source_kind"] == "sample" else "en"
        for s in e["senses"]:
            pos = f"[{s['pos']}] " if s["pos"] and s["pos"] != previous else ""
            previous = s["pos"] or previous
            out.append("<li>" + muted(pos) + span(s["definition"], language) + "</li>")
        out.append("</ol>")
    if e["note"]:
        out.append("<h3>참고</h3><p>" + span(e["note"], lang if lang != "en" else "ko") + "</p>")
    if forms := japanese.conjugate(e["headword"], e["conjugation"]):
        group = next((g for k, g in japanese.GROUPS.items() if e["conjugation"].startswith(k)), "")
        out.append(f"<h3>활용</h3><p>{muted(f'{group} · 규칙에 따라 만든 표입니다.')}</p><table cellpadding='4'>")
        for i in range(0, len(forms), 3):
            cells = "".join(f"<td>{muted(n)}</td><td>{span(f, lang)}&nbsp;&nbsp;</td>" for n, f in forms[i:i + 3])
            out.append(f"<tr>{cells}</tr>")
        out.append("</table>")
    if e["examples"]:
        out.append("<h3>예문</h3>")
        for i, x in enumerate(e["examples"]):
            out.append("<p>" + span(x["text"], lang, d.font_size + 2) + ("  " + link(f"say:{i}", "듣기", "ko", c.accent) if speak else ""))
            if x["reading"] and d.show_reading:
                out.append("<br>" + span(x["reading"], lang, color=c.accent))
            if d.show_translation and (x["ko"] or x["en"]):
                out.append("<br>" + (span(x["ko"]) if x["ko"] else span(x["en"], "en")))
            if x["credit"]:
                out.append("<br>" + span(x["credit"], size=max(d.font_size - 2, 8), color=c.muted))
            out.append("</p>")
        if d.show_reading and any(x["reading_auto"] and x["reading"] for x in e["examples"]):
            out.append("<p>" + muted("예문의 읽기는 자동으로 붙인 것이라 틀릴 수 있습니다.") + "</p>")
    if e["level"]:
        out.append("<p>" + muted("시험 등급은 비공식 자료에 따른 참고용입니다.") + "</p>")
    return "".join(out)


def compound_html(x: compound.Compound, d: Display) -> str:
    c = d.colors
    part = lambda word, number, meaning: ("<li>" + (link(f"entry:{number}", word, "zh", c.accent) if number else span(word, "zh"))
                                          + span(f"  {meaning}", bold=True) + "</li>")
    return ("<p>" + span(x.word, "zh", d.cjk_size, bold=True) + "</p><p>"
            + (span(x.reading, "zh", d.font_size + 2, c.accent) + "&nbsp;&nbsp;&nbsp;" if d.show_reading else "")
            + span("중국어", color=c.muted) + "</p><h3>두 단어를 합친 뜻</h3><p>" + span(x.meaning, size=d.font_size + 2, bold=True)
            + "</p><ol>" + part(x.head, x.head_id, x.head_meaning) + part(x.tail, x.tail_id, x.tail_meaning) + "</ol><p>"
            + span("사전에 없는 말이라 두 단어의 뜻을 합쳐 보인 것입니다. 실제로 쓰는 이름과 다를 수 있습니다. "
                   "단어를 누르면 사전의 뜻을 모두 볼 수 있습니다.", color=c.muted) + "</p>")


def side_html(e: dict, d: Display, saved: dict | None, words: list[dict], learned: dict | None = None) -> str:
    c, lang, out = d.colors, e["language"], []
    if chars := list(dict.fromkeys(HAN.findall(e["headword"] + e["alt_form"]))):
        out.append("<h4>한자 보기</h4><p>" + "&nbsp;&nbsp;".join(
            link(f"hanja:{quote(ch)}", ch, lang, c.accent) for ch in chars[:12]) + "</p>")
    for kind, title in (("synonym", "비슷한 말"), ("antonym", "반대말"), ("related", "관련 단어")):
        if items := e["relations"][kind]:
            out.append(f"<h4>{title}</h4><p>" + "<br>".join(
                link(f"search:{quote(w.split('(')[0])}", w, lang, c.accent) for w in items) + "</p>")
    if words:
        out.append("<h4>이 단어가 들어간 말</h4><p>" + "<br>".join(
            link(f"entry:{w['id']}", w["headword"], lang, c.accent)
            + (span(f"  {w['reading']}", lang, color=c.muted) if d.show_reading else "") for w in words) + "</p>")
    out.append("<h4>학습 이력</h4><p>")
    if saved:
        out.append(span(f"단어장 등록: {saved['created_at'][:10]}"))
        out.append("<br>" + span(f"찾아본 횟수: {saved['lookups']}번"))
        if learned:
            out.append("<br>" + span(f"학습 {learned['total']}번, 정답 {learned['right']}번") + "<br>" + span(f"최근 학습: {learned['last'][:10]}"))
        if saved["source"]:
            out.append("<br>" + span("만난 문장: ", color=c.muted) + span(saved["source"], lang))
        if saved["memo"]:
            out.append("<br>" + span(f"메모: {saved['memo']}"))
    else:
        out.append(span("단어장에 없는 단어입니다.", color=c.muted))
    out.append("</p><h4>출처</h4><p>" + span(f"표제어·뜻풀이: {e['source_name']}") + "<br>"
               + span(e["source_license"], color=c.muted))
    if e["source_kind"] != "sample" and (e["korean"] or e["base_verb"]):
        out.append("<br>" + span("한국어 뜻: 국립국어원 한국어기초사전") + "<br>" + span("CC BY-SA 2.0 KR", color=c.muted))
    return "".join(out) + "</p>"


class DictionaryPage(QWidget):
    search_requested = Signal(str)
    entry_requested = Signal(int)
    hanja_requested = Signal(str)
    side_changed = Signal(str)
    message = Signal(str)
    speak = Signal(object)

    def __init__(self, db, words, display: Display):
        super().__init__()
        self.db, self.words, self.display, self.current = db, words, display, None
        self.compound = None
        self.status = label("검색어를 입력하세요.", "muted")
        self.results = QListWidget()
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.currentItemChanged.connect(self._selected)
        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.anchorClicked.connect(self._say_example)
        self.listen_button = button("발음 듣기", self.say)
        self.listen_button.setEnabled(False)
        self.vocab_button = button("단어장에 추가", self.toggle_vocabulary, "primary")
        self.vocab_button.setEnabled(False)

        left, right = QWidget(), QWidget()
        ll, rl = QVBoxLayout(left), QVBoxLayout(right)
        ll.setContentsMargins(0, 0, 0, 0)
        rl.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.status)
        ll.addWidget(self.results, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(self.listen_button)
        bar.addWidget(self.vocab_button)
        rl.addLayout(bar)
        rl.addWidget(self.detail, 1)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([260, 520])
        split.setChildrenCollapsible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.addWidget(label("통합사전", "title"))
        layout.addWidget(split, 1)

    def run_search(self, query: str, language: str) -> int:
        hits = search(self.words, query, language)
        self.results.clear()
        extra = compound.split(query, self.words) if language in ("", "zh") else None
        for h in hits:
            reading = f"  {h.reading}" if h.reading and self.display.show_reading else ""
            tag = f" · {h.match}" if h.match.startswith("활용형") else ""
            item = QListWidgetItem(f"{h.headword}{reading}\n{LANGUAGES[h.language]}{tag} · {h.meaning}")
            item.setToolTip(h.match)
            item.setData(Qt.ItemDataRole.UserRole, h.entry_id)
            self.results.addItem(item)
        if extra:  # 다른 언어의 정확한 결과 다음, 비슷한 단어보다는 앞
            item = QListWidgetItem(f"{extra.word}{'  ' + extra.reading if self.display.show_reading else ''}\n중국어 · {extra.meaning}")
            item.setToolTip("두 단어를 합친 뜻")
            item.setData(Qt.ItemDataRole.UserRole, extra)
            self.results.insertItem(sum(h.match == EXACT for h in hits), item)
        if extra and not any(h.match == EXACT for h in hits):
            self.status.setText("사전에 없는 말이라 두 단어를 합친 뜻을 보여 줍니다.")
            self.results.setCurrentRow(0)
        elif hits:
            self.status.setText(f"정확한 결과가 없어 비슷한 단어 {len(hits)}개를 찾았습니다." if hits[0].match == FUZZY
                                else f"검색 결과 {len(hits)}개")
            self.results.setCurrentRow(0)
        else:
            self.status.setText("검색 결과가 없습니다.")
            self.show_entry(None)
        return len(hits) + bool(extra)

    def _selected(self, item: QListWidgetItem | None, _previous=None) -> None:
        if item:
            value = item.data(Qt.ItemDataRole.UserRole)
            extra = value if isinstance(value, compound.Compound) else None
            self.show_entry(None if extra else value, extra)

    def show_entry(self, entry_id: int | None, extra: compound.Compound | None = None) -> None:
        self.current, self.compound = entry_id, extra
        self.refresh()

    def refresh(self) -> None:
        e = self.words.entry(self.current) if self.current else None
        self.vocab_button.setEnabled(e is not None)
        self.listen_button.setEnabled(e is not None)
        if e is None:
            self.detail.setHtml(compound_html(self.compound, self.display) if self.compound else "")
            self.listen_button.setEnabled(self.compound is not None)
            self.vocab_button.setText("단어장에 추가")
            self.side_changed.emit("")
            return
        saved = self.db.saved_word(e)
        self.vocab_button.setText("단어장에서 빼기" if saved else "단어장에 추가")
        self.detail.setHtml(entry_html(e, self.display, speak=True))
        compounds = self.words.words_with(e["headword"], e["language"], exclude=e["id"])
        self.side_changed.emit(side_html(e, self.display, saved, compounds, self.db.reviews.words().get(saved["id"]) if saved else None))

    def say(self) -> None:
        if self.compound:
            self.speak.emit([Item(self.compound.word, "zh", self.compound.reading)])
            return
        if e := self.words.entry(self.current) if self.current else None:
            self.speak.emit([Item(e["headword"], e["language"], e["reading"] if e["language"] != "en" else "")])

    def _say_example(self, url: QUrl) -> None:
        kind, _, value = url.toString().partition(":")
        if kind == "say" and (e := self.words.entry(self.current)):
            self.speak.emit([Item(e["examples"][int(value)]["text"], e["language"])])

    def toggle_vocabulary(self) -> None:
        e = self.words.entry(self.current) if self.current else None
        if e is None:
            return
        if saved := self.db.saved_word(e):
            if not confirm(self, "단어장", "이 단어를 단어장에서 뺄까요?\n적어 둔 메모도 함께 삭제됩니다.", "빼기"):
                return
            self.db.delete_vocabulary(saved["id"])
            self.message.emit("단어장에서 뺐습니다.")
        else:
            self.db.add_vocabulary(e, self.words.meaning(e["id"]))
            self.message.emit("단어장에 추가했습니다.")
        self.refresh()

    def handle_link(self, url: QUrl) -> None:
        kind, _, value = url.toString(QUrl.ComponentFormattingOption.FullyEncoded).partition(":")
        if kind == "search":
            self.search_requested.emit(unquote(value))
        elif kind == "hanja":
            self.hanja_requested.emit(unquote(value))
        elif kind == "entry" and value.isdigit():
            self.entry_requested.emit(int(value))
