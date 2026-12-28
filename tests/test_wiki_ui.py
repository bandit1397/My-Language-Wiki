import time

import pytest
from PySide6.QtCore import QCoreApplication, QUrl

from mlw.core import ollama, paths
from mlw.ui import main_window as mw
from mlw.ui.pages import wiki as wiki_page
from test_ui import dispose, qapp  # noqa: F401


@pytest.fixture
def window(qapp, db, words, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    monkeypatch.setattr(wiki_page, "confirm", lambda *a: True)
    w = mw.MainWindow(db, words)
    w.show()
    w.go("나의 지식 Wiki")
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


def write(page, title, body):
    page.new()
    page.title.setText(title)
    page.body.setPlainText(body)
    page.save_button.click()


def test_write_link_and_follow(window, db):
    p = window.wiki
    write(p, "가", "내용 [[나]] <script>x</script>")
    assert "없는 문서" in p.view.toPlainText() and "<script>x</script>" in p.view.toPlainText()
    p._link(QUrl("wiki:%EB%82%98"))  # 없는 문서를 누르면 새로 만들 수 있다
    assert p.title.text() == "나" and p.tabs.currentIndex() == wiki_page.EDIT
    window._save()
    assert "이 문서를 가리키는 문서" in p.view.toPlainText()
    p._link(QUrl("wiki:%EA%B0%80"))
    assert db.wiki.get(p.current)["title"] == "가"


def test_duplicate_title_keeps_the_draft(window, db):
    p = window.wiki
    write(p, "가", "하나")
    write(p, "가", "둘")
    assert db.wiki.count() == 1 and p.dirty() and p.body.toPlainText() == "둘"


def test_unsaved_text_is_not_thrown_away(window, db, monkeypatch):
    p = window.wiki
    write(p, "가", "하나")
    write(p, "나", "둘")
    p.body.setPlainText("고치는 중")
    monkeypatch.setattr(wiki_page, "confirm", lambda *a: False)
    p.open(db.wiki.by_title("가")["id"])
    assert p.body.toPlainText() == "고치는 중"
    window.go("홈")
    window.go("나의 지식 Wiki")
    assert p.body.toPlainText() == "고치는 중"
    window.close()
    assert window.isVisible()
    monkeypatch.setattr(wiki_page, "confirm", lambda *a: True)


def test_history_and_restore(window, db):
    p = window.wiki
    write(p, "가", "처음")
    p.body.setPlainText("나중")
    p.save()
    p.tabs.setCurrentIndex(wiki_page.HISTORY)
    assert "+나중" in p.version.toPlainText() and "-처음" in p.version.toPlainText()
    assert not p.restore_button.isEnabled()
    p.history.setCurrentRow(1)
    p.restore_button.click()
    assert db.wiki.by_title("가")["body"] == "처음" and p.body.toPlainText() == "처음"


def test_merge_needs_approval_and_keeps_both(window, db):
    p = window.wiki
    common = "회의실 예약은 총무팀에 전화로 신청하고 사용한 다음 정리한다.\n"
    write(p, "가", common)
    write(p, "나", common + "음식은 금지")
    p.tabs.setCurrentIndex(wiki_page.CHECK)
    wait(lambda: "비교하는 중" not in p.report.toPlainText())
    assert "합치기 제안" in p.report.toPlainText()
    a, b = db.wiki.by_title("가")["id"], db.wiki.by_title("나")["id"]
    p._link(QUrl(f"merge:{a},{b}"))
    assert db.wiki.get(a)["body"] == common.strip() or db.wiki.get(a)["body"] == common
    assert "+음식은 금지" in p.proposal.toPlainText()
    p.approve_button.click()
    assert "음식은 금지" in db.wiki.get(a)["body"] and db.wiki.count() == 2


def test_vocabulary_turns_into_pages_and_can_be_switched_off(window, db):
    p = window.wiki
    p.auto.setChecked(False)
    window.search_for("apple")
    window.dictionary.vocab_button.click()
    window.go("나의 지식 Wiki")
    assert db.wiki.count() == 0
    p.auto.setChecked(True)
    assert db.wiki.by_title("apple")["author"] == "auto"
    assert "자동 작성" in p.list.item(0).text()


def test_keyword_search_works_without_the_model(window, db, tmp_path):
    source = tmp_path / "메모.txt"
    source.write_text("창고 열쇠는 관리실에 있습니다.", encoding="utf-8")
    window.library.add([str(source)])
    wait(lambda: window.library.current is None and db.documents.remaining() == 0)
    p = window.wiki
    write(p, "열쇠", "보관 장소")
    p.search.setText("열쇠")
    p.run_search()
    found = [p.list.item(i).text() for i in range(p.list.count())]
    assert any(x.startswith("열쇠 · Wiki") for x in found) and any(x.startswith("메모.txt") for x in found)
    assert "낱말로만" in p.status.text()
    p._chosen(next(p.list.item(i) for i in range(p.list.count()) if p.list.item(i).text().startswith("메모.txt")))
    assert window.stack.currentWidget() is window.documents


def test_meaning_search_in_the_window(meaning, window, db):
    p = window.wiki
    write(p, "공지", "The meeting was postponed until next week.")
    write(p, "식당", "这家餐厅的菜很好吃。")
    wait(lambda: db.vectors.remaining() == 0)
    p.search.setText("회의 연기")
    p.run_search()
    wait(lambda: "찾는 중" not in p.list.item(p.list.count() - 1).text())
    assert p.list.item(0).text().startswith("공지") and "자동 추정" in p.list.item(0).text()


def test_low_memory_is_explained(meaning, window, db, monkeypatch):
    monkeypatch.setattr(meaning.hardware, "available_ram_gb", lambda: 0.3)
    p = window.wiki
    write(p, "공지", "내용")
    wait(lambda: window.finder.note)
    assert "메모리가 부족" in p.status.text() and window.finder.waiting == 0


def test_documents_do_not_load_outside_images(window):
    p = window.wiki
    write(p, "그림", "![x](file:///C:/Windows/Web/Wallpaper/Windows/img0.jpg) ![y](//server/share/a.png)")
    assert p.view.loadResource(2, QUrl("file:///C:/Windows/win.ini")) is None


def test_graph(window, db):
    p = window.wiki
    write(p, "가", "[[나]]")
    write(p, "나", "[[다]]")
    write(p, "다", "")
    write(p, "라", "혼자")
    window.go("지식 그래프")
    g = window.graph
    assert "문서 4개, 연결 2개" in g.status.text()
    window.open_graph(db.wiki.by_title("가")["id"])
    assert "문서 3개" in g.status.text()
    g.all_button.click()
    assert "문서 4개" in g.status.text()
    g.open_page(db.wiki.by_title("다")["id"])
    assert window.stack.currentWidget() is p and db.wiki.get(p.current)["title"] == "다"


def test_delete(window, db):
    p = window.wiki
    write(p, "가", "하나")
    p.delete_button.click()
    assert db.wiki.count() == 0 and not p.delete_button.isEnabled() and not p.save_button.isEnabled()
