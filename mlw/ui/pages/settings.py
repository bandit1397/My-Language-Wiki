from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout, QScrollArea, QSpinBox,
                               QVBoxLayout, QWidget)

from ... import __version__
from ...core import explain, hardware, ollama, paths
from ..common import button, confirm, label
from ..theme import Display, clamp


class SettingsPage(QWidget):
    changed = Signal(str, str)
    message = Signal(str)
    check_ai = Signal()
    manual_requested = Signal()

    def __init__(self, db, dictionary, display: Display):
        super().__init__()
        self.db, self.display = db, display
        self.theme = QComboBox()
        self.theme.setMinimumHeight(30)
        self.theme.addItem("밝은 모드", "light")
        self.theme.addItem("다크 모드", "dark")
        self.font_size = self._spin(9, 20)
        self.cjk_size = self._spin(16, 72)
        self.port = self._spin(1024, 65535)
        self.port.setSuffix("")
        self.reading = QCheckBox("발음 표시 (발음기호·후리가나·병음)")
        self.translation = QCheckBox("예문 번역과 AI 해석 표시")
        self.korean_sound = QCheckBox("문장 분석에 한글 발음 표시 (참고용, 실제 소리와 다를 수 있음)")
        self.model = QComboBox()
        self.model.setMinimumHeight(30)
        self.sync()
        self.theme.currentIndexChanged.connect(lambda: self.changed.emit("theme", self.theme.currentData()))
        self.font_size.valueChanged.connect(lambda v: self.changed.emit("font_size", str(v)))
        self.cjk_size.valueChanged.connect(lambda v: self.changed.emit("cjk_size", str(v)))
        self.port.editingFinished.connect(lambda: self.changed.emit("ollama_port", str(self.port.value())))
        self.reading.toggled.connect(lambda on: self.changed.emit("show_reading", "1" if on else "0"))
        self.translation.toggled.connect(lambda on: self.changed.emit("show_translation", "1" if on else "0"))

        self.korean_sound.toggled.connect(lambda on: self.changed.emit("korean_sound", "1" if on else "0"))
        self.model.activated.connect(lambda _: self.changed.emit("ai_model", self.model.currentText()))

        view = QFormLayout()
        view.addRow("화면", self.theme)
        view.addRow("글자 크기", self.font_size)
        view.addRow("한자 표제어 크기", self.cjk_size)
        view.addRow("", self.reading)
        view.addRow("", self.translation)
        view.addRow("", self.korean_sound)

        self.ai_text = label("확인 중")
        ai = QFormLayout()
        ai.addRow("상태", self.ai_text)
        ai.addRow("사용할 모델", self.model)
        ai.addRow("Ollama 포트", self.port)
        ai.addRow("", label("모델 크기보다 약 1.4GB 많은 메모리가 비어 있어야 실행합니다. 부족하면 컴퓨터가 멈추지 않도록 실행하지 않고 알려 줍니다.", "muted"))
        ai.addRow("", self._row(button("다시 확인", self.check_ai.emit)))

        hw = hardware.detect(paths.data_dir())
        pc = QFormLayout()
        for name, value in (
            ("CPU", f"{hw.cpu} ({hw.threads}스레드)"), ("메모리", f"{hw.ram_gb:.1f} GB"),
            ("그래픽", f"{hw.gpu}" + (f" ({hw.vram_gb:.1f} GB)" if hw.vram_gb else "")),
            ("디스크 여유", f"{hw.disk_free_gb:.1f} GB"),
            ("권장 실행 모드", hw.mode), ("권장 AI 모델 크기", hw.model_advice),
        ):
            pc.addRow(name, label(value))

        folder = label(str(paths.data_dir()))
        folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        data = QFormLayout()
        data.addRow("저장 위치", folder)
        if paths.looks_cloud_synced(paths.data_dir()):
            data.addRow("주의", label("클라우드 동기화 폴더로 보입니다. 자료가 외부로 복사될 수 있으니 다른 위치를 사용하세요."))
        data.addRow("", label("암호 걸기, 자동 잠금, 백업은 [보안 및 백업] 메뉴에 있습니다.", "muted"))
        data.addRow("", self._row(button("사용 설명서 (F1)", self.manual_requested.emit), button("폴더 열기", self._open_folder),
                                  button("검색 기록 지우기", self._clear_history)))

        c = QFormLayout()
        for s in dictionary.sources():
            c.addRow(s["name"], label(" · ".join(filter(None, (s["role"], s["license"], s["url"]))), "muted"))

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(10)
        layout.addWidget(label("환경설정", "title"))
        for title, form in (("표시", view), ("로컬 AI", ai), ("이 컴퓨터", pc), ("내 자료", data), ("사전 출처와 라이선스", c)):
            form.setHorizontalSpacing(24)
            form.setVerticalSpacing(8)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
            layout.addWidget(label(title, "section"))
            layout.addLayout(form)
            layout.addSpacing(12)
        layout.addWidget(label(f"My Language Wiki {__version__}", "muted"))
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    @staticmethod
    def _spin(low: int, high: int) -> QSpinBox:
        s = QSpinBox()
        s.setMinimumHeight(30)
        s.setRange(low, high)
        s.setSuffix(" pt")
        return s

    @staticmethod
    def _row(*widgets) -> QWidget:
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        for x in widgets:
            row.addWidget(x)
        row.addStretch(1)
        return w

    def sync(self) -> None:
        """단축키 등 다른 곳에서 바뀐 설정을 화면에 반영한다."""
        d = self.display
        widgets = (self.theme, self.font_size, self.cjk_size, self.reading, self.translation, self.port, self.korean_sound)
        for w in widgets:
            w.blockSignals(True)
        self.theme.setCurrentIndex(1 if d.dark else 0)
        self.font_size.setValue(d.font_size)
        self.cjk_size.setValue(d.cjk_size)
        self.reading.setChecked(d.show_reading)
        self.translation.setChecked(d.show_translation)
        self.korean_sound.setChecked(self.db.settings().get("korean_sound") == "1")
        self.port.setValue(clamp(self.db.settings().get("ollama_port"), 1024, 65535, ollama.DEFAULT_PORT))
        for w in widgets:
            w.blockSignals(False)

    refresh = sync

    def set_ai_status(self, status: ollama.OllamaStatus) -> None:
        if [self.model.itemText(i) for i in range(self.model.count())] != status.models:
            self.model.clear()
            self.model.addItems(status.models)
        self.model.setEnabled(bool(status.models))
        self.model.setCurrentText(explain.choose_model(status.models, self.db.settings().get("ai_model", "")))
        if not status.running:
            self.ai_text.setText("꺼짐 - Ollama가 설치되지 않았거나 실행 중이 아닙니다. 사전·단어장은 AI 없이도 사용할 수 있습니다.")
        elif not status.models:
            self.ai_text.setText("켜짐 - 설치된 모델이 없습니다.")
        else:
            self.ai_text.setText("켜짐 - " + ", ".join(status.models))

    def _open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.data_dir())))

    def _clear_history(self) -> None:
        if confirm(self, "검색 기록", "검색 기록을 모두 지울까요?", "지우기"):
            self.db.clear_search_history()
            self.message.emit("검색 기록을 지웠습니다.")
