import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mlw.core import hardware  # noqa: E402
from mlw.db.database import Database  # noqa: E402
from mlw.db.dictionary import FILE_NAME, Dictionary  # noqa: E402
from mlw.wiki import semantic  # noqa: E402

REAL = Path(__file__).parent.parent / "dictdata" / FILE_NAME


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """시험이 실제 사용자 데이터를 건드리지 않게 한다."""
    monkeypatch.setenv("MLW_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture(autouse=True)
def no_meaning_model(request, monkeypatch):
    """의미 검색 모델은 필요한 시험(meaning)에서만 올린다."""
    if "meaning" not in request.fixturenames:
        monkeypatch.setattr(semantic, "available", lambda: False)


@pytest.fixture
def meaning():
    if not semantic.available():
        pytest.skip("dictdata/embedding 이 없음 (python -m dictbuild.fetch)")
    if hardware.available_ram_gb() < semantic.NEED_GB:
        pytest.skip("빈 메모리가 부족해 의미 검색 모델을 올리지 않음")
    yield semantic
    semantic.unload()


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
