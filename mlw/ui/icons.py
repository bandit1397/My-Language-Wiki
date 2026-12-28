"""직접 그린 선 아이콘. 색을 바꿔 가며 쓰므로 파일이 아니라 코드로 둔다."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PATHS = {
    "홈": "M4 11l8-7 8 7M6 9.5V20h12V9.5M10 20v-6h4v6",
    "통합사전": "M12 6.5C10 5 7 4.5 3.5 5v13.5c3.5-.5 6.5 0 8.5 1.5 2-1.5 5-2 8.5-1.5V5C17 4.5 14 5 12 6.5zM12 6.5V20",
    "문장 분석": "M4 6h16M4 11h7M4 16h5M20.5 20.5l-2.8-2.8M18.5 15a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0z",
    "문법 백과사전": "M9 6h11M9 12h11M9 18h11M4 6h1M4 12h1M4 18h1",
    "한자사전": "M4 4h16v16H4zM12 7v10M7.5 10h9M12 10c-1 3-2.5 4.5-4.5 5.5M12 10c1 3 2.5 4.5 4.5 5.5",
    "독해 학습": "M6 3h8l5 5v13H6zM14 3v5h5M9 13h7M9 17h7",
    "듣기 학습": "M4 15v-3a8 8 0 0 1 16 0v3M4 14h3.5v6H5.5A1.5 1.5 0 0 1 4 18.5zM20 14h-3.5v6h2a1.5 1.5 0 0 0 1.5-1.5z",
    "말하기 학습": "M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM6 11a6 6 0 0 0 12 0M12 17v4M9 21h6",
    "작문 첨삭": "M4 20l1-4.5L16 4.5 19.5 8 8.5 19zM13.5 7L17 10.5",
    "개인 단어장": "M7 4h10v16l-5-4-5 4z",
    "복습 및 시험": "M20 12a8 8 0 1 1-2.5-5.8M20 3.5V8h-4.5M8.5 12l2.5 2.5 4.5-4.5",
    "AI 개인 선생님": "M4 5h16v11h-9l-4 4v-4H4zM8 9h8M8 12.5h5",
    "나의 지식 Wiki": "M5 4h14v16H5zM9 4v16M12 9h4M12 13h4",
    "자료 등록": "M3 6h6l2 2h10v11H3zM12 11v5M9.5 13.5h5",
    "지식 그래프": "M8.5 12a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM20.5 6a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM20.5 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM8.3 11l7.4-3.9M8.3 13l7.4 3.9",
    "학습 통계": "M5 20v-8M12 20V5M19 20v-5M3 20h18",
    "환경설정": "M4 7h9M18 7h2M4 17h2M11 17h9M18 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM11 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z",
    "보안 및 백업": "M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6zM9 12l2 2 4-4",
    "search": "M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0zM20.5 20.5l-5-5",
    "panel": "M4 5h16v14H4zM14.5 5v14",
    "moon": "M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z",
    "sun": "M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0zM12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6L7 7M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4",
    "help": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .8-1 1.7M12 16.8v.1",
}
APP = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
       '<stop offset="0" stop-color="#3b6fe6"/><stop offset="1" stop-color="#1b2b63"/></linearGradient></defs>'
       '<rect x="2" y="2" width="60" height="60" rx="15" fill="url(#g)"/>'
       '<path d="M32 28c-5-4-12-5-20-4v23c8-1 15 0 20 4 5-4 12-5 20-4V24c-8-1-15 0-20 4z" fill="#fff"/>'
       '<path d="M32 28v23" stroke="#1b2b63" stroke-width="2.5"/>'
       '<circle cx="20" cy="14" r="4" fill="#5fd0e0"/><circle cx="32" cy="14" r="4" fill="#ff8fb0"/><circle cx="44" cy="14" r="4" fill="#ffc15e"/></svg>')


def _svg(name: str, color: str) -> bytes:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
            f'stroke-linecap="round" stroke-linejoin="round"><path d="{PATHS[name]}"/></svg>').encode()


@lru_cache(maxsize=256)
def _renderer(name: str, color: str) -> QSvgRenderer:
    return QSvgRenderer(QByteArray(_svg(name, color)))


def paint(p: QPainter, name: str, color: str, rect: QRectF) -> None:
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _renderer(name, color).render(p, rect)


def _pixmap(renderer: QSvgRenderer, size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    renderer.render(p, QRectF(0, 0, size, size))
    p.end()
    return pixmap


def icon(name: str, color: str) -> QIcon:
    out = QIcon()
    for size in (20, 30, 40):  # 화면 배율 100%, 150%, 200%
        out.addPixmap(_pixmap(_renderer(name, color), size))
    return out


def app_icon() -> QIcon:
    out, renderer = QIcon(), QSvgRenderer(QByteArray(APP.encode()))
    for size in (16, 24, 32, 48, 64, 128, 256):
        out.addPixmap(_pixmap(renderer, size))
    return out
