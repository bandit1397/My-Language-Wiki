import json
import time

import pytest
from PySide6.QtCore import QCoreApplication, QTime, QUrl

from mlw.core import llm, ollama, paths
from mlw.study import grammar, reading
from mlw.ui import main_window as mw
from mlw.ui.pages import reading as reading_page
from mlw.ui.pages import teacher as teacher_page
from mlw.ui.pages import writing as writing_page
from test_study import PASSAGE, question
from test_ui import dispose, qapp  # noqa: F401


@pytest.fixture
def window(qapp, db, words, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    for module in (reading_page, teacher_page, writing_page):
        monkeypatch.setattr(module, "confirm", lambda *a: True)
    w = mw.MainWindow(db, words)
    w.reading.daily.setChecked(False)
    w.show()
    yield w
    w.close()
    dispose(w)
    assert not paths.log_path().exists()


def wait(done, seconds=30):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "시간 초과"
        QCoreApplication.processEvents()
        time.sleep(0.005)


def turn_on(window, monkeypatch, *answers):
    """가짜 AI 를 켠다."""
    left = [a if isinstance(a, Exception) else json.dumps(a, ensure_ascii=False) for a in answers]

    def ask(self, messages, schema, limit):
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(llm.LocalAI, "ask", ask)
    wait(lambda: not window.pool.activeThreadCount())
    QCoreApplication.processEvents()
    monkeypatch.setattr(window, "check_ai", lambda: None)
    window.ai.set_status(ollama.OllamaStatus(True, ["fake:1b"]))


def test_grammar_page_quiz_and_wiki(window, db):
    window.open_grammar("ja/~ば~ほど")
    g = window.grammar
    text = g.detail.toPlainText()
    assert "다른 언어의 대응 표현" in text and "감수를 받지 않았" in text and "정답" not in text
    quiz = g.item.rows["문제"][0]
    wrong = next(i for i, o in enumerate(grammar.options(quiz, g.item.key)) if o != quiz[1])
    g._link(QUrl(f"pick:0:{wrong}"))
    assert "틀렸습니다" in g.detail.toPlainText() and "1번 풀어 0번" in g.detail.toPlainText()
    g._link(QUrl(f"pick:0:{wrong}"))  # 이미 고른 문제는 다시 기록하지 않는다
    assert db.study.score("grammar", g.item.key) == (0, 1)
    assert db.study.weak_grammar()[0]["ref"] == "ja/~ば~ほど"
    g.wiki_button.click()
    assert window.stack.currentWidget() is window.wiki
    page = db.wiki.by_origin("grammar:ja/~ば~ほど")
    assert page["category"] == "grammar" and "감수 전" in page["source"]
    window.go("문법 백과사전")
    g.wiki_button.click()
    assert db.wiki.count() == 1


def test_grammar_list_search(window):
    g = window.grammar
    assert g.list.count() == len(grammar.items())
    g.search.setText("하면 할수록")
    assert g.list.count() == 3
    g.search.setText("zzzz")
    assert "없습니다" in g.list.item(0).text()


def test_builtin_reading_works_without_ai(window, db):
    window.go("독해 학습")
    r = window.reading
    assert not r.ai_button.isEnabled()
    for _ in range(20):
        r.builtin_button.click()
    english = [p for p in reading.builtin() if p["language"] == "en"]
    assert len(db.study.passages()) == len(english)  # 모두 꺼내면 더 늘지 않는다
    wait(lambda: not r.waiting)
    text = r.text.toPlainText()
    korean = r.current["sentences"][0][1]
    assert r.current["sentences"][0][0] in text and korean not in text
    r.korean.setChecked(True)
    assert korean in r.text.toPlainText()
    r.tabs.setCurrentIndex(reading_page.QUESTIONS)
    assert "정답 근거" not in r.questions.toPlainText()
    for i, q in enumerate(r.current["questions"]):
        r._link(QUrl(f"pick:{i}:{q['options'].index(q['answer'])}"))
    assert "5문제 중 5문제" in r.questions.toPlainText()
    for tab in (reading_page.ANALYSIS, reading_page.WORDS):
        r.tabs.setCurrentIndex(tab)
    assert "핵심 어휘" in r.glossary.toPlainText()
    r.refresh()
    assert "문제 5/5" in r.list.currentItem().text()
    r.delete_button.click()
    assert len(db.study.passages()) == len(english) - 1


def test_daily_passages(window, db):
    r = window.reading
    r.time.setTime(QTime(23, 59))
    r.daily.setChecked(True)
    if time.strftime("%H:%M") < "23:59":
        r.prepare_today()
        assert db.study.passages() == []
    r.time.setTime(QTime(0, 0))
    r.prepare_today()
    r.prepare_today()
    assert sorted(p["language"] for p in db.study.passages()) == ["en", "ja", "zh"]


def test_ai_reading_is_marked(window, db, monkeypatch):
    drafts = {"questions": [question(1), question(2)]}
    order = [q["options"].index(q["answer"]) + 1 for q in reading.check_questions(json.dumps(drafts), 5)]
    turn_on(window, monkeypatch, PASSAGE, drafts, {"answers": [order[0], 0]})
    window.go("독해 학습")
    r = window.reading
    r.count.setValue(5)
    r.ai_button.click()
    wait(lambda: not window.ai.jobs)
    assert r.current["kind"] == "ai" and len(r.current["questions"]) == 1
    assert "AI 생성 · fake:1b" in r.text.toPlainText() and "버린 문제 1개" in r.status.text()


def test_daily_ai_failure_falls_back_to_builtin(window, db, monkeypatch):
    turn_on(window, monkeypatch, *[llm.ExplainError("메모리가 부족해 AI를 실행하지 않았습니다.")] * 3)
    r = window.reading
    r.time.setTime(QTime(0, 0))
    r.use_ai.setChecked(True)
    r.daily.setChecked(True)
    r.prepare_today()
    wait(lambda: len(db.study.passages()) == 3 and not window.ai.jobs)
    assert {p["kind"] for p in db.study.passages()} == {"builtin"} and "메모리가 부족" in r.status.text()


def test_teacher_shows_sources_without_ai(window, db):
    window.go("AI 개인 선생님")
    p = window.teacher
    p.input.setText("apple은 무슨 뜻인가요?")
    p.ask()
    text = p.view.toPlainText()
    assert "찾은 자료" in text and "사과" in text and "AI 생성" not in text
    window.open_link("grammar", "ja/~ば~ほど")
    assert window.stack.currentWidget() is window.grammar


def test_teacher_separates_grounded_and_extra(window, db, monkeypatch):
    turn_on(window, monkeypatch, {"answer": [{"text": "사과라는 뜻입니다.", "sources": [1]}], "extra": "과일 <b>이름</b>입니다.", "enough": True},
            llm.ExplainError("메모리가 부족해 AI를 실행하지 않았습니다."))
    window.go("AI 개인 선생님")
    p = window.teacher
    p.input.setText("apple은 무슨 뜻인가요?")
    p.ask()
    wait(lambda: not window.ai.jobs)
    text = p.view.toPlainText()
    assert "자료에 근거한 설명" in text and "AI의 추가 설명 (자료에 없는 내용)" in text and "<b>이름</b>" in text and "fake:1b" in text
    p.input.setText("또 질문")
    p.ask()
    wait(lambda: not window.ai.jobs)
    assert "메모리가 부족" in p.view.toPlainText()
    p.clear_button.click()
    assert db.study.chats() == []


def test_writing(window, db, monkeypatch):
    window.go("작문 첨삭")
    p = window.writing
    p.input.setPlainText("I go to school yesterday.")
    assert not p.fix_button.isEnabled() and p.analyze_button.isEnabled()
    turn_on(window, monkeypatch, {"corrected": "I went to school yesterday.", "comment": "좋습니다",
                                  "points": [{"before": "go", "after": "went", "reason": "과거 시제입니다."}]})
    p.fix_button.click()
    wait(lambda: not window.ai.jobs)
    text = p.view.toPlainText()
    assert "AI 생성" in text and "과거 시제입니다." in text and "I go to school yesterday." in text
    p.delete_button.click()
    assert db.study.writings() == []
    p.input.setPlainText("a" * 900)
    assert not p.fix_button.isEnabled()


def test_vectors_continue_after_ai_work(window, db, monkeypatch):
    """AI 가 일하는 동안 멈춘 의미 검색 준비가 다시 이어진다."""
    f = window.finder
    f.pause()
    f.waiting = 3
    f._interrupted()
    f.available = True
    f.update_later(10_000)
    assert not f.start_timer.isActive()
    f.resume()
    assert f.waiting == 0 and f.start_timer.isActive()
    f.start_timer.stop()
    f.available = False
