import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mlw.core import hardware  # noqa: E402
from mlw.db.database import Database  # noqa: E402
from mlw.db.dictionary import FILE_NAME, Dictionary  # noqa: E402
from mlw.speech import recognize, sound, voice  # noqa: E402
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


@pytest.fixture(autouse=True)
def silent(monkeypatch):
    """시험 중에 스피커와 마이크를 쓰지 않고, 음성 모델은 speech 시험에서만 올린다."""
    import numpy as np

    def play(self, audio, rate):
        self.audio, self.position, self.paused, self.stream = audio, len(audio), False, None

    def start(self, path=None):
        self.stop()
        self.frames, self.level = 16000 * 3, 0.5
        self.blocks = [] if path else [(np.sin(np.arange(48000) / 9) * 8000).astype(np.int16)]
        self.stream = Closed()
        if path:
            sound.save_wav(path, (np.sin(np.arange(48000) / 9) * 8000).astype(np.int16), 16000)

    class Closed:
        def close(self, **_):
            pass
    monkeypatch.setattr(sound.Player, "play", play)
    monkeypatch.setattr(sound.Recorder, "start", start)


@pytest.fixture
def speech():
    if not (voice.available() and recognize.available()):
        pytest.skip("dictdata/voice, dictdata/whisper 가 없음 (python -m dictbuild.fetch)")
    if hardware.available_ram_gb() < voice.NEED_GB + 0.3:
        pytest.skip("빈 메모리가 부족해 음성 모델을 올리지 않음")
    yield
    voice.unload()
    recognize.unload()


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
