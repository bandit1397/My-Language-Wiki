import json
import time

import pytest
from PySide6.QtCore import QCoreApplication, Qt, QUrl
from PySide6.QtTest import QTest

from mlw.core import hardware, llm, ollama, paths
from mlw.speech import voice
from mlw.study import quiz
from mlw.ui import main_window as mw
from test_ui import dispose, qapp  # noqa: F401


@pytest.fixture
def window(qapp, db, real, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    monkeypatch.setattr(voice, "available", lambda: True)
    w = mw.MainWindow(db, real)
    w.spoken = []
    monkeypatch.setattr(w.speaker, "play", w.spoken.append)
    w.review.speak.disconnect()
    w.review.speak.connect(w.spoken.append)
    w.reading.daily.setChecked(False)
    for language, name in (("en", "postpone"), ("en", "bring"), ("ja", "食べる"), ("zh", "学习")):
        e = real.entry(real.candidates(language, name)[0]["id"])
        db.add_vocabulary(e, real.meaning(e["id"]))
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


def begin(window, scope="today", mode=""):
    window.go("복습 및 시험")
    p = window.review
    p.scope.setCurrentIndex(p.scope.findData(scope))
    p.mode.setCurrentIndex(p.mode.findData(mode))
    p.start_button.click()
    wait(lambda: p.stack.currentIndex() == 1)
    return p


def wrong(q):
    return next(i for i, o in enumerate(q.options) if o != q.answer)


def test_cards_schedule_words(window, db):
    p = begin(window)
    assert [q.mode for q in p.queue] == ["flash"] * 4 and "postpone" in p.view.toPlainText() and "연기하다" not in p.view.toPlainText()
    p.rate(3)  # 답을 보기 전에는 매길 수 없다
    assert p.at == 0
    p.reveal()
    assert "연기하다" in p.view.toPlainText() and "10분" in p.rates[3].text()
    p.rates[4].click()
    assert p.at == 1 and len(db.reviews.due()) == 0 and db.reviews.started_today() == 1
    for _ in range(3):
        p.reveal()
        p.rate(4)
    assert p.stack.currentIndex() == 2 and "4문제 중 4문제" in p.report.toPlainText() and p.again_button.isHidden()
    p.home()
    assert not p.start_button.isEnabled() and "할 것이 없습니다" in p.detail.text()


def test_wrong_word_comes_back_once_right(window, db):
    p = begin(window, "all", "meaning")
    first = p.question
    p.choose(wrong(first))
    text = p.view.toPlainText()
    assert "틀렸습니다" in text and first.answer in text and len(p.queue) == 5
    p.choose(0)  # 이미 답한 뒤에는 바뀌지 않는다
    assert len(db.conn.execute("SELECT * FROM learning_history").fetchall()) == 1
    while p.stack.currentIndex() == 1:
        if p.answered:
            p.next()
        else:
            p.choose(p.question.options.index(p.question.answer))
    assert "4문제 중 3문제" in p.report.toPlainText() and first.vocabulary["headword"] in p.report.toPlainText()
    assert len(db.conn.execute("SELECT * FROM learning_history").fetchall()) == 4
    p.again()
    wait(lambda: p.stack.currentIndex() == 1)
    assert [q.vocabulary["id"] for q in p.queue] == [first.vocabulary["id"]]


def test_keyboard(window, qapp):
    p = begin(window, "all", "dictation")
    assert window.spoken and p.input.isVisible()
    window.activateWindow()
    p.input.setFocus()
    QTest.keyClicks(p.input, "12 wrong")
    assert p.input.text() == "12 wrong" and not p.answered
    p._go("Return")
    assert p.answered
    p._go("Return")
    assert p.at == 1 and not p.answered
    p._go("Return")  # 빈칸은 모르는 것
    assert p.answered and "(모름)" in p.view.toPlainText()


def test_blank_and_grammar(window, db):
    p = begin(window, "all", "blank")
    assert quiz.GAP in p.view.toPlainText()
    p.input.setText(p.question.answer)
    p.enter()
    assert "맞았습니다" in p.view.toPlainText()
    p.finish()
    p.home()
    p = begin(window, "all", "grammar")
    p.choose(wrong(p.question))
    key = p.question.grammar
    assert db.study.weak_grammar()[0]["ref"] == key and len(p.queue) == 30
    p._link(QUrl("grammar:" + str(QUrl.toPercentEncoding(key), "ascii")).toString())
    assert window.grammar.item.key == key


def test_mode_without_material(window):
    window.go("복습 및 시험")
    p = window.review
    p.scope.setCurrentIndex(p.scope.findData("all"))
    p.language.setCurrentIndex(p.language.findData("ja"))
    p.mode.setCurrentIndex(p.mode.findData("synonym"))
    p.start_button.click()
    wait(lambda: "만들 수 있는 문제가 없습니다" in p.detail.text())
    assert p.stack.currentIndex() == 0


def test_word_deleted_while_practising(window, db):
    p = begin(window, "all", "meaning")
    db.delete_vocabulary(p.question.vocabulary["id"])
    p.choose(0)
    assert p.answered and db.conn.execute("SELECT COUNT(*) FROM learning_history").fetchone()[0] == 0


def test_home_and_vocabulary_show_reviews(window, db):
    window.go("홈")
    assert window.home.review_button.isHidden()
    word = next(v for v in db.vocabulary() if v["headword"] == "postpone")
    db.reviews.record(word["id"], "word", 1)
    window.home.refresh()
    assert "1개" in window.home.review_button.text()
    window.home.review_button.click()
    assert window.stack.currentWidget() is window.review
    window.search_for("postpone")
    assert "학습 1번, 정답 0번" in window.side.toPlainText()
    window.go("개인 단어장")
    row = next(r for r in range(4) if window.vocabulary.table.item(r, 0).text() == "postpone")
    assert [window.vocabulary.table.item(row, c).text() for c in (6, 7, 8)] == ["배우는 중", "0%", "오늘"]
    window.vocabulary.table.selectRow(row)
    assert "찾아본 횟수 1번" in window.vocabulary.history.text() and "오답 1번" in window.vocabulary.history.text()


def test_source_sentence_is_kept(window, db):
    sentence = "We should abandon the plan."
    window.analyze_text(sentence)
    wait(lambda: window.sentence.key() in window.sentence.results)
    token = next(t for t in window.sentence.results[window.sentence.key()][0].tokens if t.surface == "abandon")
    window.sentence._clicked(QUrl(f"save:{token.entry_id}"))
    assert next(v for v in db.vocabulary() if v["headword"] == "abandon")["source"] == sentence


def test_statistics(window, db):
    for v in db.vocabulary()[:2]:
        db.reviews.record(v["id"], "word", 1)
    db.reviews.add_time("독해 학습", 25 * 60)
    db.study.record("grammar", "ja/~ば~ほど", "q", "ja", "x", False)
    window.go("학습 통계")
    p = window.stats
    assert p.tiles["오늘"].text() == "25분" and p.tiles["이어서 공부한 날"].text() == "1일" and p.time_chart.values[-1][2] == 25
    assert p.due_chart.values[0][2] == 2 and "하루 목표 30분 중 25분" in p.plan.toPlainText() and "~ば~ほど" in p.tables.toPlainText()
    assert "실제 시험 점수가 아니며" in " ".join(x.text() for x in p.findChildren(mw.QLabel))
    p.as_table.setChecked(True)
    assert "날짜별 공부 시간" in p.tables.toPlainText()
    p.minutes.setValue(20)
    assert db.settings()["goal_minutes"] == "20" and "7일 중 1일" in p.goal_note.text()
    p.grab()
    assert p.time_chart.bar_at(p.time_chart.width() - 12) == 29 and p.time_chart.bar_at(2) == -1
    p._link("menu:" + "복습 및 시험")
    assert window.stack.currentWidget() is window.review


def test_ai_plan(window, monkeypatch):
    asked = []
    monkeypatch.setattr(llm.LocalAI, "ask", lambda self, messages, schema, limit: asked.append(messages) or json.dumps(
        {"plan": [{"task": "매일 단어를 본다", "reason": "단어가 4개 있다"}]}, ensure_ascii=False))
    window.go("학습 통계")
    p = window.stats
    assert not p.ai_button.isEnabled()
    window.ai.set_status(ollama.OllamaStatus(True, ["fake:1b"]))
    p.ai_button.click()
    wait(lambda: not window.ai.jobs)
    assert "AI 생성" in p.plan.toPlainText() and "매일 단어를 본다" in p.plan.toPlainText() and "새 단어 4개" in asked[0][1]["content"]


def test_study_time_is_counted_only_while_studying(window, db, monkeypatch):
    monkeypatch.setattr(window, "isActiveWindow", lambda: True)
    monkeypatch.setattr(hardware, "idle_seconds", lambda: 5)
    window.go("홈")
    window._count_time()
    window.go("독해 학습")
    window._count_time()
    monkeypatch.setattr(hardware, "idle_seconds", lambda: 500)  # 자리를 비움
    window._count_time()
    assert db.reviews.activities() == [{"activity": "독해 학습", "seconds": mw.TICK}]


def test_hard_words_go_into_ai_passages(window, db, monkeypatch):
    from mlw.study import reading
    seen = []
    monkeypatch.setattr(reading, "generate", lambda ai, *a: seen.append(a[-1]) or (_ for _ in ()).throw(llm.ExplainError("끝")))
    db.reviews.record(next(v["id"] for v in db.vocabulary("en") if v["headword"] == "bring"), "word", 1)
    window.ai.set_status(ollama.OllamaStatus(True, ["fake:1b"]))
    window.reading.make()
    wait(lambda: not window.ai.jobs)
    window.ai.set_status(ollama.OllamaStatus(True, ["fake:1b"]))  # 처음 상태 확인이 늦게 끝나면 꺼짐으로 바뀐다
    window.reading.hard_words.setChecked(False)
    window.reading.make()
    wait(lambda: not window.ai.jobs)
    assert seen == [["bring"], []]
