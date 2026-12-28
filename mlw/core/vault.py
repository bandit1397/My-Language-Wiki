"""암호와 열쇠. 암호화는 모두 cryptography 라이브러리가 한다.

자료는 무작위로 만든 열쇠(master)로 잠그고, 그 열쇠를 암호와 복구 코드로 각각 감싸 security.json 에 둔다.
암호 자체나 암호를 알아낼 수 있는 값은 저장하지 않는다. 암호를 바꿔도 자료를 다시 암호화할 필요가 없다.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import unicodedata
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import paths

MIN_PASSWORD = 10
_COST = {"iterations": 3, "lanes": 4, "memory": 65536}  # Argon2id, 64MB. RFC 9106 의 메모리가 적은 환경용 값
_LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # 헷갈리는 I, L, O, U 를 뺀 32자
ON, DECRYPTING = "on", "decrypting"

current: "Vault | None" = None  # 지금 열려 있는 저장소의 열쇠. 암호화하지 않았으면 None


class WrongPassword(Exception):
    pass


class DamagedVault(Exception):
    """security.json 이 없거나 읽을 수 없다."""


def _derive(secret: str, w: dict) -> bytes:
    cost = {k: int(w[k]) for k in _COST}
    if not (1 <= cost["iterations"] <= 20 and 1 <= cost["lanes"] <= 16 and 8192 <= cost["memory"] <= 1 << 20):
        raise DamagedVault  # 남이 고친 파일이 메모리를 다 쓰게 하지 못하게 한다
    return Argon2id(salt=base64.b64decode(w["salt"]), length=32, iterations=cost["iterations"], lanes=cost["lanes"],
                    memory_cost=cost["memory"]).derive(secret.encode("utf-8"))


def _wrap(master: bytes, secret: str, kind: str) -> dict:
    w = {**_COST, "salt": base64.b64encode(os.urandom(16)).decode()}
    nonce = os.urandom(12)
    return {**w, "key": base64.b64encode(nonce + AESGCM(_derive(secret, w)).encrypt(nonce, master, kind.encode())).decode()}


def _password(text: str) -> str:
    return unicodedata.normalize("NFC", text)  # 한글을 어떻게 입력했든 같은 암호로 본다


def _code(text: str) -> str:
    return "".join(c for c in text.upper().replace("O", "0").replace("I", "1").replace("L", "1") if c in _LETTERS)


def new_code() -> str:
    """복구 코드. 120비트."""
    raw = "".join(secrets.choice(_LETTERS) for _ in range(24))
    return "-".join(raw[i:i + 4] for i in range(0, 24, 4))


class Vault:
    def __init__(self, master: bytes, wraps: dict, state: str = ON):
        self._master, self.wraps, self.state = master, wraps, state
        self.used = "password"  # 무엇으로 열었는지: password 또는 recovery

    @classmethod
    def create(cls, password: str) -> "Vault":
        master = os.urandom(32)
        return cls(master, {"password": _wrap(master, _password(password), "password")})

    @classmethod
    def unlock(cls, data: dict, secret: str) -> "Vault":
        """암호 또는 복구 코드로 연다."""
        try:
            for kind, text in (("password", _password(secret)), ("recovery", _code(secret))):
                if (w := data["wraps"].get(kind)) and text and (kind == "password" or len(text) == 24):
                    sealed = base64.b64decode(w["key"])
                    try:
                        master = AESGCM(_derive(text, w)).decrypt(sealed[:12], sealed[12:], kind.encode())
                    except InvalidTag:
                        continue
                    opened = cls(master, data["wraps"], data.get("state", ON))
                    opened.used = kind
                    return opened
        except (KeyError, TypeError, ValueError, AttributeError):
            raise DamagedVault from None
        raise WrongPassword

    def set_password(self, password: str) -> None:
        self.wraps = {**self.wraps, "password": _wrap(self._master, _password(password), "password")}

    def set_recovery(self) -> str:
        """새 복구 코드. 전의 코드는 쓸 수 없게 된다."""
        code = new_code()
        self.wraps = {**self.wraps, "recovery": _wrap(self._master, _code(code), "recovery")}
        return code

    def matches(self, secret: str) -> bool:
        try:
            Vault.unlock(self.data(), secret)
            return True
        except WrongPassword:
            return False

    def key(self, purpose: str, salt: bytes = b"") -> bytes:
        """쓰임마다 다른 열쇠를 만든다."""
        return HKDF(hashes.SHA256(), 32, salt or None, b"mlw " + purpose.encode()).derive(self._master)

    def data(self) -> dict:
        return {"version": 1, "state": self.state, "wraps": self.wraps}

    def save(self) -> None:
        """이 파일을 잃으면 자료를 열 수 없으므로 두 곳에 둔다."""
        for path in files():
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(path.name + ".part")
            with part.open("w", encoding="utf-8") as f:
                json.dump(self.data(), f)
                f.flush()
                os.fsync(f.fileno())
            part.replace(path)


def files(base: Path | None = None) -> tuple[Path, Path]:
    base = base or paths.data_dir()
    return base / "security.json", base / "database" / "security-copy.json"


def load(base: Path | None = None) -> dict | None:
    """security.json 의 내용. 암호화하지 않은 저장소면 None, 두 파일 모두 읽을 수 없으면 DamagedVault."""
    found = False
    for path in files(base):
        if path.exists():
            found = True
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data["version"] == 1 and data["wraps"]["password"]["key"]:
                    return data
            except (OSError, ValueError, KeyError, TypeError):
                continue
    if found:
        raise DamagedVault
    return None


def remove() -> None:
    for path in files():
        path.unlink(missing_ok=True)
