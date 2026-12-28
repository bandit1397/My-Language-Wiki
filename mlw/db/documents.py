"""등록한 자료. 원본 파일의 사본은 데이터 폴더의 documents/ 에 두고 여기에는 꺼낸 글과 상태를 둔다."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3

from ..core import paths
from ..ingest.digest import search_key, search_query

WAITING, WORKING, DONE, ERROR = "waiting", "working", "done", "error"


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Documents:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        with conn:  # 지난번에 처리하다 꺼진 자료를 다시 대기시킨다
            conn.execute("UPDATE documents SET status=? WHERE status=?", (WAITING, WORKING))

    @staticmethod
    def _row(row: sqlite3.Row) -> dict:
        return {**dict(row), "digest": json.loads(row["digest"])}

    def add(self, name: str, origin: str, kind: str) -> int:
        with self.conn:
            return self.conn.execute(
                "INSERT INTO documents(name,origin,kind,status,added_at) VALUES (?,?,?,?,?)",
                (name, origin, kind, WAITING, _now())).lastrowid

    def add_failed(self, name: str, origin: str, error: str) -> int:
        with self.conn:
            return self.conn.execute(
                "INSERT INTO documents(name,origin,kind,status,error,added_at) VALUES (?,?,'',?,?,?)",
                (name, origin, ERROR, error, _now())).lastrowid

    def get(self, document_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone()
        return self._row(row) if row else None

    def all(self) -> list[dict]:
        return [self._row(r) for r in self.conn.execute("SELECT * FROM documents ORDER BY id DESC")]

    def next_waiting(self) -> dict | None:
        row = self.conn.execute("SELECT * FROM documents WHERE status=? ORDER BY id LIMIT 1", (WAITING,)).fetchone()
        return self._row(row) if row else None

    def remaining(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM documents WHERE status IN (?,?)", (WAITING, WORKING)).fetchone()[0]

    def is_queued(self, origin: str) -> bool:
        return self.conn.execute("SELECT 1 FROM documents WHERE origin=? AND status IN (?,?)",
                                 (origin, WAITING, WORKING)).fetchone() is not None

    def uses(self, name: str) -> bool:
        """사본 폴더의 이 파일을 쓰는 자료가 있는지."""
        return self.conn.execute("SELECT 1 FROM documents WHERE stored=? OR origin IN (?,?)",
                                 (name, name, str(paths.original(name)))).fetchone() is not None

    def set_stored(self, document_id: int, sha256: str, stored: str, size: int) -> dict | None:
        """사본을 만든 뒤 기록한다. 같은 내용의 자료가 이미 있으면 그 자료를 돌려주고 새 항목은 없앤다."""
        with self.conn:
            other = self.conn.execute("SELECT * FROM documents WHERE sha256=? AND id<>?", (sha256, document_id)).fetchone()
            if other:
                self.conn.execute("DELETE FROM documents WHERE id=?", (document_id,))
                return self._row(other)
            self.conn.execute("UPDATE documents SET sha256=?, stored=?, size=? WHERE id=?",
                              (sha256, stored, size, document_id))
        return None

    def set_origin(self, document_id: int, origin: str) -> None:
        with self.conn:
            self.conn.execute("UPDATE documents SET origin=? WHERE id=?", (origin, document_id))

    def set_status(self, document_id: int, status: str, error: str = "") -> None:
        with self.conn:
            self.conn.execute("UPDATE documents SET status=?, error=? WHERE id=?", (status, error, document_id))

    def finish(self, document_id: int, digest: dict) -> None:
        with self.conn:
            self.conn.execute("UPDATE documents SET status=?, error='', digest=? WHERE id=?",
                              (DONE, json.dumps(digest, ensure_ascii=False), document_id))

    def delete(self, document_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM document_fts WHERE rowid IN (SELECT id FROM document_parts WHERE document_id=?)",
                              (document_id,))
            self.conn.execute("DELETE FROM documents WHERE id=?", (document_id,))

    # ---- 본문 ---------------------------------------------------------
    def save_part(self, document_id: int, position: int, total: int, label: str, text: str, method: str,
                  segments=()) -> None:
        with self.conn:
            part_id = self.conn.execute(
                "INSERT INTO document_parts(document_id,position,label,original,method) VALUES (?,?,?,?,?)",
                (document_id, position, label, text, method)).lastrowid
            self.conn.execute("INSERT INTO document_fts(rowid,key) VALUES (?,?)", (part_id, search_key(text)))
            self.conn.execute("UPDATE documents SET total=? WHERE id=?", (total, document_id))
            self.conn.executemany("INSERT INTO audio_segments VALUES (?,?,?,?,?,?)",
                                  [(document_id, position, i, *s) for i, s in enumerate(segments)])

    def segments(self, document_id: int) -> list[tuple[float, float, str]]:
        """음성 자료의 (시작, 끝, 글). 줄 수를 그대로 두고 고친 글은 고친 것을 쓴다."""
        found: dict[int, list] = {}
        for r in self.conn.execute("SELECT * FROM audio_segments WHERE document_id=? ORDER BY position, number", (document_id,)):
            found.setdefault(r["position"], []).append((r["start"], r["stop"], r["text"]))
        out = []
        for part in self.parts(document_id):
            rows, lines = found.get(part["position"], []), part["body"].split("\n")
            out += [(a, b, line) for (a, b, _), line in zip(rows, lines)] if len(lines) == len(rows) else rows
        return out

    def parts(self, document_id: int) -> list[dict]:
        """body 는 사용자가 고친 글이 있으면 그것, 없으면 원래 꺼낸 글."""
        return [dict(r) for r in self.conn.execute(
            "SELECT *, COALESCE(edited, original) AS body FROM document_parts WHERE document_id=? ORDER BY position",
            (document_id,))]

    def edit_part(self, part_id: int, text: str | None) -> None:
        """고친 글을 따로 저장한다. None 이면 원래 글로 되돌린다."""
        with self.conn:
            self.conn.execute("UPDATE document_parts SET edited=? WHERE id=?", (text, part_id))
            body = self.conn.execute("SELECT COALESCE(edited, original) FROM document_parts WHERE id=?", (part_id,)).fetchone()[0]
            self.conn.execute("DELETE FROM document_fts WHERE rowid=?", (part_id,))
            self.conn.execute("INSERT INTO document_fts(rowid,key) VALUES (?,?)", (part_id, search_key(body)))

    def search(self, text: str, limit: int = 100) -> list[dict]:
        query = search_query(text)
        if not query:
            return []
        rows = self.conn.execute(
            """SELECT p.id, p.document_id, p.position, p.label, COALESCE(p.edited, p.original) AS body, d.name
               FROM document_fts f JOIN document_parts p ON p.id=f.rowid JOIN documents d ON d.id=p.document_id
               WHERE document_fts MATCH ? ORDER BY f.rank LIMIT ?""", (query, limit))
        return [dict(r) for r in rows]

    def rebuild_index(self) -> None:
        with self.conn:
            self.conn.execute("DROP TABLE IF EXISTS document_fts")
            self.conn.execute(FTS)
            for r in self.conn.execute("SELECT id, COALESCE(edited, original) AS body FROM document_parts").fetchall():
                self.conn.execute("INSERT INTO document_fts(rowid,key) VALUES (?,?)", (r["id"], search_key(r["body"])))

    # ---- 감시 폴더 ----------------------------------------------------
    def seen_files(self) -> dict[str, tuple[int, int]]:
        return {r["path"]: (r["size"], r["modified"]) for r in self.conn.execute("SELECT * FROM watched_files")}

    def mark_seen(self, path: str, size: int, modified: int) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO watched_files VALUES (?,?,?)", (path, size, modified))


FTS = """CREATE VIRTUAL TABLE document_fts USING fts5(
        key, content='', contentless_delete=1, tokenize='unicode61 remove_diacritics 0')"""
