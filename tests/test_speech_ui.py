import time

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication, QUrl

from mlw.core import ollama, paths
from mlw.speech import recognize, sound, voice
from mlw.ui import main_window as mw
from mlw.ui import speech as ui_speech
from mlw.ui.pages import listening, speaking
from mlw.ui.speech import Item
from test_ui import dispose, qapp  # noqa: F401


@pytest.fixture
def made(monkeypatch):
    """음성 모델 대신 짧은 소리를 만든다. 부른 순서를 남긴다."""
    calls = []

    def synthesize(text, language, name="", reading="", words=None):
        calls.append((text, language, name, reading))
        return np.full(2400, 1000, np.int16), ["Zorb"] if "Zorb" in text else []
    monkeypatch.setattr(voice, "available", lambda: True)
    monkeypatch.setattr(voice, "synthesize", synthesize)
    monkeypatch.setattr(recognize, "available", lambda: True)
    return calls


@pytest.fixture
def window(qapp, db, words, made, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    db.save_text("I like tea. You like milk. We like water.", "en")
    w = mw.MainWindow(db, words)
    w.reading.daily.setChecked(False)
    w.show()
    yield w
    w.close()
    dispose(w)
    assert not paths.log_path().exists()


def wait(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "시간 초과"
        QCoreApplication.processEvents()
        time.sleep(0.003)


def open_text(window, menu="듣기 학습"):
    window.go(menu)
    page = window.stack.currentWidget()
    page.sources.list.setCurrentRow(0)
    return page


def heard_order(window):
    order = []
    window.speaker.started.connect(order.append)
    return order


def test_listen_all_repeat_and_range(window, made):
    p, order = open_text(window), heard_order(window)
    p.gap.setValue(0)
    p.repeat.setValue(2)
    p.all_button.click()
    wait(lambda: not window.speaker.active)
    assert order == [0, 0, 1, 1, 2, 2] and [c[0] for c in made] == ["I like tea.", "You like milk.", "We like water."]
    order.clear()
    p.repeat.setValue(1)
    for i in (1, 2):
        p.list.item(i).setSelected(True)
    p.loop.setChecked(True)
    p.part_button.click()
    wait(lambda: len(order) >= 5)
    assert order[:5] == [0, 1, 0, 1, 0] and p.list.item(1).text().startswith("▶") or p.list.item(2).text().startswith("▶")
    p.stop_button.click()
    assert not window.speaker.active and not p.stop_button.isEnabled()


def test_gap_is_kept_between_sentences(window):
    p = open_text(window)
    p.gap.setValue(0.5)
    began = time.monotonic()
    p.all_button.click()
    wait(lambda: not window.speaker.active)
    assert time.monotonic() - began >= 1.0


def test_speed_and_voice_are_used_and_remembered(window, db, made, monkeypatch):
    lengths = []
    original = sound.Player.play
    monkeypatch.setattr(sound.Player, "play", lambda self, a, r: (lengths.append(len(a)), original(self, a, r)))
    p = open_text(window)
    p.speed.setCurrentIndex(p.speed.findData(0.5))
    p.voice.setCurrentIndex(1)
    p.voice.activated.emit(1)
    p.play([0])
    wait(lambda: not window.speaker.active)
    assert lengths == [4800] and made[-1][2] == "am_michael" and db.settings()["listen_speed"] == "0.5"


def test_leaving_the_page_stops_sound(window):
    p = open_text(window)
    p.loop.setChecked(True)
    p.all_button.click()
    window.go("홈")
    assert not window.speaker.active


def test_text_can_be_hidden(window):
    p = open_text(window)
    p.show_text.setChecked(False)
    assert "tea" not in p.list.item(0).text()


def test_dictation_records_first_answer_only(window, db):
    p = open_text(window)
    p.tabs.setCurrentIndex(1)
    p.answer.setText("i like tee")
    p.check()
    assert "3개 중 2개" in p.result.toPlainText() and "I like tea." in p.result.toPlainText()
    p.answer.setText("I like tea")
    p.check()  # 정답을 본 뒤
    assert db.study.score("dictation", p.source.key) == (0, 1) and "모두 맞았습니다" in p.result.toPlainText()
    p.next_button.click()
    assert p.at == 1 and p.answer.text() == "" and "milk" not in p.result.toPlainText()
    p.reveal()
    p.answer.setText("You like milk")
    p.check()
    assert db.study.score("dictation", p.source.key) == (0, 1)


def test_own_text_can_be_used(window):
    window.go("듣기 학습")
    p = window.listening
    p.sources.input.setPlainText("오늘은 좋은 날입니다.")
    assert not p.sources.use_button.isEnabled()  # 한국어 음성은 없다
    p.sources.input.setPlainText("今天很好。明天见。")
    p.sources.use_button.click()
    assert [x.language for x in p.source.lines] == ["zh", "zh"] and p.voice.count() == 2


def test_save_wav(window, tmp_path, monkeypatch):
    p, target = open_text(window), tmp_path / "out.wav"
    monkeypatch.setattr(listening.QFileDialog, "getSaveFileName", lambda *a: (str(target), ""))
    messages = []
    window.speaker.message.connect(messages.append)
    p.save_button.click()
    wait(lambda: any("저장했습니다" in m for m in messages))
    assert target.stat().st_size > 2400 * 2 * 3


def test_failures_are_told(window, monkeypatch):
    messages = []
    window.speaker.message.connect(messages.append)

    def low(*a):
        raise ui_speech.LowMemory
    monkeypatch.setattr(voice, "synthesize", low)
    window.speaker.play([Item("Hi", "en")])
    wait(lambda: not window.speaker.active)
    assert "메모리" in messages[-1]
    monkeypatch.setattr(voice, "available", lambda: False)
    assert not window.speaker.play([Item("Hi", "en")]) and messages[-1] == ui_speech.MISSING

    def broken(self, audio, rate):
        raise sound.SoundError("스피커 없음")
    monkeypatch.setattr(sound.Player, "play", broken)
    window.speaker.play_audio(np.ones(10, np.int16), 16000)
    assert messages[-1] == "스피커 없음" and not window.speaker.active


def test_buttons_in_other_pages(window, made):
    window.search_for("学习")
    window.dictionary.listen_button.click()
    wait(lambda: not window.speaker.active)
    assert made[-1][0] == "学习" and made[-1][3]  # 사전의 읽기를 그대로 쓴다
    window.open_grammar("ja/~ば~ほど")
    example = window.grammar.item.rows["예"][0][0]
    window.grammar._link(QUrl("say:" + str(QUrl.toPercentEncoding(example), "ascii")))
    wait(lambda: not window.speaker.active)
    assert made[-1][:2] == (example, "ja")
    window.go("독해 학습")
    window.reading.next_builtin()
    window.reading._link(QUrl("say:2"))
    wait(lambda: not window.speaker.active)
    assert made[-1][0] == window.reading.current["sentences"][2][0]
    window.reading.practice_button.click()
    assert window.stack.currentWidget() is window.listening and len(window.listening.source.lines) == 10
    window.analyze_text("I like tea.")
    window.sentence.listen_button.click()
    wait(lambda: not window.speaker.active)
    assert made[-1][0] == "I like tea."
    wait(lambda: "say:2" in window.sentence.detail.toHtml())
    window.sentence._clicked(QUrl("say:2"))
    wait(lambda: not window.speaker.active)
    assert made[-1][0] == "tea"


def test_hanja_readings_are_spoken(window, made, monkeypatch):
    monkeypatch.setattr(window.hanja.words, "hanja", lambda c: {"char": "行", "pinyin": "háng, xíng", "onyomi": "コウ", "kunyomi": "い.く、-ゆ.き"})
    window.hanja.handle_link(QUrl("say-zh:%E8%A1%8C"))
    wait(lambda: not window.speaker.active)
    assert made == [("行", "zh", "", "háng"), ("行", "zh", "", "xíng")]
    window.hanja.handle_link(QUrl("say-kun:%E8%A1%8C"))
    wait(lambda: not window.speaker.active)
    assert [c[3] for c in made[2:]] == ["いく", "ゆき"]


def test_record_compare_and_forget(window, monkeypatch):
    p = open_text(window, "말하기 학습")
    p.record_button.click()
    assert p.recording and window.speaker.recorder.stream is not None
    p.record_button.click()
    assert p.audio is not None and p.mine_button.isEnabled()
    monkeypatch.setattr(recognize, "transcribe", lambda audio, language, cancelled: ("en", [recognize.Segment(0, 1, "I like tree.")]))
    p.compare_button.click()
    wait(lambda: not p.hearing)
    text = p.view.toPlainText()
    assert "I like tree." in text and "3개 중 2개" in text and "발음 점수가 아닙니다" in text
    order = heard_order(window)
    p.both_button.click()
    wait(lambda: len(order) == 2 and not window.speaker.active)
    p.list.setCurrentRow(1)
    assert p.audio is None and "tree" not in p.view.toPlainText()


def test_shadowing_stops_by_itself(window):
    p = open_text(window, "말하기 학습")
    p.shadow.setChecked(True)
    p.record_button.click()
    assert p.recording
    wait(lambda: not p.recording)
    assert p.audio is not None


def test_silent_recording_is_told(window, monkeypatch):
    p = open_text(window, "말하기 학습")
    monkeypatch.setattr(sound.Recorder, "stop", lambda self: np.zeros(16000, np.int16))
    p.record_button.click()
    p.record_button.click()
    assert p.audio is None and "마이크" in p.view.toPlainText()


def test_leaving_the_page_ends_recording(window):
    p = open_text(window, "말하기 학습")
    p.record_button.click()
    window.go("홈")
    assert not p.recording and window.speaker.recorder.stream is None


def test_audio_document_is_registered_and_played(window, db, tmp_path, monkeypatch):
    monkeypatch.setattr(recognize, "transcribe", lambda audio, cancelled: ("en", [recognize.Segment(0.5, 1.5, "Good morning."),
                                                                                   recognize.Segment(1.5, 2.5, "Se you.")]))
    window.go("자료 등록")
    window.documents.record()
    assert window.documents.recording
    window.documents.record()
    wait(lambda: db.documents.all() and db.documents.all()[0]["status"] in ("done", "error"))
    document = db.documents.all()[0]
    assert document["status"] == "done", document["error"]
    assert document["kind"] == "audio" and document["name"].startswith("녹음 ") and not list(paths.originals_dir().glob("*.recording"))
    assert "컴퓨터가 알아들은" in window.documents.note.text()
    part = db.documents.parts(document["id"])[0]
    db.documents.edit_part(part["id"], "Good morning.\nSee you.")  # 줄 수를 그대로 두고 고치면 반영된다
    p = open_text(window)
    assert [x.text for x in p.source.lines] == ["Good morning.", "See you."] and p.source.lines[0].clip[1:] == (0.5, 1.5)
    lengths = []
    original = sound.Player.play
    monkeypatch.setattr(sound.Player, "play", lambda self, a, r: (lengths.append((len(a), r)), original(self, a, r)))
    p.play([0])
    wait(lambda: not window.speaker.active)
    assert lengths == [(16000, 16000)]


def test_models_are_unloaded_for_ai(window, monkeypatch):
    done = []
    monkeypatch.setattr(voice, "unload", lambda: done.append("voice"))
    monkeypatch.setattr(recognize, "unload", lambda: done.append("recognize"))
    window.ai.set_status(ollama.OllamaStatus(True, ["fake:1b"]))
    window.ai.start("x", lambda ai: 1)
    wait(lambda: not window.ai.jobs)
    assert done[:2] == ["voice", "recognize"]


def test_recording_limit(window):
    p = open_text(window, "말하기 학습")
    p.record_button.click()
    window.speaker.recorder.frames = speaking.LIMIT * 16000
    p._tick()
    assert not p.recording
