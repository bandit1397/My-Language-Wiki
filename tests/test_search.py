import pytest

from mlw.core import romaji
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


@pytest.mark.parametrize("query", ["benkyou", "BENKYOU", "benkyō", "benkyo", "ben kyou"])
def test_japanese_in_alphabet(words, query):
    hit = s.search(words, query)[0]
    assert (hit.headword, hit.match) == ("勉強", "알파벳 발음: べんきょう")


def test_alphabet_respects_language_filter(words):
    assert heads(words, "benkyou", "ja") == ["勉強"]
    assert heads(words, "benkyou", "en") == heads(words, "benkyou", "zh") == []


@pytest.mark.parametrize("query,first,also", [
    ("tabemashita", "食べる", ""), ("toukyou", "東京", ""), ("tokyo", "東京", ""), ("kohi", "珈琲", ""),
    ("gakko", "学校", ""), ("shimbun", "新聞", ""), ("konnichiwa", "今日は", ""), ("tsuzuku", "続く", ""),
    ("make", "make", "負け"), ("sushi", "sushi", "寿司"), ("apple", "apple", "林檎"), ("xuexi", "学习", ""),
    ("ramen", "拉麺", "ラーメン"), ("Ōsaka", "大阪", ""), ("onēsan", "お姉さん", ""),
])
def test_alphabet_with_the_real_dictionary(real, query, first, also):
    found = heads(real, query)
    assert found[0] == first and (not also or also in found[:12])


@pytest.mark.parametrize("text,kana", [
    ("gakkou", "がっこう"), ("matcha", "まっちゃ"), ("kin'en", "きんえん"), ("kinen", "きねん"), ("onna", "おんな"),
    ("honn", "ほん"), ("sinbun", "しんぶん"), ("shimbun", "しんぶん"), ("tya", "ちゃ"), ("ra-men", "らーめん"),
    ("fairu", "ふぁいる"), ("Ōsaka", "おうさか"), ("nyuusu", "にゅうす"), ("wo", "を"),
])
def test_romaji_as_written(text, kana):
    assert romaji.readings(text)[0] == kana


def test_romaji_guesses():
    assert "おおさか" in romaji.readings("Ōsaka") and "こーひー" in romaji.readings("koohii")
    assert "こんにちは" in romaji.readings("konnichiwa") and "ぱーてぃー" in romaji.readings("paatii")


@pytest.mark.parametrize("text", ["", " ", "-", "'", "hello", "xuexi", "abc1", "勉強", "공부", "a" * 41])
def test_not_romaji(text):
    assert romaji.readings(text) == []


def test_romaji_guesses_are_limited():
    assert len(romaji.readings("aiueokakikukekosasisusesotatituteto")) <= romaji.MAX_GUESSES


def test_long_input_is_safe(words):
    s.search(words, "환" * 5000)
    s.search(words, "abc " * 5000)
