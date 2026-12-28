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


def log_path() -> Path:
    return data_dir() / "logs" / "app.log"


def ensure_dirs() -> None:
    database_path().parent.mkdir(parents=True, exist_ok=True)
    log_path().parent.mkdir(parents=True, exist_ok=True)


def looks_cloud_synced(path: Path) -> bool:
    text = str(path).lower()
    return any(marker in text for marker in _CLOUD_MARKERS)
