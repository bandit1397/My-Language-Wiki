from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from ..common import label


class PlannedPage(QWidget):
    """아직 구현하지 않은 메뉴. 작동하는 것처럼 보이는 버튼을 두지 않는다."""

    def __init__(self, title: str, stage: int, plan: str):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(12)
        layout.addWidget(label(title, "title"))
        layout.addWidget(label(f"아직 만들지 않은 기능입니다. {stage}단계에서 개발할 예정입니다."))
        layout.addWidget(label(f"예정 내용: {plan}", "muted"))
        layout.addStretch(1)

    def refresh(self) -> None:
        pass
