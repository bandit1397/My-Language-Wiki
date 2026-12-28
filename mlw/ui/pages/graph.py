from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QComboBox, QGraphicsEllipseItem, QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView,
                               QHBoxLayout, QVBoxLayout, QWidget)

from ...wiki.text import CATEGORIES
from ..common import button, label
from ..theme import FONTS, Display

MAX_NODES = 300
# 분류별 (밝은 모드, 다크 모드) 색. 이름은 범례에 함께 적는다
COLORS = {"vocabulary": ("#2f6fb7", "#7fb0ee"), "hanja": ("#b5452f", "#ee9a86"), "grammar": ("#7a4fa3", "#c3a0e6"),
          "reading": ("#2f7d4f", "#80cc9f"), "english": ("#a86a00", "#e6b866"), "japanese": ("#a33d74", "#e99ac2"),
          "chinese": ("#0f7c85", "#74cdd4"), "knowledge": ("#5a6675", "#b4bcc8")}


def layout(count: int, edges: list[tuple[int, int]], steps: int = 0):
    """힘 기반 배치. 이어진 점은 당기고 모든 점은 서로 민다. 같은 자료는 늘 같은 모양이 된다."""
    import numpy as np
    steps = steps or (60 if count > 150 else 120)
    rng = np.random.default_rng(7)
    pos = rng.uniform(-1, 1, (count, 2)) * max(1.0, count ** 0.5)
    pairs = np.array(edges, int).reshape(-1, 2)
    for step in range(steps):
        delta = pos[:, None] - pos[None]
        distance = np.maximum((delta ** 2).sum(-1), 0.01)
        force = (delta / distance[..., None]).sum(1) * 1.2 - pos * 0.14
        if len(pairs):
            pull = (pos[pairs[:, 1]] - pos[pairs[:, 0]]) * 0.35
            np.add.at(force, pairs[:, 0], pull)
            np.add.at(force, pairs[:, 1], -pull)
        size = np.maximum(np.linalg.norm(force, axis=1, keepdims=True), 1e-6)
        pos += force / size * np.minimum(size, 1.5 * (1 - step / steps) + 0.02)
    return pos


class _Node(QGraphicsEllipseItem):
    def __init__(self, page: dict, radius: float, page_widget):
        super().__init__(-radius, -radius, radius * 2, radius * 2)
        self.page, self.widget = page, page_widget
        self.setFlag(self.GraphicsItemFlag.ItemIgnoresTransformations)  # 확대해도 점과 글자 크기는 그대로
        self.setZValue(1)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"{page['title']} · {CATEGORIES.get(page['category'], '')}\n누르면 이 문서를 중심으로, 두 번 누르면 문서를 엽니다.")

    def mousePressEvent(self, event) -> None:
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self.widget.focus_later(self.page["id"])

    def mouseDoubleClickEvent(self, event) -> None:
        self.widget.open_page(self.page["id"])


class _View(QGraphicsView):
    zoomed = Signal()

    def wheelEvent(self, event) -> None:
        factor = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        if 0.05 < self.transform().m11() * factor < 6:
            self.scale(factor, factor)
            self.zoomed.emit()


class GraphPage(QWidget):
    page_requested = Signal(int)

    def __init__(self, db, display: Display):
        super().__init__()
        self.db, self.display = db, display
        self.center: int | None = None
        self._pending: int | None = None
        self.category = QComboBox()
        self.category.setMinimumHeight(32)
        self.category.addItem("모든 분류", "")
        for key, name in CATEGORIES.items():
            self.category.addItem(name, key)
        self.category.currentIndexChanged.connect(self.refresh)
        self.all_button = button("전체 보기", lambda: self.focus_on(None))
        self.status = label("", "muted")
        self.legend = label("", "muted")
        self.scene = QGraphicsScene(self)
        self.view = _View(self.scene)
        self.view.zoomed.connect(self._labels)
        self.names: list[QGraphicsSimpleTextItem] = []
        self.view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.view.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.view.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        bar = QHBoxLayout()
        bar.addWidget(self.category)
        bar.addWidget(self.all_button)
        bar.addWidget(self.status, 1)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 20)
        box.addWidget(label("지식 그래프", "title"))
        box.addLayout(bar)
        box.addWidget(self.legend)
        box.addWidget(self.view, 1)

    def focus_later(self, page_id: int) -> None:
        """두 번 누르기와 구분하려고 잠시 기다린다. 처리 중인 점을 지우지 않기 위해서이기도 하다."""
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        self._pending = page_id
        QTimer.singleShot(QApplication.doubleClickInterval(), self, self._focus_pending)

    def _focus_pending(self) -> None:
        if self._pending is not None:
            self.focus_on(self._pending)

    def open_page(self, page_id: int) -> None:
        self._pending = None
        self.page_requested.emit(page_id)

    def focus_on(self, page_id: int | None) -> None:
        self._pending = None
        self.center = page_id
        self.refresh()

    def _choose(self) -> tuple[list[dict], list[tuple[int, int]], int]:
        nodes, edges = self.db.wiki.graph()
        wanted = self.category.currentData()
        by_id = {n["id"]: n for n in nodes}
        if self.center in by_id:  # 두 단계까지 이어진 문서
            near = {self.center}
            for _ in range(2):
                near |= {b if a in near else a for a, b in edges if a in near or b in near}
            nodes = [by_id[i] for i in near]
        else:
            self.center = None
        if wanted:
            nodes = [n for n in nodes if n["category"] == wanted or n["id"] == self.center]
        degree: dict[int, int] = {}
        for a, b in edges:
            degree[a] = degree.get(a, 0) + 1
            degree[b] = degree.get(b, 0) + 1
        total = len(nodes)
        nodes.sort(key=lambda n: (n["id"] != self.center, -degree.get(n["id"], 0), n["id"]))
        nodes = [{**n, "degree": degree.get(n["id"], 0)} for n in nodes[:MAX_NODES]]
        shown = {n["id"] for n in nodes}
        return nodes, [e for e in edges if e[0] in shown and e[1] in shown], total

    def refresh(self) -> None:
        nodes, edges, total = self._choose()
        self.names = []
        self.scene.clear()
        self.all_button.setEnabled(self.center is not None)
        c, dark = self.display.colors, int(self.display.dark)
        self.view.setBackgroundBrush(QColor(c.surface))
        used = {n["category"] for n in nodes}
        self.legend.setText("&nbsp;&nbsp;".join(f'<span style="color:{COLORS[k][dark]};">●</span> {v}'
                                               for k, v in CATEGORIES.items() if k in used))
        if not nodes:
            self.status.setText("보여 줄 문서가 없습니다. '나의 지식 Wiki'에서 문서를 만들고 [[문서 제목]]으로 이으세요.")
            return
        text = f"문서 {len(nodes)}개, 연결 {len(edges)}개"
        if total > len(nodes):
            text += f" (전체 {total}개 중 연결이 많은 것)"
        self.status.setText(text + " · 마우스 휠로 확대, 끌어서 이동")
        order = {n["id"]: i for i, n in enumerate(nodes)}
        points = [QPointF(float(x) * 42, float(y) * 42) for x, y in
                  layout(len(nodes), [(order[a], order[b]) for a, b in edges])]
        pen = QPen(QColor(c.muted), 1)
        pen.setCosmetic(True)
        for a, b in edges:
            self.scene.addLine(points[order[a]].x(), points[order[a]].y(), points[order[b]].x(), points[order[b]].y(), pen)
        font = QFont()
        font.setFamilies(FONTS["ko"] + FONTS["ja"][:1] + FONTS["zh"][:1])
        for n, point in zip(nodes, points):
            radius = 6 + min(12.0, 2.2 * n["degree"] ** 0.5)
            node = _Node(n, radius, self)
            node.setBrush(QBrush(QColor(COLORS[n["category"]][dark])))
            node.setPen(QPen(QColor(c.text), 3) if n["id"] == self.center else QPen(Qt.PenStyle.NoPen))
            node.setPos(point)
            self.scene.addItem(node)
            name = QGraphicsSimpleTextItem(n["title"] if len(n["title"]) <= 16 else n["title"][:15] + "…", node)
            name.setFont(font)
            name.setBrush(QColor(c.text))
            name.setPos(-name.boundingRect().width() / 2, radius + 1)
            self.names.append(name)
        area = QPolygonF(points).boundingRect().adjusted(-60, -60, 60, 60)
        self.scene.setSceneRect(area)
        self.view.resetTransform()
        self.view.fitInView(area, Qt.AspectRatioMode.KeepAspectRatio)
        if self.view.transform().m11() > 1.3:
            self.view.resetTransform()
            self.view.scale(1.3, 1.3)
        self._labels()

    def _labels(self) -> None:
        """멀리서 볼 때는 연결이 많은 문서의 이름만 보여 글자가 겹치지 않게 한다."""
        zoom = self.view.transform().m11()
        for i, name in enumerate(self.names):
            name.setVisible(i < 40 * (1 + zoom) or zoom > 1.2)
