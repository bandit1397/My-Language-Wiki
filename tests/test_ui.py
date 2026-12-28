import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QUrl
from PySide6.QtWidgets import QApplication

from mlw import app as mlw_app
from mlw.core import netguard, ollama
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
def window(qapp, db, monkeypatch):
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(True, ["fake:1b"]))
    for module in (sentence, vocabulary):
        monkeypatch.setattr(module, "confirm", lambda *a: True)
    monkeypatch.setattr("mlw.ui.common.confirm", lambda *a: True)
    w = mw.MainWindow(db)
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


def test_sentence_save_load_delete(window, db):
    window.go("문장 분석")
    p = window.sentence
    assert not p.save_button.isEnabled()
    p.input.setPlainText("你好。你去哪儿？")
    assert "중국어 · 2문장" in p.preview.toPlainText()
    p.save_button.click()
    assert db.saved_texts()[0]["language"] == "zh"
    p.input.clear()
    p.saved.setCurrentRow(0)
    p.load_button.click()
    assert p.input.toPlainText() == "你好。你去哪儿？"
    p.delete_button.click()
    assert db.saved_texts() == []


def test_html_in_user_text_is_escaped(window):
    window.go("문장 분석")
    window.sentence.input.setPlainText('<img src="http://x/a.png"><b>hi</b>')
    assert "<b>hi</b>" in window.sentence.preview.toPlainText()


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


def test_corrupt_settings_do_not_crash(qapp, db, monkeypatch):
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    for key in ("font_size", "cjk_size", "ollama_port", "theme", "language"):
        db.set_setting(key, "garbage")
    w = mw.MainWindow(db)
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


def test_reload_same_page_after_index_rebuild(window):
    window.search_for("환경")
    window.settings._rebuild()
    window.search_for("환경")
    assert window.dictionary.results.count() >= 3


def test_all_entries_render(window, db):
    for row in db.conn.execute("SELECT id FROM dictionary_entries").fetchall():
        assert dictionary.entry_html(db.entry(row["id"]), window.display)


def test_self_test_reports(qapp, tmp_path, monkeypatch):
    # 감사 훅은 되돌릴 수 없지만 루프백은 허용하므로 다른 시험에 영향이 없다
    netguard.install()
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    report = tmp_path / "r.txt"
    mlw_app.self_test(report)
    text = report.read_text(encoding="utf-8-sig")
    assert "[정상] 외부 네트워크 차단" in text and "[정상] 화면 만들기" in text
