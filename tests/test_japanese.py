import pytest

from mlw.core.english import base_forms
from mlw.core.japanese import base_candidates, conjugate

NAMES = ("ます형", "て형", "た형", "ない형", "가능형", "수동형", "사역형", "의지형", "가정형(ば)", "명령형")


@pytest.mark.parametrize("word,kind,expected", [
    ("書く", "v5k", "書きます 書いて 書いた 書かない 書ける 書かれる 書かせる 書こう 書けば 書け"),
    ("行く", "v5k-s", "行きます 行って 行った 行かない 行ける 行かれる 行かせる 行こう 行けば 行け"),
    ("泳ぐ", "v5g", "泳ぎます 泳いで 泳いだ 泳がない 泳げる 泳がれる 泳がせる 泳ごう 泳げば 泳げ"),
    ("話す", "v5s", "話します 話して 話した 話さない 話せる 話される 話させる 話そう 話せば 話せ"),
    ("待つ", "v5t", "待ちます 待って 待った 待たない 待てる 待たれる 待たせる 待とう 待てば 待て"),
    ("死ぬ", "v5n", "死にます 死んで 死んだ 死なない 死ねる 死なれる 死なせる 死のう 死ねば 死ね"),
    ("遊ぶ", "v5b", "遊びます 遊んで 遊んだ 遊ばない 遊べる 遊ばれる 遊ばせる 遊ぼう 遊べば 遊べ"),
    ("読む", "v5m", "読みます 読んで 読んだ 読まない 読める 読まれる 読ませる 読もう 読めば 読め"),
    ("帰る", "v5r", "帰ります 帰って 帰った 帰らない 帰れる 帰られる 帰らせる 帰ろう 帰れば 帰れ"),
    ("買う", "v5u", "買います 買って 買った 買わない 買える 買われる 買わせる 買おう 買えば 買え"),
    ("食べる", "v1", "食べます 食べて 食べた 食べない 食べられる 食べられる 食べさせる 食べよう 食べれば 食べろ"),
    ("来る", "vk", "来ます 来て 来た 来ない 来られる 来られる 来させる 来よう 来れば 来い"),
    ("くる", "vk", "きます きて きた こない こられる こられる こさせる こよう くれば こい"),
    ("する", "vs-i", "します して した しない できる される させる しよう すれば しろ"),
])
def test_verbs(word, kind, expected):
    table = dict(conjugate(word, kind))
    assert [table[n] for n in NAMES] == expected.split()


def test_causative_passive():
    assert dict(conjugate("書く", "v5k"))["사역수동형"] == "書かせられる"
    assert dict(conjugate("食べる", "v1"))["사역수동형"] == "食べさせられる"


@pytest.mark.parametrize("word,kind,name,expected", [
    ("ある", "v5r-i", "ない형", "ない"), ("くださる", "v5aru", "ます형", "くださいます"),
    ("くれる", "v1-s", "명령형", "くれ"), ("問う", "v5u-s", "て형", "問うて"),
    ("高い", "adj-i", "부정형", "高くない"), ("いい", "adj-ix", "과거형", "よかった"),
    ("静か", "adj-na", "명사 수식", "静かな"), ("勉強", "vs", "ます형", "勉強します"),
])
def test_exceptions(word, kind, name, expected):
    assert dict(conjugate(word, kind))[name] == expected


def test_mismatched_kind_gives_nothing():
    assert conjugate("本", "v5k") == [] and conjugate("本", "") == []


@pytest.mark.parametrize("text,base", [
    ("食べました", "食べる"), ("行かなかった", "行く"), ("高くない", "高い"), ("静かな", "静か"), ("勉強している", "勉強"),
    ("きました", "くる"), ("よかった", "いい"),
])
def test_base_candidates(text, base):
    assert base in [b for b, _, _ in base_candidates(text)]


@pytest.mark.parametrize("word,base", [
    ("studies", "study"), ("running", "run"), ("called", "call"), ("controlled", "control"), ("making", "make"),
    ("happiest", "happy"), ("boxes", "box"), ("lying", "lie"), ("biggest", "big"), ("dogs", "dog"),
])
def test_english_base(word, base):
    assert base in base_forms(word)
