import time

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog

from mlw import app as mlw_app
from mlw.core import backup, hardware, ollama, paths, sealed, vault
from mlw.db.database import Database
from mlw.ui import lock
from mlw.ui import main_window as mw
from mlw.ui.pages import documents, security

PASSWORD = "시험용 긴 암호 1"


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def cheap(monkeypatch):
    monkeypatch.setattr(vault, "_COST", {"iterations": 1, "lanes": 1, "memory": 8192})
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    vault.current = None
    yield
    vault.current = None


def dispose(w):
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def wait(until, seconds=20):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "시간 초과"
        QApplication.processEvents()
        time.sleep(0.01)


@pytest.fixture
def window(qapp, words):
    paths.ensure_dirs()
    database = Database(paths.database_path())
    w = mw.MainWindow(database, words)
    w.show()
    yield w
    if w.lock_dialog:
        w.lock_dialog.locked = False
        w.lock_dialog.close()
        w.lock_dialog = None
    w.close()
    dispose(w)
    database.close()


def test_page_shows_only_what_works_now(window):
    window.go("보안 및 백업")
    p = window.security
    assert p.on_button.isVisible() and not p.off_button.isVisible() and not p.lock_button.isVisible() and not p.minutes.isVisible()
    assert "암호화되어 있지 않습니다" in p.state.text() and "한 적이 없습니다" in p.last.text()
    vault.current = vault.Vault.create(PASSWORD)
    p.refresh()
    assert not p.on_button.isVisible() and p.off_button.isVisible() and p.lock_button.isVisible()
    assert "평문" in p.limits.toPlainText() and "완벽한 보안은 없습니다" in p.limits.toPlainText()


def test_lock_hides_everything_until_the_password(window):
    window.lock()
    assert window.isVisible() and window.lock_dialog is None  # 암호가 없으면 잠글 수 없다
    vault.current = vault.Vault.create(PASSWORD)
    question = QDialog(window)
    question.show()
    window.lock()
    d = window.lock_dialog
    assert not window.isVisible() and not question.isVisible() and d.isVisible()
    d.reject()
    d.close()
    assert d.isVisible() and not window.isVisible()
    d.input.setText("틀린 암호")
    d.enter()
    assert d.isVisible() and "맞지 않습니다" in d.note.text()
    d.input.setText(PASSWORD)
    d.enter()
    assert window.isVisible() and window.lock_dialog is None
    assert [x["event"] for x in window.db.audit()] == ["failed", "unlock", "lock"]


def test_too_many_wrong_passwords_must_wait(qapp):
    v = vault.Vault.create(PASSWORD)
    d = lock.UnlockDialog(lambda text: vault.Vault.unlock(v.data(), text), locked=True)
    for _ in range(lock.FREE_TRIES + 1):
        d.input.setText("틀린 암호")
        d.enter()
    assert not d.open_button.isEnabled() and "초 뒤에" in d.note.text()
    d.input.setText(PASSWORD)
    d.enter()
    assert d.value is None
    d.until = 0
    d._wait()
    d.enter()
    assert d.value.key("x") == v.key("x")
    dispose(d)


def test_auto_lock_follows_the_setting(window, monkeypatch):
    monkeypatch.setattr(hardware, "idle_seconds", lambda: 10 * 60)
    window._auto_lock()
    assert window.lock_dialog is None  # 암호를 걸지 않음
    vault.current = vault.Vault.create(PASSWORD)
    window.security.minutes.setValue(0)
    window._auto_lock()
    assert window.lock_dialog is None
    window.security.minutes.setValue(11)
    window._auto_lock()
    assert window.lock_dialog is None
    window.security.minutes.setValue(10)
    window._auto_lock()
    assert window.lock_dialog is not None


def test_new_password_rules(qapp):
    d = lock.PasswordDialog("a", "b", confirm_with=lambda text: text == "지금")
    for old, new, again, word in (("틀림", "", "", "지금 암호"), ("지금", "짧다", "짧다", "10자"), ("지금", "a" * 12, "a" * 12, "같은 글자"),
                                  ("지금", PASSWORD, PASSWORD + "2", "서로 다릅니다"), ("지금", PASSWORD, PASSWORD, "")):
        d.old.setText(old)
        d.new.setText(new)
        d.again.setText(again)
        assert word in d.problem() and bool(d.problem()) == bool(word)
    dispose(d)


def test_recovery_code_must_be_written_down(qapp):
    code = vault.new_code()
    d = lock.CodeDialog(code)
    assert not d.ok.isEnabled()
    d.input.setText(code[-4:].lower())
    assert d.ok.isEnabled()
    dispose(d)


def test_locked_store_keeps_new_material_locked(window, monkeypatch, tmp_path):
    """암호화한 상태에서 등록, 읽기, 꺼내기, 삭제."""
    vault.current = vault.Vault.create(PASSWORD)
    source = tmp_path / "글.txt"
    source.write_text("The meeting was postponed. SECRETWORD", encoding="utf-8")
    window.library.add([str(source)])
    QApplication.clipboard().setText("붙여 넣은 SECRETWORD 문장입니다.")
    window.go("자료 등록")
    window.documents.paste()
    window.library.add([str(source)])  # 같은 내용
    docs = window.db.documents
    wait(lambda: window.library.current is None and not docs.remaining())
    assert [x["status"] for x in docs.all()] == ["done", "done"]
    files = list(paths.originals_dir().iterdir())
    assert len(files) == 2 and all(f.suffix == ".enc" and b"SECRETWORD" not in f.read_bytes() for f in files)
    assert not list(sealed.temp_dir().iterdir())
    monkeypatch.setattr(documents, "confirm", lambda *a: True)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "out.txt"), ""))
    page = window.documents
    page.list.setCurrentRow(1)
    assert page.document["name"] == "글.txt" and page.folder_button.text() == "원본 꺼내기"
    page.folder_button.click()
    wait(lambda: page.job is None)
    assert (tmp_path / "out.txt").read_bytes() == source.read_bytes()
    for _ in range(2):
        page.delete_button.click()
    assert list(paths.originals_dir().iterdir()) == [] and source.exists()


def test_recording_is_locked_and_the_raw_file_removed(window, monkeypatch):
    from mlw.ingest import extract
    vault.current = vault.Vault.create(PASSWORD)
    monkeypatch.setattr(extract, "_speech", lambda path, start, cancelled: iter([extract.Part(0, 1, "0:00", path.suffix, "speech", ())]))
    window.go("자료 등록")
    window.documents.record()
    window.documents.record()
    docs = window.db.documents
    wait(lambda: window.library.current is None and not docs.remaining())
    (file,), (document,) = list(paths.originals_dir().iterdir()), docs.all()
    assert file.name.endswith(".wav.enc") and document["stored"] == file.name and docs.parts(document["id"])[0]["body"] == ".wav"


def test_deleting_waiting_pasted_text_removes_its_file(window, monkeypatch):
    monkeypatch.setattr(documents, "confirm", lambda *a: True)
    window.go("자료 등록")
    window.library.set_paused(True)
    window.library.add_bytes("붙여 넣은 글".encode(), "a.txt")
    assert len(list(paths.originals_dir().iterdir())) == 1
    window.documents.delete_button.click()
    assert list(paths.originals_dir().iterdir()) == []


def test_watching_a_whole_drive_is_refused(window, monkeypatch, tmp_path):
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: tmp_path.anchor)
    window.documents.choose_folder()
    assert window.library.folder() == ""


def test_backup_button_and_restore_question(window, monkeypatch, tmp_path):
    target = tmp_path / "b.mlwbackup"
    window.db.save_text("백업할 문장", "ko")
    window.go("보안 및 백업")
    p = window.security

    def fill(self):
        if isinstance(self, lock.UnlockDialog):
            self.value = PASSWORD
        else:
            self.new.setText(PASSWORD)
        return 1
    monkeypatch.setattr(QDialog, "exec", fill)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(target), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(target), ""))
    p.backup_button.click()
    assert not p.backup_button.isEnabled() and p.bar.isVisible()
    wait(lambda: p.job is None)
    assert target.exists() and "마지막 백업" in p.last.text() and "백업" in p.log.toPlainText()
    asked = []
    monkeypatch.setattr(security, "confirm", lambda *a: asked.append(a[2]) or False)
    p.restore_button.click()
    wait(lambda: p.job is None)
    assert "지금 자료는 지우지 않고" in asked[0] and not (paths.data_dir() / "restore-new").exists() and window.after is None


def test_network_check(window):
    from mlw.core import netguard
    netguard.install()
    window.security.check_network()
    assert window.security.network.text().startswith("막혀 있습니다")


def run_main(qapp, monkeypatch, steps, answers):
    """main() 을 처음부터 끝까지 실행한다. steps: 창이 뜰 때마다 할 일. answers: 암호 창에 넣을 글."""
    import sys

    from PySide6.QtWidgets import QMessageBox
    told = []
    monkeypatch.setattr(sys, "argv", ["mlw"])
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr("PySide6.QtWidgets.QApplication", lambda argv: qapp)
    monkeypatch.setattr(QMessageBox, "information", lambda *a: told.append(a[2]))
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: told.append(a[2]))
    real_exec = QDialog.exec

    def fake_exec(self):
        if isinstance(self, lock.UnlockDialog):
            self.input.setText(answers.pop(0))
            self.enter()
            return self.value is not None
        if isinstance(self, lock.PasswordDialog):
            for w in (self.old, self.new, self.again):
                w.setText(PASSWORD)
            return self.problem() == ""
        if isinstance(self, lock.CodeDialog):
            told.append(self.code)
            return 1
        return real_exec(self)

    def run():
        w = next(x for x in qapp.topLevelWidgets() if isinstance(x, mw.MainWindow) and x.isVisible())
        steps.pop(0)(w)
        if w.isVisible():
            w.close()
        return 0
    monkeypatch.setattr(QDialog, "exec", fake_exec)
    monkeypatch.setattr(qapp, "exec", run, raising=False)
    monkeypatch.setattr(security, "confirm", lambda *a: True)
    code = mlw_app.main()
    for w in qapp.topLevelWidgets():
        if isinstance(w, mw.MainWindow):
            dispose(w)
    return code, told


def test_the_whole_life_of_a_locked_store(qapp, monkeypatch, tmp_path):
    seen, target = [], tmp_path / "b.mlwbackup"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(target), ""))

    def texts(w):
        seen.append([t["original"] for t in w.db.saved_texts()])

    def encrypt(w):
        w.db.save_text("첫 문장", "ko")
        w.security.encrypt()

    def back_up(w):
        texts(w)
        backup.create(target)
        w.db.save_text("백업 뒤 문장", "ko")

    def restore(w):
        texts(w)
        w.security.restore()
        wait(lambda: not w.isVisible())

    def decrypt(w):
        texts(w)
        w.security.decrypt()
    steps, answers = [encrypt, back_up], [PASSWORD]  # 암호를 건 뒤에 한 번 넣어 본다
    code, told = run_main(qapp, monkeypatch, steps, answers)
    assert code == 0 and not steps and "모두 암호화했습니다" in told[1]
    assert "첫 문장".encode() not in paths.database_path().read_bytes()
    recovery = told[0]
    # 프로그램을 다시 켠다. 처음에는 틀린 암호, 다음에는 맞는 암호, 복원할 때는 백업의 암호
    vault.current = None
    assert run_main(qapp, monkeypatch, [], ["틀린 암호입니다"]) == (0, [])
    code, told = run_main(qapp, monkeypatch, [restore, decrypt, texts], [PASSWORD, PASSWORD, recovery])
    assert code == 0 and seen == [["첫 문장"], ["백업 뒤 문장", "첫 문장"], ["첫 문장"], ["첫 문장"]]
    assert "지우지 않고" in told[0] and "암호화를 풀었습니다" in told[-1] and vault.load() is None
    db = Database(paths.database_path())
    assert [x["event"] for x in db.audit()][:3] == ["decrypt", "password", "unlock"]
    db.close()


def test_start_without_the_key_file(qapp, monkeypatch):
    paths.ensure_dirs()
    vault.current = vault.Vault.create(PASSWORD)
    Database(paths.database_path(), vault.current.key("database")).close()
    vault.current = None
    before = paths.database_path().read_bytes()
    code, told = run_main(qapp, monkeypatch, [], [])
    assert code == 1 and "security.json" in told[0] and paths.database_path().read_bytes() == before
    vault.files()[0].write_text("{}", encoding="utf-8")
    code, told = run_main(qapp, monkeypatch, [], [])
    assert code == 1 and "열쇠 파일이 손상" in told[0]
