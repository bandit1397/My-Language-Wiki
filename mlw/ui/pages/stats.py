from __future__ import annotations

from urllib.parse import quote, unquote

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QScrollArea, QSpinBox, QTextBrowser,
                               QVBoxLayout, QWidget)

from ...db.database import LANGUAGES
from ...db.review import KINDS
from ...study import grammar, plan, quiz, srs
from ..charts import BarChart
from ..common import button, card, label
from ..theme import Display, clamp, span


def duration(seconds: int) -> str:
    minutes = seconds // 60
    return f"{minutes // 60}시간 {minutes % 60}분" if minutes >= 60 else f"{minutes}분"


def percent(right: int, total: int) -> str:
    return f"{round(100 * right / total)}%" if total else "-"


class StatsPage(QWidget):
    message = Signal(str)
    menu_requested = Signal(str)
    word_requested = Signal(object)
    grammar_requested = Signal(str)

    def __init__(self, db, ai, display: Display):
        super().__init__()
        self.db, self.ai, self.display = db, ai, display
        self.ai_plan: list[tuple[str, str]] = []
        self.ai_error = ""
        ai.done.connect(self._planned)
        ai.changed.connect(self._update_ai)
        settings = db.settings()
        self.tiles: dict[str, QLabel] = {}
        tiles = QGridLayout()
        tiles.setSpacing(10)
        for i, name in enumerate(("오늘", "최근 7일", "최근 30일", "이어서 공부한 날", "단어장 단어", "숙달한 단어", "아직 익히는 단어", "오늘 복습할 단어")):
            box = QFrame()
            box.setObjectName("card")
            inner = QVBoxLayout(box)
            inner.setContentsMargins(16, 12, 16, 12)
            inner.setSpacing(2)
            self.tiles[name] = QLabel("")
            self.tiles[name].setObjectName("number")
            inner.addWidget(label(name, "muted"))
            inner.addWidget(self.tiles[name])
            tiles.addWidget(box, i // 4, i % 4)

        self.minutes, self.words = QSpinBox(), QSpinBox()
        self.minute_bar, self.word_bar = QProgressBar(), QProgressBar()
        self.goal_note = label("", "muted")
        goals = QGridLayout()
        for row, (name, spin, bar, key, high, default, unit) in enumerate((
                ("하루 공부 시간 목표", self.minutes, self.minute_bar, "goal_minutes", 600, 30, "분"),
                ("하루 단어 연습 목표", self.words, self.word_bar, "goal_reviews", 500, 20, "개"))):
            spin.setRange(1, high)
            spin.setSuffix(unit)
            spin.setValue(clamp(settings.get(key), 1, high, default))
            spin.valueChanged.connect(lambda n, key=key: (db.set_setting(key, str(n)), self._goals()))
            goals.addWidget(QLabel(name), row, 0)
            goals.addWidget(spin, row, 1)
            goals.addWidget(bar, row, 2)
        goals.setColumnStretch(2, 1)

        self.time_chart, self.due_chart = BarChart(display, "분"), BarChart(display, "개")
        self.tables = QTextBrowser()
        self.as_table = QCheckBox("그래프의 값을 표로 보기")
        self.as_table.toggled.connect(lambda _: self.refresh())
        self.plan = QTextBrowser()
        self.ai_button = button("AI에게 학습 계획 물어보기", self.ask_ai)
        self.stop_button = button("AI 중지", lambda: ai.cancel("plan"))
        for w in (self.tables, self.plan):
            w.setOpenLinks(False)
            w.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            w.anchorClicked.connect(lambda url: self._link(url.toString()))
            w.document().documentLayout().documentSizeChanged.connect(lambda size, w=w: w.setFixedHeight(int(size.height()) + 18))

        body = QWidget()
        body.setObjectName("plain")
        box = QVBoxLayout(body)
        box.setContentsMargins(0, 0, 12, 0)
        box.setSpacing(12)
        box.addLayout(tiles)
        box.addWidget(label("오늘 할 일", "section"))
        box.addWidget(self.plan)
        row = QHBoxLayout()
        row.addWidget(self.ai_button)
        row.addWidget(self.stop_button)
        row.addStretch(1)
        box.addLayout(row)
        for title, *inside in (("목표", goals, self.goal_note), ("공부한 시간 (최근 30일, 분)", self.time_chart),
                               ("앞으로 14일 동안 복습할 단어 (개)", self.due_chart,
                                label("이미 배운 단어의 일정만 셉니다. 새로 배우거나 틀리면 늘어납니다.", "muted"))):
            column = QVBoxLayout()
            for w in inside:
                column.addLayout(w) if w is goals else column.addWidget(w)
            box.addWidget(card(column, title))
        box.addWidget(self.as_table)
        box.addWidget(self.tables)
        box.addWidget(label("공부 시간은 이 프로그램의 창이 앞에 있고 최근 2분 안에 키보드나 마우스를 쓴 동안과, 소리를 듣거나 녹음한 동안만 셉니다. "
                            "모든 숫자는 이 프로그램 안의 학습 기록입니다. 실제 시험 점수가 아니며, 점수를 예측하지 않습니다.", "muted"))
        box.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        scroll.viewport().setAutoFillBackground(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.addWidget(label("학습 통계", "title"))
        layout.addWidget(scroll, 1)

    # ---- 화면 ---------------------------------------------------------
    def refresh(self) -> None:
        r = self.db.reviews
        self.days, self.level = r.daily_seconds(30), r.levels()
        total = sum(self.level)
        for name, text in (("오늘", duration(self.days[-1][1])), ("최근 7일", duration(sum(s for _, s in self.days[-7:]))),
                           ("최근 30일", duration(sum(s for _, s in self.days))), ("이어서 공부한 날", f"{r.streak()}일"),
                           ("단어장 단어", f"{total:,}개"), ("숙달한 단어", f"{self.level[3]:,}개"),
                           ("아직 익히는 단어", f"{total - self.level[3]:,}개"), ("오늘 복습할 단어", f"{len(r.due()):,}개")):
            self.tiles[name].setText(text)
        self.time_chart.show_values([(self._short(d), d, round(s / 60)) for d, s in self.days])
        self.forecast = r.forecast()
        self.due_chart.show_values([(self._short(d), d, n) for d, n in self.forecast])
        self._goals()
        self.tables.setHtml(self._tables())
        self._plan()
        self._update_ai()

    @staticmethod
    def _short(day: str) -> str:
        return f"{int(day[5:7])}/{int(day[8:])}"

    def _goals(self) -> None:
        r = self.db.reviews
        for bar, now, goal, unit in ((self.minute_bar, r.daily_seconds(1)[0][1] // 60, self.minutes.value(), "분"),
                                     (self.word_bar, r.reviewed_today(), self.words.value(), "개")):
            bar.setRange(0, goal)
            bar.setValue(min(now, goal))
            bar.setFormat(f"오늘 {now}{unit} / {goal}{unit}")
        days = r.goal_days(self.minutes.value())
        self.goal_note.setText(f"최근 7일 중 {days}일 시간 목표를 채웠습니다. (달성률 {percent(days, 7)})")

    def _tables(self) -> str:
        c, r = self.display.colors, self.db.reviews

        def table(title: str, head: tuple, rows: list[tuple], empty: str) -> str:
            out = f"<h4>{span(title)}</h4>"
            if not rows:
                return out + f"<p>{span(empty, color=c.muted)}</p>"
            cell = lambda x: f'<td style="padding:3px 18px 3px 0;">{x}</td>'
            return out + "<table>" + "".join("<tr>" + "".join(map(cell, row)) + "</tr>"
                                             for row in [[span(h, color=c.muted) for h in head], *rows]) + "</table>"
        t = lambda *row: tuple(span(str(x)) for x in row)
        link = lambda url, text, language: f'<a href="{url}" style="text-decoration:none;">{span(text, language, color=c.accent)}</a>'
        out = ""
        if self.as_table.isChecked():
            out += table("날짜별 공부 시간", ("날짜", "시간"), [t(d, duration(s)) for d, s in self.days if s], "기록이 없습니다.")
            out += table("날짜별 복습할 단어", ("날짜", "단어"), [t(d, f"{n}개") for d, n in self.forecast if n], "예정된 복습이 없습니다.")
        out += table("단어의 숙련도", ("단계", "단어"), [t(name, f"{n}개") for name, n in zip(srs.LEVELS, self.level)], "")
        out += f"<p>{span(f'숙달: {srs.MATURE}일이 지나도 기억할 확률이 90% 이상으로 계산된 단어입니다. 계산값이며 실제와 다를 수 있습니다.', color=c.muted)}</p>"
        by = r.by_language()
        out += table("언어별 학습량", ("언어", "단어장", "단어 연습", "문법·독해·받아쓰기"),
                     [t(LANGUAGES[k], f"{by[k]['vocabulary']}개", f"{by[k]['words']}번", f"{by[k]['answers']}문제") for k in LANGUAGES if k in by], "기록이 없습니다.")
        names = {**{k: v + " (단어)" for k, v in quiz.MODES.items() if k != "dictation"}, **KINDS}
        out += table("문제 유형별 정답률", ("유형", "정답률", "맞은 수"),
                     [t(names.get(x["mode"], x["mode"]), percent(x["right"], x["total"]), f"{x['total']}개 중 {x['right']}개") for x in r.by_mode()],
                     "아직 푼 문제가 없습니다.")
        out += table("분야별 독해", ("분야", "지문", "정답률"), [t(x["topic"], f"{x['passages']}편", percent(x["right"], x["total"])) for x in r.by_topic()],
                     "아직 푼 독해 문제가 없습니다.")
        out += table("많이 틀린 문법", ("문법", "언어", "틀린 횟수"),
                     [(link("grammar:" + quote(w["ref"]), w["ref"].partition("/")[2], w["language"]), *t(LANGUAGES[w["language"]], f"{w['total']}번 중 {w['wrong']}번"))
                      for w in self.db.study.weak_grammar(10)], "틀린 문법이 없습니다.")
        out += table("자주 틀리는 단어 (최근 다섯 번 기준)", ("단어", "뜻", "틀린 횟수"),
                     [(link(f"word:{w['id']}", w["headword"], w["language"]), *t(w["meaning_ko"][:40], f"{w['wrong']}번")) for w in r.hard(limit=10)],
                     "최근에 틀린 단어가 없습니다.")
        return out

    # ---- 계획 ---------------------------------------------------------
    def facts(self) -> dict:
        r, study = self.db.reviews, self.db.study
        reading = next((x for x in r.by_mode() if x["mode"] == "reading"), {"total": 0, "right": 0})
        return {"due": len(r.due()), "new": len(r.new()), "new_per_day": clamp(self.db.settings().get("new_per_day"), 0, 100, 10),
                "hard": [w["headword"] for w in r.hard(limit=10)], "grammar": [w["ref"].partition("/")[2] for w in study.weak_grammar(5)],
                "reading_total": reading["total"], "reading_right": reading["right"], "reading_today": study.solved_today("reading"),
                "vocabulary": sum(r.levels()), "minutes_today": r.daily_seconds(1)[0][1] // 60, "goal_minutes": self.minutes.value(),
                "goal_reviews": self.words.value()}

    def _report(self) -> str:
        r = self.db.reviews
        names = {**quiz.MODES, **KINDS}
        lines = [f"최근 7일 공부 시간: {duration(sum(s for _, s in r.daily_seconds(7)))}, 이어서 공부한 날: {r.streak()}일",
                 "단어 숙련도: " + ", ".join(f"{n} {x}개" for n, x in zip(srs.LEVELS, r.levels())), f"오늘 복습할 단어: {len(r.due())}개"]
        lines += [f"{names.get(x['mode'], x['mode'])}: {x['total']}개 중 {x['right']}개 맞음" for x in r.by_mode()]
        hard = [w["headword"] for w in r.hard(limit=10)]
        return "\n".join([*lines, "자주 틀리는 단어: " + (", ".join(hard) or "없음"), self.db.study.report()])

    def _plan(self) -> None:
        c, out = self.display.colors, []
        for task, reason, menu in plan.suggest(self.facts()):
            out.append(f'<p><a href="menu:{menu}" style="text-decoration:none;">{span(task, color=c.accent, bold=True)}</a><br>{span(reason, color=c.muted)}</p>')
        if not out:
            out.append(f"<p>{span('오늘 할 일을 모두 마쳤습니다.')}</p>")
        if "plan" in self.ai.jobs:
            out.append(f"<p>{span('AI가 학습 기록을 보고 계획을 쓰는 중입니다. 몇 분 걸릴 수 있습니다.', color=c.accent)}</p>")
        if self.ai_error:
            out.append(f"<p>{span(self.ai_error, color=c.accent)}</p>")
        if self.ai_plan:
            out.append(f"<p>{span('AI 생성 · 앞으로 일주일 제안 · 틀릴 수 있으니 참고만 하세요', color=c.accent, bold=True)}</p>")
            out += [f"<p>{span(task)}<br>{span(reason, color=c.muted)}</p>" for task, reason in self.ai_plan]
        self.plan.setHtml("".join(out))

    def _update_ai(self) -> None:
        running = "plan" in self.ai.jobs
        self.ai_button.setEnabled(self.ai.usable and not running)
        self.ai_button.setToolTip("" if self.ai.usable else "Ollama가 꺼져 있거나 모델이 없습니다. 위의 할 일은 AI 없이 정한 것입니다.")
        self.stop_button.setVisible(running)

    def ask_ai(self) -> None:
        report = self._report()
        self.ai_plan, self.ai_error = [], ""
        self.ai.start("plan", lambda ai: plan.ask(ai, report))
        self._plan()

    def _planned(self, tag, result, error: str) -> None:
        if tag == "plan":
            self.ai_plan, self.ai_error = result or [], error
            self._plan()

    def _link(self, url: str) -> None:
        kind, _, value = url.partition(":")
        value = unquote(value)
        if kind == "menu":
            self.menu_requested.emit(value)
        elif kind == "grammar" and grammar.get(value):
            self.grammar_requested.emit(value)
        elif kind == "word" and (w := next((x for x in self.db.reviews.everything() if str(x["id"]) == value), None)):
            self.word_requested.emit(w)
