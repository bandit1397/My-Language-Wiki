from __future__ import annotations

from urllib.parse import quote, unquote

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QSplitter, QTextBrowser, QVBoxLayout, QWidget

from ...core.search import search
from ...db.database import LANGUAGES
from ..common import button, label
from ..theme import Display, span

LEVEL_NOTE = "난이도는 추정값이며 공식 등급이 아닙니다."


def entry_html(e: dict, d: Display) -> str:
    c, lang = d.colors, e["language"]
    big = d.cjk_size if lang in ("ja", "zh") else max(d.font_size + 9, 18)
    out = ["<p>" + span(e["headword"], lang, big, bold=True)]
    if e["alt_form"]:
        out.append("&nbsp;&nbsp;" + span(f"번체 {e['alt_form']}", lang, d.font_size + 3, c.muted))
    out.append("</p>")
    tags = [LANGUAGES[lang]] + ([e["level"]] if e["level"] else [])
    line = span(" · ".join(tags), color=c.muted)
    if e["reading"] and d.show_reading:
        line = span(e["reading"], lang, d.font_size + 2, c.accent) + "&nbsp;&nbsp;&nbsp;" + line
    out.append(f"<p>{line}</p><h3>뜻</h3><ol>")
    for s in e["senses"]:
        out.append("<li>" + span(f"[{s['pos']}] ", color=c.muted) + span(s["meaning_ko"], bold=True))
        if s["definition"]:
            out.append("<br>" + span(s["definition"], lang, color=c.muted))
        out.append("</li>")
    out.append("</ol>")
    if e["note"]:
        out.append("<h3>용법</h3><p>" + span(e["note"], lang if lang != "en" else "ko") + "</p>")
    if e["examples"]:
        out.append("<h3>예문</h3>")
        for x in e["examples"]:
            out.append("<p>" + span(x["text"], lang, d.font_size + 2))
            if x["reading"] and d.show_reading:
                out.append("<br>" + span(x["reading"], lang, color=c.accent))
            if x["translation_ko"] and d.show_translation:
                out.append("<br>" + span(x["translation_ko"], color=c.muted))
            out.append("</p>")
    if e["level"]:
        out.append("<p>" + span(LEVEL_NOTE, size=max(d.font_size - 1, 8), color=c.muted) + "</p>")
    return "".join(out)


def side_html(e: dict, d: Display, saved: dict | None) -> str:
    c, out = d.colors, []
    for kind, title in (("synonym", "비슷한 말"), ("antonym", "반대말"), ("related", "관련 단어")):
        if words := e["relations"][kind]:
            links = "<br>".join(
                f'<a style="color:{c.accent};text-decoration:none" href="search:{quote(w.split("(")[0])}">'
                f"{span(w, e['language'], color=c.accent)}</a>" for w in words)
            out.append(f"<h4>{title}</h4><p>{links}</p>")
    out.append("<h4>학습 이력</h4><p>")
    if saved:
        out.append(span(f"단어장 등록: {saved['created_at'][:10]}"))
        if saved["memo"]:
            out.append("<br>" + span(f"메모: {saved['memo']}"))
    else:
        out.append(span("단어장에 없는 단어입니다.", color=c.muted))
    out.append("</p><h4>출처</h4><p>" + span(e["source_name"]) + "<br>"
               + span(e["source_license"], color=c.muted) + "</p>")
    return "".join(out)


class DictionaryPage(QWidget):
    search_requested = Signal(str)
    side_changed = Signal(str)
    message = Signal(str)

    def __init__(self, db, display: Display):
        super().__init__()
        self.db, self.display, self.current = db, display, None
        self.status = label("검색어를 입력하세요.", "muted")
        self.results = QListWidget()
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.currentItemChanged.connect(self._selected)
        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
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
        layout.setContentsMargins(20, 16, 20, 20)
        layout.addWidget(label("통합사전", "title"))
        layout.addWidget(split, 1)

    def run_search(self, query: str, language: str) -> int:
        hits = search(self.db.conn, query, language)
        self.results.clear()
        for h in hits:
            reading = f"  {h.reading}" if h.reading and self.display.show_reading else ""
            item = QListWidgetItem(f"{h.headword}{reading}\n{LANGUAGES[h.language]} · {h.meaning}")
            item.setToolTip(h.match)
            item.setData(Qt.ItemDataRole.UserRole, h.entry_id)
            self.results.addItem(item)
        if hits:
            fuzzy = hits[0].match == "비슷한 단어"
            self.status.setText(f"정확한 결과가 없어 비슷한 단어 {len(hits)}개를 찾았습니다." if fuzzy
                                else f"검색 결과 {len(hits)}개")
            self.results.setCurrentRow(0)
        else:
            self.status.setText("검색 결과가 없습니다.")
            self.show_entry(None)
        return len(hits)

    def _selected(self, item: QListWidgetItem | None, _previous=None) -> None:
        if item:
            self.show_entry(item.data(Qt.ItemDataRole.UserRole))

    def show_entry(self, entry_id: int | None) -> None:
        self.current = entry_id
        self.refresh()

    def refresh(self) -> None:
        e = self.db.entry(self.current) if self.current else None
        self.vocab_button.setEnabled(e is not None)
        if e is None:
            self.detail.clear()
            self.vocab_button.setText("단어장에 추가")
            self.side_changed.emit("")
            return
        vid = self.db.vocabulary_id(e["id"])
        saved = next((v for v in self.db.vocabulary() if v["id"] == vid), None) if vid else None
        self.vocab_button.setText("단어장에서 빼기" if saved else "단어장에 추가")
        self.detail.setHtml(entry_html(e, self.display))
        self.side_changed.emit(side_html(e, self.display, saved))

    def toggle_vocabulary(self) -> None:
        if not self.current:
            return
        vid = self.db.vocabulary_id(self.current)
        if vid:
            from ..common import confirm
            if not confirm(self, "단어장", "이 단어를 단어장에서 뺄까요?\n적어 둔 메모도 함께 삭제됩니다.", "빼기"):
                return
            self.db.delete_vocabulary(vid)
            self.message.emit("단어장에서 뺐습니다.")
        else:
            added = self.db.add_vocabulary(self.current)
            self.message.emit("단어장에 추가했습니다." if added else "이미 단어장에 있는 단어입니다.")
        self.refresh()

    def handle_link(self, url: QUrl) -> None:
        text = url.toString(QUrl.ComponentFormattingOption.FullyEncoded)
        if text.startswith("search:"):
            self.search_requested.emit(unquote(text[7:]))
