"""프로그램 시작점."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from .core import applog, netguard, paths


def self_test(report: Path) -> int:
    """설치된 컴퓨터에서 핵심 기능을 점검하고 결과를 파일로 남긴다. 사용자 자료는 건드리지 않는다."""
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    from .core.search import search
    from .db.database import Database
    from .db.dictionary import open_best
    from .nlp.analyzer import analyze
    from .ui import theme
    from .ui.main_window import MainWindow

    from .study import grammar as grammar_data, reading
    from .core.lowmemory import LowMemory
    lines, failed, skipped = [], False, False

    def check(name: str, action) -> None:
        nonlocal failed, skipped
        try:
            ok = bool(action())
            detail = ""
        except LowMemory:
            skipped = True
            lines.append(f"[건너뜀] {name}: 빈 메모리가 부족합니다. 다른 프로그램을 끄고 다시 점검하세요.")
            return
        except Exception as exc:  # 점검 항목 하나의 실패가 나머지를 막지 않게 한다
            ok, detail = False, f" ({applog.describe(exc)})"
        failed |= not ok
        lines.append(f"[{'정상' if ok else '실패'}] {name}{detail}")

    def blocked() -> bool:
        import socket
        try:
            with socket.socket() as s:
                s.settimeout(2)
                s.connect(("192.0.2.1", 80))
        except netguard.ExternalNetworkBlocked:
            return True
        return False

    app = QApplication.instance() or QApplication(sys.argv[:1])
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "test.db")
        words, notice = open_best()
        check(f"사전 파일 ({sum(words.counts().values()):,}개 표제어)", lambda: not notice and not words.is_sample)
        check("한자사전", lambda: "배울 학" in words.hanja("學")["hun"])
        for name, query, expected in (("영어", "apple", "apple"), ("일본어", "べんきょう", "勉強"),
                                      ("중국어 병음", "xuexi", "学习"), ("초성", "ㅎㄱ", ""), ("일본어 활용형", "食べました", "食べる")):
            check(f"검색: {name}", lambda q=query, x=expected: (h := search(words, q)) and x in h[0].headword)
        for name, lang, text, grammar in (
                ("일본어", "ja", "本を読んでいます。", "~ている"), ("중국어", "zh", "我把苹果吃完了。", "把자문"),
                ("영어", "en", "The report was approved yesterday.", "수동태")):
            check(f"문장 분석: {name}", lambda x=lang, t=text, g=grammar: g in [p.name for p in analyze(t, x, words).grammar])
        check("글자 인식 (네 언어)", _ocr_works)
        check("PDF 읽기", lambda: _pdf_works(Path(tmp)))
        check("뜻으로 찾기", _meaning_works)
        check("음성 만들기와 음성 인식 (세 언어)", _speech_works)
        check("음성 파일 읽기", lambda: _audio_works(Path(tmp)))
        check("문법 자료와 내장 지문", lambda: len(grammar_data.search("하면 할수록")) >= 3 and len(reading.builtin()) >= 12)
        check("복습 문제와 복습 일정", lambda: _review_works(words))
        check("단어장 등록·삭제", lambda: db.add_vocabulary(words.entry(1), "뜻") and (db.delete_vocabulary(1) or not db.vocabulary()))
        check("외부 네트워크 차단", blocked)
        families = set(QFontDatabase.families())
        for lang, name in (("ko", "한국어"), ("ja", "일본어"), ("zh", "중국어")):
            check(f"{name} 글꼴", lambda x=lang: families & set(theme.FONTS[x][:-1]))

        def window() -> bool:
            w = MainWindow(db, words)
            w.search_for("사과")
            count = w.dictionary.results.count()
            w.close()
            app.processEvents()
            return count >= 3
        check("화면 만들기", window)
        words.close()
        db.close()
    lines.append("결과: " + ("실패한 항목이 있습니다." if failed else "건너뛴 항목 말고는 정상" if skipped else "모든 항목 정상"))
    report.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    return 1 if failed else 0


def _ocr_works() -> bool:
    """시험 글자를 그려서 다시 읽는다."""
    from PIL import Image, ImageDraw, ImageFont

    from .ingest import ocr
    fonts = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts"
    page = Image.new("RGB", (900, 420), "white")
    draw = ImageDraw.Draw(page)
    lines = (("malgun.ttf", "회의는 금요일에 시작합니다"), ("segoeui.ttf", "The meeting was postponed"),
             ("YuGothM.ttc", "カタカナを読む練習"), ("msyh.ttc", "会议推迟到下星期五"))
    for i, (font, text) in enumerate(lines):
        draw.text((40, 30 + i * 95), text, fill="black", font=ImageFont.truetype(str(fonts / font), 36))
    read = ocr.recognize(page).replace(" ", "")
    ocr.unload()
    return all(text.replace(" ", "") in read for _, text in lines)


def _meaning_works() -> bool:
    from .wiki import semantic
    # 부품이 제대로 들어 있는지 보는 점검이다. 짧은 의역은 틀릴 수 있어 뚜렷한 번역문으로 확인한다
    texts = ["회의가 다음 주로 미뤄졌다.", "공원에서 매일 아침 달린다.", "날씨가 추우니 옷을 따뜻하게 입자."]
    queries = ["The meeting was postponed until next week.", "毎朝公園を走ります。", "It is cold, so wear warm clothes."]
    best = (semantic.embed(queries, query=True) @ semantic.embed(texts).T).argmax(1).tolist()
    semantic.unload()
    return best == [0, 1, 2]


def _review_works(words) -> bool:
    from .db.database import Database
    from .study import quiz
    db = Database(":memory:")
    for language, word in (("en", "postpone"), ("ja", "食べる"), ("zh", "学习")):
        e = words.entry(words.candidates(language, word)[0]["id"])
        db.add_vocabulary(e, words.meaning(e["id"]))
    saved = db.reviews.new()
    maker = quiz.Maker(words, saved, seed=1)
    made = all(maker.make(v, mode) for v in saved for mode in ("meaning", "word", "blank", "example"))
    db.reviews.record(saved[0]["id"], "flash", 4)
    works = made and db.reviews.schedule(saved[0]["id"])["stability"] > 1 and not db.reviews.due()
    db.close()
    return works


def _speech_works() -> bool:
    """문장을 소리로 만들고, 그 소리를 다시 글로 바꿔 원문과 비교한다."""
    from .speech import recognize, sound, voice
    from .speech.compare import compare
    texts = {"en": "The meeting was postponed until next week.", "ja": "会議は来週に延期されました。", "zh": "我们明天早上九点开会。"}
    audio = {k: sound.resample(voice.synthesize(v, k)[0], voice.RATE, recognize.RATE).astype("int16") for k, v in texts.items()}
    voice.unload()
    heard = {k: " ".join(s.text for s in recognize.transcribe(v, k)[1]) for k, v in audio.items()}
    recognize.unload()
    results = [compare(texts[k], heard[k], k, by_sound=True) for k in texts]
    return all(r.right >= r.total * 0.8 for r in results)


def _audio_works(folder: Path) -> bool:
    """Windows 의 미디어 기능으로 소리를 읽을 수 있는지. 재생 부품이 들어 있는지도 본다."""
    import numpy as np
    import sounddevice

    from .speech import decode, sound
    sound.save_wav(folder / "tone.wav", (np.sin(np.arange(44100) / 20) * 9000).astype(np.int16), 44100)
    sounddevice.query_hostapis()
    return abs(len(decode._media_foundation(folder / "tone.wav", lambda: False)) - decode.RATE) < 400


def _pdf_works(folder: Path) -> bool:
    from PIL import Image

    from .ingest.extract import parts
    Image.new("RGB", (300, 300), "white").save(folder / "test.pdf")
    return [p.text for p in parts(folder / "test.pdf", "pdf", lambda image: "인식한 글")] == ["인식한 글"]


def main() -> int:
    netguard.install()
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        report = Path(sys.argv[2])
        try:
            return self_test(report)
        except Exception as exc:  # DLL 누락 등으로 점검을 시작하지 못한 경우도 알린다
            report.write_text(f"결과: 점검을 시작하지 못했습니다. ({applog.describe(exc)})\n", encoding="utf-8-sig")
            return 1

    from PySide6.QtWidgets import QApplication, QMessageBox

    from .db.database import Database
    from .db.dictionary import open_best
    from .db.schema import NewerDatabaseError
    from .ui.main_window import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("My Language Wiki")
    app.setStyle("Fusion")

    def on_error(kind, exc, tb) -> None:
        if issubclass(kind, KeyboardInterrupt):
            return
        applog.log_exception(exc)
        QMessageBox.warning(None, "오류", f"작업 중 오류가 발생했습니다.\n오류 기록: {paths.log_path()}")

    sys.excepthook = on_error
    try:
        paths.ensure_dirs()
        db = Database(paths.database_path())
    except NewerDatabaseError:
        QMessageBox.critical(None, "시작할 수 없음",
                             "자료가 더 새로운 버전의 프로그램에서 만들어졌습니다.\n최신 버전의 My Language Wiki로 열어 주세요.")
        return 1
    except (sqlite3.Error, OSError) as exc:
        applog.log_exception(exc)
        QMessageBox.critical(None, "시작할 수 없음",
                             f"자료를 열 수 없습니다. 자료 파일은 변경하지 않았습니다.\n\n위치: {paths.database_path()}\n"
                             "폴더의 쓰기 권한과 디스크 여유 공간을 확인해 주세요.")
        return 1
    words, notice = open_best()
    window = MainWindow(db, words, notice)
    window.show()
    code = app.exec()
    words.close()
    db.close()
    return code
