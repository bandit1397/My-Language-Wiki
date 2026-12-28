"""DB 연결. 암호화한 저장소는 SQLCipher 로, 아니면 파이썬의 sqlite3 로 연다."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from sqlcipher3 import dbapi2 as cipher

ERRORS = (sqlite3.Error, cipher.Error)


def is_plain(path: Path) -> bool:
    """암호화하지 않은 DB 파일인지. 없거나 비어 있으면 True."""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except FileNotFoundError:
        return True
    return head in (b"", b"SQLite format 3\0")


def connect(path: Path | str, key: bytes | None = None):
    """key 가 있어도 아직 바꾸지 않은 평문 DB 는 평문으로 연다. (암호화하다 멈춘 경우)"""
    exists = path != ":memory:" and Path(path).exists() and Path(path).stat().st_size > 0
    if key is None or exists and is_plain(Path(path)):
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
    else:
        conn = cipher.connect(str(path))
        conn.execute("PRAGMA cipher_log_level = NONE")
        conn.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
        conn.row_factory = cipher.Row
    conn.execute("PRAGMA temp_store = MEMORY")  # 정렬 등에 쓰는 임시 내용을 디스크에 쓰지 않는다
    return conn


def tables(conn) -> dict[str, int]:
    """표마다 줄 수. 옮긴 뒤에 빠진 것이 없는지 비교한다."""
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    return {n: conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}


def copy_as(source: Path, target: Path, old: bytes | None, new: bytes | None) -> None:
    """열쇠를 바꾼 사본을 만들고 내용이 같은지 확인한다. source 는 고치지 않는다."""
    for old_part in (target, target.with_name(target.name + "-journal")):
        old_part.unlink(missing_ok=True)
    conn = cipher.connect(str(source))
    try:
        conn.execute("PRAGMA cipher_log_level = NONE")
        if old:
            conn.execute(f"PRAGMA key = \"x'{old.hex()}'\"")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute("ATTACH DATABASE ? AS other KEY " + (f"\"x'{new.hex()}'\"" if new else "''"), (str(target),))
        conn.execute("SELECT sqlcipher_export('other')")
        conn.execute(f"PRAGMA other.user_version = {conn.execute('PRAGMA main.user_version').fetchone()[0]}")
        conn.commit()
        conn.execute("DETACH DATABASE other")
        before = tables(conn)
    finally:
        conn.close()
    check = connect(target, new)
    try:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or tables(check) != before:
            raise cipher.DatabaseError("copy differs")
    finally:
        check.close()
