import json
import shutil
import sqlite3
import time

import pytest

from mlw.core import japanese
from mlw.core.search import FUZZY, search
from mlw.db import dictionary
from mlw.db.dictionary import Dictionary


# ---- 원본 변환 규칙 (dictbuild) ----
def test_split_equivalent():
    from dictbuild.readers import split_equivalent as f
    assert f("en", "edge; to verge, an apple") == [("edge", ""), ("verge", ""), ("apple", "")]
    assert f("en", "put on (clothes)") == [("put on", "")]
    assert f("ja", "はし【端】。へん【辺・偏】") == [("端", "はし"), ("辺", "へん"), ("偏", "へん")]
    assert f("ja", "ジーンズ。バキューム・クリーナー") == [("ジーンズ", "ジーンズ"), ("バキュームクリーナー",) * 2]
    assert f("zh", "边，边上 ") == [("边", ""), ("边上", "")]


@pytest.mark.parametrize("number,marks", [
    ("nu:3 er2", "nǚ ér"), ("xue2 xi2", "xué xí"), ("gui4", "guì"), ("liu2", "liú"), ("de5", "de"), ("hao3", "hǎo"),
    ("Bei3 jing1", "Běi jīng"), ("dou1", "dōu"), ("lu:e4", "lüè"), ("xiong2", "xióng"),
])
def test_pinyin_marks(number, marks):
    from dictbuild.readers import pinyin_marks
    assert pinyin_marks(number) == marks


def test_svg_path_to_absolute():
    from dictbuild.readers import _absolute
    assert _absolute("M10,20c1,2,3,4,5,6s1,1,2,2") == [[10, 20], [11, 22, 13, 24, 15, 26], [17, 28, 16, 27, 17, 28]]
    with pytest.raises(ValueError):
        _absolute("M1,1L2,2")


# ---- 파일 선택 ----
def test_missing_file_falls_back_to_sample(monkeypatch, tmp_path):
    monkeypatch.setenv("MLW_DICTIONARY", str(tmp_path / "none.db"))
    d, notice = dictionary.open_best()
    assert d.is_sample and "없어" in notice
    assert search(d, "사과")


@pytest.mark.parametrize("content", [b"", b"garbage" * 1000])
def test_broken_file_falls_back_to_sample(monkeypatch, tmp_path, content):
    path = tmp_path / "bad.db"
    path.write_bytes(content)
    monkeypatch.setenv("MLW_DICTIONARY", str(path))
    d, notice = dictionary.open_best()
    assert d.is_sample and "손상" in notice
    assert path.read_bytes() == content


def test_other_format_is_refused(monkeypatch, tmp_path):
    path = tmp_path / "한글 폴더 #1" / "old.db"
    path.parent.mkdir()
    conn = sqlite3.connect(path)
    conn.executescript("CREATE TABLE meta(key,value); INSERT INTO meta VALUES('format','1')")
    conn.close()
    with pytest.raises(dictionary.IncompatibleDictionary):
        Dictionary.open(path)


# ---- 실제 사전 ----
def heads(d, q, lang=""):
    return [h.headword for h in search(d, q, lang)]


@pytest.mark.parametrize("query,expected", [
    ("환경", {"environment", "環境", "环境"}), ("협상", {"negotiation", "交渉", "协商"}), ("ㅎㄱ", {"学校", "环境"}),
    ("애매하다", {"曖昧", "含糊"}), ("went", {"go"}), ("食べました", {"食べる"}), ("静かな", {"静か"}),
    ("學習", {"学习", "学習"}), ("xuexi", {"学习"}), ("nü er", {"女儿"}), ("きれい", {"綺麗"}), ("look up", {"look up"}),
    ("enviroment", {"environment"}), ("recieve", {"receive"}), ("べんきゅう", {"勉強"}), ("ice cream", {"ice cream"}),
])
def test_real_queries(real, query, expected):
    assert expected <= set(heads(real, query)[:15])


def test_real_is_read_only(real):
    with pytest.raises(sqlite3.OperationalError):
        real.conn.execute("DELETE FROM entries")


def test_real_size_and_korean_coverage(real):
    counts = real.counts()
    assert counts["en"] > 100_000 and counts["ja"] > 200_000 and counts["zh"] > 100_000
    for lang, level in (("ja", "JLPT%"), ("zh", "HSK%")):
        total, korean = real.conn.execute(
            """SELECT COUNT(*), SUM(EXISTS(SELECT 1 FROM korean k WHERE k.entry_id=e.id AND k.kind<>'cognate'))
               FROM entries e WHERE language=? AND level LIKE ?""", (lang, level)).fetchone()
        assert total > 4000 and korean / total > 0.85


def test_real_polyphone_is_flagged(real):
    kinds = {r[0] for r in real.conn.execute(
        "SELECT DISTINCT k.kind FROM korean k JOIN entries e ON e.id=k.entry_id WHERE e.headword='行' AND e.language='zh'")}
    assert kinds == {"ambiguous"}


def test_real_false_friend_is_not_shown_as_meaning(real):
    # 工夫 는 한국어 '공부'와 한자가 같지만 뜻이 다르다
    e = real.entry(real.find("", "ja", "工夫", "くふう"))
    assert "공부" not in [k["word"] for k in e["korean"] if k["kind"] != "cognate"]


def test_real_hanja(real):
    h = real.hanja("價")
    assert (h["hun"], h["simplified"], h["shinjitai"], h["strokes"]) == ("값 가", "价", "価", 15)
    assert real.hanja("価")["hun"].startswith("값 가")
    assert [len(json.loads(real.hanja(c)["stroke_paths"])) for c in "一木語"] == [1, 4, 14]
    assert "學" in [x["char"] for x in real.search_hanja("배울 학")]
    assert [x["char"] for x in real.search_hanja("学校")] == ["学", "校"]


@pytest.mark.parametrize("query,first", [
    ("gaku", "学"), ("GAKU", "学"), ("yama", "山"), ("taberu", "食"), ("umi", "海"), ("がく", "学"), ("xue", "学"), ("xué", "学"),
])
def test_real_hanja_in_alphabet(real, query, first):
    assert real.search_hanja(query)[0]["char"] == first


def test_real_hanja_alphabet_mixes_pinyin_and_japanese(real):
    found = [h["char"] for h in real.search_hanja("shi")]
    assert {"是", "十", "市", "四"} <= set(found) and len(found) == len(set(found))
    assert "高" in [h["char"] for h in real.search_hanja("ko")]  # こう 를 줄여 쓴 것
    assert real.search_hanja("hello") == [] and real.search_hanja("  ") == []


@pytest.mark.parametrize("word,reading,verb,meaning", [
    ("削り", "けずり", "削る", "깎다"), ("帰り", "かえり", "帰る", "돌아오다"), ("受け", "うけ", "受ける", "받다"),
    ("急ぎ", "いそぎ", "急ぐ", "서두르다"), ("寝", "ね", "寝る", "자다"),
])
def test_real_noun_shows_its_verb(real, word, reading, verb, meaning):
    e = real.entry(real.find("", "ja", word, reading))
    assert e["base_verb"]["headword"] == verb and meaning in [k["word"] for k in e["base_verb"]["korean"]]


def test_real_verb_is_not_shown_without_reason(real):
    for word, reading in (("始まり", "はじまり"), ("削る", "けずる"), ("削り", "はつり"), ("学校", "がっこう")):
        assert real.entry(real.find("", "ja", word, reading))["base_verb"] is None
    english = real.entry(real.find("", "en", "apple"))
    assert english["base_verb"] is None
    # 단어장과 퀴즈에 쓰는 뜻은 단어 자체의 것만 쓴다
    assert "깎다" not in real.meaning(real.find("", "ja", "削り", "けずり"))
    assert search(real, "削り")[0].meaning.startswith("(동사 削る)")


def test_verb_meaning_is_labelled_on_screen(real):
    from mlw.ui.pages.dictionary import entry_html, side_html
    from mlw.ui.theme import Display
    e = real.entry(real.find("", "ja", "削り", "けずり"))
    page = entry_html(e, Display())
    assert "한국어기초사전" in side_html(e, Display(), None, [])
    assert "동사 " in page and "이 단어 자체의 한국어 뜻 자료는 없어" in page and "깎다" in page
    assert "한국어 뜻 자료가 없습니다" not in page


def test_kana_words_are_not_linked_to_verbs():
    assert japanese.verbs_of_noun("あり", "あり") == [] and japanese.verbs_of_noun("削り", "") == []
    assert ("削る", "けずる", "v5r") in japanese.verbs_of_noun("削り", "けずり")


def test_real_examples_have_credit(real):
    missing = real.conn.execute("SELECT COUNT(*) FROM examples WHERE credit=''").fetchone()[0]
    assert missing == 0


def test_real_search_speed(real):
    slow = []
    for q in ("하", "た", "a", "the", "学", "enviroment", "ㄱ", "zzqqxx", "べんきゅう", "shi", "이해할 수 없다"):
        search(real, q)
        start = time.perf_counter()
        search(real, q)
        if (elapsed := time.perf_counter() - start) > 0.5:
            slow.append((q, elapsed))
    assert not slow


def test_real_no_false_fuzzy(real):
    assert all(h.match == FUZZY for h in search(real, "enviroment"))
