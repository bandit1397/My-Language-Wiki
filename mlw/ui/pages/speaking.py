from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem, QProgressBar, QSplitter, QTextBrowser,
                               QVBoxLayout, QWidget)

from ...speech import recognize, sound
from ...speech.compare import compare
from ..common import button, label
from ..sources import Source, SourceList
from ..theme import Display, span
from .listening import result_html, safe_name, set_language

LIMIT = 60  # 초


class SpeakingPage(QWidget):
    message = Signal(str)

    def __init__(self, db, words, speaker, display: Display):
        super().__init__()
        self.db, self.words, self.speaker, self.display = db, words, speaker, display
        self.source: Source | None = None
        self.audio = None  # 마지막 녹음 (16kHz int16). 저장하기 전에는 메모리에만 있다
        self.recording = self.shadowing = False
        self.hearing = 0  # 인식 중인 요청 번호
        self.number = 0
        self.after: list | None = None  # 원음 다음에 이어서 틀 내 녹음
        self.said, self.error = "", ""
        speaker.stopped.connect(self._stopped)
        speaker.heard.connect(self._heard)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._tick)
        self.sources = SourceList(db)
        self.sources.chosen.connect(self.open)
        self.title = label("왼쪽에서 연습할 글을 고르세요.", "section")
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(lambda _: self._changed())
        self.hear_button = button("원음 듣기", lambda: self.speaker.play([self.line().item]))
        self.slow_button = button("느리게", lambda: self.speaker.play([self.line().item], 0.7))
        self.record_button = button("녹음", self.toggle, "primary")
        self.shadow = QCheckBox("쉐도잉 (원음을 틀면서 녹음, 이어폰 필요)")
        self.level = QProgressBar()
        self.level.setRange(0, 100)
        self.level.setTextVisible(False)
        self.level.setMaximumHeight(8)
        self.mine_button = button("내 녹음 듣기", lambda: self.speaker.play_audio(self.audio, sound.Recorder.RATE))
        self.both_button = button("원음과 이어서 듣기", self.play_both)
        self.compare_button = button("글로 바꿔 원문과 비교", self.recognize)
        self.save_button = button("녹음 저장(WAV)", self.save)
        self.view = QTextBrowser()

        def row(*widgets) -> QHBoxLayout:
            r = QHBoxLayout()
            for w in widgets:
                r.addWidget(w)
            r.addStretch(1)
            return r
        right = QWidget()
        box = QVBoxLayout(right)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.title)
        box.addWidget(self.list, 2)
        box.addLayout(row(self.hear_button, self.slow_button, self.record_button, self.shadow))
        box.addWidget(self.level)
        box.addLayout(row(self.mine_button, self.both_button, self.compare_button, self.save_button))
        box.addWidget(self.view, 3)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(self.sources)
        split.addWidget(right)
        split.setSizes([290, 650])
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.addWidget(label("말하기 학습", "title"))
        layout.addWidget(split, 1)
        self._changed()

    def refresh(self) -> None:
        self.sources.refresh()
        self._show()

    def line(self):
        row = self.list.currentRow()
        return self.source.lines[row] if self.source and 0 <= row < len(self.source.lines) else None

    def open(self, source: Source) -> None:
        self._abandon()
        self.source = source
        self.title.setText(source.title)
        self.list.blockSignals(True)
        self.list.clear()
        for i, x in enumerate(source.lines, 1):
            self.list.addItem(QListWidgetItem(f"{i}. {x.text}"))
        if source.lines:
            set_language(self.list, source.lines[0].language, self.display.font_size + 1)
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self._changed()

    def _abandon(self) -> None:
        if self.recording:
            self.finish()

    def _changed(self) -> None:
        self._abandon()
        self.audio, self.said, self.error, self.hearing, self.after = None, "", "", 0, None
        self._show()

    # ---- 녹음 ---------------------------------------------------------
    def toggle(self) -> None:
        if self.recording:
            self.finish()
            return
        x = self.line()
        if x is None:
            return
        self.speaker.stop()
        try:
            self.speaker.recorder.start()
        except sound.SoundError as exc:
            self.message.emit(str(exc))
            return
        self.recording, self.audio, self.said, self.error, self.hearing = True, None, "", "", 0
        self.shadowing = self.shadow.isChecked() and self.speaker.play([x.item])
        self.timer.start()
        self._show()

    def finish(self) -> None:
        self.timer.stop()
        self.recording = False
        self.audio = self.speaker.recorder.stop()
        if self.shadowing:
            self.shadowing = False
            self.speaker.stop()
        self.level.setValue(0)
        if not len(self.audio) or abs(self.audio.astype("int32")).max() < 60:
            self.audio = None
            self.error = "소리가 녹음되지 않았습니다. 마이크 연결과 Windows 설정의 '개인 정보 > 마이크'를 확인해 주세요."
        self._show()

    def _tick(self) -> None:
        recorder = self.speaker.recorder
        self.level.setValue(min(100, int(recorder.level * 140)))
        self.record_button.setText(f"녹음 끝내기 ({int(recorder.seconds)}초)")
        if recorder.seconds >= LIMIT:
            self.finish()

    def _stopped(self, finished: bool) -> None:
        if self.shadowing and finished:  # 따라 말하는 말이 조금 늦게 끝난다
            self.shadowing = False
            QTimer.singleShot(1500, self, lambda: self.recording and self.finish())
        elif self.after is not None:
            audio, self.after = self.after, None
            if finished:
                QTimer.singleShot(400, self, lambda: self.speaker.play_audio(audio, sound.Recorder.RATE))

    def play_both(self) -> None:
        self.after = None
        if self.speaker.play([self.line().item]):
            self.after = self.audio

    def save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "녹음 저장", f"{safe_name(self.line().text)[:30]}.wav", "WAV (*.wav)")
        if path:
            try:
                sound.save_wav(path, self.audio, sound.Recorder.RATE)
                self.message.emit("녹음을 저장했습니다.")
            except OSError:
                self.message.emit("파일을 저장하지 못했습니다. 다른 위치에 저장해 보세요.")

    # ---- 인식 ---------------------------------------------------------
    def recognize(self) -> None:
        self.number += 1
        self.hearing, self.said, self.error = self.number, "", ""
        self.speaker.recognize(self.number, self.audio, self.line().language)
        self._show()

    def _heard(self, tag, result, error: str) -> None:
        if tag != self.hearing:
            return
        self.hearing = 0
        self.said, self.error = result or "", error or ("" if result else "알아들은 말이 없습니다. 조금 더 크게 다시 녹음해 보세요.")
        self._show()

    def _show(self) -> None:
        c, d, x, has = self.display.colors, self.display, self.line(), self.audio is not None
        ready = x is not None and not self.recording
        for w in (self.hear_button, self.slow_button, self.shadow):
            w.setEnabled(ready)
        self.record_button.setEnabled(x is not None)
        if not self.recording:
            self.record_button.setText("다시 녹음" if has else "녹음")
        for w in (self.mine_button, self.both_button, self.save_button):
            w.setEnabled(ready and has)
        available = recognize.available()
        self.compare_button.setEnabled(ready and has and not self.hearing and available)
        self.compare_button.setToolTip("" if available else "음성 인식 파일이 없는 배포본입니다.")
        if x is None:
            self.view.setHtml(f"<p>{span('문장을 고르면 원음을 듣고 따라 말하며 녹음할 수 있습니다.', color=c.muted)}</p>")
            return
        out = [f"<p>{span(x.text, x.language, d.font_size + 6)}</p>"]
        if x.korean and d.show_translation:
            out.append(f"<p>{span(x.korean, color=c.muted)}</p>")
        if self.recording:
            out.append(f"<p>{span('녹음하는 중입니다.', color=c.accent, bold=True)}</p>")
        elif self.hearing:
            out.append(f"<p>{span('컴퓨터가 녹음을 듣고 글로 바꾸는 중입니다. 처음에는 몇 초 더 걸립니다.', color=c.accent)}</p>")
        elif self.said:
            out.append(f"<h4>{span('컴퓨터가 알아들은 글')}</h4><p>{span(self.said, x.language, d.font_size + 2)}</p>")
            out.append(f"<h4>{span('원문과 비교')}</h4>" + result_html(compare(x.text, self.said, x.language, self.words, by_sound=True),
                                                                       x.language, d, "밑줄 친 곳은 다르게 알아들었습니다."))
            out.append(f"<p>{span('이것은 발음 점수가 아닙니다. 음성 인식은 틀린 발음을 문맥으로 맞게 적기도 하고, 바른 발음을 잘못 듣기도 합니다. '
                                  '성조와 억양은 평가하지 않습니다.', color=c.muted)}</p>")
        elif has:
            out.append(f"<p>{span('녹음했습니다. 원음과 이어서 들어 보세요.')}</p>")
        if self.error:
            out.append(f"<p>{span(self.error, color=c.accent)}</p>")
        out.append(f"<p>{span('녹음은 저장 버튼을 누르기 전에는 파일로 남기지 않습니다. 다른 문장으로 옮기면 사라집니다.', color=c.muted)}</p>")
        self.view.setHtml("".join(out))
