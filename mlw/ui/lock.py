"""암호를 묻는 창, 잠금 창, 오래 걸리는 저장소 작업 창."""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox,
                               QProgressBar, QVBoxLayout)

from ..core import applog, backup, protect, sealed, vault
from .common import button, label

FREE_TRIES = 4


class _Signals(QObject):
    progress = Signal(object, object)
    done = Signal(object, str)


class _Work(QRunnable):
    def __init__(self, action, signals):
        super().__init__()
        self.action, self.signals = action, signals

    def run(self) -> None:
        try:
            self.signals.done.emit(self.action(lambda done, total: self.signals.progress.emit(done, total)), "")
        except InterruptedError:
            self.signals.done.emit(None, "그만두었습니다.")
        except Exception as exc:
            self.signals.done.emit(None, explain(exc))


def explain(exc: Exception) -> str:
    if isinstance(exc, vault.WrongPassword):
        return "암호가 맞지 않습니다."
    if isinstance(exc, protect.NotEnoughSpace) or isinstance(exc, OSError) and exc.errno == 28:
        return "디스크 여유 공간이 부족합니다. 파일을 정리한 뒤 다시 해 주세요. 자료는 잃지 않았습니다."
    if isinstance(exc, backup.NewerBackup):
        return "더 새로운 버전에서 만든 백업입니다. 최신 버전의 프로그램으로 복원해 주세요."
    if isinstance(exc, sealed.Damaged):
        return "보관한 파일이 손상되어 풀 수 없습니다."
    if isinstance(exc, (backup.BadBackup, vault.DamagedVault)):
        return "백업 파일이 아니거나 손상되었습니다. 지금 자료는 바뀌지 않았습니다."
    applog.log_exception(exc)
    if isinstance(exc, OSError):
        return "파일을 읽거나 쓸 수 없습니다. 위치와 권한, 디스크 여유를 확인해 주세요."
    return "작업 중 오류가 났습니다."


class Job(QObject):
    """작업 스레드에서 action(progress) 를 하나 실행한다."""
    progress = Signal(object, object)
    done = Signal(object, str)

    def __init__(self, action, parent=None):
        super().__init__(parent)
        self.signals = _Signals(self)
        self.signals.progress.connect(self.progress)
        self.signals.done.connect(self.done)
        self.action, self.pool = action, QThreadPool(self)

    def start(self) -> None:
        self.pool.start(_Work(self.action, self.signals))

    def wait(self) -> None:
        self.pool.waitForDone(60_000)


class WorkDialog(QDialog):
    """끝날 때까지 닫을 수 없는 진행 창."""

    def __init__(self, title: str, text: str, action, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self.result_value, self.error, self.finished_ = None, "", False
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        box = QVBoxLayout(self)
        box.addWidget(label(text))
        box.addWidget(self.bar)
        self.job = Job(action, self)
        self.job.progress.connect(self._progress)
        self.job.done.connect(self._done)

    def _progress(self, done, total) -> None:
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(1000 * done / total) if total else 0)

    def _done(self, value, error: str) -> None:
        self.result_value, self.error, self.finished_ = value, error, True
        self.accept()

    def reject(self) -> None:
        if self.finished_:
            super().reject()

    def run(self) -> bool:
        self.job.start()
        self.exec()
        return not self.error


def _secret() -> QLineEdit:
    w = QLineEdit()
    w.setEchoMode(QLineEdit.EchoMode.Password)
    w.setMaxLength(200)
    return w


class UnlockDialog(QDialog):
    """켤 때와 잠겼을 때. 맞는 암호나 복구 코드를 넣어야 닫힌다."""

    def __init__(self, check, locked: bool):
        """check(글) 은 틀리면 WrongPassword 를 낸다. locked 이면 끝내기 단추가 없다."""
        super().__init__()
        self.check, self.locked, self.failures, self.value = check, locked, 0, None
        self.setWindowTitle("My Language Wiki")
        self.setMinimumWidth(400)
        self.input = _secret()
        self.show_ = QCheckBox("입력한 글자 보기")
        self.show_.toggled.connect(lambda on: self.input.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        self.note = label("암호를 잊었으면 암호를 걸 때 적어 둔 복구 코드를 넣으세요.", "muted")
        self.open_button = button("열기", self.enter, "primary")
        self.open_button.setDefault(True)
        row = QHBoxLayout()
        row.addWidget(self.show_, 1)
        if not locked:
            quit_button = button("끝내기", super().reject)
            quit_button.setAutoDefault(False)
            row.addWidget(quit_button)
        row.addWidget(self.open_button)
        box = QVBoxLayout(self)
        box.addWidget(label("잠겨 있습니다. 암호를 넣으세요." if locked else "자료가 암호화되어 있습니다. 암호를 넣으세요."))
        box.addWidget(self.input)
        box.addWidget(self.note)
        box.addLayout(row)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._wait)
        self.until = 0.0

    def enter(self) -> None:
        text = self.input.text()
        if not text or not self.open_button.isEnabled():
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.value = self.check(text)
        except vault.WrongPassword:
            self.failures += 1
            self.input.selectAll()
            self.note.setText("맞지 않습니다. 한/영 전환과 Caps Lock을 확인하세요.")
            if self.failures > FREE_TRIES:
                self.until = time.monotonic() + min(60, 2 ** (self.failures - FREE_TRIES + 1))
                self._wait()
                self.timer.start()
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.input.clear()
        self.accept()

    def _wait(self) -> None:
        left = self.until - time.monotonic()
        self.open_button.setEnabled(left <= 0)
        if left > 0:
            self.note.setText(f"여러 번 틀려 {int(left) + 1}초 뒤에 다시 시도할 수 있습니다.")
        else:
            self.timer.stop()
            self.note.setText("다시 시도할 수 있습니다.")

    def reject(self) -> None:
        if not self.locked:
            super().reject()


class PasswordDialog(QDialog):
    """새 암호 정하기. 필요하면 지금 암호를 먼저 확인한다."""

    def __init__(self, title: str, text: str, parent=None, confirm_with=None, fresh: bool = True):
        super().__init__(parent)
        self.confirm_with, self.fresh = confirm_with, fresh
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        self.old, self.new, self.again = _secret(), _secret(), _secret()
        self.note = label("", "warning")
        self.note.hide()
        form = QFormLayout()
        if confirm_with:
            form.addRow("지금 암호", self.old)
        if fresh:
            form.addRow("새 암호", self.new)
            form.addRow("새 암호 한 번 더", self.again)
        buttons = QDialogButtonBox()
        buttons.addButton("확인", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("취소", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.enter)
        buttons.rejected.connect(self.reject)
        box = QVBoxLayout(self)
        box.addWidget(label(text))
        box.addLayout(form)
        box.addWidget(self.note)
        box.addWidget(buttons)

    def problem(self) -> str:
        if self.confirm_with and not self.confirm_with(self.old.text()):
            return "지금 암호가 맞지 않습니다."
        if self.fresh:
            text = self.new.text()
            if len(text) < vault.MIN_PASSWORD:
                return f"암호는 {vault.MIN_PASSWORD}자 이상이어야 합니다. 여러 단어를 이어 쓰면 외우기 쉽습니다."
            if len(set(text)) < 5:
                return "같은 글자가 너무 많습니다."
            if text != self.again.text():
                return "두 번 넣은 암호가 서로 다릅니다."
        return ""

    def enter(self) -> None:
        if problem := self.problem():
            self.note.setText(problem)
            self.note.show()
        else:
            self.accept()


class CodeDialog(QDialog):
    """복구 코드를 한 번 보여 주고 적었는지 확인한다."""

    def __init__(self, code: str, parent=None):
        super().__init__(parent)
        self.code = code
        self.setWindowTitle("복구 코드")
        self.setMinimumWidth(460)
        shown = label(code, "title")
        shown.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.input = QLineEdit()
        self.input.setPlaceholderText("적은 코드의 마지막 네 글자")
        self.input.setMaxLength(8)
        self.input.textChanged.connect(lambda text: self.ok.setEnabled(vault._code(text) == code[-4:]))
        self.ok = button("적어 두었습니다", self.accept, "primary")
        self.ok.setEnabled(False)
        box = QVBoxLayout(self)
        box.addWidget(label("암호를 잊었을 때 자료를 여는 코드입니다. 종이에 적어 이 컴퓨터와 다른 곳에 보관하세요. 다시 보여 주지 않습니다."))
        box.addWidget(shown)
        box.addWidget(label("암호와 복구 코드를 모두 잃으면 누구도 자료를 열 수 없습니다. 개발자도 열 수 없습니다.", "warning"))
        box.addWidget(self.input)
        box.addWidget(self.ok)


def offer_new_password(parent=None) -> bool:
    """복구 코드로 열었으면 새 암호를 정하게 한다."""
    if vault.current.used != "recovery":
        return False
    vault.current.used = "password"
    ask = PasswordDialog("새 암호", "복구 코드로 열었습니다. 앞으로 쓸 새 암호를 정하세요.", parent)
    if not ask.exec():
        return False
    vault.current.set_password(ask.new.text())
    vault.current.save()
    return True


def tell(title: str, text: str) -> None:
    QMessageBox.information(None, title, text)
