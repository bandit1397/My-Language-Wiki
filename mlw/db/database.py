"""SQLite 접근 계층. 화면 코드는 이 클래스를 통해서만 데이터를 읽고 쓴다."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

from ..core import textutil
from . import schema

LANGUAGES = {"en": "영어", "ja": "일본어", "zh": "중국어"}
_SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample_dictionary.json"


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        try:
            schema.migrate(self.conn)
        except Exception:
            self.conn.close()
            raise

    def close(self) -> None:
        self.conn.close()

    # ---- 사전 등록 ----------------------------------------------------
    def load_sample_dictionary(self) -> int:
        """내장 샘플 사전을 등록한다. 같은 버전이 있으면 아무 일도 하지 않는다."""
        data = json.loads(_SAMPLE.read_text(encoding="utf-8"))
        meta = data["source"]
        row = self.conn.execute("SELECT version FROM sources WHERE name=?", (meta["name"],)).fetchone()
        if row and row["version"] == meta["version"]:
            return 0
        with self.conn:
            self.conn.execute("DELETE FROM sources WHERE name=?", (meta["name"],))
            source_id = self.conn.execute(
                "INSERT INTO sources(name,license,kind,version) VALUES (?,?,'sample',?)",
                (meta["name"], meta["license"], meta["version"]),
            ).lastrowid
            for entry in data["entries"]:
                self._insert_entry(source_id, entry)
            # 재등록으로 끊어진 단어장 연결을 복구한다
            self.conn.execute(
                """UPDATE vocabulary SET entry_id = (
                       SELECT e.id FROM dictionary_entries e
                       WHERE e.language=vocabulary.language AND e.headword=vocabulary.headword
                         AND e.reading=vocabulary.reading LIMIT 1)
                   WHERE entry_id IS NULL"""
            )
        return len(data["entries"])

    def _insert_entry(self, source_id: int, e: dict) -> None:
        entry_id = self.conn.execute(
            """INSERT INTO dictionary_entries(source_id,external_id,language,headword,alt_form,reading,level,note)
               VALUES (?,?,?,?,?,?,?,?)""",
            (source_id, e["id"], e["lang"], e["word"], e.get("alt", ""), e.get("reading", ""),
             e.get("level", ""), e.get("note", "")),
        ).lastrowid
        self.conn.executemany(
            "INSERT INTO word_senses(entry_id,position,pos,meaning_ko,definition) VALUES (?,?,?,?,?)",
            [(entry_id, i, s.get("pos", ""), s["ko"], s.get("def", "")) for i, s in enumerate(e["senses"])],
        )
        self.conn.executemany(
            "INSERT INTO example_sentences(entry_id,position,text,reading,translation_ko) VALUES (?,?,?,?,?)",
            [(entry_id, i, x["text"], x.get("reading", ""), x.get("ko", ""))
             for i, x in enumerate(e.get("examples", []))],
        )
        self.conn.executemany(
            "INSERT INTO word_relations(entry_id,kind,word) VALUES (?,?,?)",
            [(entry_id, kind, w) for kind in ("synonym", "antonym", "related") for w in e.get(kind, [])],
        )
        self._index_entry(entry_id)

    def _index_entry(self, entry_id: int) -> None:
        e = self.conn.execute("SELECT * FROM dictionary_entries WHERE id=?", (entry_id,)).fetchone()
        keys = {("word", textutil.normalize(e["headword"]))}
        if e["alt_form"]:
            keys.add(("word", textutil.normalize(e["alt_form"])))
        if e["reading"]:
            if e["language"] == "zh":
                keys.add(("pinyin", textutil.normalize_pinyin(e["reading"])))
            elif e["language"] == "ja":
                keys.add(("reading", textutil.normalize(e["reading"])))
        for s in self.conn.execute("SELECT meaning_ko FROM word_senses WHERE entry_id=?", (entry_id,)):
            for term in s["meaning_ko"].replace(";", ",").split(","):
                if term := textutil.normalize(term):
                    keys.add(("meaning", term))
                    if initials := textutil.choseong(term):
                        keys.add(("choseong", initials))
        self.conn.executemany(
            "INSERT INTO search_keys(entry_id,kind,key) VALUES (?,?,?)",
            [(entry_id, kind, key) for kind, key in sorted(keys) if key],
        )

    def rebuild_search_index(self) -> int:
        """검색 색인을 사전 원본 표에서 처음부터 다시 만든다."""
        with self.conn:
            # 색인이 손상되었을 수 있으므로 트리거에 의존하지 않고 FTS 를 먼저 비운다
            self.conn.execute("INSERT INTO search_fts(search_fts) VALUES ('rebuild')")
            self.conn.execute("DELETE FROM search_keys")
            ids = [r["id"] for r in self.conn.execute("SELECT id FROM dictionary_entries")]
            for entry_id in ids:
                self._index_entry(entry_id)
        return len(ids)

    # ---- 사전 조회 ----------------------------------------------------
    def entry(self, entry_id: int) -> dict | None:
        row = self.conn.execute(
            """SELECT e.*, s.name AS source_name, s.license AS source_license, s.kind AS source_kind
               FROM dictionary_entries e JOIN sources s ON s.id=e.source_id WHERE e.id=?""",
            (entry_id,),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["senses"] = [dict(r) for r in self.conn.execute(
            "SELECT pos,meaning_ko,definition FROM word_senses WHERE entry_id=? ORDER BY position", (entry_id,))]
        result["examples"] = [dict(r) for r in self.conn.execute(
            "SELECT text,reading,translation_ko FROM example_sentences WHERE entry_id=? ORDER BY position",
            (entry_id,))]
        result["relations"] = {"synonym": [], "antonym": [], "related": []}
        for r in self.conn.execute("SELECT kind,word FROM word_relations WHERE entry_id=?", (entry_id,)):
            result["relations"][r["kind"]].append(r["word"])
        return result

    def counts(self) -> dict[str, int]:
        return {name: self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for name, table in (("entries", "dictionary_entries"), ("vocabulary", "vocabulary"),
                                    ("texts", "saved_texts"), ("searches", "search_history"))}

    # ---- 단어장 -------------------------------------------------------
    def add_vocabulary(self, entry_id: int) -> bool:
        """새로 추가되면 True, 이미 있으면 False."""
        e = self.entry(entry_id)
        if e is None:
            return False
        with self.conn:
            cur = self.conn.execute(
                """INSERT OR IGNORE INTO vocabulary(entry_id,language,headword,reading,meaning_ko,created_at)
                   VALUES (?,?,?,?,?,?)""",
                (entry_id, e["language"], e["headword"], e["reading"],
                 "; ".join(s["meaning_ko"] for s in e["senses"]), _now()),
            )
        return cur.rowcount == 1

    def vocabulary_id(self, entry_id: int) -> int | None:
        row = self.conn.execute("SELECT id FROM vocabulary WHERE entry_id=?", (entry_id,)).fetchone()
        return row["id"] if row else None

    def vocabulary(self, language: str = "") -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM vocabulary WHERE ?='' OR language=? ORDER BY id DESC", (language, language))]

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

    # ---- 설정 ---------------------------------------------------------
    def settings(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in self.conn.execute("SELECT key,value FROM settings")}

    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
