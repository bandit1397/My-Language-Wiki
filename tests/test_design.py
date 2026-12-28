"""색의 명암비, 메뉴 묶음, 목록 모양, 창 크기."""
import dataclasses

import pytest
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QCheckBox, QPushButton

from mlw.ui import icons, rows, theme
from mlw.ui import main_window as mw
from test_ui import dispose, page, qapp, window  # noqa: F401


def contrast(a: str, b: str) -> float:
    def light(color):
        parts = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in QColor(color).getRgbF()[:3]]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("c", [theme.LIGHT, theme.DARK], ids=["light", "dark"])
def test_text_is_readable_on_every_background(c):
    pairs = [(ink, paper) for ink in (c.text, c.muted) for paper in (c.window, c.surface, c.selected, c.hover)]
    pairs += [(c.accent, c.window), (c.accent, c.surface), (c.good, c.surface), (c.fill_text, c.fill), (c.fill_text, c.fill_hover),
              (c.text, c.notice), (c.text, c.progress), (c.badge_text, c.badge),
              (c.side_text, c.sidebar), (c.side_text, c.side_hover), (c.side_muted, c.sidebar), *c.languages.values()]
    pairs += [(ink, c.surface) for ink, _ in c.languages.values()]
    assert [(p, round(contrast(*p), 2)) for p in pairs if contrast(*p) < 4.5] == []
    assert all(QColor(v).isValid() for v in dataclasses.asdict(c).values() if isinstance(v, str))


def test_every_menu_has_an_icon_and_groups_stay_in_place():
    assert all(name in icons.PATHS for name in mw.MENU)
    assert [mw.MENU[i] for i in mw.GROUPS] == ["통합사전", "독해 학습", "나의 지식 Wiki", "학습 통계"]
    for name in icons.PATHS:
        assert icons._renderer(name, "#000000").isValid(), name
    assert all((theme.ICONS / f"{n}.svg").is_file() for n in ("down", "up", "check"))


def test_language_names_become_tags():
    names = theme.LIGHT.languages
    assert rows.split_language("중국어 · 공부", names) == ("중국어", "공부")
    assert rows.split_language("영어 초급 · ~하고 있다", names) == ("영어", "초급 · ~하고 있다")
    assert rows.split_language("독해 지문 · 일본어", names) == ("일본어", "독해 지문")
    assert rows.split_language("단어 · 2026-01-01", names) == ("", "단어 · 2026-01-01")


def test_buttons_are_not_cut_off(window, qapp):  # noqa: F811
    for size in ("11", "13"):
        window.change_setting("font_size", size)
        window.resize(max(900, window.centralWidget().minimumSizeHint().width()), 600)  # _fit 이 정하는 가장 좁은 폭
        for name in mw.MENU:
            window.go(name)
            qapp.processEvents()
            for w in page(window).findChildren(QPushButton) + page(window).findChildren(QCheckBox):
                if w.isVisible() and w.text():
                    assert w.width() >= w.sizeHint().width() - 1, (size, name, w.text(), w.width(), w.sizeHint().width())


def test_due_count_shows_on_the_menu(window, db):  # noqa: F811
    window.search_for("apple")
    window.dictionary.vocab_button.click()
    item = window.menu.item(mw.MENU.index("복습 및 시험"))
    assert not item.data(rows.BADGE)
    db.reviews.record(db.vocabulary()[0]["id"], "meaning", 1)
    window.go("홈")
    assert item.data(rows.BADGE) == str(len(db.reviews.due()) or "")


def test_window_size_is_remembered(qapp, db, words, window):  # noqa: F811
    window.resize(790, 640)
    wanted = window.size()
    window.close()
    again = mw.MainWindow(db, words)
    assert again.size() == wanted
    db.set_setting("window_size", "99999xabc")  # 저장 값이 이상해도 화면 안에 든다
    again.close()
    third = mw.MainWindow(db, words)
    assert third.width() <= third.screen().availableGeometry().width()
    third.close()
    dispose(again), dispose(third)
