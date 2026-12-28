"""저장소 전체를 암호화하거나 푼다. DB 와 화면을 모두 닫은 뒤에 부른다.

어느 순간에 꺼져도 자료를 열 수 있고, 다음에 켤 때 이어서 끝낸다. 파일마다 새 파일을 만들어 확인한 뒤에 옛 파일을 지운다.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from ..db import engine
from . import paths, sealed, vault


class NotEnoughSpace(Exception):
    pass


def _space() -> None:
    """가장 큰 파일 하나를 새로 쓸 자리가 있는지. 하나씩 바꾸므로 전체 크기만큼은 필요 없다."""
    folder, db = paths.originals_dir(), paths.database_path()
    sizes = [p.stat().st_size for p in (db, *(folder.iterdir() if folder.is_dir() else ())) if p.is_file()]
    if shutil.disk_usage(paths.data_dir()).free < max(sizes, default=0) + (200 << 20):
        raise NotEnoughSpace


def _connect():
    return engine.connect(paths.database_path(), vault.current and vault.current.key("database"))


def files_of(conn) -> list[str]:
    """DB 에 적힌, 사본 폴더 안의 파일 이름. 아직 처리하지 않은 녹음과 붙여 넣은 글도 들어간다."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='documents'").fetchone():
        return []
    names = [r[1] or (path.name if (path := paths.inside(r[0])) else "") for r in conn.execute("SELECT origin, stored FROM documents ORDER BY id")]
    return [n for n in dict.fromkeys(names) if n and paths.original(n).is_file()]


def _twin(name: str, lock: bool) -> str:
    """잠그거나 푼 뒤의 이름."""
    path = Path(name)
    return sealed.name_for(path.stem, path.suffix) if lock else path.stem


def _stale(names: list[str], lock: bool) -> list[Path]:
    """이름을 바꾼 직후에 꺼져 남은 옛 파일."""
    folder = paths.originals_dir()
    return [p for p in (folder.iterdir() if folder.is_dir() else ()) if p.is_file() and (p.suffix == sealed.SUFFIX) != lock
            and p.name not in names and _twin(p.name, lock) in names]


def leftovers() -> int:
    """암호화한 저장소의 사본 폴더에 잠기지 않은 채 있는 파일 수."""
    folder = paths.originals_dir()
    return sum(p.is_file() and p.suffix != sealed.SUFFIX for p in folder.iterdir()) if vault.current and folder.is_dir() else 0


def _convert_db(new: bytes | None) -> None:
    db = paths.database_path()
    if not db.exists() or engine.is_plain(db) == (new is None):
        return
    key = vault.current.key("database")
    part = db.with_name("mlw.db.new")
    engine.copy_as(db, part, None if new else key, new)
    part.replace(db)


def _same(source: Path, made: Path) -> bool:
    """잠근 파일을 다시 풀어 원본과 같은지 본다."""
    with source.open("rb") as a, sealed.reading(made) as b:
        while True:
            block = a.read(sealed.CHUNK)
            if b.read(sealed.CHUNK) != block:
                return False
            if not block:
                return True


def _convert_files(lock: bool, progress) -> int:
    """파일마다 바꾼 파일을 만들고, DB 에 새 이름을 적고, 옛 파일을 지운다. 손상되어 풀지 못한 파일 수를 돌려준다."""
    folder, damaged = paths.originals_dir(), 0
    conn = _connect()
    try:
        names = [n for n in files_of(conn) if n.endswith(sealed.SUFFIX) != lock]
        for i, name in enumerate(names):
            progress(i, len(names))
            source, new = folder / name, _twin(name, lock)
            try:
                with sealed.reading(source) as f:
                    sealed.write_from(f.read, folder / new)
            except sealed.Damaged:
                damaged += 1  # 풀 수 없는 파일은 지우지 않고 그대로 둔다
                continue
            if lock and not _same(source, folder / new):
                raise sealed.Damaged
            with conn:
                conn.execute("UPDATE documents SET stored=? WHERE stored=?", (new, name))
                conn.execute("UPDATE documents SET origin=? WHERE stored='' AND origin IN (?,?)", (new, name, str(source)))
            source.unlink()
        for path in _stale(files_of(conn), lock):
            path.unlink()
        return damaged
    finally:
        conn.close()


def encrypt(progress=lambda done, total: None) -> None:
    """vault.current 로 저장소를 잠근다. 열쇠 파일을 가장 먼저 쓴다."""
    _space()
    vault.current.state = vault.ON
    vault.current.save()
    _convert_db(vault.current.key("database"))
    _convert_files(True, progress)


def decrypt(progress=lambda done, total: None) -> int:
    """암호화를 푼다. 열쇠 파일을 가장 나중에 지운다. 손상되어 풀지 못한 파일 수를 돌려준다."""
    _space()
    vault.current.state = vault.DECRYPTING
    vault.current.save()
    damaged = _convert_files(False, progress)
    _convert_db(None)
    vault.remove()
    vault.current = None
    return damaged


def unfinished() -> bool:
    """암호화하거나 풀다가 멈춘 저장소인지."""
    if vault.current is None:
        return False
    if vault.current.state == vault.DECRYPTING or paths.database_path().exists() and engine.is_plain(paths.database_path()):
        return True
    if not paths.database_path().exists():
        return False
    conn = _connect()
    try:
        names = files_of(conn)
        return any(not n.endswith(sealed.SUFFIX) for n in names) or bool(_stale(names, True))
    finally:
        conn.close()


def finish(progress=lambda done, total: None) -> None:
    decrypt(progress) if vault.current.state == vault.DECRYPTING else encrypt(progress)
