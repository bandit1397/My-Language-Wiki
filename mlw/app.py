"""프로그램 시작점."""

from __future__ import annotations

import io
import os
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

    from .core import hardware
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
        check("한자사전: 일본어 알파벳 발음", lambda: words.search_hanja("gaku")[0]["char"] == "学")
        for name, query, expected in (("영어", "apple", "apple"), ("일본어", "べんきょう", "勉強"),
                                      ("일본어 알파벳 발음", "benkyou", "勉強"),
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
        check("암호화, 백업과 복원", lambda: _security_works(Path(tmp)))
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
    connected = hardware.network_connected()
    if connected is not None:
        lines.append("[알림] " + ("이 컴퓨터가 네트워크에 연결된 상태에서 점검했습니다. 연결을 끊고 한 번 더 점검하면 오프라인에서 되는지 확인할 수 있습니다."
                                if connected else "네트워크가 끊긴 상태에서 점검했습니다."))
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


def _security_works(folder: Path) -> bool:
    """임시 폴더의 가상 자료를 암호화하고, 백업하고, 복원하고, 다시 푼다."""
    from .core import backup, protect, sealed, vault
    from .db.database import Database
    secret, before = "점검용 문장 SELFTEST", os.environ.get("MLW_DATA_DIR")
    os.environ["MLW_DATA_DIR"] = str(folder / "security")

    def opened() -> list[str]:
        db = Database(paths.database_path(), vault.current and vault.current.key("database"))
        try:
            with sealed.reading(paths.original(db.documents.get(1)["stored"])) as f:
                return [db.saved_texts()[0]["original"], f.read().decode()]
        finally:
            db.close()

    def leaked() -> bool:
        return any(secret.encode() in p.read_bytes() for p in (folder / "security").rglob("*") if p.is_file())
    try:
        paths.ensure_dirs()
        db = Database(paths.database_path())
        db.save_text(secret, "ko")
        number = db.documents.add("a.txt", "a.txt", "txt")
        sealed.write_from(io.BytesIO(secret.encode()).read, paths.original("a.txt"))
        db.documents.set_stored(number, "0", "a.txt", 1)
        db.close()
        ok = leaked()
        vault.current = vault.Vault.create("점검용 암호 1234")
        protect.encrypt()
        ok = ok and not leaked() and opened() == [secret, secret]
        backup.create(folder / "b.mlwbackup")
        ok = ok and secret.encode() not in (folder / "b.mlwbackup").read_bytes()
        backup.prepare(folder / "b.mlwbackup", "점검용 암호 1234")
        backup.swap()
        vault.current = vault.Vault.unlock(vault.load(), "점검용 암호 1234")
        ok = ok and opened() == [secret, secret]
        protect.decrypt()
        return ok and opened() == [secret, secret]
    finally:
        vault.current = None
        if before is None:
            del os.environ["MLW_DATA_DIR"]
        else:
            os.environ["MLW_DATA_DIR"] = before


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

    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .core import backup, sealed, vault
    from .db import engine
    from .db.database import Database
    from .db.dictionary import open_best
    from .db.schema import NewerDatabaseError
    from .ui.main_window import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("My Language Wiki")
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)  # 암호 창을 닫을 때 끝나지 않게 한다

    def on_error(kind, exc, tb) -> None:
        if issubclass(kind, KeyboardInterrupt):
            return
        applog.log_exception(exc)
        QMessageBox.warning(None, "오류", f"작업 중 오류가 발생했습니다.\n오류 기록: {paths.log_path()}")

    sys.excepthook = on_error
    words = None
    events: list[tuple[str, str]] = []  # DB 를 열기 전에 있었던 일
    try:
        while True:
            try:
                paths.ensure_dirs()
                if backup.finish_swap():
                    events.append(("restore", ""))
                backup.discard()
                sealed.clean_temp()
                if not _unlock(events):
                    return 0
                db = Database(paths.database_path(), vault.current and vault.current.key("database"))
            except NewerDatabaseError:
                QMessageBox.critical(None, "시작할 수 없음",
                                     "자료가 더 새로운 버전의 프로그램에서 만들어졌습니다.\n최신 버전의 My Language Wiki로 열어 주세요.")
                return 1
            except vault.DamagedVault:
                QMessageBox.critical(None, "시작할 수 없음", "열쇠 파일이 손상되어 자료를 열 수 없습니다. 자료 파일은 변경하지 않았습니다.\n"
                                     f"백업이 있으면 다음 두 파일을 백업해 둔 것으로 바꾸거나 새 폴더에 복원하세요.\n\n{vault.files()[0]}\n{vault.files()[1]}")
                return 1
            except (*engine.ERRORS, OSError) as exc:
                applog.log_exception(exc)
                lost = vault.current is None and not engine.is_plain(paths.database_path())
                QMessageBox.critical(None, "시작할 수 없음",
                                     f"자료를 열 수 없습니다. 자료 파일은 변경하지 않았습니다.\n\n위치: {paths.database_path()}\n"
                                     + ("자료가 손상되었거나, 암호화한 자료의 열쇠 파일(security.json)이 없습니다." if lost else
                                        "폴더의 쓰기 권한과 디스크 여유 공간을 확인해 주세요."))
                return 1
            for event in events:
                db.log(*event)
            events.clear()
            if words is None:
                words, notice = open_best()
            window = MainWindow(db, words, notice)
            window.closed.connect(app.quit)
            window.show()
            code = app.exec()
            db.close()
            if window.after is None:
                return code
            name, value = window.after
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            _change_store(name, value, events)
    finally:
        if words is not None:
            words.close()


def _unlock(events: list) -> bool:
    """암호화한 저장소면 암호를 묻는다. 그만두면 False. 암호화하거나 풀다가 멈춘 것이 있으면 이어서 끝낸다."""
    from PySide6.QtCore import QCoreApplication

    from .core import protect, vault
    from .ui import theme
    from .ui.lock import UnlockDialog, WorkDialog, offer_new_password, tell
    data, vault.current = vault.load(), None
    if data is None:
        return True
    theme.apply(QCoreApplication.instance(), theme.Display.from_settings({}))  # 설정도 잠겨 있어 기본 모양으로 보인다
    dialog = UnlockDialog(lambda text: vault.Vault.unlock(data, text), locked=False)
    if not dialog.exec():
        return False
    vault.current = dialog.value
    events.append(("unlock", ""))
    if dialog.failures:
        events.append(("failed", f"{dialog.failures}번"))
    if offer_new_password():
        events.append(("password", ""))
    if protect.unfinished():
        work = WorkDialog("이어서 하기", "지난번에 끝내지 못한 암호화 작업을 이어서 합니다. 끄지 말고 기다려 주세요.", protect.finish)
        if not work.run():
            tell("끝내지 못함", f"{work.error}\n자료는 그대로 쓸 수 있습니다. 다음에 켤 때 다시 합니다.")
    return True


def _change_store(name: str, value, events: list) -> None:
    """창과 DB 를 닫은 뒤에 저장소 전체를 바꾼다."""
    from .core import backup, protect, vault
    from .ui.lock import WorkDialog, explain, tell
    if name == "restore":
        try:
            old = backup.swap()
            vault.current = None
            events.append(("restore", ""))
            tell("복원", f"복원했습니다. 전의 자료는 지우지 않고 여기에 두었습니다.\n\n{old}")
        except OSError as exc:
            tell("복원", f"{explain(exc)}\n자료 폴더를 연 프로그램을 닫고 다시 켜면 이어서 합니다.")
        return
    if name == "encrypt":
        vault.current = value
    work = WorkDialog("암호 걸기" if name == "encrypt" else "암호화 풀기", "자료를 바꾸고 확인하는 중입니다. 끄지 말고 기다려 주세요.",
                      protect.encrypt if name == "encrypt" else protect.decrypt)
    if not work.run():
        if vault.load() is None:
            vault.current = None
        tell("끝내지 못함", f"{work.error}\n다음에 켤 때 이어서 합니다." if vault.current else f"{work.error}\n암호를 걸지 않았습니다. 자료는 그대로입니다.")
    elif name == "encrypt":
        tell("암호 걸기", "자료를 모두 암호화했습니다. 이제 정한 암호로 여세요.")
    else:
        broken = f"\n손상되어 풀지 못한 사본이 {work.result_value}개 있습니다." if work.result_value else ""
        tell("암호화 풀기", f"암호화를 풀었습니다. 이제 암호 없이 열립니다.{broken}")
