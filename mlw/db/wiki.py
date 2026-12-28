"""개인 Wiki 저장소. 문서를 바꿀 때마다 이전 내용을 이력에 남긴다."""

from __future__ import annotations

import datetime as dt
import sqlite3
import uuid

from ..ingest.digest import search_key, search_query
from ..wiki import text as t

STALE_DAYS = 90
THIN_CHARS = 30


class TitleTaken(ValueError):
    """같은 제목의 문서가 이미 있다."""


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Wiki:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # ---- 읽기 ---------------------------------------------------------
    def _page(self, row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        tags = [r[0] for r in self.conn.execute("SELECT tag FROM wiki_tags WHERE page_id=? ORDER BY tag", (row["id"],))]
        return {**dict(row), "tags": tags}

    def get(self, page_id: int) -> dict | None:
        return self._page(self.conn.execute("SELECT * FROM wiki_pages WHERE id=?", (page_id,)).fetchone())

    def by_title(self, title: str) -> dict | None:
        return self._page(self.conn.execute("SELECT * FROM wiki_pages WHERE title_key=?", (t.title_key(title),)).fetchone())

    def by_uid(self, uid: str) -> dict | None:
        return self._page(self.conn.execute("SELECT * FROM wiki_pages WHERE uid=?", (uid,)).fetchone())

    def by_origin(self, origin: str) -> dict | None:
        return self._page(self.conn.execute("SELECT * FROM wiki_pages WHERE origin=?", (origin,)).fetchone())

    def listing(self, category: str = "") -> list[dict]:
        """목록용. 본문은 넣지 않는다."""
        return [dict(r) for r in self.conn.execute(
            """SELECT id,title,category,language,author,checked,updated_at FROM wiki_pages
               WHERE ?='' OR category=? ORDER BY updated_at DESC, id DESC""", (category, category))]

    def count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM wiki_pages").fetchone()[0]

    def search(self, query: str, limit: int = 50) -> list[dict]:
        match = search_query(query)
        if not match:
            return []
        return [dict(r) for r in self.conn.execute(
            """SELECT p.id,p.title,p.body,p.category FROM wiki_fts f JOIN wiki_pages p ON p.id=f.rowid
               WHERE wiki_fts MATCH ? ORDER BY f.rank LIMIT ?""", (match, limit))]

    # ---- 쓰기 ---------------------------------------------------------
    def _index(self, page_id: int, title: str, body: str, tags) -> None:
        c = self.conn
        c.execute("DELETE FROM wiki_fts WHERE rowid=?", (page_id,))
        c.execute("INSERT INTO wiki_fts(rowid,key) VALUES (?,?)", (page_id, search_key(f"{title}\n{t.plain(body)}\n{' '.join(tags)}")))
        c.execute("DELETE FROM wiki_links WHERE page_id=?", (page_id,))
        c.executemany("INSERT INTO wiki_links VALUES (?,?,?)", [(page_id, t.title_key(x), x) for x in t.links(body)])

    def _set_tags(self, page_id: int, tags) -> list[str]:
        clean = list(dict.fromkeys(x.strip().lstrip("#").replace(" ", "_") for x in tags if x.strip().lstrip("#")))
        self.conn.execute("DELETE FROM wiki_tags WHERE page_id=?", (page_id,))
        self.conn.executemany("INSERT INTO wiki_tags VALUES (?,?)", [(page_id, x) for x in clean])
        return clean

    def _version(self, page: dict, title: str, body: str, author: str, note: str) -> None:
        self.conn.execute("INSERT INTO wiki_versions(page_id,title,body,author,note,created_at) VALUES (?,?,?,?,?,?)",
                          (page["id"], title, body, author, note, _now()))

    def _check_title(self, title: str, page_id: int = 0) -> str:
        title = t.clean_title(title)
        if not title:
            raise ValueError("제목을 입력해 주세요.")
        other = self.conn.execute("SELECT id FROM wiki_pages WHERE title_key=?", (t.title_key(title),)).fetchone()
        if other and other["id"] != page_id:
            raise TitleTaken("같은 제목의 문서가 이미 있습니다.")
        return title

    def create(self, title: str, body: str, category: str = "knowledge", language: str = "", level: str = "", tags=(),
               author: str = "user", origin: str | None = None, source: str = "", document_id: int | None = None,
               uid: str = "") -> int:
        title, now = self._check_title(title), _now()
        with self.conn:
            page_id = self.conn.execute(
                """INSERT INTO wiki_pages(uid,title,title_key,category,language,level,body,author,origin,source,document_id,
                   created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (uid or uuid.uuid4().hex, title, t.title_key(title), category, language, level, body, author, origin, source,
                 document_id, now, now)).lastrowid
            self._version({"id": page_id}, title, body, author, "처음 만듦")
            self._index(page_id, title, body, self._set_tags(page_id, tags))
        return page_id

    def save(self, page_id: int, *, title: str | None = None, body: str | None = None, category: str | None = None,
             language: str | None = None, level: str | None = None, tags=None, author: str = "user", note: str = "") -> bool:
        """바뀐 것이 있으면 저장하고 True. 제목을 바꾸면 이 문서로 오는 링크도 고친다."""
        page = self.get(page_id)
        new = {k: page[k] if v is None else v for k, v in
               (("title", title), ("body", body), ("category", category), ("language", language), ("level", level))}
        new["title"] = self._check_title(new["title"], page_id)
        new_tags = page["tags"] if tags is None else tags
        text_changed = (new["title"], new["body"]) != (page["title"], page["body"])
        if not text_changed and sorted(new_tags) == page["tags"] and all(new[k] == page[k] for k in new):
            return False
        # AI 가 쓴 글이 섞인 문서는 사람이 고쳐도 AI 표시를 지우지 않는다. 누가 고쳤는지는 이력에 남는다
        page_author = page["author"] if not text_changed or page["author"] == "ai" else author
        with self.conn:
            self.conn.execute(
                """UPDATE wiki_pages SET title=?,title_key=?,body=?,category=?,language=?,level=?,author=?,checked=0,updated_at=?
                   WHERE id=?""",
                (new["title"], t.title_key(new["title"]), new["body"], new["category"], new["language"], new["level"],
                 page_author, _now(), page_id))
            if text_changed:
                self._version(page, new["title"], new["body"], author, note)
            self._index(page_id, new["title"], new["body"], self._set_tags(page_id, new_tags))
            if t.title_key(new["title"]) != page["title_key"]:
                for r in self.conn.execute("SELECT p.* FROM wiki_links l JOIN wiki_pages p ON p.id=l.page_id WHERE l.target_key=?",
                                           (page["title_key"],)).fetchall():
                    changed = t.rename_links(r["body"], page["title"], new["title"])
                    self.conn.execute("UPDATE wiki_pages SET body=?, updated_at=? WHERE id=?", (changed, _now(), r["id"]))
                    self._version(dict(r), r["title"], changed, r["author"], f"링크 이름 변경: {new['title']}")
                    self._index(r["id"], r["title"], changed, self.get(r["id"])["tags"])
        return True

    def delete(self, page_id: int) -> None:
        with self.conn:
            # 자동으로 만든 문서를 지우면 다시 만들지 않는다
            self.conn.execute("INSERT OR IGNORE INTO wiki_dismissed SELECT origin FROM wiki_pages WHERE id=? AND origin IS NOT NULL",
                              (page_id,))
            self.conn.execute("DELETE FROM wiki_fts WHERE rowid=?", (page_id,))
            self.conn.execute("DELETE FROM wiki_pages WHERE id=?", (page_id,))

    def mark_checked(self, page_id: int) -> None:
        """공부하고 내용을 확인함."""
        with self.conn:
            self.conn.execute("UPDATE wiki_pages SET checked=1, checked_at=?, study_count=study_count+1 WHERE id=?", (_now(), page_id))

    def versions(self, page_id: int) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM wiki_versions WHERE page_id=? ORDER BY id DESC", (page_id,))]

    def restore(self, page_id: int, version_id: int) -> bool:
        """이전 버전의 내용으로 되돌린다. 지금 내용도 이력에 남아 있다."""
        v = self.conn.execute("SELECT * FROM wiki_versions WHERE id=? AND page_id=?", (version_id, page_id)).fetchone()
        return self.save(page_id, body=v["body"], author=v["author"], note=f"{v['created_at'][:16].replace('T', ' ')} 버전으로 복구")

    def origins(self) -> set[str]:
        """이미 만들었거나 사용자가 지운 자동 문서."""
        return {r[0] for r in self.conn.execute(
            "SELECT origin FROM wiki_pages WHERE origin IS NOT NULL UNION SELECT origin FROM wiki_dismissed")}

    # ---- 연결 ---------------------------------------------------------
    def backlinks(self, page_id: int) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            """SELECT s.id,s.title FROM wiki_pages p JOIN wiki_links l ON l.target_key=p.title_key JOIN wiki_pages s ON s.id=l.page_id
               WHERE p.id=? AND s.id<>p.id ORDER BY s.title""", (page_id,))]

    def outlinks(self, page_id: int) -> list[dict]:
        """id 가 None 이면 아직 없는 문서."""
        return [dict(r) for r in self.conn.execute(
            """SELECT p.id, COALESCE(p.title,l.target) AS title FROM wiki_links l LEFT JOIN wiki_pages p ON p.title_key=l.target_key
               WHERE l.page_id=? ORDER BY 2""", (page_id,))]

    def graph(self) -> tuple[list[dict], list[tuple[int, int]]]:
        edges = {tuple(sorted((r[0], r[1]))) for r in self.conn.execute(
            "SELECT l.page_id,p.id FROM wiki_links l JOIN wiki_pages p ON p.title_key=l.target_key WHERE l.page_id<>p.id")}
        return [dict(r) for r in self.conn.execute("SELECT id,title,category FROM wiki_pages")], sorted(edges)

    # ---- 점검 ---------------------------------------------------------
    def missing(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            """SELECT l.target AS title, COUNT(*) AS count FROM wiki_links l LEFT JOIN wiki_pages p ON p.title_key=l.target_key
               WHERE p.id IS NULL GROUP BY l.target_key ORDER BY 2 DESC, 1""")]

    def orphans(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            """SELECT id,title FROM wiki_pages p WHERE
               NOT EXISTS (SELECT 1 FROM wiki_links l JOIN wiki_pages x ON x.title_key=l.target_key WHERE l.page_id=p.id AND x.id<>p.id)
               AND NOT EXISTS (SELECT 1 FROM wiki_links l WHERE l.target_key=p.title_key AND l.page_id<>p.id) ORDER BY title""")]

    def stale(self, days: int = STALE_DAYS) -> list[dict]:
        limit = (dt.datetime.now() - dt.timedelta(days=days)).isoformat(timespec="seconds")
        return [dict(r) for r in self.conn.execute(
            """SELECT id,title,MAX(updated_at,checked_at) AS last FROM wiki_pages WHERE MAX(updated_at,checked_at)<? ORDER BY last""",
            (limit,))]

    def thin(self) -> list[dict]:
        return [{"id": r["id"], "title": r["title"]} for r in self.conn.execute("SELECT id,title,body FROM wiki_pages ORDER BY title")
                if len(t.plain(r["body"])) < THIN_CHARS]

    def for_compare(self) -> list[dict]:
        """비교할 문서. 단어와 한자 문서는 형식이 모두 비슷해 뺀다."""
        return [dict(r) for r in self.conn.execute(
            "SELECT id,title,body FROM wiki_pages WHERE category NOT IN ('vocabulary','hanja') ORDER BY updated_at DESC LIMIT 1500")]

    # ---- 제안: 사용자가 승인해야 반영한다 -------------------------------
    def propose(self, page_id: int, body: str, reason: str, author: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM wiki_proposals WHERE page_id=? AND reason=?", (page_id, reason))
            self.conn.execute("INSERT INTO wiki_proposals(page_id,body,reason,author,created_at) VALUES (?,?,?,?,?)",
                              (page_id, body, reason, author, _now()))

    def proposals(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            """SELECT x.*,p.title,p.body AS current FROM wiki_proposals x JOIN wiki_pages p ON p.id=x.page_id ORDER BY x.id""")]

    def decide(self, proposal_id: int, approve: bool) -> None:
        x = self.conn.execute("SELECT * FROM wiki_proposals WHERE id=?", (proposal_id,)).fetchone()
        if x is None:
            return
        if approve:
            self.save(x["page_id"], body=x["body"], author=x["author"], note=f"제안 승인: {x['reason']}")
        with self.conn:
            self.conn.execute("DELETE FROM wiki_proposals WHERE id=?", (proposal_id,))

    def rebuild_index(self) -> None:
        with self.conn:
            self.conn.execute("DROP TABLE IF EXISTS wiki_fts")
            self.conn.execute(FTS)
            for r in self.conn.execute("SELECT id,title,body FROM wiki_pages").fetchall():
                self._index(r["id"], r["title"], r["body"], self.get(r["id"])["tags"])


FTS = """CREATE VIRTUAL TABLE wiki_fts USING fts5(
        key, content='', contentless_delete=1, tokenize='unicode61 remove_diacritics 0')"""


class Vectors:
    """의미 검색용 벡터. 언제든 다시 만들 수 있는 파생 자료이며, 원문이 바뀌면 트리거가 지운다."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def use_model(self, name: str) -> None:
        """모델이 바뀌면 이전 벡터는 비교할 수 없으므로 비운다."""
        row = self.conn.execute("SELECT value FROM settings WHERE key='embedding_model'").fetchone()
        if row is None or row["value"] != name:
            with self.conn:
                self.conn.execute("DELETE FROM embeddings")
                self.conn.execute("INSERT OR REPLACE INTO settings VALUES ('embedding_model',?)", (name,))

    _PENDING = """SELECT 'page' AS kind, id, title || char(10) || body AS text FROM wiki_pages p
                  WHERE NOT EXISTS (SELECT 1 FROM embeddings e WHERE e.kind='page' AND e.ref_id=p.id)
                  UNION ALL SELECT 'part', id, COALESCE(edited,original) FROM document_parts p
                  WHERE NOT EXISTS (SELECT 1 FROM embeddings e WHERE e.kind='part' AND e.ref_id=p.id)"""

    def pending(self, limit: int) -> list[dict]:
        return [dict(r) for r in self.conn.execute(f"{self._PENDING} LIMIT ?", (limit,))]

    def remaining(self) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM ({self._PENDING})").fetchone()[0]

    def store(self, kind: str, ref_id: int, text: str, chunks: list[tuple[int, int, bytes]]) -> None:
        """만드는 동안 원문이 바뀌었으면 버린다."""
        table = ("SELECT title || char(10) || body FROM wiki_pages WHERE id=?" if kind == "page"
                 else "SELECT COALESCE(edited,original) FROM document_parts WHERE id=?")
        row = self.conn.execute(table, (ref_id,)).fetchone()
        if row is None or row[0] != text:
            return
        with self.conn:
            self.conn.executemany("INSERT OR REPLACE INTO embeddings VALUES (?,?,?,?,?,?)",
                                  [(kind, ref_id, i, *c) for i, c in enumerate(chunks or [(0, 0, b"")])])

    def all(self) -> list[tuple]:
        return [tuple(r) for r in self.conn.execute(
            "SELECT kind,ref_id,start,length,vector FROM embeddings WHERE length>0")]

    def passage(self, kind: str, ref_id: int, start: int, length: int) -> dict | None:
        if kind == "page":
            r = self.conn.execute("SELECT id,title,title || char(10) || body AS text FROM wiki_pages WHERE id=?", (ref_id,)).fetchone()
            return r and {"kind": "page", "id": r["id"], "title": r["title"], "label": "Wiki", "text": r["text"][start:start + length]}
        r = self.conn.execute(
            """SELECT p.document_id,p.position,p.label,COALESCE(p.edited,p.original) AS text,d.name
               FROM document_parts p JOIN documents d ON d.id=p.document_id WHERE p.id=?""", (ref_id,)).fetchone()
        return r and {"kind": "part", "id": r["document_id"], "position": r["position"], "title": r["name"],
                      "label": r["label"], "text": r["text"][start:start + length]}
