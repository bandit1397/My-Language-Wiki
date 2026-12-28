"""여러 화면이 함께 쓰는 작은 도구."""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QLabel, QMessageBox, QPushButton, QSizePolicy, QWidget

from ..db.database import LANGUAGES


def label(text: str, name: str = "") -> QLabel:
    w = QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(True)
    w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return w


def button(text: str, slot, name: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(name)
    b.clicked.connect(lambda: slot())
    return b


def language_combo(first: str = "모든 언어", korean: bool = False) -> QComboBox:
    combo = QComboBox()
    combo.setMinimumHeight(32)
    combo.addItem(first, "")
    for code, name in LANGUAGES.items():
        combo.addItem(name, code)
    if korean:
        combo.addItem("한국어", "ko")
    return combo


def confirm(parent: QWidget, title: str, question: str, action: str) -> bool:
    box = QMessageBox(QMessageBox.Icon.Question, title, question, parent=parent)
    yes = box.addButton(action, QMessageBox.ButtonRole.DestructiveRole)
    no = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no)
    box.exec()
    return box.clickedButton() is yes
