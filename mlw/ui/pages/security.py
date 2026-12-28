from __future__ import annotations

import datetime as dt
import socket
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QProgressBar, QScrollArea, QSpinBox, QTextBrowser, QVBoxLayout,
                               QWidget)

from ...core import backup, netguard, paths, protect, vault
from ..common import button, card, confirm, label
from ..lock import CodeDialog, Job, PasswordDialog, UnlockDialog
from ..theme import Display, clamp, span

EVENTS = {"unlock": "암호로 열기", "failed": "틀린 암호", "lock": "잠금", "encrypt": "암호 걸기", "decrypt": "암호화 풀기", "password": "암호 바꾸기", "recovery": "복구 코드 만들기",
          "backup": "백업", "restore": "복원", "export": "평문으로 내보내기"}
LIMITS = """
<p><b>막아 주는 것</b><br>꺼져 있는 컴퓨터나 USB, 백업 파일을 다른 사람이 가져가도 암호 없이는 내용을 읽을 수 없습니다.</p>
<p><b>막지 못하는 것</b><br>
· 프로그램이 켜져 있는 동안 같은 컴퓨터에서 도는 악성 프로그램이나 관리자. 잠금 화면은 화면을 가릴 뿐이고 열쇠는 메모리에 남습니다.<br>
· 문서를 읽거나 듣는 동안 잠깐 만드는 임시 파일(끝나면 지움)과, 녹음하는 동안의 녹음 파일. 지운 파일은 디스크에서 되살릴 수 있는 경우가 있습니다.<br>
· 암호화하기 전에 있던 파일의 흔적, Windows가 메모리를 디스크에 옮겨 적은 내용.<br>
· 등록하기 전의 원래 파일과, 밖으로 내보낸 파일.</p>
<p><b>Obsidian과 함께 쓸 때</b><br>Markdown 파일은 암호화하지 않은 평문이어야 Obsidian이 열 수 있습니다. 그래서 내보낸 폴더는 이 암호로 보호되지 않습니다.
민감한 내용은 내보내지 말고 이 프로그램 안에서만 관리하세요. 내보내기는 할 때마다 물어봅니다.</p>
<p><b>더 안전하게</b><br>회사 규정이 허용하면 Windows의 BitLocker(디스크 전체 암호화)를 함께 쓰세요. 완벽한 보안은 없습니다.</p>
"""


def network_blocked() -> bool:
    """바깥 주소로 연결을 시도해 막히는지 본다. 막히면 아무것도 보내지지 않는다. 주소는 문서용으로 예약된 것이다."""
    try:
        with socket.socket() as s:
            s.settimeout(1)
            s.connect(("192.0.2.1", 80))
    except netguard.ExternalNetworkBlocked:
        return True
    except OSError:
        return False
    return False


class SecurityPage(QWidget):
    message = Signal(str)
    lock_requested = Signal()
    close_requested = Signal(str, object)  # 창과 DB 를 닫은 뒤에 할 일 (이름, 새 열쇠)

    def __init__(self, db, display: Display):
        super().__init__()
        self.db, self.display, self.job, self.cancel = db, display, None, False
        self.state = label("", "section")
        self.state_note = label("", "muted")
        self.on_button = button("암호 걸기", self.encrypt, "primary")
        self.password_button = button("암호 바꾸기", self.change_password)
        self.code_button = button("복구 코드 새로 만들기", self.new_code)
        self.off_button = button("암호화 풀기", self.decrypt)
        self.lock_button = button("지금 잠그기 (Ctrl+L)", self.lock_requested.emit)
        self.minutes = QSpinBox()
        self.minutes.setRange(0, 240)
        self.minutes.setSuffix("분")
        self.minutes.setSpecialValueText("쓰지 않음")
        self.minutes.setValue(clamp(db.settings().get("lock_minutes"), 0, 240, 10))
        self.minutes.valueChanged.connect(lambda n: db.set_setting("lock_minutes", str(n)))
        self.backup_button = button("백업 만들기", self.make_backup, "primary")
        self.restore_button = button("백업에서 복원", self.restore)
        self.cancel_button = button("그만두기", self._cancel)
        self.bar = QProgressBar()
        self.last = label("", "muted")
        self.network = label("", "muted")
        self.network.hide()
        self.places = label("", "muted")
        self.log = QTextBrowser()
        self.limits = QTextBrowser()
        for w in (self.log, self.limits):
            w.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            w.document().documentLayout().documentSizeChanged.connect(lambda size, w=w: w.setFixedHeight(int(size.height()) + 18))

        def row(*widgets) -> QHBoxLayout:
            r = QHBoxLayout()
            for w in widgets:
                r.addWidget(w)
            r.addStretch(1)
            return r
        body = QWidget()
        body.setObjectName("plain")
        box = QVBoxLayout(body)
        box.setContentsMargins(0, 0, 12, 0)
        box.setSpacing(14)
        self.lock_label = QLabel("쓰지 않으면 자동으로 잠그기")
        for title, *inside in (
                ("암호", self.state, self.state_note, row(self.on_button, self.password_button, self.code_button, self.off_button),
                 row(self.lock_label, self.minutes, self.lock_button)),
                ("백업", label("단어장, 학습 기록, Wiki, 등록한 자료를 파일 하나에 암호화해 담습니다. 사전과 프로그램은 들어가지 않습니다. "
                             "USB처럼 이 컴퓨터와 다른 곳에 보관하세요.", "muted"),
                 row(self.backup_button, self.restore_button, self.cancel_button), self.bar, self.last),
                ("외부 연결", row(button("외부 연결이 막혀 있는지 점검", self.check_network)), self.network),
                ("자료 위치", self.places)):
            column = QVBoxLayout()
            column.setSpacing(10)
            for w in inside:
                column.addWidget(w) if isinstance(w, QWidget) else column.addLayout(w)
            box.addWidget(card(column, title))
        box.addWidget(label("알아 둘 것", "section"))
        box.addWidget(self.limits)
        box.addWidget(label("보안 기록", "section"))
        box.addWidget(self.log)
        box.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        scroll.viewport().setAutoFillBackground(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.addWidget(label("보안 및 백업", "title"))
        layout.addWidget(scroll, 1)
        self.bar.hide()

    def refresh(self) -> None:
        on, busy = vault.current is not None, self.job is not None
        self.state.setText("자료가 암호화되어 있습니다." if on else "자료가 암호화되어 있지 않습니다.")
        self.state_note.setText("단어장, 저장한 글, Wiki, 학습 기록과 등록한 자료의 사본이 AES-256으로 잠겨 있습니다." if on else
                                "이 컴퓨터를 볼 수 있는 사람은 자료 폴더의 내용을 읽을 수 있습니다. 민감한 자료를 넣기 전에 암호를 거세요.")
        self.on_button.setVisible(not on)
        for w in (self.password_button, self.code_button, self.off_button, self.lock_button, self.minutes, self.lock_label):
            w.setVisible(on)
        for w in (self.on_button, self.password_button, self.code_button, self.off_button, self.backup_button, self.restore_button):
            w.setEnabled(not busy)
        self.cancel_button.setVisible(busy)
        self.bar.setVisible(busy)
        last = self.db.settings().get("last_backup", "")
        if last:
            days = (dt.date.today() - dt.date.fromisoformat(last[:10])).days
            self.last.setText(f"마지막 백업: {last[:16].replace('T', ' ')}" + (f" ({days}일 전). 새로 백업하는 것이 좋습니다." if days >= 7 else ""))
        else:
            self.last.setText("아직 백업한 적이 없습니다.")
        cloud = " 클라우드와 동기화되는 폴더로 보입니다. 다른 위치로 옮기는 것이 좋습니다." if paths.looks_cloud_synced(paths.data_dir()) else ""
        old = [p.name for p in paths.data_dir().glob("복원 전 자료 *")] if paths.data_dir().is_dir() else []
        if loose := protect.leftovers():
            cloud += f"\n사본 폴더에 잠기지 않은 파일이 {loose}개 있습니다. (녹음하는 중의 파일이거나 녹음하다 꺼져서 남은 파일)"
        if old:
            cloud += f"\n복원하기 전의 자료가 남아 있습니다: {', '.join(old)}. 필요 없으면 폴더를 직접 지우세요. 그때 암호화하지 않았다면 이 폴더의 내용도 평문입니다."
        self.places.setText(f"{paths.data_dir()}{cloud}\n이 프로그램은 이 폴더, 직접 고른 파일, 정해 둔 감시 폴더와 Wiki 내보내기 폴더만 읽습니다.")
        self.limits.setHtml(LIMITS)
        c = self.display.colors
        rows = "".join(f'<tr><td style="padding-right:18px;">{span(r["created_at"].replace("T", " "), color=c.muted)}</td>'
                       f'<td>{span(EVENTS.get(r["event"], r["event"]))} {span(r["detail"], color=c.muted)}</td></tr>' for r in self.db.audit(20))
        self.log.setHtml(f"<table>{rows}</table>" if rows else f"<p>{span('기록이 없습니다.', color=c.muted)}</p>")

    # ---- 암호 ---------------------------------------------------------
    def encrypt(self) -> None:
        if not confirm(self, "암호 걸기", "자료 전체를 암호화할까요?\n\n· 켤 때마다 암호를 넣어야 합니다.\n· 암호와 복구 코드를 모두 잃으면 자료를 영영 열 수 없습니다.\n"
                                     "· 등록한 자료의 사본은 잠근 파일로 바뀌고, 잠그지 않은 사본은 지워집니다. 원래 위치의 내 파일은 그대로입니다.\n\n"
                                     "먼저 백업을 만들어 두는 것이 안전합니다.", "계속"):
            return
        ask = PasswordDialog("암호 걸기", "이 프로그램에서만 쓸 암호를 정하세요. 회사 계정의 암호와 다르게 정하는 것이 좋습니다.", self)
        if not ask.exec():
            return
        made = vault.Vault.create(ask.new.text())
        if CodeDialog(made.set_recovery(), self).exec():
            self.db.log("encrypt")
            self.close_requested.emit("encrypt", made)
        else:
            self.message.emit("복구 코드를 확인하지 않아 암호를 걸지 않았습니다. 자료는 그대로입니다.")

    def _password_ok(self, text: str) -> bool:
        return vault.current.matches(text)

    def change_password(self) -> None:
        ask = PasswordDialog("암호 바꾸기", "전에 만든 백업은 그때의 암호로 열립니다.", self, confirm_with=self._password_ok)
        if ask.exec():
            vault.current.set_password(ask.new.text())
            vault.current.save()
            self.db.log("password")
            self.message.emit("암호를 바꿨습니다. 복구 코드는 그대로 쓸 수 있습니다.")
            self.refresh()

    def new_code(self) -> None:
        ask = PasswordDialog("복구 코드 새로 만들기", "새 코드를 만들면 전의 코드는 쓸 수 없습니다.", self, confirm_with=self._password_ok, fresh=False)
        if not ask.exec():
            return
        before = vault.current.wraps
        if CodeDialog(vault.current.set_recovery(), self).exec():
            vault.current.save()
            self.db.log("recovery")
            self.message.emit("복구 코드를 새로 만들었습니다.")
            self.refresh()
        else:
            vault.current.wraps = before
            self.message.emit("전의 복구 코드를 그대로 둡니다.")

    def decrypt(self) -> None:
        ask = PasswordDialog("암호화 풀기", "자료를 암호화하지 않은 상태로 되돌립니다. 이 컴퓨터를 볼 수 있는 사람은 내용을 읽을 수 있게 됩니다.", self,
                             confirm_with=self._password_ok, fresh=False)
        if ask.exec():
            self.db.log("decrypt")
            self.close_requested.emit("decrypt", None)

    # ---- 백업 ---------------------------------------------------------
    def _start(self, action, done) -> None:
        self.cancel = False
        self.job = Job(action, self)
        self.job.progress.connect(self._progress)
        self.job.done.connect(lambda value, error: self._done(done, value, error))
        self.bar.setRange(0, 0)
        self.job.start()
        self.refresh()

    def _progress(self, done, total) -> None:
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(1000 * done / total) if total else 0)

    def _done(self, action, value, error: str) -> None:
        self.job = None
        if error:
            self.message.emit(error)
        else:
            action(value)
        self.refresh()

    def _cancel(self) -> None:
        self.cancel = True

    def make_backup(self) -> None:
        password = ""
        if vault.current is None:
            ask = PasswordDialog("백업 암호", "백업 파일을 잠글 암호를 정하세요. 이 암호를 잊으면 백업을 열 수 없습니다.", self)
            if not ask.exec():
                return
            password = ask.new.text()
        name = f"MyLanguageWiki {dt.datetime.now():%Y-%m-%d}{backup.SUFFIX}"
        target, _ = QFileDialog.getSaveFileName(self, "백업을 저장할 곳", name, f"백업 (*{backup.SUFFIX})")
        if target:
            self._start(lambda progress: backup.create(Path(target), password, progress, lambda: self.cancel), self._backed_up)

    def _backed_up(self, count: int) -> None:
        self.db.set_setting("last_backup", dt.datetime.now().isoformat(timespec="seconds"))
        self.db.log("backup", f"자료 {count}개")
        self.message.emit("백업을 만들고 다시 읽어 확인했습니다.")

    def restore(self) -> None:
        source, _ = QFileDialog.getOpenFileName(self, "복원할 백업", "", f"백업 (*{backup.SUFFIX})")
        if not source:
            return
        ask = UnlockDialog(lambda text: text, locked=False)
        ask.setWindowTitle("백업 암호")
        ask.note.setText("백업을 만들 때의 암호나 복구 코드를 넣으세요.")
        if ask.exec():
            secret = ask.value
            self._start(lambda progress: backup.prepare(Path(source), secret, progress, lambda: self.cancel), self._prepared)

    def _prepared(self, found: dict) -> None:
        if not self.window().isVisible():  # 그사이에 화면이 잠겼다
            backup.discard()
            return
        after = "복원한 뒤에는 백업을 만들 때의 암호로 엽니다." if found["encrypted"] else "이 백업의 자료는 암호화하지 않은 상태로 복원됩니다."
        if confirm(self, "복원", f"{found['created'].replace('T', ' ')}에 만든 백업입니다. 단어 {found['words']}개, 자료 {found['documents']}개가 들어 있습니다.\n\n"
                               f"지금 자료를 이 백업으로 바꿀까요?\n지금 자료는 지우지 않고 '복원 전 자료' 폴더로 옮깁니다.\n{after}", "복원"):
            self.close_requested.emit("restore", None)
        else:
            backup.discard()
            self.message.emit("복원하지 않았습니다. 자료는 그대로입니다.")

    # ---- 점검 ---------------------------------------------------------
    def check_network(self) -> None:
        self.network.show()
        self.network.setText("막혀 있습니다. 이 프로그램이 바깥 주소로 연결하려 하면 거절됩니다. (다른 프로그램과 일부 부품의 연결까지 막는 것은 아닙니다)"
                             if network_blocked() else "막혀 있지 않습니다. 프로그램을 다시 켜도 같으면 사용을 멈추고 알려 주세요.")

    def shutdown(self) -> None:
        self.cancel = True
        if self.job:
            self.job.wait()
