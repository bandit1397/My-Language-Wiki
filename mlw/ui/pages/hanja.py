from __future__ import annotations

import json
import unicodedata
from urllib.parse import quote, unquote

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QSplitter, QTextBrowser,
                               QVBoxLayout, QWidget)

from ..speech import Item
from ..common import button, label
from ..theme import Display, span
from .dictionary import link


class StrokeView(QWidget):
    """KanjiVG 획순 자료를 한 획씩 그린다. 자료가 없으면 숨긴다."""

    STEP = 0.06

    def __init__(self, display: Display):
        super().__init__()
        self.display, self.strokes, self.progress = display, [], 0.0
        self.setFixedSize(190, 190)
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._tick)

    def load(self, data: str) -> None:
        self.strokes = []
        for stroke in json.loads(data) if data else []:
            path = QPainterPath(QPointF(*stroke[0]))
            for c in stroke[1:]:
                if len(c) == 6:
                    path.cubicTo(*c)
                else:
                    path.moveTo(*c)
            self.strokes.append(path)
        self.setVisible(bool(self.strokes))
        self.play()

    def play(self) -> None:
        self.progress = 0.0
        self.timer.start()
        self.update()

    def _tick(self) -> None:
        self.progress += self.STEP
        if self.progress >= len(self.strokes):
            self.progress = float(len(self.strokes))
            self.timer.stop()
        self.update()

    def hideEvent(self, event) -> None:
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        c = self.display.colors
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(c.border), 1))
        p.setBrush(QColor(c.surface))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 5, 5)
        p.setPen(QPen(QColor(c.border), 1, Qt.PenStyle.DashLine))
        p.drawLine(self.width() // 2, 6, self.width() // 2, self.height() - 6)
        p.drawLine(6, self.height() // 2, self.width() - 6, self.height() // 2)
        p.scale(self.width() / 109, self.height() / 109)  # KanjiVG 좌표는 109x109
        p.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(QColor(c.border), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        for path in self.strokes:
            p.drawPath(path)
        for i, path in enumerate(self.strokes):
            part = min(1.0, self.progress - i)
            if part <= 0:
                break
            pen.setColor(QColor(c.text if part >= 1 else c.accent))
            pen.setStyle(Qt.PenStyle.SolidLine)
            if part < 1:
                length = max(path.length() / pen.widthF(), 0.1)
                pen.setDashPattern([length * part, length * 2])
            p.setPen(pen)
            p.drawPath(path)


def hanja_html(h: dict, d: Display, words, neighbours) -> str:
    c, out = d.colors, []
    muted = lambda text: span(text, color=c.muted)
    out.append("<p>" + span(h["char"], "ko", d.cjk_size + 16) + "&nbsp;&nbsp;"
               + span(h["hun"] or "한국 훈음 자료 없음", size=d.font_size + 5, bold=True) + "</p>")
    radical = unicodedata.normalize("NFKC", chr(0x2F00 + h["radical"] - 1)) if 1 <= h["radical"] <= 214 else ""
    radical_info = neighbours(radical)
    name = f"{radical} ({radical_info['hun'].split(',')[0]})" if radical_info and radical_info["hun"] else radical
    chars = lambda text, lang: "&nbsp;".join(link(f"hanja:{quote(x)}", x, lang, c.accent) for x in text)
    rows = [("부수", span(f"{name}, {h['radical']}번 부수")), ("총획수", span(f"{h['strokes']}획"))]
    say = "&nbsp;&nbsp;" + link(f"say:{quote(h['char'])}", "듣기", "ko", c.accent)
    if d.show_reading:
        rows += [("중국어 병음", span(h["pinyin"] or "-", "zh") + (say.replace("say:", "say-zh:") if h["pinyin"] else "")), ("일본어 음독", span(h["onyomi"] or "-", "ja") + (say.replace("say:", "say-on:") if h["onyomi"] else "")),
                 ("일본어 훈독", span(h["kunyomi"] or "-", "ja") + (say.replace("say:", "say-kun:") if h["kunyomi"] else ""))]
    for title, key, lang in (("중국어 간체자", "simplified", "zh"), ("번체자(정자)", "traditional", "zh"),
                             ("일본어 신자체", "shinjitai", "ja")):
        if h[key]:
            rows.append((title, chars(h[key], lang)))
    if h["components"]:
        rows.append(("구성 요소", span(h["components"], "ja")))
    if h["similar"]:
        rows.append(("모양이 비슷한 한자", chars(h["similar"], "ja")))
    if h["meaning_en"]:
        rows.append(("영어 뜻", span(h["meaning_en"], "en")))
    out.append("<table cellpadding='4'>" + "".join(
        f"<tr><td>{muted(k)}&nbsp;&nbsp;</td><td>{v}</td></tr>" for k, v in rows) + "</table>")

    family = "".join(dict.fromkeys(h["char"] + h["simplified"] + h["traditional"] + h["shinjitai"]))
    for lang, title in (("ja", "일본어"), ("zh", "중국어")):
        found = {}
        for char in family:
            for w in words.words_with(char, lang, 10):
                found.setdefault(w["headword"], w)
        if found:
            out.append(f"<h3>{title} 단어</h3><p>")
            for w in list(found.values())[:10]:
                reading = span(f" {w['reading']} ", lang, color=c.muted) if d.show_reading else " "
                out.append(link(f"entry:{w['id']}", w["headword"], lang, c.accent) + reading
                           + span(words.meaning(w["id"])[:40]) + "<br>")
            out.append("</p>")
    out.append("<p>" + muted("구성 요소와 비슷한 한자는 자동으로 계산한 참고 자료입니다. 한자의 유래는 검증된 자료가 없어 표시하지 않습니다.") + "</p>")
    return "".join(out)


class HanjaPage(QWidget):
    entry_requested = Signal(int)
    speak = Signal(object)

    def __init__(self, words, display: Display):
        super().__init__()
        self.words, self.display, self.current = words, display, None
        self.box = QLineEdit()
        self.box.setPlaceholderText("한자, 훈음(배울 학), 병음(xue), 음독·훈독(がく, gaku)으로 검색")
        self.box.setMaxLength(50)
        self.box.returnPressed.connect(self.run_search)
        self.status = label("한자를 검색하세요. 여러 글자를 넣으면 모두 보여 줍니다.", "muted")
        self.results = QListWidget()
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.currentItemChanged.connect(self._selected)
        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.anchorClicked.connect(self.handle_link)
        self.strokes = StrokeView(display)
        self.replay = button("획순 다시 보기", self.strokes.play)
        self.stroke_note = label("일본식 자형 기준 획순입니다.", "muted")
        self.stroke_note.setFixedWidth(190)

        top = QHBoxLayout()
        top.addWidget(self.box, 1)
        top.addWidget(button("찾기", self.run_search, "primary"))
        left, right, drawing = QWidget(), QWidget(), QVBoxLayout()
        ll, rl = QVBoxLayout(left), QHBoxLayout(right)
        ll.setContentsMargins(0, 0, 0, 0)
        rl.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.status)
        ll.addWidget(self.results, 1)
        for w in (self.strokes, self.replay, self.stroke_note):
            drawing.addWidget(w)
            w.hide()
        drawing.addStretch(1)
        rl.addWidget(self.detail, 1)
        rl.addLayout(drawing)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([230, 620])
        split.setChildrenCollapsible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.addWidget(label("한자사전", "title"))
        layout.addLayout(top)
        layout.addWidget(split, 1)

    def run_search(self) -> None:
        query = self.box.text().strip()
        if not query:
            return
        found = self.words.search_hanja(query)
        self.results.clear()
        for h in found:
            item = QListWidgetItem(f"{h['char']}   {h['hun'] or h['meaning_en'][:30]}")
            item.setData(Qt.ItemDataRole.UserRole, h["char"])
            self.results.addItem(item)
        if found:
            self.status.setText(f"한자 {len(found)}자")
            self.results.setCurrentRow(0)
        else:
            self.status.setText("샘플 사전에는 한자 자료가 없습니다." if self.words.is_sample else "찾는 한자가 없습니다.")
            self.show_char(None)

    def _selected(self, item: QListWidgetItem | None, _previous=None) -> None:
        if item:
            self.show_char(item.data(Qt.ItemDataRole.UserRole))

    def show_char(self, char: str | None) -> None:
        self.current = char
        h = self.words.hanja(char) if char else None
        self.strokes.load(h["stroke_paths"] if h else "")
        for w in (self.replay, self.stroke_note):
            w.setVisible(bool(self.strokes.strokes))
        self.refresh()

    def refresh(self) -> None:
        h = self.words.hanja(self.current) if self.current else None
        self.detail.setHtml(hanja_html(h, self.display, self.words, self.words.hanja) if h else "")
        self.strokes.update()

    def handle_link(self, url: QUrl) -> None:
        kind, _, value = url.toString(QUrl.ComponentFormattingOption.FullyEncoded).partition(":")
        if kind == "hanja":
            self.box.setText(unquote(value))
            self.run_search()
        elif kind.startswith("say-") and (h := self.words.hanja(unquote(value))):
            key, language = {"say-zh": ("pinyin", "zh"), "say-on": ("onyomi", "ja"), "say-kun": ("kunyomi", "ja")}[kind]
            readings = dict.fromkeys(x.replace(".", "").strip("- ") for x in h[key].replace("、", ",").split(","))
            self.speak.emit([Item(h["char"], language, x) for x in list(readings)[:6] if x])
        elif kind == "entry" and value.isdigit():
            self.entry_requested.emit(int(value))
