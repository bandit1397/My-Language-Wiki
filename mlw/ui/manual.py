"""사용 설명서. 글은 mlw/data/manual.md 에 있고, 배포본에는 웹 브라우저로 볼 수 있는 파일로도 넣는다."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor, QTextDocument, QTextTable
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QTextBrowser, QVBoxLayout

from .common import button

PATH = Path(__file__).parent.parent / "data" / "manual.md"


def fill(document: QTextDocument) -> None:
    document.setMarkdown(PATH.read_text(encoding="utf-8"), QTextDocument.MarkdownFeature.MarkdownDialectGitHub | QTextDocument.MarkdownFeature.MarkdownNoHTML)
    for frame in document.rootFrame().childFrames():
        if isinstance(frame, QTextTable):
            shape = frame.format()
            shape.setCellPadding(5)
            shape.setBorder(1)
            shape.setCellSpacing(0)
            shape.setBorderCollapse(True)
            frame.setFormat(shape)


class ManualDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("사용 설명서")
        self.resize(760, 680)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        fill(self.view.document())
        self.box = QLineEdit()
        self.box.setPlaceholderText("설명서에서 찾기 (예: 백업)")
        self.box.returnPressed.connect(self.find)
        find = button("찾기", self.find)
        find.setAutoDefault(False)
        row = QHBoxLayout()
        row.addWidget(self.box, 1)
        row.addWidget(find)
        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.view, 1)
        self.view.moveCursor(QTextCursor.MoveOperation.Start)
        self.view.setFocus(Qt.FocusReason.OtherFocusReason)

    def find(self) -> None:
        """다음 위치로 간다. 끝까지 갔으면 처음부터 다시 찾는다."""
        if text := self.box.text().strip():
            if not self.view.find(text):
                self.view.moveCursor(QTextCursor.MoveOperation.Start)
                self.view.find(text)
