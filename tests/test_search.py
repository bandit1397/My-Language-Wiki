import pytest

from mlw.core import search as s


def words(db, query, language=""):
    return [h.headword for h in s.search(db.conn, query, language)]


@pytest.mark.parametrize("query,expected", [
    ("apple", "apple"), ("APPLE", "apple"), ("ａｐｐｌｅ", "apple"), ("put off", "put off"),
    ("べんきょう", "勉強"), ("ベンキョウ", "勉強"), ("こんぴゅーたー", "コンピューター"),
    ("学习", "学习"), ("學習", "学习"), ("xuexi", "学习"), ("xué xí", "学习"), ("xue2 xi2", "学习"),
    ("nǔlì", "努力"), ("nuli", "努力"), ("계약서", "contract"),
])
def test_exact(db, query, expected):
    hit = s.search(db.conn, query)[0]
    assert (hit.headword, hit.match) == (expected, s.EXACT)


def test_korean_meaning_finds_all_languages(db):
    assert {"apple", "林檎", "苹果"} <= set(words(db, "사과"))


def test_choseong(db):
    assert {"environment", "環境", "环境"} <= set(words(db, "ㅎㄱ"))


def test_partial_and_prefix(db):
    assert "environment" in words(db, "viron")
    assert "思い出す" in words(db, "出す")
    assert words(db, "neg")[0] == "negotiate"


@pytest.mark.parametrize("typo,expected", [("negociate", "negotiate"), ("enviroment", "environment")])
def test_typo(db, typo, expected):
    hits = s.search(db.conn, typo)
    assert hits[0].headword == expected and hits[0].match == s.FUZZY


def test_language_filter(db):
    assert words(db, "환경", "ja") == ["環境"]


@pytest.mark.parametrize("query", ["", "   ", "%", "_", '"', "' OR 1=1 --", "a\"b*", "\\", "\U0010ffff", "ㄱ" * 50])
def test_hostile_input_finds_nothing(db, query):
    assert words(db, query) == []


def test_no_match(db):
    assert words(db, "zzzzqqqq") == []
