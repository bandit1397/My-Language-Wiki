"""오류 기록. 사용자 원문이 섞일 수 있으므로 예외 메시지는 기록하지 않고
예외 종류와 코드 위치만 남긴다."""

from __future__ import annotations

import datetime as dt
import traceback

from . import paths

_MAX_BYTES = 1_000_000


def describe(exc: BaseException) -> str:
    frames = traceback.extract_tb(exc.__traceback__)
    where = " > ".join(f"{f.filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{f.lineno}({f.name})" for f in frames)
    return f"{type(exc).__name__} @ {where}"


def log_exception(exc: BaseException) -> None:
    try:
        path = paths.log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > _MAX_BYTES:
            path.replace(path.with_suffix(".old.log"))
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now().isoformat(timespec='seconds')} {describe(exc)}\n")
    except OSError:
        pass  # 기록 실패가 프로그램을 멈추게 하지 않는다
