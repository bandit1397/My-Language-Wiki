import time

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QUrl
from PySide6.QtWidgets import QApplication

from mlw import app as mlw_app
from mlw.core import explain, netguard, ollama
from mlw.ui import main_window as mw
from mlw.ui.pages import dictionary, sentence, vocabulary


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def dispose(w):
    """창을 실제로 없앤다. 쌓이면 스타일 적용이 점점 느려진다."""
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def window(qapp, db, words, monkeypatch):
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(True, ["fake:1b"]))
    for module in (dictionary, sentence, vocabulary):
        monkeypatch.setattr(module, "confirm", lambda *a: True)
    w = mw.MainWindow(db, words)
    w.show()
    yield w
    w.close()
    dispose(w)


def page(w):
    return w.stack.currentWidget()


def test_all_18_menus_open(window):
    assert len(mw.MENU) == 18
    for i in range(18):
        window.menu.setCurrentRow(i)
        assert window.stack.currentIndex() == i


def test_search_shows_entry_and_records_history(window, db):
    window.resize(1800, 800)  # 창이 좁으면 정보 패널을 숨긴다
    window.search_for("学习")
    assert page(window) is window.dictionary
    assert "xuéxí" in window.dictionary.detail.toPlainText()
    assert "샘플" in window.side.toPlainText()
    assert window.side.isVisible()
    assert db.search_history()[0]["query"] == "学习"


def test_no_result_clears_previous_entry(window):
    window.search_for("apple")
    window.search_for("zzzzqqqq")
    assert window.dictionary.detail.toPlainText() == ""
    assert not window.dictionary.vocab_button.isEnabled()


def test_language_filter_is_applied_and_saved(window, db):
    window.language.setCurrentIndex(window.language.findData("ja"))
    window.search_for("사과")
    assert window.dictionary.results.count() == 1
    assert db.settings()["language"] == "ja"


def test_vocabulary_flow(window, db):
    window.search_for("apple")
    window.dictionary.vocab_button.click()
    window.go("개인 단어장")
    table = window.vocabulary.table
    assert table.rowCount() == 1
    table.item(0, vocabulary.MEMO).setText("내 메모")
    assert db.vocabulary()[0]["memo"] == "내 메모"
    table.selectRow(0)
    window.vocabulary.open_button.click()
    assert "apple" in window.dictionary.detail.toPlainText()
    window.dictionary.vocab_button.click()
    assert db.vocabulary() == []
    window.search_for("apple")
    window.dictionary.vocab_button.click()
    window.go("개인 단어장")
    table.selectRow(0)
    window.vocabulary.delete_button.click()
    assert db.vocabulary() == [] and table.rowCount() == 0


def analyzed(window, text):
    """분석이 끝날 때까지 기다린다."""
    p = window.sentence
    window.go("문장 분석")
    p.input.setPlainText(text)
    p.analyze_button.click()
    wait(lambda: not p.waiting)
    return p


def wait(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "시간 초과"
        QCoreApplication.processEvents()
        time.sleep(0.005)


def test_sentence_save_load_delete(window, db):
    window.go("문장 분석")
    p = window.sentence
    assert not p.save_button.isEnabled() and not p.analyze_button.isEnabled()
    p.input.setPlainText("你好。你去哪儿？")
    assert "중국어 · 2문장" in p.info.text()
    p.save_button.click()
    assert db.saved_texts()[0]["language"] == "zh"
    p.input.clear()
    p.saved.setCurrentRow(0)
    p.load_button.click()
    assert p.input.toPlainText() == "你好。你去哪儿？"
    wait(lambda: not p.waiting)
    p.delete_button.click()
    assert db.saved_texts() == []


def test_every_sentence_is_analyzed(window, db):
    p = analyzed(window, "我学习。你好。我学习。")
    assert p.sentences.count() == 3 and all(r is not None for r, _ in p.results.values())
    assert "xué" in p.detail.toPlainText()
    entry_id = next(t.entry_id for t in p.results[p.key()][0].tokens if t.surface == "学习")
    p._clicked(QUrl(f"save:{entry_id}"))
    assert db.vocabulary()[0]["headword"] == "学习"
    p._clicked(QUrl(f"entry:{entry_id}"))
    assert page(window) is window.dictionary


def test_korean_cannot_be_analyzed(window):
    window.go("문장 분석")
    window.sentence.input.setPlainText("안녕하세요.")
    assert not window.sentence.analyze_button.isEnabled()


def test_ai_result_is_labelled_and_user_edit_is_separate(window, db, monkeypatch):
    monkeypatch.setattr(explain.Job, "run", lambda self: explain.Explanation("나는 공부한다.", model=self.model))
    p = analyzed(window, "我学习。")
    p.set_ai_status(ollama.OllamaStatus(False))
    assert not p.ai_button.isEnabled()
    p.set_ai_status(ollama.OllamaStatus(True, ["fake:1b"]))
    p.ai_button.click()
    wait(lambda: not p.jobs)
    assert "AI 생성 · fake:1b" in p.detail.toPlainText() and "나는 공부한다." in p.detail.toPlainText()
    p.store_note(p.key(), "저는 공부합니다.", "", "")
    notes = db.sentence_notes("zh", "我学习。")
    assert notes["ai"]["translation"] == "나는 공부한다." and notes["user"]["translation"] == "저는 공부합니다."
    assert "내 해석" in p.detail.toPlainText()
    p.remove_ai_button.click()
    assert "AI 생성" not in p.detail.toPlainText() and "저는 공부합니다." in p.detail.toPlainText()


def test_ai_failure_is_shown(window, db, monkeypatch):
    def fail(self):
        raise explain.ExplainError("메모리가 부족해 AI를 실행하지 않았습니다.")
    monkeypatch.setattr(explain.Job, "run", fail)
    p = analyzed(window, "我学习。")
    p.set_ai_status(ollama.OllamaStatus(True, ["fake:1b"]))
    p.ai_button.click()
    wait(lambda: not p.jobs)
    assert "메모리가 부족" in p.detail.toPlainText() and db.sentence_notes("zh", "我学习。") == {}


def test_html_in_user_text_is_escaped(window, db):
    p = analyzed(window, 'I say <img src="http://x/a.png"><b>hi</b>')
    db.save_sentence_note(*p.key(), "ai", "<b>해석</b>", model="<i>m</i>", details={"points": [["<u>", "<s>설명"]]})
    p._show()
    text = p.detail.toPlainText()
    assert "<b>hi</b>" in text and "<b>해석</b>" in text and "<i>m</i>" in text and "<s>설명" in text


def test_theme_font_and_reading_settings(window, db):
    window.search_for("学习")
    window.toggle_theme()
    assert db.settings()["theme"] == "dark" and window.settings.theme.currentData() == "dark"
    window.settings.reading.setChecked(False)
    window.go("통합사전")
    assert "xuéxí" not in window.dictionary.detail.toPlainText()
    window.settings.font_size.setValue(16)
    assert window.display.font_size == 16
    for _ in range(10):
        window._zoom(1)
    assert window.display.font_size == 20


def test_corrupt_settings_do_not_crash(qapp, db, words, monkeypatch):
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    for key in ("font_size", "cjk_size", "ollama_port", "theme", "language"):
        db.set_setting(key, "garbage")
    w = mw.MainWindow(db, words)
    assert w.display.font_size == 11
    w.close()
    dispose(w)


def test_ai_status_reaches_screen(window, qapp):
    window.pool.waitForDone(3000)
    qapp.processEvents()
    assert "켜짐" in window.ai_button.text()
    assert "fake:1b" in window.settings.ai_text.text()


def test_related_word_link_searches(window):
    window.dictionary.handle_link(QUrl("search:%E5%AD%A6%E4%B9%A0"))
    assert window.search_box.text() == "学习"


def test_all_sample_entries_render(window, words):
    for row in words.conn.execute("SELECT id FROM entries").fetchall():
        window.open_entry(row["id"])
        assert window.dictionary.detail.toPlainText()


def test_vocabulary_word_missing_from_dictionary(window, db):
    db.add_vocabulary({"key": "x:1", "language": "en", "headword": "nonexistentword", "reading": ""}, "뜻")
    window.open_word(db.vocabulary()[0])
    assert "없는 단어" in window.statusBar().currentMessage()


def test_notice_when_only_sample(qapp, db, words, monkeypatch):
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    w = mw.MainWindow(db, words, "사전 파일이 없습니다.")
    w.show()
    assert w.home.notice.isVisible()
    w.close()
    dispose(w)


@pytest.fixture
def full(qapp, db, real, monkeypatch):
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    w = mw.MainWindow(db, real)
    w.show()
    yield w
    w.close()
    dispose(w)


def test_real_entry_shows_sources_and_conjugation(full):
    full.search_for("食べました")
    text = full.dictionary.detail.toPlainText()
    assert "먹다" in text and "食べて" in text and "2그룹" in text
    assert "JMdict" in full.side.toPlainText() and "한국어기초사전" in full.side.toPlainText()


def test_hanja_page(full, qapp):
    full.go("한자사전")
    full.hanja.box.setText("배울 학")
    full.hanja.run_search()
    assert {"学", "學"} <= {full.hanja.results.item(i).text()[0] for i in range(full.hanja.results.count())}
    full.open_hanja("學")
    text = full.hanja.detail.toPlainText()
    assert "배울 학" in text and "16획" in text and "ガク" in text
    assert len(full.hanja.strokes.strokes) == 16
    full.hanja.strokes.progress = 2.5
    assert not full.hanja.strokes.grab().isNull()
    full.hanja.box.setText("abcxyz")
    full.hanja.run_search()
    assert full.hanja.detail.toPlainText() == "" and not full.hanja.strokes.isVisible()


def test_links_between_dictionary_and_hanja(full):
    full.search_for("学校")
    full.dictionary.handle_link(QUrl("hanja:%E6%A0%A1"))
    assert page(full) is full.hanja and full.hanja.current == "校"
    target = full.words.words_with("校", "ja")[0]
    full.hanja.handle_link(QUrl(f"entry:{target['id']}"))
    assert page(full) is full.dictionary and full.dictionary.current == target["id"]


def test_compound_word_in_dictionary(full):
    full.search_for("服务局")
    d = full.dictionary
    assert page(full) is d and d.compound.word == "服务局" and d.current is None
    assert "서비스 + 국(기관)" in d.detail.toPlainText() and "사전에 없는 말" in d.detail.toPlainText()
    assert not d.vocab_button.isEnabled() and d.listen_button.isEnabled()
    said = []
    d.speak.connect(said.append)
    d.listen_button.click()
    assert said[0][0].text == "服务局"
    d.handle_link(QUrl(f"entry:{d.compound.head_id}"))
    assert d.compound is None and "服务" in d.detail.toPlainText() and d.vocab_button.isEnabled()
    full.search_for("邮局")
    assert d.compound is None and "우체국" in d.detail.toPlainText()


def test_self_test_skips_when_memory_is_short(qapp, real, tmp_path, monkeypatch):
    from mlw.core import hardware
    from mlw.ingest import ocr
    netguard.install()
    ocr.unload()
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    monkeypatch.setattr(hardware, "available_ram_gb", lambda: 0.3)
    report = tmp_path / "r.txt"
    mlw_app.self_test(report)
    text = report.read_text(encoding="utf-8-sig")
    assert "[건너뜀] 글자 인식" in text and "[실패] 글자 인식" not in text


def test_self_test_reports(qapp, real, tmp_path, monkeypatch):
    # 감사 훅은 되돌릴 수 없지만 루프백은 허용하므로 다른 시험에 영향이 없다
    netguard.install()
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    report = tmp_path / "r.txt"
    mlw_app.self_test(report)
    text = report.read_text(encoding="utf-8-sig")
    # offscreen 에는 글꼴 목록이 없다. 글꼴은 배포본 점검(build.ps1)이 실제 화면으로 확인한다
    assert [x for x in text.splitlines() if x.startswith("[실패]") and "글꼴" not in x] == []
    assert text.count("[정상]") >= 10


@pytest.mark.parametrize("arrange,expected", [(None, 0), ("newer", 1), ("broken", 1)])
def test_main_starts_like_the_real_program(qapp, monkeypatch, tmp_path, arrange, expected):
    """main() 을 처음부터 끝까지 실행한다. 창을 띄운 뒤 바로 끝낸다."""
    import sqlite3
    import sys

    from PySide6.QtWidgets import QMessageBox

    from mlw.core import paths
    shown, boxes = [], []
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    monkeypatch.setattr(sys, "argv", ["mlw"])
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr("PySide6.QtWidgets.QApplication", lambda argv: qapp)
    monkeypatch.setattr(qapp, "exec", lambda: shown.extend(
        w for w in qapp.topLevelWidgets() if isinstance(w, mw.MainWindow) and w.isVisible()) or 0, raising=False)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: boxes.append(a[2]))
    if arrange:
        paths.ensure_dirs()
        if arrange == "broken":
            paths.database_path().write_bytes(b"not a database" * 100)
        else:
            conn = sqlite3.connect(paths.database_path())
            conn.execute("PRAGMA user_version = 999")
            conn.close()
    before = paths.database_path().read_bytes() if arrange else b""
    assert mlw_app.main() == expected
    if arrange:
        assert len(boxes) == 1 and not shown
        assert paths.database_path().read_bytes() == before
    else:
        assert len(shown) == 1 and not boxes
        shown[0].close()
        dispose(shown[0])
