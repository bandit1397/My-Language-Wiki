"""Obsidian 에서 열 수 있는 폴더로 내보내고, 밖에서 고친 내용을 제안으로 가져온다.

내보낸 파일은 암호화되지 않은 평문이다. 내보낸 뒤 밖에서 고친 파일은 덮어쓰지 않는다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from . import text as t

MAX_FILE = 5 * 1024**2
_FIELDS = {"id", "title", "language", "category", "level", "created", "updated", "source", "original_file", "related",
           "tags", "study_count", "checked", "author", "ai_generated"}


@dataclass
class Result:
    written: int = 0
    unchanged: int = 0
    created: int = 0
    proposed: int = 0
    skipped: list[str] = field(default_factory=list)


def _hash(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _read(path: Path) -> str | None:
    try:
        if path.is_symlink() or path.stat().st_size > MAX_FILE:
            return None
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def page_text(wiki, page: dict, origin_path: str = "") -> str:
    related = [f"[[{x['title']}]]" for x in wiki.outlinks(page["id"]) if x["id"]]
    fields = {"id": page["uid"], "title": page["title"], "language": page["language"], "category": page["category"],
              "level": page["level"], "created": page["created_at"], "updated": page["updated_at"], "source": page["source"],
              "original_file": origin_path, "related": related, "tags": page["tags"], "study_count": page["study_count"],
              "checked": bool(page["checked"]), "author": page["author"], "ai_generated": page["author"] == "ai"}
    return t.with_header(fields, page["body"])


def index_text(wiki) -> str:
    out = ["# My Language Wiki", "", f"문서 {wiki.count()}개"]
    for category, name in t.CATEGORIES.items():
        rows = sorted(wiki.listing(category), key=lambda p: p["title"])
        if rows:
            out += ["", f"## {name}", "", *(f"- [[{p['title']}]]" for p in rows)]
    return "\n".join(out) + "\n"


def export(db, target: Path) -> Result:
    wiki, result = db.wiki, Result()
    known = {r["path"]: r["hash"] for r in db.conn.execute("SELECT * FROM wiki_exports")}
    records = []

    def write(path: Path, content: str) -> None:
        old = _read(path) if path.exists() else None
        key, digest = str(path), _hash(content)
        if path.exists() and (old is None or _hash(old) not in (digest, known.get(key))):
            result.skipped.append(path.name)
            return
        if old is not None and _hash(old) == digest:
            result.unchanged += 1
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(path.name + ".part")
            part.write_text(content, encoding="utf-8", newline="\n")
            part.replace(path)
            result.written += 1
        records.append((key, digest))

    try:
        for row in wiki.listing():
            page = wiki.get(row["id"])
            document = db.documents.get(page["document_id"]) if page["document_id"] else None
            write(target / "wiki" / page["category"] / f"{page['title']}.md",
                  page_text(wiki, page, document["origin"] if document else ""))
        write(target / "index.md", index_text(wiki))
    finally:
        with db.conn:
            db.conn.executemany("INSERT OR REPLACE INTO wiki_exports VALUES (?,?)", records)
    return result


def bring_back(db, source: Path) -> Result:
    """밖에서 고친 문서는 제안으로, 새 파일은 새 문서로 가져온다."""
    wiki, result = db.wiki, Result()
    known = {r["path"]: r["hash"] for r in db.conn.execute("SELECT * FROM wiki_exports")}
    records = []

    def taken(path: Path, content: str, fields: dict) -> None:
        """내용을 모두 가져온 파일은 다음에 내보낼 때 새로 써도 된다. 모르는 머리말이 있으면 그대로 둔다."""
        if set(fields) <= _FIELDS:
            records.append((str(path), _hash(content)))

    base = source / "wiki" if (source / "wiki").is_dir() else source
    for path in sorted(base.rglob("*.md"))[:5000]:
        if any(x.startswith(".") for x in path.relative_to(base).parts) or path == source / "index.md":
            continue
        content = _read(path)
        if content is None:
            result.skipped.append(path.name)
            continue
        if known.get(str(path)) == _hash(content):
            result.unchanged += 1
            continue
        fields, body = t.split_header(content)
        page = wiki.by_uid(str(fields.get("id") or "-"))
        author = "ai" if fields.get("ai_generated") is True else "user"
        if page:
            taken(path, content, fields)
            if page["body"].strip() == body:
                result.unchanged += 1
            else:
                wiki.propose(page["id"], body, "폴더에서 고친 내용", author)
                result.proposed += 1
            continue
        category = path.relative_to(base).parts[0] if len(path.relative_to(base).parts) > 1 else ""
        tags = fields.get("tags")
        try:
            wiki.create(path.stem, body, category if category in t.CATEGORIES else "knowledge",
                        tags=[str(x) for x in tags] if isinstance(tags, list) else [], author=author, source=path.name)
            taken(path, content, fields)
            result.created += 1
        except ValueError:
            result.skipped.append(path.name)
    with db.conn:
        db.conn.executemany("INSERT OR REPLACE INTO wiki_exports VALUES (?,?)", records)
    return result
