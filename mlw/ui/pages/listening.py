from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QSpinBox, QSplitter, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from ...db.database import LANGUAGES
from ...speech.compare import Result, compare
from ...speech.voice import VOICES
from ..common import button, label
from ..sources import Source, SourceList
from ..theme import FONTS, Display, clamp, span

SPEEDS = (0.5, 0.6, 0.75, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0)


def result_html(r: Result, language: str, d: Display, missing: str) -> str:
    """원문에서 어긋난 곳을 표시한다. 색 없이도 알 수 있게 굵은 밑줄을 쓴다."""
    c = d.colors
    out = "".join(span(t, language, d.font_size + 4) if ok is not False else
                  f"<u>{span(t, language, d.font_size + 4, c.accent, bold=True)}</u>" for t, ok in r.units)
    html = f"<p>{out}</p><p>{span(f'{r.total}개 중 {r.right}개가 같습니다.')}"
    if r.right < r.total:
        html += " " + span(missing, color=c.muted)
    if r.extra:
        html += f"<br>{span('원문에 없는 말: ', color=c.muted)}{span(', '.join(r.extra), language)}"
    return html + "</p>"


def set_language(widget, language: str, size: int) -> None:
    font = QFont()
    font.setFamilies(FONTS[language])
    font.setPointSize(size)
    widget.setFont(font)


class ListeningPage(QWidget):
    message = Signal(str)

    def __init__(self, db, words, speaker, display: Display):
        super().__init__()
        self.db, self.words, self.speaker, self.display = db, words, speaker, display
        self.source: Source | None = None
        self.numbers: list[int] = []  # 지금 재생하는 문장들의 번호
        self.mine = False  # 이 화면이 튼 소리인지
        self.at = 0  # 받아쓰기 문장
        self.revealed = False
        speaker.started.connect(self._started)
        speaker.stopped.connect(self._stopped)
        settings = db.settings()

        self.sources = SourceList(db)
        self.sources.chosen.connect(self.open)
        self.title = label("왼쪽에서 들을 글을 고르세요.", "section")
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.itemDoubleClicked.connect(lambda item: self.play([self.list.row(item)]))
        self.list.itemSelectionChanged.connect(self._update)
        self.all_button = button("전체 듣기", lambda: self.play(range(len(self.source.lines))), "primary")
        self.part_button = button("고른 문장 듣기", lambda: self.play(self.selected()))
        self.pause_button = button("잠깐 멈춤", self.pause)
        self.stop_button = button("정지", speaker.stop)
        self.save_button = button("음성 파일(WAV)로 저장", self.save)

        def combo(values, current) -> QComboBox:
            w = QComboBox()
            w.setMinimumHeight(32)
            for value, name in values:
                w.addItem(name, value)
            w.setCurrentIndex(max(0, w.findData(current)))
            return w
        try:
            speed = float(settings.get("listen_speed", "1.0"))
        except ValueError:
            speed = 1.0
        self.speed = combo([(x, f"{x:g}배") for x in SPEEDS], speed)
        if self.speed.currentData() != speed:
            self.speed.setCurrentIndex(self.speed.findData(1.0))
        self.speed.currentIndexChanged.connect(lambda _: db.set_setting("listen_speed", str(self.speed.currentData())))
        self.gap = QDoubleSpinBox()
        self.gap.setRange(0, 20)
        self.gap.setSingleStep(0.5)
        self.gap.setDecimals(1)
        self.gap.setSuffix("초")
        self.gap.setValue(clamp(settings.get("listen_gap"), 0, 200, 5) / 10)
        self.gap.valueChanged.connect(lambda v: db.set_setting("listen_gap", str(round(v * 10))))
        self.repeat = QSpinBox()
        self.repeat.setRange(1, 10)
        self.repeat.setSuffix("번씩")
        self.repeat.setValue(clamp(settings.get("listen_repeat"), 1, 10, 1))
        self.repeat.valueChanged.connect(lambda v: db.set_setting("listen_repeat", str(v)))
        for w in (self.gap, self.repeat):
            w.setMinimumHeight(32)
        self.loop = QCheckBox("끝나면 되풀이")
        self.voice = QComboBox()
        self.voice.setMinimumHeight(32)
        self.voice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.voice.activated.connect(lambda _: db.set_setting(f"voice_{self._voice_language()}", self.voice.currentData()))
        self.show_text = QCheckBox("글 보기")
        self.show_text.setChecked(True)
        self.show_korean = QCheckBox("해석 보기")
        for w in (self.show_text, self.show_korean):
            w.toggled.connect(lambda _: self._fill())

        def row(*widgets) -> QHBoxLayout:
            r = QHBoxLayout()
            for w in widgets:
                r.addWidget(w)
            r.addStretch(1)
            return r

        listen = QWidget()
        box = QVBoxLayout(listen)
        box.setContentsMargins(0, 8, 0, 0)
        box.addLayout(row(self.all_button, self.part_button, self.pause_button, self.stop_button))
        box.addLayout(row(QLabel("속도"), self.speed, QLabel("문장 사이"), self.gap, self.repeat, self.loop))
        box.addLayout(row(QLabel("목소리"), self.voice, self.show_text, self.show_korean, self.save_button))
        box.addWidget(self.list, 1)
        box.addWidget(label("여러 문장을 이어 고르면(Shift+클릭) 그 구간만 듣습니다. 두 번 누르면 그 문장만 나옵니다. "
                            "음성 자료가 아닌 글은 기계가 만든 소리이며, 억양과 드문 이름은 실제와 다를 수 있습니다.", "muted"))

        self.place = label("", "muted")
        self.hear_button = button("듣기", lambda: self.play([self.at]), "primary")
        self.slow_button = button("느리게 듣기", lambda: self.play([self.at], 0.7))
        self.answer = QLineEdit()
        self.answer.setPlaceholderText("들은 대로 적고 Enter")
        self.answer.setMaxLength(1000)
        self.answer.returnPressed.connect(self.check)
        self.check_button = button("확인", self.check, "primary")
        self.reveal_button = button("정답 보기", self.reveal)
        self.previous_button = button("이전 문장", lambda: self.move(-1))
        self.next_button = button("다음 문장", lambda: self.move(1))
        self.result = QTextBrowser()
        dictation = QWidget()
        box = QVBoxLayout(dictation)
        box.setContentsMargins(0, 8, 0, 0)
        box.addWidget(self.place)
        box.addLayout(row(self.hear_button, self.slow_button, self.previous_button, self.next_button))
        box.addWidget(self.answer)
        box.addLayout(row(self.check_button, self.reveal_button))
        box.addWidget(self.result, 1)

        self.tabs = QTabWidget()
        self.tabs.addTab(listen, "듣기")
        self.tabs.addTab(dictation, "받아쓰기")
        right = QWidget()
        box = QVBoxLayout(right)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.title)
        box.addWidget(self.tabs, 1)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(self.sources)
        split.addWidget(right)
        split.setSizes([290, 650])
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.addWidget(label("듣기 학습", "title"))
        layout.addWidget(split, 1)
        self._update()

    def refresh(self) -> None:
        self.sources.refresh()
        self._fill()

    # ---- 듣기 ---------------------------------------------------------
    def open(self, source: Source) -> None:
        if self.mine:
            self.speaker.stop()
        self.source, self.at = source, 0
        self.title.setText(source.title)
        self.list.clear()
        self._voices()
        self._fill()
        self._dictation()

    def _voice_language(self) -> str:
        return next((x.language for x in self.source.lines if not x.clip and x.language in VOICES), "") if self.source else ""

    def _voices(self) -> None:
        language = self._voice_language()
        self.voice.clear()
        for value, name in VOICES.get(language, ()):
            self.voice.addItem(f"{LANGUAGES[language]} {name}", value)
        self.voice.setCurrentIndex(max(0, self.voice.findData(self.db.settings().get(f"voice_{language}", ""))))
        self.voice.setEnabled(bool(language))

    def _fill(self) -> None:
        lines = self.source.lines if self.source else []
        if self.list.count() != len(lines):
            self.list.clear()
            for _ in lines:
                self.list.addItem(QListWidgetItem())
        now = self.numbers[self.speaker.index] if self.mine and self.speaker.active and self.speaker.index < len(self.numbers) else -1
        for i, x in enumerate(lines):
            text = f"{'▶ ' if i == now else ''}{i + 1}. " + (x.text if self.show_text.isChecked() else "· · ·")
            if self.show_korean.isChecked() and x.korean:
                text += "\n" + x.korean
            item = self.list.item(i)
            font = QFont()
            font.setFamilies(FONTS[x.language])
            font.setPointSize(self.display.font_size + 1)
            font.setBold(i == now)
            item.setFont(font)
            item.setText(text)
        if now >= 0:
            self.list.scrollToItem(self.list.item(now))
        self._update()

    def selected(self) -> list[int]:
        return sorted(i.row() for i in self.list.selectedIndexes())

    def _update(self) -> None:
        ready, active = bool(self.source and self.source.lines), self.mine and self.speaker.active
        for w in (self.all_button, self.save_button, self.hear_button, self.slow_button, self.answer, self.check_button, self.reveal_button):
            w.setEnabled(ready)
        self.part_button.setEnabled(bool(self.list.selectedIndexes()))
        self.pause_button.setEnabled(active)
        self.pause_button.setText("이어서 듣기" if active and self.speaker.player.paused else "잠깐 멈춤")
        self.stop_button.setEnabled(active)
        self.previous_button.setEnabled(ready and self.at > 0)
        self.next_button.setEnabled(ready and self.at < len(self.source.lines) - 1)

    def play(self, numbers, speed: float = 0) -> None:
        dictation = self.tabs.currentIndex() == 1
        self.numbers = list(numbers)
        items = [self.source.lines[i].item for i in self.numbers]
        self.mine = False
        if dictation:
            self.mine = self.speaker.play(items, speed or 1.0)
        else:
            self.mine = self.speaker.play(items, self.speed.currentData(), self.gap.value(), self.repeat.value(), self.loop.isChecked())
        self.mine = self.mine and self.speaker.active
        self._fill()

    def pause(self) -> None:
        self.speaker.pause()
        self._update()

    def _started(self, _index: int) -> None:
        if self.mine:
            self._fill()

    def _stopped(self, _finished: bool) -> None:
        if self.mine:
            self.mine = False
            self._fill()

    def save(self) -> None:
        numbers = self.selected() or range(len(self.source.lines))
        path, _ = QFileDialog.getSaveFileName(self, "음성 파일로 저장", f"{safe_name(self.source.title)}.wav", "WAV (*.wav)")
        if path:
            self.speaker.save([self.source.lines[i].item for i in numbers], path, self.speed.currentData(), self.gap.value())

    # ---- 받아쓰기 -------------------------------------------------------
    def _dictation(self) -> None:
        self.revealed = False
        self.answer.clear()
        lines = self.source.lines if self.source else []
        self.place.setText(f"{self.at + 1} / {len(lines)}번 문장" if lines else "")
        if lines:
            set_language(self.answer, lines[self.at].language, self.display.font_size + 2)
        self.result.setHtml(f"<p>{span('소리를 듣고 적어 보세요. 띄어쓰기와 문장부호는 비교하지 않습니다.', color=self.display.colors.muted)}</p>")
        self._update()

    def move(self, step: int) -> None:
        self.at += step
        self._dictation()
        self.play([self.at])
        self.answer.setFocus()

    def check(self) -> None:
        typed = self.answer.text().strip()
        if not typed or not self.source:
            return
        x = self.source.lines[self.at]
        r = compare(x.text, typed, x.language, self.words)
        if not self.revealed:  # 정답을 본 뒤에 적은 것은 기록하지 않는다
            self.db.study.record("dictation", self.source.key, x.text, x.language, typed, r.perfect)
        note = "일본어는 한자 대신 가나로 적어도 됩니다." if x.language == "ja" else ""
        source = "이 문장은 음성 인식으로 얻은 글이라 원문이 틀렸을 수 있습니다." if x.clip else ""
        self.result.setHtml(f"<p>{span('모두 맞았습니다.' if r.perfect else '다른 곳이 있습니다.', bold=True)}</p>"
                            + result_html(r, x.language, self.display, "밑줄 친 곳이 다릅니다.")
                            + f"<p>{span('내가 쓴 글: ', color=self.display.colors.muted)}{span(typed, x.language)}</p>"
                            + (f"<p>{span(x.korean)}</p>" if x.korean else "")
                            + f"<p>{span(' '.join(filter(None, (note, source))), color=self.display.colors.muted)}</p>")
        self.revealed = True

    def reveal(self) -> None:
        x = self.source.lines[self.at]
        self.revealed = True
        self.result.setHtml(f"<p>{span(x.text, x.language, self.display.font_size + 4)}</p><p>{span(x.korean)}</p>")


def safe_name(text: str) -> str:
    return "".join(c for c in text if c.isalnum() or c in " -_")[:60].strip() or "음성"
