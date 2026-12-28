"""한 계열의 막대그래프. 색은 하나만 쓰고, 값은 말풍선과 표로도 볼 수 있게 한다."""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from .theme import Display

LEFT, RIGHT, TOP, BOTTOM = 44, 8, 22, 24


def scale(highest: float) -> tuple[float, int]:
    """(눈금 간격, 눈금 수). 눈금은 정수로만."""
    if highest <= 4:
        return 1, max(1, math.ceil(highest))
    raw = highest / 4
    power = 10 ** math.floor(math.log10(raw))
    step = max(1, next(m * power for m in (1, 2, 5, 10) if m * power >= raw))
    return step, math.ceil(highest / step)


class BarChart(QWidget):
    def __init__(self, display: Display, unit: str):
        super().__init__()
        self.display, self.unit = display, unit
        self.values: list[tuple[str, str, float]] = []  # (축 이름, 말풍선 이름, 값)
        self.setMinimumHeight(170)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    def show_values(self, values: list[tuple[str, str, float]]) -> None:
        self.values = values
        self.setAccessibleDescription(", ".join(f"{name} {value:g}{self.unit}" for _, name, value in values))
        self.update()

    def _slot(self) -> float:
        return (self.width() - LEFT - RIGHT) / max(1, len(self.values))

    def bar_at(self, x: float) -> int:
        i = int((x - LEFT) // self._slot())
        return i if 0 <= i < len(self.values) and x >= LEFT else -1

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            i = self.bar_at(event.pos().x())
            if i >= 0:
                _, name, value = self.values[i]
                QToolTip.showText(event.globalPos(), f"{name}: {value:g}{self.unit}", self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)

    def paintEvent(self, _event) -> None:
        c = self.display.colors
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = p.font()
        font.setPointSize(max(8, self.display.font_size - 2))
        p.setFont(font)
        highest = max((v for *_, v in self.values), default=0)
        bottom, height = self.height() - BOTTOM, self.height() - BOTTOM - TOP
        step, count = scale(highest) if highest else (1, 1)
        top_value = step * count
        for i in range(count + 1):
            y = bottom - height * i / count
            p.setPen(QPen(QColor(c.border), 1))
            p.drawLine(QPointF(LEFT, y), QPointF(self.width() - RIGHT, y))
            p.setPen(QColor(c.muted))
            p.drawText(QRectF(0, y - 9, LEFT - 6, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{step * i:g}")
        slot = self._slot()
        width = min(24.0, max(2.0, slot - max(2.0, slot * 0.3)))
        every = max(1, math.ceil(p.fontMetrics().horizontalAdvance("00/00") * 1.3 / slot))
        best = max(range(len(self.values)), key=lambda i: self.values[i][2]) if highest else -1
        for i, (name, _, value) in enumerate(self.values):
            x = LEFT + slot * (i + 0.5)
            if value > 0:
                h = max(2.0, height * value / top_value)
                r = min(4.0, width / 2, h)
                path = QPainterPath(QPointF(x - width / 2, bottom))
                path.lineTo(x - width / 2, bottom - h + r)
                path.quadTo(x - width / 2, bottom - h, x - width / 2 + r, bottom - h)
                path.lineTo(x + width / 2 - r, bottom - h)
                path.quadTo(x + width / 2, bottom - h, x + width / 2, bottom - h + r)
                path.lineTo(x + width / 2, bottom)
                p.fillPath(path, QColor(c.accent))
                if i == best or i == len(self.values) - 1 and value < highest * 0.85:
                    p.setPen(QColor(c.text))
                    p.drawText(QRectF(x - 40, bottom - h - 19, 80, 17), Qt.AlignmentFlag.AlignCenter, f"{value:g}")
            if (len(self.values) - 1 - i) % every == 0:
                p.setPen(QColor(c.muted))
                p.drawText(QRectF(x - 40, bottom + 4, 80, 18), Qt.AlignmentFlag.AlignCenter, name)
        p.end()
