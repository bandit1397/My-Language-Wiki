import wave
from pathlib import Path

import numpy as np
import pytest

from mlw.core import hardware
from mlw.core.lowmemory import LowMemory
from mlw.ingest import extract
from mlw.speech import decode, g2p, numbers, recognize, sound, voice
from mlw.speech.compare import compare

lexicon = pytest.mark.skipif(not (voice.folder() / "english.json").exists(), reason="dictdata/voice 가 없음")


def tone(seconds: float, rate: int, hz: float = 440):
    return (np.sin(2 * np.pi * hz * np.arange(int(seconds * rate)) / rate) * 9000).astype(np.int16)


def pitch(audio, rate: int) -> float:
    return np.argmax(np.abs(np.fft.rfft(audio[:rate].astype(float)))) * rate / len(audio[:rate])


# ---- 숫자 ----------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("in 2024", "in twenty twenty four"), ("in 2005", "in two thousand five"), ("1,250 people", "one thousand two hundred fifty people"),
    ("$3.50", "three dollars and fifty cents"), ("$3 million", "three million dollars"), ("12.5%", "twelve point five percent"),
    ("the 21st", "the twenty first"), ("at 9:05", "at nine oh five"), ("$1", "one dollar"), ("0", "zero"), ("1900", "nineteen hundred")])
def test_english_numbers(text, expected):
    assert numbers.english_text(text) == expected


@pytest.mark.parametrize("n, zh, ja", [(0, "零", "零"), (10, "十", "十"), (110, "一百一十", "百十"), (105, "一百零五", "百五"), (2024, "二千零二十四", "二千二十四"),
                                       (10000, "一万", "一万"), (12345, "一万二千三百四十五", "一万二千三百四十五"), (100001, "十万零一", "十万一")])
def test_han_numbers(n, zh, ja):
    assert numbers.han(n, True) == zh and numbers.han(n, False) == ja


def test_chinese_number_text():
    assert numbers.chinese_text("2024年买2本，85%") == "二零二四年买两本，百分之八十五"
    assert numbers.chinese_text("3.14") == "三点一四"


@pytest.mark.parametrize("text, kana", [
    ("300円", "さんびゃくえん"), ("2本", "にほん"), ("3本", "さんぼん"), ("1本", "いっぽん"), ("9時10分", "くじじゅっぷん"), ("4月", "しがつ"),
    ("8回", "はっかい"), ("学校へ行こうと思う。", "がっこーえいこーとおもう"), ("先生は", "せんせーわ"), ("こんにちは", "こんにちわ")])
def test_japanese_sounds(text, kana):
    assert "".join(k for _, k in g2p.japanese_kana(text)) == kana


# ---- 발음 기호 -------------------------------------------------------------
def test_pinyin_syllables():
    assert g2p.syllable("xué") == "ɕɥe↗" and g2p.syllable("shì") == "ʂɨ↘" and g2p.syllable("nǚ") == "ny↓" and g2p.syllable("jiǔ") == "ʨjou↓"
    assert g2p.syllable("hello!") == ""


def test_chinese_tone_changes(real):
    def pinyin(text):
        return " ".join(s for _, sounds in g2p.chinese_pinyin(text, real) for s in sounds)
    assert pinyin("不是").startswith("bú") and pinyin("一定").startswith("yí") and pinyin("第一天").startswith("dì yī")


@lexicon
def test_english_sounds():
    sounds, guessed = g2p.phonemes("The apple and the book.", "en")
    assert sounds.startswith("ði") and " ðə " in sounds and sounds.endswith(".") and guessed == []
    assert g2p.phonemes("I read it zorbified.", "en")[1] == ["zorbified"]  # 추측한 단어를 알려 준다


@lexicon
def test_every_symbol_is_known_to_the_model(real):
    import json

    from mlw.study import reading
    vocab = json.loads((voice.folder() / "tokenizer.json").read_text(encoding="utf-8"))["model"]["vocab"]
    for p in reading.builtin():
        for text, _ in p["sentences"]:
            sounds, _ = g2p.phonemes(text, p["language"], words=real)
            assert sounds and not set(sounds) - set(vocab), text


def test_long_text_is_split():
    parts = voice.pieces("abc def, " * 200)
    assert max(map(len, parts)) <= voice.MAX_TOKENS and "".join(parts).replace(" ", "") == "abcdef," * 200


# ---- 소리 ------------------------------------------------------------------
@pytest.mark.parametrize("speed", [0.5, 0.75, 1.5, 2.0])
def test_speed_changes_length_but_not_pitch(speed):
    audio = tone(3, 24000)
    out = sound.stretch(audio, speed, 24000)
    assert abs(len(out) - len(audio) / speed) < 2 and abs(pitch(out, 24000) - 440) < 3 and np.abs(out[2000:-2000]).max() < 10500


def test_resample_removes_sounds_that_do_not_fit():
    low, high = sound.resample(tone(1, 44100), 44100, 16000), sound.resample(tone(1, 44100, 12000), 44100, 16000)
    assert len(low) == 16000 and abs(pitch(low, 16000) - 440) < 2 and np.abs(high[100:-100]).max() < 400


def test_wav_is_read_in_two_ways(tmp_path):
    sound.save_wav(tmp_path / "a.wav", tone(2, 44100), 44100)
    for audio in (decode.read(tmp_path / "a.wav"), decode._media_foundation(tmp_path / "a.wav", lambda: False)):
        assert abs(len(audio) - 32000) < 400 and abs(pitch(audio, 16000) - 440) < 2


def test_stereo_is_mixed(tmp_path):
    with wave.open(str(tmp_path / "s.wav"), "wb") as f:
        f.setparams((2, 2, 16000, 0, "NONE", ""))
        f.writeframes(np.stack([np.full(1600, 1000), np.full(1600, 3000)], 1).astype("<i2").tobytes())
    assert set(decode.read(tmp_path / "s.wav")) == {2000}


@pytest.mark.parametrize("name", ["a.mp3", "a.wav", "a.mp4"])
def test_broken_audio_is_reported(tmp_path, name):
    (tmp_path / name).write_bytes(b"#EXTM3U\nhttp://192.0.2.1/x.mp3\n" * 50)
    with pytest.raises(sound.SoundError):
        decode.read(tmp_path / name)


# ---- 비교 ------------------------------------------------------------------
def test_compare_english():
    assert compare("It takes 15 minutes, doesn't it?", "it takes fifteen minutes doesn't it", "en").perfect
    r = compare("She went to the old school.", "she want to school", "en")
    assert [t for t, ok in r.units if ok is False] == ["went", "the", "old"] and (r.right, r.total) == (3, 6)
    assert compare("Go home.", "go right home", "en").extra == ["right"]
    assert compare("Go.", "", "en").right == 0


def test_compare_japanese_by_reading():
    assert compare("朝ご飯を食べた。", "あさごはんをたべた", "ja").perfect
    r = compare("朝ご飯を食べた。", "昼ご飯を食べた", "ja")
    assert not r.perfect and r.right >= r.total - 1


def test_compare_chinese(real):
    assert compare("会议推迟了。", "會議推遲了", "zh", real).perfect
    assert not compare("他在家。", "她在家。", "zh", real).perfect
    assert compare("他在家。", "她在家。", "zh", real, by_sound=True).perfect  # 소리가 같다


# ---- 자료 등록 ---------------------------------------------------------------
def test_long_audio_is_cut_in_quiet_places():
    audio = np.tile(tone(1, 16000), 700)
    audio[16000 * 302:16000 * 303] = 0
    edges = extract.cuts(audio, 16000)
    assert len(edges) == 4 and edges[0] == 0 and edges[-1] == len(audio) and 302 <= edges[1] / 16000 <= 303


def test_audio_parts_resume_and_keep_times(tmp_path, monkeypatch):
    sound.save_wav(tmp_path / "long.wav", tone(620, 8000), 8000)
    monkeypatch.setattr(recognize, "available", lambda: True)
    monkeypatch.setattr(recognize, "transcribe", lambda audio, cancelled: ("en", [recognize.Segment(1.0, 2.5, "Hello."), recognize.Segment(3, 4, "Bye.")]))
    parts = list(extract.parts(tmp_path / "long.wav", "audio", start=1))
    assert [p.position for p in parts] == [1] and parts[0].total == 2 and parts[0].method == "speech"
    start = parts[0].segments[0][0]
    assert 295 <= start - 1 <= 305 and parts[0].text == "Hello.\nBye."


def test_low_memory_does_not_load_models(tmp_path, monkeypatch):
    sound.save_wav(tmp_path / "a.wav", tone(1, 16000), 16000)
    monkeypatch.setattr(hardware, "available_ram_gb", lambda: 0.3)
    recognize.unload()
    voice.unload()
    voice._cache.clear()
    with pytest.raises(LowMemory):
        recognize.transcribe(tone(1, 16000))
    monkeypatch.setattr(recognize, "available", lambda: True)
    with pytest.raises(extract.ExtractError, match="메모리"):
        list(extract.parts(tmp_path / "a.wav", "audio"))
    if voice.available():
        with pytest.raises(LowMemory):
            voice.synthesize("你好", "zh")


# ---- 실제 모델 ----------------------------------------------------------------
def test_models_understand_their_own_speech(speech, real):
    texts = {"en": "The meeting was postponed until next week.", "ja": "私の町の商店街では、この十年で店の数が半分に減った。",
             "zh": "她包的饺子又大又好吃，全家人都喜欢。"}  # 뒤의 두 문장은 16비트로 계산하면 소리가 사라졌다
    audio = {k: voice.synthesize(v, k, words=real)[0] for k, v in texts.items()}
    voice.unload()
    for k, text in texts.items():
        heard = recognize.transcribe(sound.resample(audio[k], voice.RATE, recognize.RATE).astype(np.int16), k)[1]
        r = compare(text, " ".join(s.text for s in heard), k, real, by_sound=True)
        assert r.right >= r.total * 0.8, k
    assert recognize.transcribe(np.zeros(32000, np.int16), "en")[1] == []
