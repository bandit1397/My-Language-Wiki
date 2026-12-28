import pytest

from mlw.core import search as s


def heads(words, query, language=""):
    return [h.headword for h in s.search(words, query, language)]


@pytest.mark.parametrize("query,expected", [
    ("apple", "apple"), ("APPLE", "apple"), ("ａｐｐｌｅ", "apple"), ("put off", "put off"),
    ("べんきょう", "勉強"), ("ベンキョウ", "勉強"), ("こんぴゅーたー", "コンピューター"),
    ("学习", "学习"), ("學習", "学习"), ("xuexi", "学习"), ("xué xí", "学习"), ("xue2 xi2", "学习"),
    ("nǔlì", "努力"), ("nuli", "努力"), ("계약서", "contract"),
])
def test_exact(words, query, expected):
    hit = s.search(words, query)[0]
    assert (hit.headword, hit.match) == (expected, s.EXACT)


def test_korean_meaning_finds_all_languages(words):
    assert {"apple", "林檎", "苹果"} <= set(heads(words, "사과"))


def test_choseong(words):
    assert {"environment", "環境", "环境"} <= set(heads(words, "ㅎㄱ"))


def test_partial_and_prefix(words):
    assert "environment" in heads(words, "viron")
    assert "思い出す" in heads(words, "出す")
    assert heads(words, "neg")[0] == "negotiate"


@pytest.mark.parametrize("typo,expected", [("negociate", "negotiate"), ("enviroment", "environment")])
def test_typo(words, typo, expected):
    hits = s.search(words, typo)
    assert hits[0].headword == expected and hits[0].match == s.FUZZY


def test_language_filter(words):
    assert heads(words, "환경", "ja") == ["環境"]


@pytest.mark.parametrize("query", ["", "   ", "%", "_", '"', "' OR 1=1 --", "a\"b*", "\\", "\U0010ffff", "ㄱ" * 50])
def test_hostile_input_finds_nothing(words, query):
    assert heads(words, query) == []


def test_no_match(words):
    assert heads(words, "zzzzqqqq") == []


def test_english_inflection(words):
    hit = s.search(words, "negotiated")[0]
    assert hit.headword == "negotiate" and hit.match.startswith(s.INFLECTED)


def test_long_input_is_safe(words):
    s.search(words, "환" * 5000)
    s.search(words, "abc " * 5000)
