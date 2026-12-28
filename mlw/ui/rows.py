"""목록과 왼쪽 메뉴의 줄을 그린다. 글자와 줄 번호는 그대로 두고 모양만 바꾼다."""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QListWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QWidget

from . import icons
from .theme import Display

BADGE = Qt.ItemDataRole.UserRole + 7  # 메뉴 오른쪽에 보일 숫자
_ON = QStyle.StateFlag.State_Selected
_HOVER = QStyle.StateFlag.State_MouseOver


def _small(font: QFont, step: float = 1) -> QFont:
    out = QFont(font)
    out.setPointSizeF(max(8.0, font.pointSizeF() - step))
    return out


def _bold(font: QFont) -> QFont:
    out = QFont(font)
    out.setWeight(QFont.Weight.DemiBold)
    return out


def split_language(line: str, names) -> tuple[str, str]:
    """'중국어 · 공부' → ('중국어', '공부'). 언어 이름이 없으면 ('', 원래 글)."""
    parts = line.split(" · ")
    for i, part in enumerate(parts):
        first, _, rest = part.partition(" ")
        if first in names:
            parts[i] = rest
            return first, " · ".join(x for x in parts if x)
    return "", line


class RowDelegate(QStyledItemDelegate):
    """첫 줄은 굵게, 둘째 줄은 흐리게, 언어 이름은 색 꼬리표로 보인다."""

    def __init__(self, display: Display, parent):
        super().__init__(parent)
        self.display = display

    def _option(self, option, index) -> tuple[QStyleOptionViewItem, list[str]]:
        o = QStyleOptionViewItem(option)
        self.initStyleOption(o, index)
        return o, str(index.data() or "").split("\n")

    def sizeHint(self, option, index) -> QSize:
        o, lines = self._option(option, index)
        height = QFontMetrics(o.font).height()
        if not index.flags() & Qt.ItemFlag.ItemIsEnabled:  # 안내 글은 줄을 바꿔 모두 보인다
            width = max(80, o.widget.viewport().width() - 28 if o.widget else 200)
            box = QFontMetrics(o.font).boundingRect(QRect(0, 0, width, 2000), Qt.TextFlag.TextWordWrap, "\n".join(lines))
            return QSize(80, box.height() + 24)
        return QSize(80, height + 16 + (len(lines) - 1) * (QFontMetrics(_small(o.font)).height() + 5))

    def paint(self, p: QPainter, option, index) -> None:
        o, lines = self._option(option, index)
        c = self.display.colors
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = o.rect.adjusted(4, 1, -4, -1)
        text = area.adjusted(10, 7, -8, -7)
        if not index.flags() & Qt.ItemFlag.ItemIsEnabled:
            p.setFont(o.font)
            p.setPen(QColor(c.muted))
            p.drawText(text, Qt.TextFlag.TextWordWrap, "\n".join(lines))
            p.restore()
            return
        if o.state & (_ON | _HOVER):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.selected if o.state & _ON else c.hover))
            p.drawRoundedRect(area, 7, 7)
            if o.state & _ON:
                p.setBrush(QColor(c.accent))
                p.drawRoundedRect(QRectF(area.left(), area.top() + 7, 3, area.height() - 14), 1.5, 1.5)
        font = _bold(o.font) if len(lines) > 1 else o.font
        y = text.top()
        for i, line in enumerate(lines):
            x, metrics = text.left(), QFontMetrics(font)
            if i:
                name, line = split_language(line, c.languages)
                if name:
                    x += self._tag(p, name, x, y, _small(o.font, 2), metrics.height()) + 7
            p.setFont(font)
            p.setPen(QColor(c.muted if i else c.text))
            width = text.right() - x
            p.drawText(QRect(x, y, width, metrics.height()), Qt.AlignmentFlag.AlignVCenter,
                       metrics.elidedText(line, Qt.TextElideMode.ElideRight, width))
            y += metrics.height() + 5
            font = _small(o.font)
        p.restore()

    def _tag(self, p: QPainter, name: str, x: int, y: int, font: QFont, height: int) -> int:
        ink, paper = self.display.colors.languages[name]
        width = QFontMetrics(font).horizontalAdvance(name) + 12
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(paper))
        p.drawRoundedRect(x, y, width, height, 5, 5)
        p.setFont(font)
        p.setPen(QColor(ink))
        p.drawText(QRect(x, y, width, height), Qt.AlignmentFlag.AlignCenter, name)
        return width


class MenuDelegate(QStyledItemDelegate):
    """아이콘과 묶음 이름이 있는 메뉴. groups 는 {줄 번호: 그 위에 쓸 이름}."""

    def __init__(self, display: Display, groups: dict[int, str], parent):
        super().__init__(parent)
        self.display, self.groups = display, groups

    def _heading(self, option) -> int:
        return QFontMetrics(_small(option.font, 2)).height() + 13

    def sizeHint(self, option, index) -> QSize:
        return QSize(80, QFontMetrics(option.font).height() + 13 + (self._heading(option) if index.row() in self.groups else 0))

    def paint(self, p: QPainter, option, index) -> None:
        o = QStyleOptionViewItem(option)
        self.initStyleOption(o, index)
        c, area = self.display.colors, QRect(o.rect)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if index.row() in self.groups:
            top = self._heading(o)
            p.setFont(_small(o.font, 2))
            p.setPen(QColor(c.side_muted))
            p.drawText(area.adjusted(12, 8, 0, 0), Qt.AlignmentFlag.AlignTop, self.groups[index.row()])
            area.setTop(area.top() + top)
        area.adjust(0, 1, 0, -1)
        on = bool(o.state & _ON)
        if on or o.state & _HOVER:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.fill if on else c.side_hover))
            p.drawRoundedRect(area, 7, 7)
        color = c.fill_text if on else c.side_text
        icons.paint(p, index.data(), color, QRectF(area.left() + 11, area.center().y() - 8.5, 18, 18))
        text = area.adjusted(39, 0, -8, 0)
        if badge := index.data(BADGE):
            font = _bold(_small(o.font, 2))
            width = max(22, QFontMetrics(font).horizontalAdvance(badge) + 12)
            spot = QRect(area.right() - width - 7, area.center().y() - 9, width, 19)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.badge))
            p.drawRoundedRect(spot, 9, 9)
            p.setFont(font)
            p.setPen(QColor(c.badge_text))
            p.drawText(spot, Qt.AlignmentFlag.AlignCenter, badge)
            text.setRight(spot.left() - 4)
        p.setFont(_bold(o.font) if on else o.font)
        p.setPen(QColor(color))
        p.drawText(text, Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(index.data(), Qt.TextElideMode.ElideRight, text.width()))
        p.restore()


def dress(root: QWidget, display: Display, menu: QListWidget) -> None:
    """root 안의 모든 목록에 같은 모양을 쓴다. 긴 문장을 줄 바꿔 보이는 목록은 그대로 둔다."""
    for w in root.findChildren(QListWidget):
        if w is not menu and not w.wordWrap():
            w.setItemDelegate(RowDelegate(display, w))
            w.setMouseTracking(True)
            w.setResizeMode(QListWidget.ResizeMode.Adjust)
