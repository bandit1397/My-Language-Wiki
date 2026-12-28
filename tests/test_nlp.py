import sys

import pytest

from mlw.nlp import chinese, english, hangul, japanese
from mlw.nlp.analyzer import analyze


def names(a):
    return [p.name for p in a.grammar]


def token(a, surface):
    return next(t for t in a.tokens if t.surface == surface)


def rebuilt(a):
    return "".join(t.surface + (" " if t.space_after else "") for t in a.tokens)


@pytest.mark.parametrize("language,text", [
    ("ja", "食べさせられなかったので、先生に行ってもらいました。"), ("ja", "「はい」と言った…！？"), ("ja", "ABC123を買う。"),
    ("zh", "这本书是我昨天在北京买的。"), ("zh", "iPhone 15很贵，对吧？"), ("zh", "𠮷野家"), ("zh", "。"),
    ("en", "I can't believe it's $5.50, really!"), ("en", "Hello"), ("en", "..."), ("ja", "。"),
])
def test_no_text_is_lost(real, language, text):
    a = analyze(text, language, real)
    assert rebuilt(a).replace(" ", "") == text.replace(" ", "")
    assert "".join(t for t, _ in a.chunks).replace(" ", "") == text.replace(" ", "")


def test_korean_is_not_supported(words):
    with pytest.raises(ValueError):
        analyze("안녕하세요.", "ko", words)


def test_japanese(real):
    a = analyze("食べさせられなかったので、先生に行ってもらいました。", "ja", real)
    assert {"사역수동형", "부정형", "~てもらう", "~ので"} <= set(names(a))
    assert token(a, "食べ").lemma == "食べる" and "먹다" in token(a, "食べ").meaning
    assert "2그룹" in token(a, "食べ").note
    assert token(a, "食べ").ruby == [("食", "た"), ("べ", "")]
    assert all(w != "真下" for w, _, _ in a.expressions)
    b = analyze("高い物が必ずしもいいとは限らない。", "ja", real)
    assert "~とは限らない" in names(b) and ("物が", "S") in b.chunks
    assert "必ずしも" in [w for w, _, _ in b.expressions]


@pytest.mark.parametrize("surface,reading,expected", [
    ("お茶", "おちゃ", [("お", ""), ("茶", "ちゃ")]), ("行っ", "いっ", [("行", "い"), ("っ", "")]),
    ("ひらがな", "ひらがな", [("ひらがな", "")]), ("学校", "がっこう", [("学校", "がっこう")]),
])
def test_furigana(surface, reading, expected):
    assert japanese.furigana(surface, reading) == expected


@pytest.mark.parametrize("text,expected", [
    ("我把苹果吃完了。", {"把자문", "결과보어"}), ("他被老师批评了。", {"被자문"}), ("这本书是我昨天买的。", {"是……的 구문", "양사"}),
    ("今天比昨天冷。", {"비교문"}), ("他跑得很快。", {"정도보어"}), ("你看得懂吗？", {"가능보어"}), ("我去过北京。", {"경험의 过"}),
    ("虽然很累，但是我很高兴。", {"접속 표현"}), ("我不去。", {"성조 변화"}),
])
def test_chinese_grammar(real, text, expected):
    assert expected <= set(names(analyze(text, "zh", real)))


@pytest.mark.parametrize("text,expected", [
    ("请把门关上。", ["请", "把", "门", "关上", "。"]), ("这本书很好。", ["这", "本", "书", "很", "好", "。"]),
])
def test_chinese_segmentation(real, text, expected):
    assert chinese.segment(text, real) == expected


def test_chinese_details(real):
    a = analyze("我每天学习汉语。", "zh", real)
    assert token(a, "学习").reading == "xué xí" and a.traditional == "我每天學習漢語。"
    assert ("跑", "V") in analyze("他跑得很快。", "zh", real).chunks
    assert ("快", "C") in analyze("他跑得很快。", "zh", real).chunks


def test_english(real):
    a = analyze("The report that she submitted yesterday was approved by the manager.", "en", real)
    assert a.chunks[0] == ("The report that she submitted yesterday", "S") and a.chunks[1] == ("was approved", "V")
    assert {"수동태", "관계사"} <= set(names(a))
    assert ("관계절", "that she submitted yesterday") in a.clauses
    b = analyze("Having finished his work, he put the meeting off until Friday.", "en", real)
    assert "put off" in [w for w, _, _ in b.expressions]
    assert ("분사구문", "Having finished his work") in b.clauses


def test_english_and_chinese_work_without_parser(real, monkeypatch):
    monkeypatch.setattr(english, "_nlp", None)
    monkeypatch.setattr(chinese, "_nlp", None)
    monkeypatch.setitem(sys.modules, "spacy", None)
    a = analyze("She went home.", "en", real)
    assert token(a, "went").lemma == "go" and "단어만" in a.limits
    assert "把자문" in names(analyze("我把苹果吃了。", "zh", real))


def test_works_with_sample_dictionary(words):
    for language, text in (("ja", "勉強します。"), ("zh", "我学习。"), ("en", "I eat an apple.")):
        assert rebuilt(analyze(text, language, words)) == text


def test_hangul_sounds():
    assert hangul.kana("がっこう") == "갓코우" and hangul.kana("しゃしん") == "샤신"
    assert [hangul.pinyin_syllable(s) for s in ("běi", "jīng", "xué", "zhōng", "nǚ", "shì", "quán")] == \
        ["베이", "징", "쉐", "중", "뉘", "스", "취안"]
