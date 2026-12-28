"""암호화, 백업, 복원. 가상 자료만 쓴다."""
import json
import os
import shutil

import pytest

from mlw.core import backup, paths, protect, sealed, vault
from mlw.db import engine, schema
from mlw.db.database import Database

PASSWORD, SECRET = "시험용 긴 암호 1", "비밀문장 SECRETWORD"
BIG = os.urandom(sealed.CHUNK * 2) + b"tail"


@pytest.fixture(autouse=True)
def no_vault(request, monkeypatch):
    if "real_cost" not in request.keywords:  # 시험이 빨리 끝나도록 암호 해시의 비용만 낮춘다
        monkeypatch.setattr(vault, "_COST", {"iterations": 1, "lanes": 1, "memory": 8192})
    vault.current = None
    yield
    vault.current = None


def open_db() -> Database:
    return Database(paths.database_path(), vault.current and vault.current.key("database"))


@pytest.fixture
def store():
    """평문 저장소: 문장, Wiki, 처리한 자료 2개, 아직 처리하지 않은 녹음과 붙여 넣은 글."""
    paths.ensure_dirs()
    paths.originals_dir().mkdir()
    db = open_db()
    db.save_text(SECRET, "ko")
    db.wiki.create("비밀 문서", SECRET, "reading")
    for i, (name, data) in enumerate((("a.txt", SECRET.encode()), ("b.pdf", BIG))):
        paths.original(name).write_bytes(data)
        number = db.documents.add(name, rf"C:\없는 폴더\{name}", "txt")
        db.documents.set_stored(number, str(i), name, len(data))
    paths.original("r.recording").write_bytes(SECRET.encode())
    db.documents.add("녹음.wav", "r.recording", "audio")
    paths.original("p.txt").write_bytes(SECRET.encode() + b"2")
    db.documents.add("옛 방식.txt", str(paths.original("p.txt")), "txt")  # 예전 버전은 전체 경로를 적었다
    db.close()


def contents() -> dict:
    db = open_db()
    try:
        files = {}
        for x in db.documents.all():
            with sealed.reading(paths.original(x["stored"]) if x["stored"] else paths.inside(x["origin"])) as f:
                files[x["name"]] = f.read()
        return {"texts": [t["original"] for t in db.saved_texts()], "found": len(db.wiki.search("SECRETWORD")), "files": files}
    finally:
        db.close()


def leaks() -> list[str]:
    needles = (SECRET.encode(), b"SECRETWORD", BIG[:64], "비밀 문서".encode())
    return [str(p) for p in paths.data_dir().rglob("*") if p.is_file() and any(n in p.read_bytes() for n in needles)]


def lock_store() -> str:
    vault.current = vault.Vault.create(PASSWORD)
    code = vault.current.set_recovery()
    protect.encrypt()
    return code


# ---- 암호 ------------------------------------------------------------------
@pytest.mark.real_cost
def test_password_and_recovery_code():
    v = vault.Vault.create(PASSWORD)
    code = v.set_recovery()
    text = json.dumps(v.data())
    assert PASSWORD not in text and code not in text and v._master.hex() not in text
    for secret, used in ((PASSWORD, "password"), (code, "recovery"), (code.lower().replace("-", " "), "recovery")):
        again = vault.Vault.unlock(v.data(), secret)
        assert again.key("x") == v.key("x") and again.used == used
    for wrong in ("", "시험용 긴 암호 2", PASSWORD + " ", vault.new_code()):
        with pytest.raises(vault.WrongPassword):
            vault.Vault.unlock(v.data(), wrong)


def test_hangul_typed_in_another_form_is_the_same_password():
    import unicodedata
    v = vault.Vault.create(unicodedata.normalize("NFD", PASSWORD))
    assert v.matches(PASSWORD)


def test_changing_the_password_keeps_the_key_and_ends_the_old_password():
    v = vault.Vault.create(PASSWORD)
    code, key = v.set_recovery(), v.key("database")
    v.set_password("완전히 새로운 암호")
    assert not v.matches(PASSWORD) and v.matches("완전히 새로운 암호") and v.matches(code)
    assert vault.Vault.unlock(v.data(), "완전히 새로운 암호").key("database") == key
    v.set_recovery()
    assert not v.matches(code)


def test_key_file_has_a_spare_and_refuses_absurd_cost():
    assert vault.load() is None
    v = vault.Vault.create(PASSWORD)
    v.save()
    vault.files()[0].write_text("깨짐", encoding="utf-8")
    assert vault.Vault.unlock(vault.load(), PASSWORD).key("x") == v.key("x")
    vault.files()[1].write_bytes(b"")
    with pytest.raises(vault.DamagedVault):
        vault.load()
    data = json.loads(json.dumps(v.data()))
    data["wraps"]["password"]["memory"] = 1 << 30
    with pytest.raises(vault.DamagedVault):
        vault.Vault.unlock(data, PASSWORD)


# ---- 파일 ------------------------------------------------------------------
@pytest.mark.parametrize("size", [0, 1, sealed.CHUNK - 1, sealed.CHUNK, sealed.CHUNK + 1, sealed.CHUNK * 3])
def test_sealed_file_round_trip(tmp_path, size):
    vault.current = vault.Vault.create(PASSWORD)
    data = os.urandom(size)
    (tmp_path / "in").write_bytes(data)
    with (tmp_path / "in").open("rb") as f:
        sealed.write_from(f.read, tmp_path / "x.pdf.enc")
    with sealed.reading(tmp_path / "x.pdf.enc") as f:
        assert f.read(5) + f.read() == data
    with sealed.opened(tmp_path / "x.pdf.enc") as plain:
        assert plain.suffix == ".pdf" and plain.read_bytes() == data
    assert not plain.exists()


def test_changed_sealed_file_is_noticed(tmp_path):
    vault.current = vault.Vault.create(PASSWORD)
    path = tmp_path / "x.enc"
    with open(tmp_path / "in", "w+b") as f:
        f.write(BIG)
        f.seek(0)
        sealed.write_from(f.read, path)
    good, block = path.read_bytes(), sealed.CHUNK + sealed.TAG
    head = len(sealed.MAGIC) + 16
    swapped = good[:head] + good[head + block:head + 2 * block] + good[head:head + block] + good[head + 2 * block:]
    flipped = bytearray(good)
    flipped[head + 100] ^= 1
    for bad in (flipped, swapped, good[:-1], good[:head + 2 * block], good[:head + block], good[:head], good[:3], b""):
        path.write_bytes(bad)
        with pytest.raises(sealed.Damaged), sealed.reading(path) as f:
            f.read()
    path.write_bytes(good)
    vault.current = vault.Vault.create(PASSWORD)  # 암호가 같아도 열쇠는 다르다
    with pytest.raises(sealed.Damaged), sealed.reading(path) as f:
        f.read()


# ---- 저장소 전체 -----------------------------------------------------------
def test_encrypt_and_decrypt_the_whole_store(store):
    before = contents()
    assert len(before["files"]) == 4 and before["found"] == 1 and leaks()
    lock_store()
    assert leaks() == [] and contents() == before and not protect.unfinished() and protect.leftovers() == 0
    names = [p.name for p in paths.originals_dir().iterdir()]
    assert len(names) == 4 and all(n.endswith(".enc") for n in names)
    db = open_db()
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == len(schema.MIGRATIONS)
    assert db.conn.execute("PRAGMA foreign_key_check").fetchall() == []
    db.close()
    vault.current = vault.Vault.unlock(vault.load(), PASSWORD)
    assert contents() == before
    assert protect.decrypt() == 0
    assert vault.current is None and vault.load() is None and contents() == before


def test_without_the_key_the_database_does_not_open(store):
    lock_store()
    raw = paths.database_path().read_bytes()
    for key in (None, os.urandom(32)):
        with pytest.raises(engine.ERRORS):
            Database(paths.database_path(), key)
    assert paths.database_path().read_bytes() == raw


class Crash(BaseException):
    pass


def crash_after(monkeypatch, count: int) -> None:
    """파일을 바꾸거나 지우는 순간 가운데 count 번째에서 꺼진 것처럼 만든다."""
    from pathlib import Path
    left = [count]
    for name in ("replace", "unlink"):
        real = getattr(Path, name)

        def fake(self, *a, real=real, **k):
            if left[0] <= 0:
                raise Crash
            left[0] -= 1
            return real(self, *a, **k)
        monkeypatch.setattr(Path, name, fake)


@pytest.mark.parametrize("direction", ["encrypt", "decrypt"])
def test_power_loss_at_any_moment_loses_nothing(store, monkeypatch, direction):
    before = contents()
    if direction == "decrypt":
        lock_store()
    else:
        vault.current = vault.Vault.create(PASSWORD)
    first, copy, stopped = vault.current, paths.data_dir().with_name("start"), 0
    shutil.copytree(paths.data_dir(), copy)
    for count in range(100):
        shutil.rmtree(paths.data_dir())
        shutil.copytree(copy, paths.data_dir())
        vault.current = first
        first.state = vault.ON
        with monkeypatch.context() as m:
            crash_after(m, count)
            try:
                getattr(protect, direction)()
                break
            except Crash:
                stopped += 1
        data = vault.load()  # 다시 켠다
        vault.current = vault.Vault.unlock(data, PASSWORD) if data else None
        sealed.clean_temp()
        assert contents() == before, count
        if vault.current and protect.unfinished():
            protect.finish()
            assert contents() == before, count
        if direction == "encrypt" and vault.current:
            assert leaks() == [], count
    assert stopped > 8


def test_not_enough_space_changes_nothing(store, monkeypatch):
    before = contents()
    monkeypatch.setattr(protect.shutil, "disk_usage", lambda p: type("U", (), {"free": 1000}))
    with pytest.raises(protect.NotEnoughSpace):
        lock_store()
    vault.current = None
    assert vault.load() is None and contents() == before


def test_damaged_copy_does_not_block_decrypting(store):
    lock_store()
    db = open_db()
    broken = db.documents.get(1)["stored"]
    db.close()
    paths.original(broken).write_bytes(b"x" * 100)
    assert protect.decrypt() == 1
    assert paths.original(broken).exists() and vault.current is None
    with pytest.raises(sealed.Damaged), sealed.reading(paths.original(broken)):
        pass


# ---- 백업 ------------------------------------------------------------------
@pytest.mark.parametrize("locked", [False, True])
def test_backup_and_restore(store, tmp_path, locked):
    code = lock_store() if locked else ""
    before, target = contents(), tmp_path / "b.mlwbackup"
    assert backup.create(target, "백업 전용 암호 9") == 4
    password = PASSWORD if locked else "백업 전용 암호 9"
    assert SECRET.encode() not in target.read_bytes() and not list(sealed.temp_dir().iterdir())
    db = open_db()  # 백업한 뒤에 자료가 바뀐다
    db.delete_text(1)
    db.documents.delete(1)
    db.close()
    with pytest.raises(vault.WrongPassword):
        backup.prepare(target, "틀린 암호 1234")
    found = backup.prepare(target, code or password)
    assert found["documents"] == 4 and found["encrypted"] == locked
    old = backup.swap()
    assert (old / "database" / "mlw.db").exists() and not (paths.data_dir() / "restore-new").exists()
    vault.current = vault.Vault.unlock(vault.load(), password) if locked else None
    assert vault.load() is None if not locked else True
    assert contents() == before


def test_restore_on_another_computer(store, tmp_path, monkeypatch):
    lock_store()
    before = contents()
    backup.create(tmp_path / "b.mlwbackup")
    monkeypatch.setenv("MLW_DATA_DIR", str(tmp_path / "other"))
    vault.current = None
    paths.ensure_dirs()
    backup.prepare(tmp_path / "b.mlwbackup", PASSWORD)
    backup.swap()
    vault.current = vault.Vault.unlock(vault.load(), PASSWORD)
    assert contents() == before


def test_damaged_backup_is_refused_and_the_store_is_untouched(store, tmp_path):
    target = tmp_path / "b.mlwbackup"
    backup.create(target, PASSWORD)
    good, before = target.read_bytes(), contents()
    head = good.replace(b'"app": "', b'"app": "9')  # 머리말만 고침
    for bad in (good[:-1], good[: len(good) // 2], good[:40], b"", b"hello", good[:-50] + b"\0" * 50, head):
        target.write_bytes(bad)
        with pytest.raises((backup.BadBackup, vault.WrongPassword)):
            backup.prepare(target, PASSWORD)
        assert not (paths.data_dir() / "restore-new").exists() and contents() == before


def test_backup_can_not_write_outside_its_folder(store, tmp_path, monkeypatch):
    import io
    import tarfile
    for name in ("../evil.txt", "documents/../../evil.txt", "/evil.txt", "C:/evil.txt", "logs/app.log", "documents/a:b"):
        v = vault.Vault.create(PASSWORD)
        head = json.dumps({"format": 1, "wraps": v.wraps}).encode()
        with (tmp_path / "x").open("wb") as out:
            out.write(backup.MAGIC + len(head).to_bytes(4, "big") + head)
            writer = sealed.Writer(out, backup._key(v, head))
            with tarfile.open(fileobj=writer, mode="w|") as tar:
                entry = tarfile.TarInfo(name)
                entry.size = 3
                tar.addfile(entry, io.BytesIO(b"bad"))
            writer.finish()
        with pytest.raises(backup.BadBackup):
            backup.prepare(tmp_path / "x", PASSWORD)
    assert not list(tmp_path.rglob("evil*"))


def test_power_loss_while_restoring(store, tmp_path, monkeypatch):
    from pathlib import Path
    backup.create(tmp_path / "b.mlwbackup", PASSWORD)
    before, real = contents(), Path.rename
    db = open_db()
    db.delete_text(1)
    db.close()
    copy = tmp_path / "start"
    shutil.copytree(paths.data_dir(), copy)
    for count in range(5):
        shutil.rmtree(paths.data_dir())
        shutil.copytree(copy, paths.data_dir())
        backup.prepare(tmp_path / "b.mlwbackup", PASSWORD)
        left = [count]

        def fake(self, target):
            if left[0] <= 0:
                raise Crash
            left[0] -= 1
            return real(self, target)
        with monkeypatch.context() as m:
            m.setattr(Path, "rename", fake)
            try:
                backup.swap()
            except Crash:
                pass
        assert backup.finish_swap() == (count < 4)
        assert contents() == before and len(list(paths.data_dir().glob("복원 전 자료 *"))) == 1


def test_cancelled_backup_leaves_no_file(store, tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    with pytest.raises(InterruptedError):
        backup.create(folder / "b.mlwbackup", PASSWORD, cancelled=lambda: True)
    assert list(folder.iterdir()) == []


# ---- 그 밖 -----------------------------------------------------------------
def test_stored_names_and_folders_stay_in_bounds(tmp_path):
    assert paths.original(r"..\..\mlw.db").parent == paths.originals_dir()
    assert paths.inside(r"C:\Users\a\글.txt") is None and paths.inside("abc.txt") == paths.originals_dir() / "abc.txt"
    assert paths.too_wide(tmp_path) and paths.too_wide(paths.data_dir() / "documents")
    assert paths.too_wide(tmp_path / tmp_path.anchor) and paths.too_wide(type(tmp_path)(os.environ["SystemRoot"]) / "System32")
    assert not paths.too_wide(tmp_path / "자료")


def test_temporary_files_are_cleaned_but_others_stay(store):
    sealed.temp_dir().mkdir()
    (sealed.temp_dir() / "left.pdf").write_bytes(b"x")
    paths.original("half.part").write_bytes(b"x")
    sealed.clean_temp()
    assert not list(sealed.temp_dir().iterdir()) and len(list(paths.originals_dir().iterdir())) == 4


def test_readers_leave_no_plain_copy(tmp_path):
    """끝까지 읽을 때, 중간에 그만둘 때, 손상된 파일일 때 모두 임시 파일이 남지 않아야 한다."""
    import make_files as make
    from PIL import Image

    from mlw.ingest import extract
    vault.current = vault.Vault.create(PASSWORD)
    make.text_pdf(tmp_path / "a.pdf", ["first page of text", "second page of text"])
    pages = [Image.new("RGB", (60, 60), c) for c in ("red", "blue")]
    pages[0].save(tmp_path / "a.tif", save_all=True, append_images=pages[1:])
    make.docx(tmp_path / "a.docx", ["one", "two"])
    make.hwp(tmp_path / "a.hwp", ["하나", "둘"])
    (tmp_path / "a.txt").write_text("글", encoding="utf-8")
    for name in ("pdf", "tif", "docx", "hwp", "txt", "png", "xlsx", "pptx", "hwpx", "mp3", "wav"):
        good = tmp_path / f"a.{name}"
        for data in ([good.read_bytes(), good.read_bytes()[:-40]] if good.exists() else []) + [b"broken" * 50]:
            locked = tmp_path / f"x.{name}.enc"
            (tmp_path / "in").write_bytes(data)
            with (tmp_path / "in").open("rb") as f:
                sealed.write_from(f.read, locked)
            for limit in (1, 99):
                try:
                    with sealed.opened(locked) as plain:
                        for i, _ in enumerate(extract.parts(plain, extract.kind_of(good), lambda image: "글")):
                            if i + 1 >= limit:
                                break
                except extract.ExtractError:
                    pass
                assert list(sealed.temp_dir().iterdir()) == [], (name, limit)


def test_audit_log_keeps_the_latest(db):
    for i in range(1010):
        db.log("lock", str(i))
    assert [x["detail"] for x in db.audit(2)] == ["1009", "1008"] and len(db.audit(5000)) == 1000
