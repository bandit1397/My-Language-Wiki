import os
import time

import make_files as make
import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from mlw.core import ollama, paths
from mlw.ingest import ocr
from mlw.ui import main_window as mw
from mlw.ui.pages import documents
from test_ui import dispose, qapp  # noqa: F401


@pytest.fixture
def window(qapp, db, words, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    monkeypatch.setattr(documents, "confirm", lambda *a: True)
    w = mw.MainWindow(db, words)
    w.show()
    w.go("자료 등록")
    yield w
    w.close()
    dispose(w)


def wait(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "시간 초과"
        QCoreApplication.processEvents()
        time.sleep(0.005)


def idle(w):
    return lambda: w.library.current is None and w.db.documents.remaining() == 0


def text_file(folder, name, text):
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_register_mixed_files_and_continue_after_errors(window, db, tmp_path):
    good = text_file(tmp_path, "a.txt", "I eat an apple. 我学习。")
    copy = text_file(tmp_path, "copy.txt", "I eat an apple. 我学习。")
    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"not a zip")
    old = text_file(tmp_path, "old.doc", "x")
    last = str(make.docx(tmp_path / "b.docx", ["마지막 문서입니다."]))
    window.documents.add_paths([good, copy, str(broken), old, str(tmp_path / "gone.txt"), last])
    wait(idle(window))
    found = {x["name"]: x for x in db.documents.all()}
    assert set(found) == {"a.txt", "broken.docx", "old.doc", "gone.txt", "b.docx"}  # 같은 내용은 한 번만
    assert found["a.txt"]["status"] == found["b.docx"]["status"] == "done"
    assert all(found[n]["status"] == "error" and found[n]["error"] for n in ("broken.docx", "old.doc", "gone.txt"))
    assert (paths.originals_dir() / found["a.txt"]["stored"]).read_bytes() == (tmp_path / "a.txt").read_bytes()
    assert not list(paths.originals_dir().glob("*.part"))
    assert not paths.log_path().exists()
    assert window.documents.list.count() == 5


def test_delete_keeps_the_users_file(window, db, tmp_path):
    source = text_file(tmp_path, "a.txt", "나의 글")
    window.library.add([source])
    wait(idle(window))
    window.documents.delete_button.click()
    assert db.documents.all() == [] and os.path.exists(source)
    assert list(paths.originals_dir().iterdir()) == []


def test_pause_and_resume_continue_from_the_same_page(window, db, tmp_path, monkeypatch):
    calls = []

    def slow(image, cancelled):
        calls.append(1)
        end = time.monotonic() + 0.15
        while time.monotonic() < end and not cancelled():
            time.sleep(0.01)
        return f"인식한 글 {len(calls)}"
    monkeypatch.setattr(ocr, "recognize", slow)
    window.library.add([str(make.text_pdf(tmp_path / "scan.pdf", [[]] * 6))])
    wait(lambda: window.library.done_parts >= 2)
    window.documents.pause_button.click()
    wait(lambda: window.library.current is None)
    number = db.documents.all()[0]["id"]
    before = db.documents.parts(number)
    assert 2 <= len(before) < 6 and db.documents.all()[0]["status"] == "waiting"
    assert "일시 중지" in window.documents.status.text()
    window.documents.pause_button.click()
    wait(idle(window))
    after = db.documents.parts(number)
    assert [p["position"] for p in after] == list(range(6)) and after[:len(before)] == before
    assert db.documents.all()[0]["status"] == "done"


def test_edit_search_and_send_to_analysis(window, db, tmp_path):
    window.library.add([text_file(tmp_path, "a.txt", "我学习。")])
    wait(idle(window))
    p = window.documents
    p.body.setPlainText("我学习汉语。")
    p.refresh()
    assert p.body.toPlainText() == "我学习汉语。"  # 목록이 바뀌어도 고치던 글이 남는다
    p.save_button.click()
    part = db.documents.parts(p.document["id"])[0]
    assert part["edited"] == "我学习汉语。" and part["original"] == "我学习。"
    p.search.setText("汉语")
    p.fill()
    assert p.list.count() == 1 and "a.txt" in p.list.item(0).text()
    p.analyze_button.click()
    assert window.stack.currentWidget() is window.sentence and window.sentence.input.toPlainText() == "我学习汉语。"
    wait(lambda: not window.sentence.waiting)


def test_paste_text_and_screenshot(window, db, monkeypatch):
    monkeypatch.setattr(ocr, "recognize", lambda image, cancelled: f"{image.width}x{image.height}")
    QApplication.clipboard().setText("붙여 넣은 문장입니다.")
    window.documents.paste()
    image = QImage(40, 30, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFF)
    QApplication.clipboard().setImage(image)
    window.documents.paste()
    wait(idle(window))
    screenshot, text = db.documents.all()
    assert db.documents.parts(text["id"])[0]["body"] == "붙여 넣은 문장입니다."
    assert db.documents.parts(screenshot["id"])[0]["body"] == "40x30"
    assert len(list(paths.originals_dir().iterdir())) == 2


def test_watch_folder_registers_only_finished_new_files(window, db, tmp_path):
    folder = tmp_path / "watch"
    folder.mkdir()
    first = text_file(folder, "a.txt", "첫 번째 글")
    text_file(folder, "ignore.exe", "x")
    window.library.set_folder(str(folder))
    scan = window.library.scan
    wait(lambda: window.library._pending)
    assert db.documents.all() == []
    text_file(folder, "a.txt", "첫 번째 글을 다 썼다")
    settle(window, scan)
    settle(window, scan)
    wait(idle(window))
    assert [x["name"] for x in db.documents.all()] == ["a.txt"]
    assert db.documents.parts(db.documents.all()[0]["id"])[0]["body"] == "첫 번째 글을 다 썼다"
    window.library.delete(db.documents.all()[0]["id"])
    settle(window, scan)
    settle(window, scan)
    assert db.documents.all() == [] and os.path.exists(first)  # 지운 자료를 다시 등록하지 않는다
    window.library.set_folder(str(tmp_path / "missing"))
    wait(lambda: window.library.watch_failed)
    assert "열 수 없음" in window.documents.status.text()


def settle(window, scan):
    done = []
    window.library.signals.scanned.connect(lambda *_: done.append(1))
    wait(lambda: window.library.scan_pool.activeThreadCount() == 0)
    scan()
    wait(lambda: done)


def test_document_text_is_escaped(window, db, tmp_path):
    window.library.add([text_file(tmp_path, "b.txt", "<b>굵은 글씨가 아니라 그냥 글입니다</b>")])
    wait(idle(window))
    assert "<b>굵은 글씨가" in window.documents.info.toPlainText()


def test_closing_during_work_is_safe(qapp, words, tmp_path, monkeypatch):  # noqa: F811
    from mlw.db.database import Database
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    monkeypatch.setattr(ocr, "recognize", lambda image, cancelled: time.sleep(0.05) or "글자")
    db = Database(tmp_path / "x.db")
    w = mw.MainWindow(db, words)
    w.library.add([str(make.text_pdf(tmp_path / "s.pdf", [[]] * 30))])
    wait(lambda: w.library.done_parts >= 1)
    w.close()
    QCoreApplication.processEvents()
    dispose(w)
    db.close()
    again = Database(tmp_path / "x.db")
    assert again.documents.next_waiting()["name"] == "s.pdf"
    again.close()
