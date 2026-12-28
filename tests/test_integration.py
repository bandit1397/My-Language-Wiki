"""처음부터 끝까지 이어서 써 보는 시험, 자료가 많을 때, 사용 설명서. AI 는 없는 상태로 한다."""
import re
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog

import mlw.ui
from mlw.core import backup, paths, vault
from mlw.ui import main_window as mw
from mlw.ui import manual
from mlw.ui.pages import wiki as wiki_page
from test_security_ui import PASSWORD, cheap, dispose, qapp, run_main, wait, window  # noqa: F401


def test_a_whole_week_with_the_program(qapp, real, monkeypatch, tmp_path):  # noqa: F811
    """찾기 → 단어장 → 복습 → 문장 → 자료 → Wiki → 독해 → 내보내기 → 암호화 → 껐다 켜기 → 백업 → 복원."""
    target, out, seen = tmp_path / "b.mlwbackup", tmp_path / "vault", {}
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(out))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(target), ""))
    monkeypatch.setattr(wiki_page, "confirm", lambda *a: True)
    source = tmp_path / "공지.txt"
    source.write_text("The meeting was postponed until next Friday. Please bring the report.", encoding="utf-8")

    def summary(w) -> dict:
        counts = w.db.counts()
        counts["learned"] = len(w.db.reviews.words())
        counts["body"] = [p["body"] for x in w.db.documents.all() for p in w.db.documents.parts(x["id"])]
        return counts

    def first_day(w):
        for query, headword in (("사과", ""), ("postpone", "postpone"), ("食べました", "食べる"), ("xuexi", "学习")):
            w.search_for(query)
            assert w.dictionary.results.count(), query
            if headword:
                assert w.words.entry(w.dictionary.current)["headword"] == headword
                w.dictionary.vocab_button.click()
        assert w.db.counts()["vocabulary"] == 3
        w.go("복습 및 시험")
        w.review.start()
        for word in w.db.vocabulary():
            w.db.reviews.record(word["id"], "meaning", 3)
        w.go("문장 분석")
        w.sentence.open_text("本を読んでいます。")
        w._analyze()
        w._save()
        assert w.db.counts()["texts"] == 1
        w.library.add([str(source)])
        wait(lambda: w.library.current is None and not w.db.documents.remaining())
        w.go("나의 지식 Wiki")
        wait(lambda: w.db.counts()["wiki"] >= 4)
        w.reading.prepare_today()
        assert w.db.study.passages()
        w.wiki.export()
        assert len(list(out.rglob("*.md"))) >= 4
        for name in mw.MENU:
            w.go(name)
        seen.update(summary(w))
        w.security.encrypt()

    def second_day(w):
        now = summary(w)
        assert now == {**seen, "wiki": now["wiki"]} and now["wiki"] >= seen["wiki"]
        seen.update(now)
        w.search_for("學")  # 암호화한 뒤에도 사전이 된다
        assert w.dictionary.results.count()
        backup.create(target)
        for word in w.db.vocabulary():
            w.db.delete_vocabulary(word["id"])

    def third_day(w):
        assert summary(w)["vocabulary"] == 0
        w.security.restore()
        wait(lambda: not w.isVisible())

    def last_day(w):
        assert summary(w)["vocabulary"] == 3 and summary(w)["body"] == seen["body"]

    assert run_main(qapp, monkeypatch, [first_day, second_day], [PASSWORD])[0] == 0
    vault.current = None
    assert run_main(qapp, monkeypatch, [third_day, last_day], [PASSWORD] * 3)[0] == 0
    assert not paths.log_path().exists()  # 오류가 한 번도 기록되지 않았다
    assert b"postponed until" not in b"".join(p.read_bytes() for p in paths.data_dir().rglob("*") if p.is_file())


def test_three_thousand_words_do_not_freeze_the_screens(window):  # noqa: F811
    """단어장을 다시 열 때 칸마다 폭을 다시 재느라 1분 넘게 멈추던 문제."""
    with window.db.conn as c:
        c.executemany("INSERT INTO vocabulary(entry_key,language,headword,reading,meaning_ko,created_at) VALUES (?,'en',?,'','뜻','2026-01-01T00:00:00')",
                      [(f"x:{i}", f"word{i}") for i in range(3000)])
    window.wiki.auto.setChecked(False)
    for name in ("개인 단어장", "홈", "개인 단어장", "학습 통계", "복습 및 시험"):
        started = time.perf_counter()
        window.go(name)
        assert time.perf_counter() - started < 8, name  # 정상이면 1초 안팎. 느린 컴퓨터를 생각해 넉넉히 둔다
    assert window.vocabulary.table.rowCount() == 3000


def test_manual_opens_and_finds(window):  # noqa: F811
    QTest.keyClick(window, Qt.Key.Key_F1)
    window.open_manual()
    d = window.manual
    assert d.isVisible() and "복구 코드" in d.view.toPlainText()
    assert "**" not in d.view.toPlainText() and "|--" not in d.view.toPlainText()  # 서식이 풀리지 않았다
    d.box.setText("감시 폴더")
    for _ in range(3):  # 끝까지 가면 처음부터 다시 찾는다
        d.find()
        assert d.view.textCursor().selectedText() == "감시 폴더"


def test_manual_names_real_buttons_and_keys():
    text = manual.PATH.read_text(encoding="utf-8")
    code = "".join(p.read_text(encoding="utf-8") for p in Path(mlw.ui.__file__).parent.rglob("*.py"))
    named = re.findall(r"\[\*\*([^*]+)\*\*\]", text)
    assert len(named) > 20
    for name in named:
        assert f'button("{name}' in code or f'"{name}"' in code, name
    for name in re.findall(r"\| (F\d+|Ctrl\+[A-Z]) \|", text):
        assert f'("{name}"' in code, name
