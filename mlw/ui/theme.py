"""색상·글꼴·스타일시트."""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QTextBrowser, QWidget

from . import icons

# Windows 10/11 에 기본 포함된 글꼴을 언어별로 우선 지정한다 (한자 자형 차이 때문)
FONTS = {
    "ko": ["Malgun Gothic", "Segoe UI"],
    "en": ["Segoe UI", "Malgun Gothic"],
    "ja": ["Yu Gothic UI", "Meiryo", "MS Gothic", "Malgun Gothic"],
    "zh": ["Microsoft YaHei UI", "Microsoft YaHei", "SimSun", "Malgun Gothic"],
}


ICONS = Path(__file__).resolve().parent.parent / "data" / "icons"


@dataclass(frozen=True)
class Colors:
    window: str
    surface: str
    border: str
    text: str
    muted: str
    accent: str  # 링크, 강조하는 글자, 그래프
    fill: str  # 중요한 버튼의 바탕
    fill_hover: str
    fill_text: str
    selected: str
    hover: str
    good: str
    notice: str
    progress: str  # 글자가 위에 놓이는 막대
    scroll: str
    sidebar: str
    side_text: str
    side_muted: str
    side_hover: str
    badge: str
    badge_text: str
    languages: dict[str, tuple[str, str]]  # 언어 이름: (글자, 바탕)


# 글자와 바탕의 명암비는 모두 4.5:1 이상이다 (tests/test_design.py)
LIGHT = Colors(
    window="#f3f5fa", surface="#ffffff", border="#d9dfeb", text="#1a2233", muted="#56627a",
    accent="#2a56c6", fill="#2a56c6", fill_hover="#2147a8", fill_text="#ffffff", selected="#e2eafc", hover="#f0f3fa",
    good="#17744a", notice="#fff1d6", progress="#a9c2f8", scroll="#b9c3d6", sidebar="#1a2440", side_text="#d0d8ea", side_muted="#8f9dbe", side_hover="#2a375c",
    badge="#ffc15e", badge_text="#2b1c00",
    languages={"영어": ("#0a6475", "#dcf2f5"), "일본어": ("#a92650", "#fce6ed"), "중국어": ("#8f4205", "#fdeed8"),
               "한국어": ("#5140a8", "#ebe8fb")})
DARK = Colors(
    window="#12161f", surface="#1b212d", border="#343e51", text="#e7ebf3", muted="#a6b1c5",
    accent="#8fb3ff", fill="#345bc4", fill_hover="#2c4fb0", fill_text="#ffffff", selected="#2a3a5e", hover="#242c3b",
    good="#6fcf9a", notice="#40331a", progress="#2f52ab", scroll="#46526a", sidebar="#0d111a", side_text="#c3ccde", side_muted="#8491ad", side_hover="#1e2636",
    badge="#ffc15e", badge_text="#2b1c00",
    languages={"영어": ("#7fdbe9", "#17363d"), "일본어": ("#ffa3bd", "#45202e"), "중국어": ("#ffc67a", "#43301a"),
               "한국어": ("#c0b5ff", "#2f2a52")})


@dataclass
class Display:
    """화면 표시 설정. 저장 값이 잘못되어도 안전한 범위로 맞춘다."""
    dark: bool = False
    font_size: int = 11
    cjk_size: int = 28
    show_reading: bool = True
    show_translation: bool = True

    @classmethod
    def from_settings(cls, s: dict[str, str]) -> "Display":
        return cls(
            s.get("theme") == "dark",
            clamp(s.get("font_size"), 9, 20, 11),
            clamp(s.get("cjk_size"), 16, 72, 28),
            s.get("show_reading", "1") == "1",
            s.get("show_translation", "1") == "1",
        )

    @property
    def colors(self) -> Colors:
        return DARK if self.dark else LIGHT


def clamp(value: str | None, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def span(text: str, lang: str = "ko", size: int | None = None, color: str = "", bold: bool = False) -> str:
    """사용자·사전 문자열을 항상 이스케이프해서 HTML 로 만든다."""
    families = ",".join(f"'{f}'" for f in FONTS.get(lang, FONTS["ko"]))
    style = f"font-family:{families};"
    if size:
        style += f"font-size:{size}pt;"
    if color:
        style += f"color:{color};"
    if bold:
        style += "font-weight:600;"
    return f'<span style="{style}">{escape(text)}</span>'


def apply(app: QApplication, d: Display) -> None:
    c = d.colors
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark if d.dark else Qt.ColorScheme.Light)
    font = QFont()
    font.setFamilies(FONTS["ko"] + FONTS["ja"][:1] + FONTS["zh"][:1])
    font.setPointSize(d.font_size)
    app.setFont(font)
    p = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, c.window), (QPalette.ColorRole.WindowText, c.text),
        (QPalette.ColorRole.Base, c.surface), (QPalette.ColorRole.AlternateBase, c.window),
        (QPalette.ColorRole.Text, c.text), (QPalette.ColorRole.Button, c.surface),
        (QPalette.ColorRole.ButtonText, c.text), (QPalette.ColorRole.Highlight, c.selected),
        (QPalette.ColorRole.HighlightedText, c.text), (QPalette.ColorRole.PlaceholderText, c.muted),
        (QPalette.ColorRole.ToolTipBase, c.surface), (QPalette.ColorRole.ToolTipText, c.text),
        (QPalette.ColorRole.Link, c.accent),
    ):
        p.setColor(role, QColor(color))
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(c.muted))
    app.setPalette(p)
    down, up, check = ((ICONS / f"{n}.svg").as_posix() for n in ("down", "up", "check"))
    app.setWindowIcon(icons.app_icon())
    app.setStyleSheet(f"""
        * {{ font-size: {d.font_size}pt; }}
        QToolTip {{ background: {c.surface}; color: {c.text}; border: 1px solid {c.border}; padding: 5px 8px; }}
        #sidebar {{ background: {c.sidebar}; border: none; border-radius: 0; padding: 8px; outline: 0; }}
        #topbar {{ background: {c.surface}; border-bottom: 1px solid {c.border}; }}
        #brand {{ font-size: {d.font_size + 1}pt; font-weight: 700; }}
        #title {{ font-size: {d.font_size + 8}pt; font-weight: 700; }}
        #number {{ font-size: {d.font_size + 9}pt; font-weight: 700; color: {c.accent}; }}
        #section {{ font-size: {d.font_size + 1}pt; font-weight: 700; }}
        #muted {{ color: {c.muted}; }}
        #warning {{ background: {c.notice}; border-radius: 8px; padding: 10px 14px; }}
        #hero {{ border-radius: 12px; background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1b2b63, stop:1 #2f62dc); }}
        #hero QLabel {{ color: #ffffff; background: transparent; }}
        #heroTitle {{ font-size: {d.font_size + 9}pt; font-weight: 700; }}
        #hero QPushButton {{ background: #ffffff; color: #1f3f96; border: 2px solid #ffffff; font-weight: 700; padding: 9px 18px; }}
        #hero QPushButton:hover, #hero QPushButton:focus {{ background: #e2eafc; border-color: #ffc15e; }}
        #side {{ background: {c.surface}; border: none; border-left: 1px solid {c.border}; border-radius: 0; padding: 12px; }}
        QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
            background: {c.surface}; border: 1px solid {c.border}; border-radius: 7px; padding: 6px 10px;
            selection-background-color: {c.fill}; selection-color: {c.fill_text}; }}
        QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
            border: 2px solid {c.accent}; padding: 5px 9px; }}
        QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {c.muted}; background: {c.window}; }}
        #search {{ background: {c.window}; padding: 8px 10px; }}
        #search:focus {{ background: {c.surface}; padding: 7px 9px; }}
        QComboBox {{ padding-right: 12px; }}
        QComboBox:focus {{ padding-right: 11px; }}
        QComboBox:hover, QSpinBox:hover {{ border-color: {c.accent}; }}
        QComboBox::drop-down {{ border: none; width: 26px; }}
        QComboBox::down-arrow {{ image: url("{down}"); width: 12px; height: 12px; }}
        QComboBox QAbstractItemView {{ background: {c.surface}; border: 1px solid {c.border}; outline: 0; padding: 4px;
            selection-background-color: {c.selected}; selection-color: {c.text}; }}
        QComboBox QAbstractItemView::item {{ min-height: 30px; padding: 0 8px; }}
        QSpinBox, QDoubleSpinBox {{ padding-right: 24px; }}
        QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ border: none; background: transparent; width: 22px; }}
        QAbstractSpinBox::up-button {{ subcontrol-position: top right; margin-top: 2px; }}
        QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; margin-bottom: 2px; }}
        QAbstractSpinBox::up-arrow {{ image: url("{up}"); width: 11px; height: 11px; }}
        QAbstractSpinBox::down-arrow {{ image: url("{down}"); width: 11px; height: 11px; }}
        QCheckBox, QRadioButton {{ spacing: 8px; padding: 3px 0; }}
        QCheckBox::indicator {{ width: 17px; height: 17px; border: 1px solid {c.muted}; border-radius: 5px; background: {c.surface}; }}
        QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border: 2px solid {c.accent}; width: 15px; height: 15px; }}
        QCheckBox::indicator:checked {{ background: {c.fill}; border-color: {c.fill}; image: url("{check}"); }}
        QCheckBox::indicator:disabled {{ border-color: {c.border}; }}
        QCheckBox:disabled {{ color: {c.muted}; }}
        QTextBrowser, QListWidget, QTableWidget, QGraphicsView {{
            background: {c.surface}; border: 1px solid {c.border}; border-radius: 9px; }}
        QTextBrowser {{ padding: 6px 12px; }}
        QListWidget {{ outline: 0; padding: 4px 0; }}
        QListWidget::item {{ padding: 6px 8px; }}
        QListWidget::item:selected {{ background: {c.selected}; color: {c.text}; }}
        QTableWidget {{ gridline-color: {c.border}; alternate-background-color: {c.hover}; outline: 0; }}
        QTableWidget::item {{ padding: 2px 6px; }}
        QTableWidget::item:selected {{ background: {c.selected}; color: {c.text}; }}
        QHeaderView, QTableCornerButton::section {{ background: transparent; border: none; }}
        QHeaderView::section {{ background: {c.window}; color: {c.muted}; border: none; border-bottom: 1px solid {c.border};
            padding: 8px 6px; font-weight: 600; }}
        QPushButton {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: 7px; padding: 7px 13px; }}
        QPushButton:hover {{ background: {c.hover}; border-color: {c.accent}; }}
        QPushButton:focus {{ border: 2px solid {c.accent}; padding: 6px 12px; }}
        QPushButton:pressed {{ background: {c.selected}; }}
        QPushButton:disabled {{ color: {c.muted}; background: {c.window}; border-color: {c.border}; }}
        QPushButton#primary {{ background: {c.fill}; color: {c.fill_text}; border-color: {c.fill}; font-weight: 600; }}
        QPushButton#primary:hover, QPushButton#primary:pressed {{ background: {c.fill_hover}; border-color: {c.fill_hover}; }}
        QPushButton#primary:focus {{ border: 2px solid {c.text}; }}
        QPushButton#primary:disabled {{ background: {c.border}; color: {c.muted}; border-color: {c.border}; }}
        QPushButton#flat {{ border: 2px solid transparent; background: transparent; padding: 6px 8px; }}
        QPushButton#flat:hover {{ background: {c.hover}; }}
        QPushButton#flat:focus {{ border-color: {c.accent}; }}
        QPushButton#tile {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: 10px; padding: 0; }}
        QPushButton#tile:hover {{ background: {c.hover}; border-color: {c.accent}; }}
        QPushButton#tile:focus {{ border: 2px solid {c.accent}; }}
        QFrame#card {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: 10px; }}
        QTabWidget::pane {{ border: none; border-top: 1px solid {c.border}; }}
        QTabWidget::tab-bar {{ left: 2px; }}
        QTabBar::tab {{ background: transparent; color: {c.muted}; border: none; border-bottom: 3px solid transparent; padding: 8px 14px 6px 14px; }}
        QTabBar::tab:hover {{ color: {c.text}; }}
        QTabBar::tab:selected {{ color: {c.accent}; border-bottom-color: {c.accent}; font-weight: 700; }}
        QTabBar::tab:focus {{ background: {c.hover}; }}
        QProgressBar {{ background: {c.selected}; border: none; border-radius: 6px; text-align: center; color: {c.text}; }}
        QProgressBar::chunk {{ background: {c.progress}; border-radius: 6px; }}
        QScrollBar {{ background: transparent; border: none; }}
        QScrollBar:vertical {{ width: 13px; }}
        QScrollBar:horizontal {{ height: 13px; }}
        QScrollBar::handle {{ background: {c.scroll}; border-radius: 4px; margin: 2px 3px; }}
        QScrollBar::handle:horizontal {{ margin: 3px 2px; min-width: 36px; }}
        QScrollBar::handle:vertical {{ min-height: 36px; }}
        QScrollBar::handle:hover {{ background: {c.muted}; }}
        QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; width: 0; height: 0; }}
        QStatusBar {{ background: {c.surface}; color: {c.muted}; border-top: 1px solid {c.border}; }}
        QStatusBar::item {{ border: none; }}
        #plain {{ background: transparent; }}
        QSplitter::handle {{ background: transparent; }}
    """)


def style_documents(root: QWidget, d: Display) -> None:
    """글을 보여 주는 칸의 제목 색과 줄 간격. 내용을 넣기 전에 정해야 한다."""
    c = d.colors
    for w in root.findChildren(QTextBrowser):
        w.document().setDefaultStyleSheet(
            f"h2 {{ color: {c.text}; margin-top: 10px; }} h3 {{ color: {c.accent}; margin-top: 18px; margin-bottom: 6px; }}"
            f"h4 {{ color: {c.accent}; margin-top: 14px; margin-bottom: 4px; }} a {{ color: {c.accent}; }}"
            "p { line-height: 135%; margin-top: 6px; margin-bottom: 6px; } li { line-height: 135%; margin-bottom: 5px; }")
