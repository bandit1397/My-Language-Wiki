import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mlw.db.database import Database  # noqa: E402
from mlw.db.dictionary import FILE_NAME, Dictionary  # noqa: E402

REAL = Path(__file__).parent.parent / "dictdata" / FILE_NAME


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """시험이 실제 사용자 데이터를 건드리지 않게 한다."""
    monkeypatch.setenv("MLW_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture
def db():
    database = Database(":memory:")
    yield database
    database.close()


@pytest.fixture(scope="session")
def words():
    dictionary = Dictionary.sample()
    yield dictionary
    dictionary.close()


@pytest.fixture(scope="session")
def real():
    """dictbuild 로 만든 실제 사전. 없으면 관련 시험을 건너뛴다."""
    if not REAL.exists():
        pytest.skip("dictdata/mlw_dictionary.db 가 없음 (python -m dictbuild.build)")
    dictionary = Dictionary.open(REAL)
    yield dictionary
    dictionary.close()
