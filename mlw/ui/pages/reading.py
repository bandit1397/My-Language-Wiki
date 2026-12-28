from __future__ import annotations

import datetime as dt
from collections import Counter

from PySide6.QtCore import Qt, QThreadPool, QTime, QTimer, QUrl, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QListWidget, QListWidgetItem, QSpinBox, QSplitter,
                               QTabWidget, QTextBrowser, QTimeEdit, QVBoxLayout, QWidget)

from ...db.database import LANGUAGES
from ...nlp.base import ROLES
from ...study import grammar, reading
from ..ai import OFF, AiRunner
from ..speech import Item
from ..common import button, confirm, label
from ..theme import Display, clamp, span
from .grammar import quiz_html
from .sentence import AnalyzeSignals, AnalyzeTask

TEXT, ANALYSIS, QUESTIONS, WORDS, SETTINGS = range(5)


def reading_of(a) -> str:
    """문장 전체의 발음."""
    if a.language == "ja":
        return "".join(t.reading or t.surface for t in a.tokens)
    if a.language == "zh":
        return " ".join(t.reading if t.is_word else t.surface for t in a.tokens)
    return " ".join(t.reading.strip("/[]") or t.surface for t in a.tokens if t.is_word)


class ReadingPage(QWidget):
    message = Signal(str)
    grammar_requested = Signal(str)
    entry_requested = Signal(int)
    speak = Signal(object)
    listen_requested = Signal(str)

    def __init__(self, db, words, ai: AiRunner, display: Display):
        super().__init__()
        self.db, self.study, self.words, self.ai, self.display = db, db.study, words, ai, display
        self.current: dict | None = None
        self.analyses: dict[tuple[str, str], object] = {}
        self.waiting: set[tuple[str, str]] = set()
        self.chosen: dict[int, str] = {}
        self.hide_korean = True
        self.tried: set[tuple[str, str]] = set()  # 오늘 AI 로 만들기를 시도한 (날짜, 언어)
        self.background = None
        self.closed = False
        self.signals = AnalyzeSignals(self)
        self.signals.analyzed.connect(self._analyzed)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        ai.done.connect(self._made)
        ai.changed.connect(self._update_buttons)
        settings = db.settings()

        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(lambda item, _: item and item.data(Qt.ItemDataRole.UserRole) and self.open(
            item.data(Qt.ItemDataRole.UserRole)))
        self.language = QComboBox()
        self.language.setMinimumHeight(32)
        for code, name in LANGUAGES.items():
            self.language.addItem(name, code)
        self.language.currentIndexChanged.connect(lambda _: self._levels())
        self.level, self.topic = QComboBox(), QComboBox()
        self.topic.addItem("주제 자동", "")
        for x in reading.TOPICS:
            self.topic.addItem(x, x)
        for combo in (self.level, self.topic):
            combo.setMinimumHeight(32)
        self.count = QSpinBox()
        self.count.setRange(5, 15)
        self.count.setSuffix("문장")
        self.count.setMinimumHeight(32)
        self.count.setValue(clamp(settings.get("reading_count"), 5, 15, 10))
        self.count.valueChanged.connect(lambda n: db.set_setting("reading_count", str(n)))
        self.builtin_button = button("내장 지문 꺼내기", self.next_builtin)
        self.ai_button = button("AI로 새 지문 만들기", self.make)
        self.hard_words = QCheckBox("AI 지문에 최근 틀린 단어 넣기")
        self.hard_words.setChecked(settings.get("reading_hard_words", "1") == "1")
        self.hard_words.toggled.connect(lambda on: db.set_setting("reading_hard_words", "1" if on else "0"))
        self.stop_button = button("AI 중지", lambda: self.ai.cancel(self._running()))
        self.delete_button = button("이 지문 삭제", self.delete)
        self.status = label("", "muted")

        self.text, self.analysis, self.questions, self.glossary = (QTextBrowser() for _ in range(4))
        for b in (self.text, self.analysis, self.questions, self.glossary):
            b.setOpenLinks(False)
            b.anchorClicked.connect(self._link)
        self.korean = QCheckBox("해석 보기")
        self.korean.toggled.connect(self._toggle_korean)
        first = QWidget()
        box = QVBoxLayout(first)
        box.setContentsMargins(0, 8, 0, 0)
        self.listen_button = button("전체 듣기", lambda: self.speak.emit([Item(t, self.current["language"]) for t, _ in self.current["sentences"]]))
        self.practice_button = button("듣기 학습에서 열기", lambda: self.listen_requested.emit(f"passage:{self.current['id']}"))
        bar = QHBoxLayout()
        for w in (self.korean, self.listen_button, self.practice_button):
            bar.addWidget(w)
        bar.addStretch(1)
        box.addLayout(bar)
        box.addWidget(self.text, 1)

        self.daily = QCheckBox("매일 정한 시간이 지나면 언어별로 한 편씩 준비")
        self.daily.setChecked(settings.get("reading_daily", "1") == "1")
        self.time = QTimeEdit(QTime.fromString(settings.get("reading_time", "09:00"), "HH:mm"))
        self.time.setDisplayFormat("HH:mm")
        self.time.setMinimumHeight(30)
        self.use_ai = QCheckBox("자동으로 준비할 때 AI로 새로 만들기 (느리고 메모리를 많이 씁니다)")
        self.use_ai.setChecked(settings.get("reading_ai") == "1")
        for box_, key in ((self.daily, "reading_daily"), (self.use_ai, "reading_ai")):
            box_.toggled.connect(lambda on, k=key: db.set_setting(k, "1" if on else "0"))
        self.time.timeChanged.connect(lambda t_: db.set_setting("reading_time", t_.toString("HH:mm")))
        options = QWidget()
        form = QFormLayout(options)
        form.addRow("", self.daily)
        form.addRow("준비 시간", self.time)
        form.addRow("", self.use_ai)
        form.addRow("", label("프로그램이 켜져 있어야 합니다. 그 시간에 컴퓨터가 꺼져 있었다면 다음에 프로그램을 켤 때 그날 분을 준비합니다.\n"
                              "AI를 쓰지 않거나 실패하면 내장 지문에서 아직 읽지 않은 것을 꺼냅니다. "
                              f"내장 지문은 언어마다 {len(reading.builtin()) // 3}편이며, 모두 읽으면 AI로 만들 때만 새 지문이 생깁니다.", "muted"))

        self.tabs = QTabWidget()
        for w, name in ((first, "지문"), (self.analysis, "문장 분석"), (self.questions, "문제"), (self.glossary, "어휘·문법"), (options, "자동 준비 설정")):
            self.tabs.addTab(w, name)
        self.tabs.currentChanged.connect(lambda _: self._show())

        def row(*widgets) -> QHBoxLayout:
            r = QHBoxLayout()
            for w in widgets:
                r.addWidget(w)
            return r

        left = QWidget()
        box = QVBoxLayout(left)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.list, 1)
        box.addLayout(row(self.language, self.level))
        box.addLayout(row(self.topic, self.count))
        box.addWidget(self.hard_words)
        box.addLayout(row(self.builtin_button, self.ai_button))
        box.addLayout(row(self.stop_button, self.delete_button))
        box.addWidget(self.status)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(left)
        split.addWidget(self.tabs)
        split.setSizes([330, 610])
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.addWidget(label("독해 학습", "title"))
        layout.addWidget(split, 1)
        self._levels()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.prepare_today)
        self.timer.start(60_000)
        self.refresh()

    # ---- 목록 ---------------------------------------------------------
    def _levels(self) -> None:
        self.level.clear()
        self.level.addItems(reading.LEVELS[self.language.currentData()])

    def refresh(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for p in self.study.passages():
            made = "AI 생성" if p["kind"] == "ai" else "내장"
            solved = f"문제 {p['solved']}/{p['total']}" if p["total"] else "문제 없음"
            item = QListWidgetItem(f"{p['title']}\n{LANGUAGES[p['language']]} · {p['topic']} · {made} · {solved} · {p['created_at'][:10]}")
            item.setData(Qt.ItemDataRole.UserRole, p["id"])
            self.list.addItem(item)
            if self.current and p["id"] == self.current["id"]:
                self.list.setCurrentItem(item)
        if not self.list.count():
            item = QListWidgetItem("아직 지문이 없습니다.\n아래의 [내장 지문 꺼내기]를 눌러 보세요.")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._update_buttons()
        self._show()

    def _running(self):
        return next((t for t in self.ai.jobs if isinstance(t, tuple) and t[0] == "reading"), None)

    def _update_buttons(self) -> None:
        running = self._running()
        self.ai_button.setEnabled(self.ai.usable and running is None)
        self.ai_button.setToolTip("이 컴퓨터 안의 AI로 만듭니다." if self.ai.usable else OFF)
        self.stop_button.setEnabled(running is not None)
        for b in (self.delete_button, self.listen_button, self.practice_button):
            b.setEnabled(self.current is not None)
        if running:
            self.status.setText(f"AI가 {LANGUAGES[running[1]]} 지문을 만드는 중입니다. 몇 분에서 수십 분 걸릴 수 있습니다. 그동안 다른 화면을 써도 됩니다.")

    # ---- 지문 준비 ------------------------------------------------------
    def _take_builtin(self, language: str, day: str = "") -> int | None:
        used = self.study.used_builtin()
        recent = self.study.recent_topics(language, 2)
        left = [p for p in reading.builtin() if p["language"] == language and p["key"] not in used]
        left.sort(key=lambda p: p["topic"] in recent)
        return self.study.add_passage(left[0], "builtin", day) if left else None

    def next_builtin(self) -> None:
        language = self.language.currentData()
        if passage := self._take_builtin(language):
            self.open(passage)
            self.refresh()
        else:
            self.message.emit(f"{LANGUAGES[language]} 내장 지문을 모두 꺼냈습니다. 목록에서 다시 풀거나 AI로 새 지문을 만들 수 있습니다.")

    def make(self) -> None:
        self._generate(self.language.currentData(), self.level.currentText(), self.topic.currentData(), "")

    def _generate(self, language: str, level: str, topic: str, day: str) -> bool:
        if not topic:  # 최근에 나온 주제를 피해 돌아가며 고른다
            recent = self.study.recent_topics(language, len(reading.TOPICS) - 1)
            topic = next(x for x in (*reading.TOPICS[-2:], *reading.TOPICS) if x not in recent)
        previous, count = self.study.passage_texts(language), self.count.value()
        self.status.setText("")
        words = [w["headword"] for w in self.db.reviews.hard(language, 6)] if self.hard_words.isChecked() else []
        return self.ai.start(("reading", language, day), lambda ai: reading.generate(ai, language, level, topic, count, previous, words))

    def _made(self, tag, result, error: str) -> None:
        if not isinstance(tag, tuple) or tag[0] != "reading":
            return
        _, language, day = tag
        if result:
            passage = self.study.add_passage(result, "ai", day)
            dropped = result["drafts"] - len(result["questions"])
            self.status.setText(f"새 지문을 만들었습니다. 검증을 통과한 문제 {len(result['questions'])}개"
                                + (f", 버린 문제 {dropped}개" if dropped else "") + ".")
            if not day:
                self.open(passage)
        else:
            self.status.setText(error)
            if day and language not in self.study.made_on(day):
                self._take_builtin(language, day)
        self.refresh()
        if day:
            self.prepare_today()

    def prepare_today(self) -> None:
        """정한 시간이 지났고 오늘 것이 없으면 준비한다. 켤 때와 1분마다 부른다."""
        now = dt.datetime.now()
        if self.closed or not self.daily.isChecked() or now.strftime("%H:%M") < self.time.time().toString("HH:mm"):
            return
        day, made = now.date().isoformat(), []
        for language in LANGUAGES:
            if language in self.study.made_on(day):
                continue
            if self.use_ai.isChecked() and self.ai.usable and (day, language) not in self.tried:
                if self._running() is None:
                    self.tried.add((day, language))
                    self._generate(language, reading.LEVELS[language][0], "", day)
                return  # 하나씩 차례로 만든다
            if self._take_builtin(language, day):
                made.append(LANGUAGES[language])
        if made:
            self.message.emit(f"오늘의 독해 지문을 준비했습니다: {', '.join(made)}")
            self.refresh()

    def delete(self) -> None:
        if self.current and confirm(self, "지문 삭제", "이 지문을 삭제할까요?\n삭제하면 되돌릴 수 없습니다. 문제를 푼 기록은 남습니다.", "삭제"):
            self.study.delete_passage(self.current["id"])
            self.current = None
            self.refresh()

    # ---- 보기 ---------------------------------------------------------
    def open(self, passage_id: int) -> None:
        if self.current and self.current["id"] == passage_id:
            return
        self.current = self.study.passage(passage_id)
        self.chosen = {}
        self.korean.setChecked(False)
        self.pool.clear()
        self.waiting.clear()
        if self.background is None:
            self.background = self.words.clone()
        language = self.current["language"]
        for text, _ in self.current["sentences"]:
            key = (language, text)
            if key not in self.analyses and key not in self.waiting:
                self.waiting.add(key)
                self.pool.start(AnalyzeTask(key, self.background, self.signals))
        if self.tabs.currentIndex() == SETTINGS:
            self.tabs.setCurrentIndex(TEXT)
        self._update_buttons()
        self._show()

    def _analyzed(self, key, result, _examples) -> None:
        if self.closed or key not in self.waiting:
            return
        self.waiting.discard(key)
        self.analyses[key] = result
        if not self.waiting:  # 문장마다 다시 그리면 읽던 위치가 흔들린다
            self._show()

    def _toggle_korean(self, on: bool) -> None:
        self.hide_korean = not on
        self._show()

    def _show(self) -> None:
        c, p, index = self.display.colors, self.current, self.tabs.currentIndex()
        browser = {TEXT: self.text, ANALYSIS: self.analysis, QUESTIONS: self.questions, WORDS: self.glossary}.get(index)
        if browser is None:
            return
        if p is None:
            browser.setHtml(f"<p>{span('왼쪽에서 지문을 고르세요.', color=c.muted)}</p>")
            return
        note = (f"AI 생성 · {p['model']} · 지문, 해석, 문제가 틀릴 수 있으니 확인하세요" if p["kind"] == "ai" else reading.SOURCE)
        head = (f"<p>{span(p['title'], p['language'], self.display.font_size + 6, bold=True)}</p>"
                f"<p>{span(f'{p['level']} · {p['topic']}', color=c.muted)}<br>{span(note, color=c.accent if p['kind'] == 'ai' else c.muted)}</p>")
        body = {TEXT: self._text_html, ANALYSIS: self._analysis_html, QUESTIONS: self._questions_html, WORDS: self._words_html}[index]()
        position = browser.verticalScrollBar().value() if getattr(browser, "shown", None) == p["id"] else 0
        browser.setHtml(head + body)
        browser.shown = p["id"]
        browser.verticalScrollBar().setValue(position)

    def _rows(self):
        """(번호, 문장, 해석, 분석 또는 None)"""
        for i, (text, korean) in enumerate(self.current["sentences"], 1):
            yield i, text, korean, self.analyses.get((self.current["language"], text))

    def _wait_note(self) -> str:
        return f"<p>{span('단어와 발음을 분석하는 중입니다. 처음 한 번은 몇 초 걸립니다.', color=self.display.colors.muted)}</p>" if self.waiting else ""

    def _text_html(self) -> str:
        c, d, out = self.display.colors, self.display, [self._wait_note()]
        for i, text, korean, a in self._rows():
            out.append(f"<p>{span(f'{i}. ', color=c.muted)}{span(text, self.current['language'], d.font_size + 4)}"
                       f'  <a href="say:{i - 1}" style="text-decoration:none;">{span("듣기", color=c.accent)}</a>')
            if a and d.show_reading:
                out.append(f"<br>{span(reading_of(a), self.current['language'], color=c.muted)}")
            if not self.hide_korean:
                out.append(f"<br>{span(korean)}")
            out.append("</p>")
        return "".join(out)

    def _grammar_link(self, language: str, name: str, text: str) -> str:
        item = grammar.for_point(language, name, text)
        shown = span(name if name != "접속 표현" else text, language, bold=True, color=self.display.colors.accent if item else "")
        return f'<a href="grammar:{item.key}" style="text-decoration:none;">{shown}</a>' if item else shown

    def _analysis_html(self) -> str:
        c, d, lang, out = self.display.colors, self.display, self.current["language"], [self._wait_note()]
        for i, text, korean, a in self._rows():
            out.append(f"<h4>{span(f'{i}. ')}{span(text, lang)}</h4><p>{span(korean, color=c.muted)}</p>")
            if a is None:
                if not self.waiting:
                    out.append(f"<p>{span('이 문장은 분석하지 못했습니다.', color=c.muted)}</p>")
                continue
            if any(role for _, role in a.chunks):
                out.append("<p>" + " &nbsp;/&nbsp; ".join(
                    span(x, lang) + (span(f" {ROLES[r]}", size=max(8, d.font_size - 2), color=c.accent) if r else "") for x, r in a.chunks) + "</p>")
            rows = []
            for t in a.tokens:
                if t.is_word:
                    word = span(t.surface, lang, color=c.accent if t.entry_id else "")
                    if t.entry_id:
                        word = f'<a href="entry:{t.entry_id}" style="text-decoration:none;">{word}</a>'
                    cells = (word, span(t.reading, lang), span(t.pos, color=c.muted), span(t.meaning or "사전에 없음", color="" if t.meaning else c.muted))
                    rows.append("<tr>" + "".join(f'<td style="padding:2px 10px 2px 0;">{x}</td>' for x in cells) + "</tr>")
            out.append(f'<table cellspacing="0">{"".join(rows)}</table>')
            if a.grammar:
                out.append("<p>" + "<br>".join(f"{self._grammar_link(lang, g.name, g.text)}  {span(g.explanation)}" for g in a.grammar) + "</p>")
        return "".join(out) + f"<p>{span('단어·문법 분석은 자동 분석이라 틀릴 수 있습니다.', color=c.muted)}</p>"

    def _questions_html(self) -> str:
        c, p, out = self.display.colors, self.current, []
        if not p["questions"]:
            return f"<p>{span('검증을 통과한 문제가 없습니다.', color=c.muted)}</p>"
        for i, q in enumerate(p["questions"]):
            reason = f"정답 근거: {q['evidence']}번 문장. {q['reason']}" + (f" 다른 보기: {q['wrong']}" if q["wrong"] else "")
            out.append(quiz_html(self.display, p["language"], i + 1, q["question"], q["options"], q["answer"], self.chosen.get(i), reason, f"pick:{i}"))
        if len(self.chosen) == len(p["questions"]):
            right = sum(self.chosen[i] == q["answer"] for i, q in enumerate(p["questions"]))
            out.append(f"<p>{span(f'{len(p['questions'])}문제 중 {right}문제를 맞았습니다.', bold=True)}</p>")
        return "".join(out)

    def _words_html(self) -> str:
        c, lang, out = self.display.colors, self.current["language"], [self._wait_note()]
        words, count, points = {}, Counter(), {}
        for _, _, _, a in self._rows():
            for t in a.tokens if a else []:
                if t.entry_id and t.meaning and t.pos not in ("조사", "조동사", "한정사", "전치사", "대명사", "접속사", "어기조사", "개사"):
                    words.setdefault(t.entry_id, t)
                    count[t.entry_id] += 1
            for g in a.grammar if a else []:
                points.setdefault((g.name, g.text if g.name == "접속 표현" else ""), g)
        out.append(f"<h4>{span('핵심 어휘')}</h4><table cellspacing='0'>")
        for i, _ in count.most_common(40):
            t = words[i]
            cells = (f'<a href="entry:{i}" style="text-decoration:none;">{span(t.lemma or t.surface, lang, color=c.accent)}</a>',
                     span(t.reading, lang), span(t.meaning), span(t.level, color=c.muted),
                     f'<a href="save:{i}" style="text-decoration:none;">{span("+단어장", color=c.accent)}</a>')
            out.append("<tr>" + "".join(f'<td style="padding:3px 10px 3px 0;">{x}</td>' for x in cells) + "</tr>")
        out.append(f"</table><h4>{span('이 지문의 문법')}</h4>")
        out += [f"<p>{self._grammar_link(lang, g.name, g.text)}<br>{span(g.explanation)}</p>" for g in points.values()]
        return "".join(out)

    def _link(self, url: QUrl) -> None:
        kind, _, value = url.toString(QUrl.ComponentFormattingOption.FullyDecoded).partition(":")
        if kind == "grammar":
            self.grammar_requested.emit(value)
        elif kind == "say":
            self.speak.emit([Item(self.current["sentences"][int(value)][0], self.current["language"])])
        elif kind == "entry":
            self.entry_requested.emit(int(value))
        elif kind == "save" and (e := self.words.entry(int(value))):
            added = not self.db.saved_word(e) and self.db.add_vocabulary(e, self.words.meaning(e["id"]))
            self.message.emit(f"{e['headword']}: " + ("단어장에 추가했습니다." if added else "이미 단어장에 있습니다."))
        elif kind == "pick":
            number, _, choice = value.partition(":")
            i, q = int(number), self.current["questions"][int(number)]
            if choice == "again":
                self.chosen.pop(i, None)
            elif i not in self.chosen:
                self.chosen[i] = picked = q["options"][int(choice)]
                self.study.record("reading", str(self.current["id"]), q["question"], self.current["language"], picked, picked == q["answer"])
            self._show()

    def shutdown(self) -> None:
        self.closed = True
        self.timer.stop()
        self.pool.clear()
        self.pool.waitForDone(10_000)
        if self.background is not None:
            self.background.close()
            self.background = None
