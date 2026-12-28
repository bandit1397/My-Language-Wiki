"""개인 자료(mlw.db) 접근 계층. 사전은 dictionary.py 가 담당한다."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from . import engine, schema
from .documents import Documents
from .review import Reviews
from .study import Study
from .wiki import Vectors, Wiki

LANGUAGES = {"en": "영어", "ja": "일본어", "zh": "중국어"}


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str, key: bytes | None = None):
        self.conn = engine.connect(path, key)
        self.conn.execute("PRAGMA foreign_keys = ON")
        try:
            schema.migrate(self.conn)
        except Exception:
            self.conn.close()
            raise
        self.documents = Documents(self.conn)
        self.study = Study(self.conn)
        self.reviews = Reviews(self.conn)
        self.wiki, self.vectors = Wiki(self.conn), Vectors(self.conn)

    def close(self) -> None:
        self.conn.close()

    # ---- 보안 기록 ----------------------------------------------------
    def log(self, event: str, detail: str = "") -> None:
        """언제 무엇을 했는지만 남긴다. 제목, 파일 이름, 암호는 적지 않는다."""
        with self.conn:
            self.conn.execute("INSERT INTO audit_logs(event,detail,created_at) VALUES (?,?,?)", (event, detail, _now()))
            self.conn.execute("DELETE FROM audit_logs WHERE id <= (SELECT MAX(id) FROM audit_logs) - 1000")

    def audit(self, limit: int = 20) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,))]

    def counts(self) -> dict[str, int]:
        return {name: self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for name, table in (("vocabulary", "vocabulary"), ("texts", "saved_texts"), ("documents", "documents"), ("wiki", "wiki_pages"),
                                    ("searches", "search_history"))}

    # ---- 단어장 -------------------------------------------------------
    def add_vocabulary(self, entry: dict, meaning: str, source: str = "") -> bool:
        """새로 추가되면 True, 이미 있으면 False."""
        with self.conn:
            cur = self.conn.execute(
                """INSERT OR IGNORE INTO vocabulary(entry_key,language,headword,reading,meaning_ko,source,created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (entry["key"], entry["language"], entry["headword"], entry["reading"], meaning, source[:500], _now()))
        return cur.rowcount == 1

    def saved_word(self, entry: dict) -> dict | None:
        """이 표제어에 해당하는 단어장 항목."""
        row = self.conn.execute(
            """SELECT * FROM vocabulary WHERE entry_key=? OR (language=? AND headword=? AND reading=?)
               ORDER BY entry_key=? DESC LIMIT 1""",
            (entry["key"], entry["language"], entry["headword"], entry["reading"], entry["key"])).fetchone()
        return dict(row) if row else None

    def vocabulary(self, language: str = "") -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM vocabulary WHERE ?='' OR language=? ORDER BY id DESC", (language, language))]

    def count_lookup(self, entry: dict) -> None:
        """단어장에 있는 단어를 사전에서 찾아본 횟수."""
        if saved := self.saved_word(entry):
            with self.conn:
                self.conn.execute("UPDATE vocabulary SET lookups=lookups+1 WHERE id=?", (saved["id"],))

    def set_memo(self, vocabulary_id: int, memo: str) -> None:
        with self.conn:
            self.conn.execute("UPDATE vocabulary SET memo=? WHERE id=?", (memo, vocabulary_id))

    def delete_vocabulary(self, vocabulary_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM vocabulary WHERE id=?", (vocabulary_id,))

    # ---- 검색 기록 ----------------------------------------------------
    def record_search(self, query: str, language: str = "") -> None:
        query = query.strip()
        if not query:
            return
        with self.conn:
            self.conn.execute(
                """INSERT INTO search_history(query,language,searched_at) VALUES (?,?,?)
                   ON CONFLICT(query,language) DO UPDATE SET count=count+1, searched_at=excluded.searched_at""",
                (query, language, _now()),
            )

    def search_history(self, limit: int = 20) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM search_history ORDER BY searched_at DESC, id DESC LIMIT ?", (limit,))]

    def clear_search_history(self) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM search_history")

    # ---- 저장한 문장 --------------------------------------------------
    def save_text(self, original: str, language: str | None) -> int:
        if not original.strip():
            raise ValueError("빈 문장은 저장할 수 없습니다.")
        with self.conn:
            return self.conn.execute(
                "INSERT INTO saved_texts(language,original,created_at) VALUES (?,?,?)",
                (language, original, _now()),
            ).lastrowid

    def saved_texts(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM saved_texts ORDER BY id DESC")]

    def delete_text(self, text_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM saved_texts WHERE id=?", (text_id,))

    # ---- 문장 해석 (AI 가 만든 것과 사용자가 쓴 것을 따로 둔다) --------
    def sentence_notes(self, language: str, sentence: str) -> dict[str, dict]:
        result = {}
        for row in self.conn.execute("SELECT * FROM sentence_notes WHERE language=? AND sentence=?", (language, sentence)):
            result[row["kind"]] = {**dict(row), "details": json.loads(row["details"])}
        return result

    def save_sentence_note(self, language: str, sentence: str, kind: str, translation: str, literal: str = "",
                           note: str = "", model: str = "", details: dict | None = None) -> None:
        with self.conn:
            self.conn.execute(
                """INSERT INTO sentence_notes(language,sentence,kind,model,translation,literal,note,details,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(language,sentence,kind) DO UPDATE SET model=excluded.model,
                   translation=excluded.translation, literal=excluded.literal, note=excluded.note,
                   details=excluded.details, updated_at=excluded.updated_at""",
                (language, sentence, kind, model, translation, literal, note,
                 json.dumps(details or {}, ensure_ascii=False), _now()))

    def delete_sentence_note(self, language: str, sentence: str, kind: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM sentence_notes WHERE language=? AND sentence=? AND kind=?",
                              (language, sentence, kind))

    # ---- 설정 ---------------------------------------------------------
    def settings(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in self.conn.execute("SELECT key,value FROM settings")}

    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
