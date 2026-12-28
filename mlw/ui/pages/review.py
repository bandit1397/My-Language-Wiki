from __future__ import annotations

import random
from urllib.parse import quote, unquote

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QComboBox, QFormLayout, QGridLayout, QHBoxLayout, QLineEdit, QProgressBar, QPushButton, QSpinBox, QStackedWidget,
                               QTextBrowser, QVBoxLayout, QWidget)

from ...core import applog
from ...db.database import LANGUAGES
from ...speech import voice
from ...study import quiz, srs
from ...study.quiz import Question
from ..common import button, card, label, language_combo
from ..speech import Item
from ..theme import FONTS, Display, clamp, span

SCOPES = {"today": "오늘 복습할 단어", "hard": "최근 틀린 단어", "all": "단어장 전체"}
MOST_RETRIES = 2


class _Signals(QObject):
    done = Signal(int, object, int)  # 번호, 문제들, 만들지 못한 단어 수


class _Build(QRunnable):
    """예문에서 단어를 찾는 데 시간이 걸려 작업 스레드에서 만든다."""

    def __init__(self, number, words, make, signals):
        super().__init__()
        self.number, self.words, self.make, self.signals = number, words, make, signals

    def run(self) -> None:
        questions, missed = [], 0
        try:
            clone = self.words.clone()
            try:
                questions, missed = self.make(clone)
            finally:
                clone.close()
        except Exception as exc:
            applog.log_exception(exc)
        self.signals.done.emit(self.number, questions, missed)


class ReviewPage(QWidget):
    message = Signal(str)
    speak = Signal(object)
    word_requested = Signal(object)
    grammar_requested = Signal(str)

    def __init__(self, db, words, display: Display):
        super().__init__()
        self.db, self.words, self.display = db, words, display
        self.queue: list[Question] = []
        self.at = self.number = 0
        self.answered = self.revealed = False
        self.tries: dict[int, int] = {}  # 단어마다 다시 푼 횟수
        self.retry: set[int] = set()  # 다시 푸는 문제의 자리
        self.results: list[tuple[Question, bool]] = []  # 처음 푼 결과
        self.signals = _Signals(self)
        self.signals.done.connect(self._built)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        settings = db.settings()

        # 준비
        self.summary = label("", "section")
        self.detail = label("", "muted")
        self.scope, self.mode = QComboBox(), QComboBox()
        for key, name in SCOPES.items():
            self.scope.addItem(name, key)
        self.mode.addItem("섞어서", "")
        for key, name in quiz.MODES.items():
            self.mode.addItem(name, key)
        self.mode.addItem("문법 선택", "grammar")
        self.language = language_combo()
        self.count, self.new = QSpinBox(), QSpinBox()
        self.count.setRange(5, 200)
        self.count.setSuffix("문제까지")
        self.count.setValue(clamp(settings.get("review_count"), 5, 200, 30))
        self.count.valueChanged.connect(lambda n: db.set_setting("review_count", str(n)))
        self.new.setRange(0, 100)
        self.new.setSuffix("개")
        self.new.setValue(clamp(settings.get("new_per_day"), 0, 100, 10))
        self.new.valueChanged.connect(lambda n: (db.set_setting("new_per_day", str(n)), self._summary()))
        for w in (self.scope, self.mode, self.count, self.new):
            w.setFixedWidth(280)
        self.language.setFixedWidth(280)
        for w in (self.scope, self.mode, self.language):
            w.currentIndexChanged.connect(lambda _: self._summary())
        self.start_button = button("시작", self.start, "primary")
        self.start_button.setFixedWidth(280)
        setup = QWidget()
        box = QVBoxLayout(setup)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.summary)
        form = QFormLayout()
        for name, w in (("무엇을", self.scope), ("어떻게", self.mode), ("언어", self.language), ("분량", self.count), ("하루에 새로 배울 단어", self.new)):
            form.addRow(name, w)
        form.setHorizontalSpacing(24)
        form.setVerticalSpacing(10)
        column = QVBoxLayout()
        column.setSpacing(14)
        column.addLayout(form)
        column.addWidget(self.detail)
        column.addWidget(self.start_button)
        box.addWidget(card(column))
        box.addWidget(label("복습 시기는 FSRS라는 공개된 간격 반복 방식으로 정합니다. 맞힌 단어는 점점 뜸하게, 틀린 단어는 곧 다시 나옵니다. "
                            "날짜가 되기 전에 연습해서 맞힌 것은 일정을 바꾸지 않습니다.", "muted"))
        box.addStretch(1)

        # 문제
        self.progress = QProgressBar()
        self.progress.setFormat("%v / %m")
        self.progress.setFixedHeight(22)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(lambda url: self._link(url.toString()))
        self.options = [button("", lambda i=i: self.choose(i)) for i in range(4)]
        self.option_box = QWidget()
        grid = QGridLayout(self.option_box)
        grid.setContentsMargins(0, 0, 0, 0)
        for i, b in enumerate(self.options):
            b.setMinimumHeight(48)
            grid.addWidget(b, i // 2, i % 2)
        self.input = QLineEdit()
        self.input.setMaxLength(200)
        self.input.setPlaceholderText("적고 Enter")
        self.show_button = button("답 보기 (Space)", self.reveal, "primary")
        self.rates = {n: button("", lambda n=n: self.rate(n)) for n in srs.RATINGS}
        self.rate_box = QWidget()
        rates = QHBoxLayout(self.rate_box)
        rates.setContentsMargins(0, 0, 0, 0)
        for b in self.rates.values():
            b.setMinimumHeight(48)
            rates.addWidget(b)
        self.listen_button = button("듣기", self.say)
        self.next_button = button("다음 (Enter)", self.next, "primary")
        self.quit_button = button("그만하기", self.finish)
        bar = QHBoxLayout()
        for w in (self.listen_button, self.show_button, self.next_button):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(self.quit_button)
        play = QWidget()
        box = QVBoxLayout(play)
        box.setContentsMargins(0, 0, 0, 0)
        for w in (self.progress, self.view, self.option_box, self.input, self.rate_box):
            box.addWidget(w, 1 if w is self.view else 0)
        box.addLayout(bar)
        for n in range(1, 5):
            QShortcut(QKeySequence(str(n)), play, lambda n=n: self._digit(n), context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        for key in ("Return", "Enter", "Space"):
            QShortcut(QKeySequence(key), play, lambda key=key: self._go(key), context=Qt.ShortcutContext.WidgetWithChildrenShortcut)

        # 결과
        self.report = QTextBrowser()
        self.report.setOpenLinks(False)
        self.report.anchorClicked.connect(lambda url: self._link(url.toString()))
        self.again_button = button("틀린 것만 다시", self.again)
        end = QWidget()
        box = QVBoxLayout(end)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.report, 1)
        bar = QHBoxLayout()
        bar.addWidget(self.again_button)
        bar.addWidget(button("처음으로", self.home, "primary"))
        bar.addStretch(1)
        box.addLayout(bar)

        self.stack = QStackedWidget()
        for w in (setup, play, end):
            self.stack.addWidget(w)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.addWidget(label("복습 및 시험", "title"))
        layout.addWidget(self.stack, 1)

    # ---- 준비 ---------------------------------------------------------
    def refresh(self) -> None:
        if self.stack.currentIndex() == 0:
            self._summary()
        elif self.stack.currentIndex() == 1:
            self._show()

    def _chosen(self) -> list[dict]:
        language, reviews = self.language.currentData(), self.db.reviews
        return {"today": lambda: reviews.today(language, self.new.value()), "hard": lambda: reviews.hard(language, 200),
                "all": lambda: reviews.everything(language)}[self.scope.currentData()]()

    def _summary(self) -> None:
        language, reviews, grammar = self.language.currentData(), self.db.reviews, self.mode.currentData() == "grammar"
        due, today = len(reviews.due(language)), len(reviews.today(language, self.new.value()))
        self.summary.setText(f"오늘 복습할 단어 {due}개, 새로 배울 단어 {today - due}개")
        self.scope.setEnabled(not grammar)
        ready = grammar or bool(self._chosen())
        self.start_button.setEnabled(ready)
        if grammar:
            text = "문법 백과사전의 연습 문제가 나옵니다. 많이 틀린 문법이 먼저 나옵니다."
        elif not reviews.everything():
            text = "단어장이 비어 있습니다. 통합사전에서 '단어장에 추가'를 누르면 여기에서 복습할 수 있습니다."
        elif not ready:
            text = "지금은 할 것이 없습니다. '단어장 전체'를 고르면 더 연습할 수 있습니다."
        else:
            text = {"": "처음 배우는 단어는 카드로, 배운 단어는 여러 유형으로 나옵니다.",
                    "synonym": "유의어 자료는 영어에만 있습니다.", "blank": "사전에 예문이 있는 단어만 나옵니다.",
                    "example": "사전에 예문이 있는 단어만 나옵니다."}.get(self.mode.currentData(), "")
        self.detail.setText(text)

    def start(self, only: list[dict] | None = None) -> None:
        mode, language, count = self.mode.currentData(), self.language.currentData(), self.count.value()
        sound, seed = voice.available(), random.random()
        if mode in quiz.SOUND and not sound:
            self.message.emit("음성 파일이 없는 배포본이라 듣기 문제를 낼 수 없습니다.")
            return
        weak = [w["ref"] for w in self.db.study.weak_grammar(50)]
        chosen, pool = only or self._chosen(), self.db.reviews.everything()
        if not only and self.scope.currentData() == "all":
            random.shuffle(chosen)

        def make(words):
            if mode == "grammar":
                return quiz.grammar_questions(language, count, weak, seed), 0
            maker, out, missed = quiz.Maker(words, pool, sound, seed), [], 0
            for v in chosen:
                if len(out) >= count:
                    break
                if q := maker.make(v, mode):
                    out.append(q)
                else:
                    missed += 1
            return out, missed
        self.number += 1
        self.start_button.setEnabled(False)
        self.detail.setText("문제를 만드는 중입니다. 처음 한 번은 몇 초 걸립니다.")
        self.pool.start(_Build(self.number, self.words, make, self.signals))

    def _built(self, number: int, questions: list[Question], missed: int) -> None:
        if number != self.number:
            return
        self._summary()
        if not questions:
            self.detail.setText("이 유형으로 만들 수 있는 문제가 없습니다. 다른 유형을 골라 주세요.")
            return
        if missed:
            self.message.emit(f"자료가 없어 이 유형의 문제를 만들지 못한 단어 {missed}개는 뺐습니다.")
        self.queue, self.at, self.results, self.tries, self.retry = questions, 0, [], {}, set()
        self.stack.setCurrentIndex(1)
        self._ask()

    # ---- 문제 풀기 ------------------------------------------------------
    @property
    def question(self) -> Question | None:
        return self.queue[self.at] if self.at < len(self.queue) else None

    def _ask(self) -> None:
        self.answered, self.revealed, self.given = False, False, ""
        self.input.clear()
        self._show()
        if self.question.mode in quiz.SOUND:
            self.say()
        if self.question.typed:
            self.input.setFocus()
        else:
            self.view.setFocus()

    def _show(self) -> None:
        q, c, d = self.question, self.display.colors, self.display
        self.progress.setRange(0, len(self.queue))
        self.progress.setValue(self.at + 1)
        flash, open_ = q.mode == "flash", self.answered or self.revealed
        self.option_box.setVisible(bool(q.options) and not self.answered)
        self.input.setVisible(q.typed and not self.answered)
        self.show_button.setVisible(flash and not self.revealed)
        self.rate_box.setVisible(flash and self.revealed)
        self.next_button.setVisible(self.answered)
        self.listen_button.setVisible(q.vocabulary is not None and (open_ or q.mode in (*quiz.SOUND, "flash", "meaning", "synonym")))
        font = self.input.font()
        font.setFamilies(FONTS[q.language])
        self.input.setFont(font)
        for b, text in zip(self.options, q.options):
            font = b.font()
            font.setFamilies(FONTS[q.options_language])
            b.setFont(font)
            shown = text if len(text) <= 40 else text[:39] + "…"
            b.setText(f"{q.options.index(text) + 1}. {shown}".replace("&", "&&"))
            b.setToolTip(text)
        if flash and self.revealed:
            row, when = self.db.reviews.schedule(q.vocabulary["id"]), srs.now()
            for n, b in self.rates.items():
                changes = n == 1 or self.at in self.retry or srs.is_due(row, when)
                b.setText(f"{n}. {srs.RATINGS[n]}\n{srs.interval(row, n, when) if changes else '일정 그대로'}")

        mode = {**quiz.MODES, "grammar": "문법 선택"}[q.mode]
        out = [f"<p>{span(f'{mode} · {LANGUAGES[q.language]}' + (' · 다시 풀기' if self.at in self.retry else ''), color=c.muted)}</p>",
               f"<p>{span(q.title)}</p>"]
        if q.text:
            out.append(f"<p>{span(q.text, q.language, d.cjk_size if len(q.text) < 12 else d.font_size + 7)}</p>")
        if q.note:
            out.append(f"<p>{span(q.note)}</p>")
        if self.answered:
            right = q.check(self.given)
            out.append(f"<p>{span('맞았습니다.' if right else '틀렸습니다.', color=c.good if right else c.accent, bold=True)}</p>")
            if not right:
                out.append(f"<p>{span('내 답: ', color=c.muted)}{span(self.given or '(모름)', q.options_language if q.options else q.language)}</p>")
            out.append(f"<p>{span('정답: ', color=c.muted)}{span(q.answer, q.options_language if q.options else q.language, d.font_size + 3, bold=True)}</p>")
        if open_:
            out.append(self._word_html(q))
        self.view.setHtml("".join(out))

    def _word_html(self, q: Question) -> str:
        c, v, out = self.display.colors, q.vocabulary, ""
        if v:
            out = (f"<p>{span(v['headword'], v['language'], self.display.font_size + 5, bold=True)} {span(v['reading'], v['language'], color=c.muted)}"
                   f"<br>{span(v['meaning_ko'])}</p>")
            if v["memo"]:
                out += f"<p>{span('메모: ' + v['memo'], color=c.muted)}</p>"
            if v["source"]:
                out += f"<p>{span('만난 문장: ', color=c.muted)}{span(v['source'], v['language'])}</p>"
            out += f'<p><a href="word:{v["id"]}">{span("사전에서 보기", color=c.accent)}</a></p>'
        if q.after:
            out += f"<p>{span(q.after)}</p>"
        if q.grammar:
            out += f'<p><a href="grammar:{quote(q.grammar)}">{span("문법 백과사전에서 보기", color=c.accent)}</a></p>'
        return out

    def _link(self, url: str) -> None:
        kind, _, value = url.partition(":")
        if kind == "word":
            if v := next((q.vocabulary for q in self.queue if q.vocabulary and str(q.vocabulary["id"]) == value), None):
                self.word_requested.emit(v)
        elif kind == "grammar":
            self.grammar_requested.emit(unquote(value))

    def say(self) -> None:
        v = self.question.vocabulary if self.question else None
        if v:
            self.speak.emit([Item(v["headword"], v["language"], v["reading"] if v["language"] != "en" else "")])

    def _digit(self, n: int) -> None:
        self.rate(n) if self.question and self.question.mode == "flash" else self.choose(n - 1)

    def _go(self, key: str) -> None:
        q, focused = self.question, self.focusWidget()
        if isinstance(focused, QPushButton) and focused.isVisible():
            focused.click()
        elif q and q.mode == "flash":
            self.reveal()
        elif self.answered:
            self.next()
        elif q and q.typed and key != "Space":
            self.enter()

    def choose(self, index: int) -> None:
        q = self.question
        if q and not self.answered and index < len(q.options):
            self._answer(q.options[index])

    def enter(self) -> None:
        """빈칸으로 Enter 를 누르면 모르는 것으로 본다."""
        if self.question and not self.answered:
            self._answer(self.input.text().strip())

    def _answer(self, given: str) -> None:
        self.given, self.answered = given, True
        self._record(3 if self.question.check(given) else 1)
        self._show()
        self.next_button.setFocus()

    def reveal(self) -> None:
        if self.question and self.question.mode == "flash" and not self.revealed:
            self.revealed = True
            self._show()

    def rate(self, rating: int) -> None:
        if self.question and self.question.mode == "flash" and self.revealed:
            self._record(rating)
            self.next()

    def _record(self, rating: int) -> None:
        q, right, retry = self.question, rating > 1, self.at in self.retry
        if q.grammar:
            self.db.study.record("grammar", q.grammar, q.text, q.language, self.given, right)
        else:
            self.db.reviews.record(q.vocabulary["id"], q.mode, rating, retry)
        if not retry:
            self.results.append((q, right))
        elif right:
            return
        key = q.vocabulary["id"] if q.vocabulary else 0
        if not right and key and self.tries.get(key, 0) < MOST_RETRIES:  # 틀린 단어는 끝에 한 번 더
            self.tries[key] = self.tries.get(key, 0) + 1
            self.retry.add(len(self.queue))
            self.queue.append(q)

    def next(self) -> None:
        if not (self.answered or self.revealed):
            return
        self.at += 1
        if self.question:
            self._ask()
        else:
            self.finish()

    # ---- 결과 ---------------------------------------------------------
    def finish(self) -> None:
        c, right = self.display.colors, sum(ok for _, ok in self.results)
        wrong = [q for q, ok in self.results if not ok]
        self.queue_wrong = [q.vocabulary for q in wrong if q.vocabulary]
        if not self.results:
            self.home()
            return
        out = [f"<h3>{span(f'{len(self.results)}문제 중 {right}문제를 맞혔습니다.')}</h3>"]
        if wrong:
            out.append(f"<p>{span('틀린 문제', bold=True)}</p>")
            for q in wrong:
                if v := q.vocabulary:
                    out.append(f"<p>{span(v['headword'], v['language'], bold=True)} {span(v['reading'], v['language'], color=c.muted)} {span(v['meaning_ko'])}</p>")
                else:
                    out.append(f"<p>{span(q.text.replace('(　)', f'({q.answer})'), q.language)}<br>{span(q.after, color=c.muted)}</p>")
        out.append(f"<p>{span('이 결과는 이 프로그램 안의 학습 기록이며 실제 시험 점수를 뜻하지 않습니다.', color=c.muted)}</p>")
        self.report.setHtml("".join(out))
        self.again_button.setVisible(bool(self.queue_wrong))
        self.stack.setCurrentIndex(2)

    def again(self) -> None:
        ids = {v["id"] for v in self.queue_wrong}
        self.stack.setCurrentIndex(0)
        self.start([v for v in self.db.reviews.everything() if v["id"] in ids])

    def home(self) -> None:
        self.queue, self.at = [], 0
        self.stack.setCurrentIndex(0)
        self._summary()

    def shutdown(self) -> None:
        self.number += 1
        self.pool.waitForDone(10_000)
