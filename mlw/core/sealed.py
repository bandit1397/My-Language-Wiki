"""큰 파일을 조각마다 AES-256-GCM 으로 잠그고 읽는다.

형식: 표시(8) + 무작위 값(16) + 조각들. 파일마다 열쇠가 다르고, 조각 번호와 마지막 조각인지가 함께 검증된다.
그래서 내용을 고치거나, 조각을 바꾸거나, 뒤를 잘라 내면 읽을 때 드러난다.
"""

from __future__ import annotations

import io
import os
import uuid
from contextlib import contextmanager
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import paths, vault

MAGIC, CHUNK, TAG = b"MLWSEAL1", 1 << 20, 16
SUFFIX = ".enc"


class Damaged(Exception):
    """열쇠가 다르거나 파일이 바뀌었다."""


def _nonce(number: int, last: bool) -> bytes:
    return number.to_bytes(11, "big") + bytes([last])


class Writer(io.RawIOBase):
    def __init__(self, target, key_for):
        """key_for(salt) 가 이 파일의 열쇠를 준다."""
        salt = os.urandom(16)
        self.target, self.cipher, self.waiting, self.number = target, AESGCM(key_for(salt)), bytearray(), 0
        target.write(MAGIC + salt)

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self.waiting += data
        while len(self.waiting) > CHUNK:  # 마지막 조각은 finish 에서 쓰도록 남긴다
            self._seal(bytes(self.waiting[:CHUNK]), False)
            del self.waiting[:CHUNK]
        return len(data)

    def _seal(self, data: bytes, last: bool) -> None:
        self.target.write(self.cipher.encrypt(_nonce(self.number, last), data, None))
        self.number += 1

    def finish(self) -> None:
        self._seal(bytes(self.waiting), True)
        self.waiting.clear()


class Reader(io.RawIOBase):
    def __init__(self, source, key_for):
        head = source.read(len(MAGIC) + 16)
        if len(head) != len(MAGIC) + 16 or not head.startswith(MAGIC):
            raise Damaged
        self.source, self.cipher, self.number, self.ready, self.at = source, AESGCM(key_for(head[len(MAGIC):])), 0, b"", 0
        self.next = source.read(CHUNK + TAG)
        if not self.next:  # 빈 파일이라도 조각이 하나는 있다
            raise Damaged

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        out = []
        while size != 0:
            if self.at >= len(self.ready):
                if not self.next:
                    break
                block, self.next = self.next, self.source.read(CHUNK + TAG)
                try:
                    self.ready, self.at = self.cipher.decrypt(_nonce(self.number, not self.next), block, None), 0
                except InvalidTag:
                    raise Damaged from None
                self.number += 1
                continue
            piece = self.ready[self.at:] if size < 0 else self.ready[self.at:self.at + size]
            self.at += len(piece)
            out.append(piece)
            size -= len(piece) if size > 0 else 0
        return b"".join(out)


def _file_key(salt: bytes) -> bytes:
    if vault.current is None:
        raise Damaged  # 암호화를 풀 때 손상되어 남겨 둔 파일
    return vault.current.key("file", salt)


def _copy(read, write, cancelled) -> None:
    while block := read(CHUNK):
        if cancelled():
            raise InterruptedError
        write(block)


def name_for(name: str, suffix: str) -> str:
    """저장할 이름. 잠글 때는 내용의 해시가 이름에 드러나지 않게 바꾼다."""
    return vault.current.key("name", name.encode()).hex()[:32] + suffix + SUFFIX if vault.current else name + suffix


@contextmanager
def reading(path: Path):
    """잠긴 파일이면 풀면서 읽는다."""
    with path.open("rb") as f:
        yield Reader(f, _file_key) if path.suffix == SUFFIX else f


def write_from(read, target: Path, cancelled=lambda: False) -> None:
    """read(크기) 가 주는 내용을 저장한다. 이름이 .enc 로 끝나면 잠근다."""
    locked = target.suffix == SUFFIX
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(f"{uuid.uuid4().hex}.part")
    try:
        with part.open("wb") as f:
            writer = Writer(f, _file_key) if locked else f
            _copy(read, writer.write, cancelled)
            if locked:
                writer.finish()
            f.flush()
            os.fsync(f.fileno())
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def temp_dir() -> Path:
    return paths.data_dir() / "temp"


def clean_temp() -> None:
    """꺼지면서 남은 임시 파일을 지운다. 프로그램이 만든 임시 파일만 지운다."""
    found = list(temp_dir().iterdir()) if temp_dir().is_dir() else []
    for path in found + list(paths.originals_dir().glob("*.part")):
        if path.is_file():
            try:
                path.unlink()
            except OSError:
                pass


@contextmanager
def opened(path: Path):
    """파일 경로가 필요한 읽기 도구를 위해, 잠긴 파일을 잠깐 풀어 놓고 끝나면 지운다."""
    if path.suffix != SUFFIX:
        yield path
        return
    temp_dir().mkdir(parents=True, exist_ok=True)
    plain = temp_dir() / (uuid.uuid4().hex + Path(path.stem).suffix)
    try:
        # SHORT_LIVED: 될 수 있으면 디스크에 쓰지 않고 메모리에 두도록 Windows 에 알린다
        with reading(path) as source, open(plain, "wb", opener=lambda p, flags: os.open(p, flags | os.O_SHORT_LIVED)) as f:
            _copy(source.read, f.write, lambda: False)
        yield plain
    except Damaged:
        raise OSError("damaged") from None
    finally:
        try:
            plain.unlink(missing_ok=True)
        except OSError:
            pass  # 읽기 도구가 아직 열고 있으면 다음에 켤 때 clean_temp 가 지운다
