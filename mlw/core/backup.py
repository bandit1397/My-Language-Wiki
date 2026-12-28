"""암호화한 백업 파일 만들기와 복원.

형식: 표시 + 머리말 길이(4) + 머리말(JSON) + sealed 형식으로 잠근 tar.
머리말에는 암호로 감싼 열쇠와 만든 날짜만 있다. 머리말을 고치면 열쇠가 달라져 열리지 않는다.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import re
import shutil
import tarfile
from pathlib import Path

from .. import __version__
from ..db import engine, schema
from . import paths, protect, sealed, vault

MAGIC, SUFFIX = b"MLWBACK1", ".mlwbackup"
_NAME = re.compile(r"database/mlw\.db|security\.json|documents/[0-9A-Za-z][0-9A-Za-z._-]{0,150}")
ITEMS = ("security.json", "database", "documents")


class BadBackup(Exception):
    """백업 파일이 아니거나 손상되었다."""


class NewerBackup(Exception):
    pass


def _key(v: vault.Vault, head: bytes):
    return lambda salt: v.key("backup " + hashlib.sha256(head).hexdigest(), salt)


def _header(f) -> tuple[bytes, dict]:
    try:
        if f.read(len(MAGIC)) != MAGIC:
            raise BadBackup
        size = int.from_bytes(f.read(4), "big")
        if not 0 < size < 20_000:
            raise BadBackup
        head = f.read(size)
        data = json.loads(head)
        if data["format"] != 1:
            raise NewerBackup
        return head, data
    except (ValueError, KeyError, TypeError):
        raise BadBackup from None


def info(path: Path) -> dict:
    """백업을 만든 날짜와 프로그램 버전. 아직 검증하지 않은 값이다."""
    with path.open("rb") as f:
        return _header(f)[1]


def create(target: Path, password: str = "", progress=lambda done, total: None, cancelled=lambda: False) -> int:
    """백업을 만들고 처음부터 끝까지 다시 읽어 확인한다. 넣은 자료 파일 수를 돌려준다.

    암호화한 저장소는 지금의 암호와 복구 코드로 열린다. 아니면 password 로 잠근다.
    """
    v = vault.current or vault.Vault.create(password)
    database = paths.database_path()
    sealed.temp_dir().mkdir(parents=True, exist_ok=True)
    snapshot = sealed.temp_dir() / "backup.db"
    conn = engine.connect(database, vault.current and vault.current.key("database"))
    try:
        conn.execute("BEGIN IMMEDIATE")  # 복사하는 동안 다른 곳에서 쓰지 못하게 한다
        shutil.copyfile(database, snapshot)
        names = protect.files_of(conn)
        conn.rollback()
    finally:
        conn.close()
    files = [paths.original(n) for n in names if _NAME.fullmatch("documents/" + n)]
    total = snapshot.stat().st_size + sum(p.stat().st_size for p in files)
    head = json.dumps({"format": 1, "app": __version__, "created": dt.datetime.now().isoformat(timespec="seconds"),
                       "encrypted": vault.current is not None, "size": total, "wraps": v.wraps}).encode()
    part, done = target.with_name(target.name + ".part"), 0

    class Counting(io.RawIOBase):
        def __init__(self, f):
            self.f = f

        def read(self, size=-1):
            nonlocal done
            if cancelled():
                raise InterruptedError
            data = self.f.read(size)
            done += len(data)
            progress(done, total * 2)
            return data
    try:
        if shutil.disk_usage(target.parent).free < total + (50 << 20):
            raise OSError(28, "disk full")
        with part.open("wb") as out:
            out.write(MAGIC + len(head).to_bytes(4, "big") + head)
            writer = sealed.Writer(out, _key(v, head))
            with tarfile.open(fileobj=writer, mode="w|", format=tarfile.PAX_FORMAT) as tar:
                def add(name: str, path: Path) -> None:
                    entry = tarfile.TarInfo(name)
                    entry.size = path.stat().st_size
                    with path.open("rb") as f:
                        tar.addfile(entry, Counting(f))
                add("database/mlw.db", snapshot)
                if vault.current:
                    data = json.dumps(vault.current.data()).encode()
                    entry = tarfile.TarInfo("security.json")
                    entry.size = len(data)
                    tar.addfile(entry, io.BytesIO(data))
                for path in files:
                    add("documents/" + path.name, path)
            writer.finish()
        with part.open("rb") as f:
            _header(f)
            reader = sealed.Reader(f, _key(v, head))
            while block := reader.read(sealed.CHUNK):
                if cancelled():
                    raise InterruptedError
                done += len(block)
                progress(min(done, total * 2), total * 2)
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
        snapshot.unlink(missing_ok=True)
    return len(files)


# ---- 복원 ------------------------------------------------------------------
def _staging() -> Path:
    return paths.data_dir() / "restore-new"


def _journal() -> Path:
    return paths.data_dir() / "restore.json"


def discard() -> None:
    """꺼내 놓고 쓰지 않은 백업 내용을 지운다."""
    if not _journal().exists() and _staging().is_dir():
        shutil.rmtree(_staging(), ignore_errors=True)


def prepare(source: Path, secret: str, progress=lambda done, total: None, cancelled=lambda: False) -> dict:
    """백업을 따로 꺼내고 열리는지 확인한다. 지금 자료는 건드리지 않는다. {문서 수, 단어 수, 만든 날짜, 암호화}를 돌려준다."""
    discard()
    folder = _staging()
    folder.mkdir(parents=True)
    try:
        with source.open("rb") as f:
            head, data = _header(f)
            v = vault.Vault.unlock(data, secret)
            size = max(int(data.get("size", 0)), source.stat().st_size)
            if shutil.disk_usage(folder).free < size + (50 << 20):
                raise OSError(28, "disk full")
            done = 0
            reader = sealed.Reader(f, _key(v, head))
            with tarfile.open(fileobj=reader, mode="r|") as tar:
                for entry in tar:
                    if not entry.isreg() or not _NAME.fullmatch(entry.name) or ".." in entry.name:
                        raise BadBackup  # 정해진 자리 밖에는 쓰지 않는다
                    path = folder / entry.name
                    path.parent.mkdir(exist_ok=True)
                    content = tar.extractfile(entry)
                    with path.open("xb") as out:
                        while block := content.read(sealed.CHUNK):
                            if cancelled():
                                raise InterruptedError
                            out.write(block)
                            done += len(block)
                            progress(done, size)
            while reader.read(sealed.CHUNK):  # 끝까지 검증한다
                pass
        encrypted = (folder / "security.json").exists()
        database = folder / "database" / "mlw.db"
        if not database.exists() or engine.is_plain(database) == encrypted:
            raise BadBackup
        if encrypted:
            shutil.copyfile(folder / "security.json", folder / "database" / "security-copy.json")
        conn = engine.connect(database, v.key("database") if encrypted else None)
        try:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BadBackup
            if conn.execute("PRAGMA user_version").fetchone()[0] > len(schema.MIGRATIONS):
                raise NewerBackup
            return {"documents": conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
                    "words": conn.execute("SELECT COUNT(*) FROM vocabulary").fetchone()[0], "created": str(data.get("created", ""))[:16],
                    "encrypted": encrypted}
        finally:
            conn.close()
    except (sealed.Damaged, tarfile.TarError, FileExistsError, vault.DamagedVault, EOFError, *engine.ERRORS):
        discard()
        raise BadBackup from None
    except BaseException:
        discard()
        raise


def swap() -> Path:
    """꺼내 놓은 자료로 바꾼다. 지금 자료는 지우지 않고 '복원 전 자료' 폴더로 옮긴다. DB 를 닫은 뒤에 부른다."""
    base = paths.data_dir()
    old = f"복원 전 자료 {dt.datetime.now():%Y-%m-%d %H%M%S}"
    part = _journal().with_name("restore.json.part")
    part.write_text(json.dumps({"old": old, "items": [x for x in ITEMS if (base / x).exists()]}), encoding="utf-8")
    part.replace(_journal())
    finish_swap()
    return base / old


def finish_swap() -> bool:
    """바꾸다가 꺼졌으면 이어서 끝낸다. 켤 때마다 부른다. 이어서 한 일이 있으면 True."""
    if not _journal().exists():
        return False
    base, plan = paths.data_dir(), json.loads(_journal().read_text(encoding="utf-8"))
    old = base / Path(plan["old"]).name
    old.mkdir(exist_ok=True)
    for name in plan["items"]:
        if name in ITEMS and not (old / name).exists():
            (base / name).rename(old / name)
    for name in ITEMS:
        if (_staging() / name).exists():
            (_staging() / name).rename(base / name)
    _journal().unlink()
    shutil.rmtree(_staging(), ignore_errors=True)
    return True
