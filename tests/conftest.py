import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mlw.db.database import Database  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """시험이 실제 사용자 데이터를 건드리지 않게 한다."""
    monkeypatch.setenv("MLW_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture
def db():
    database = Database(":memory:")
    database.load_sample_dictionary()
    yield database
    database.close()
