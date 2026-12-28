"""색상·글꼴·스타일시트."""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

# Windows 10/11 에 기본 포함된 글꼴을 언어별로 우선 지정한다 (한자 자형 차이 때문)
FONTS = {
    "ko": ["Malgun Gothic", "Segoe UI"],
    "en": ["Segoe UI", "Malgun Gothic"],
    "ja": ["Yu Gothic UI", "Meiryo", "MS Gothic", "Malgun Gothic"],
    "zh": ["Microsoft YaHei UI", "Microsoft YaHei", "SimSun", "Malgun Gothic"],
}


@dataclass(frozen=True)
class Colors:
    window: str
    surface: str
    sidebar: str
    border: str
    text: str
    muted: str
    accent: str
    accent_text: str
    selected: str
    good: str


LIGHT = Colors("#f4f5f7", "#ffffff", "#e9ecf0", "#cfd5dd", "#1c2430", "#5a6675", "#1f5fa8", "#ffffff", "#d5e3f4", "#1c7a45")
DARK = Colors("#181b20", "#21252c", "#14171b", "#3a414c", "#e6e9ee", "#a0a9b6", "#6ea8ea", "#10151c", "#2c3f57", "#6cc793")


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
    app.setStyleSheet(f"""
        * {{ font-size: {d.font_size}pt; }}
        #sidebar {{ background: {c.sidebar}; border: none; border-right: 1px solid {c.border}; padding: 6px; outline: 0; }}
        #sidebar::item {{ padding: 5px 10px; border-radius: 5px; }}
        #sidebar::item:hover {{ background: {c.border}; }}
        #sidebar::item:selected {{ background: {c.accent}; color: {c.accent_text}; }}
        #topbar {{ background: {c.surface}; border-bottom: 1px solid {c.border}; }}
        #brand {{ font-weight: 700; color: {c.accent}; }}
        #title {{ font-size: {d.font_size + 7}pt; font-weight: 700; }}
        #section {{ font-weight: 600; }}
        #muted {{ color: {c.muted}; }}
        #warning {{ background: {c.selected}; border-radius: 5px; padding: 8px 12px; }}
        #side {{ background: {c.surface}; border: none; border-left: 1px solid {c.border}; padding: 8px; }}
        QLineEdit, QPlainTextEdit {{
            background: {c.surface}; border: 1px solid {c.border}; border-radius: 5px; padding: 5px 8px; }}
        QLineEdit:focus, QPlainTextEdit:focus {{ border: 1px solid {c.accent}; }}
        QTextBrowser, QListWidget, QTableWidget {{
            background: {c.surface}; border: 1px solid {c.border}; border-radius: 5px; }}
        QListWidget::item {{ padding: 5px; }}
        QTableWidget {{ gridline-color: {c.border}; }}
        QHeaderView::section {{ background: {c.window}; border: none; border-bottom: 1px solid {c.border}; padding: 6px; }}
        QPushButton {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: 5px; padding: 6px 14px; }}
        QPushButton:hover, QPushButton:focus {{ border-color: {c.accent}; }}
        QPushButton:disabled {{ color: {c.muted}; }}
        QPushButton#primary {{ background: {c.accent}; color: {c.accent_text}; border-color: {c.accent}; font-weight: 600; }}
        QPushButton#primary:disabled {{ background: {c.border}; color: {c.muted}; border-color: {c.border}; }}
        QPushButton#flat {{ border: none; background: transparent; }}
        QPushButton#flat:hover, QPushButton#flat:focus {{ color: {c.accent}; }}
        QFrame#card {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: 5px; }}
        #plain {{ background: transparent; }}
        QSplitter::handle {{ background: transparent; }}
    """)
