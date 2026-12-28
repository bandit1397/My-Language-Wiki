"""사용자 데이터 폴더 결정. 프로그램(코드) 폴더와 사용자 데이터 폴더는 항상 분리한다.

우선순위
1. 환경변수 MLW_DATA_DIR
2. 휴대용 모드: 실행 파일 옆에 portable.txt 가 있으면 그 옆의 MyLanguageWikiData
3. %LOCALAPPDATA%/MyLanguageWiki
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_CLOUD_MARKERS = ("onedrive", "dropbox", "google drive", "googledrive", "icloud", "naver mybox", "내 드라이브")


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def is_portable() -> bool:
    return is_frozen() and (Path(sys.executable).parent / "portable.txt").exists()


def data_dir() -> Path:
    override = os.environ.get("MLW_DATA_DIR")
    if override:
        return Path(override)
    if is_portable():
        return Path(sys.executable).parent / "MyLanguageWikiData"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "MyLanguageWiki"


def database_path() -> Path:
    return data_dir() / "database" / "mlw.db"


def originals_dir() -> Path:
    """등록한 자료의 원본 사본."""
    return data_dir() / "documents"


def original(stored: str) -> Path:
    """사본의 경로. 자료에 이상한 이름이 들어 있어도 사본 폴더 밖을 가리키지 않게 한다."""
    return originals_dir() / (Path(stored).name or "-")


def inside(origin: str) -> Path | None:
    """프로그램이 직접 만든 원본(붙여 넣은 글, 녹음)이면 그 경로. 사용자의 파일이면 None."""
    path = Path(origin)
    return original(origin) if path.name and (str(path) == path.name or path.parent == originals_dir()) else None


def too_wide(folder: Path) -> bool:
    """통째로 읽어서는 안 되는 폴더: 드라이브 전체, Windows, 프로그램 폴더, 이 프로그램의 자료 폴더."""
    folder, data = folder.resolve(), data_dir().resolve()
    system = [Path(os.environ[k]).resolve() for k in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData") if os.environ.get(k)]
    return (folder == Path(folder.anchor) or data.is_relative_to(folder) or folder.is_relative_to(data)
            or any(folder.is_relative_to(x) or x.is_relative_to(folder) for x in system))


def log_path() -> Path:
    return data_dir() / "logs" / "app.log"


def ensure_dirs() -> None:
    database_path().parent.mkdir(parents=True, exist_ok=True)
    log_path().parent.mkdir(parents=True, exist_ok=True)


def looks_cloud_synced(path: Path) -> bool:
    text = str(path).lower()
    return any(marker in text for marker in _CLOUD_MARKERS)
