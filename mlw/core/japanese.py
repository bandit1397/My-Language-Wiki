"""일본어 규칙 활용. 활용 종류는 JMdict 품사 부호(v5k, v1, adj-i ...)를 따른다."""

from __future__ import annotations

# 1그룹: 어미 → (ない형, ます형, て형, た형, 가능·가정·명령의 え단, 의지형)
_GODAN = {
    "v5u": ("う", "わ", "い", "って", "った", "え", "お"), "v5k": ("く", "か", "き", "いて", "いた", "け", "こ"),
    "v5g": ("ぐ", "が", "ぎ", "いで", "いだ", "げ", "ご"), "v5s": ("す", "さ", "し", "して", "した", "せ", "そ"),
    "v5t": ("つ", "た", "ち", "って", "った", "て", "と"), "v5n": ("ぬ", "な", "に", "んで", "んだ", "ね", "の"),
    "v5b": ("ぶ", "ば", "び", "んで", "んだ", "べ", "ぼ"), "v5m": ("む", "ま", "み", "んで", "んだ", "め", "も"),
    "v5r": ("る", "ら", "り", "って", "った", "れ", "ろ"),
}
GROUPS = {"v5": "1그룹 동사", "v1": "2그룹 동사", "vk": "3그룹 동사", "vs": "3그룹 동사", "ad": "형용사"}


def endings(kind: str) -> tuple[str, list[tuple[str, str]]]:
    """(사전형 어미, [(활용 이름, 활용 어미), ...]). 규칙을 모르는 종류면 빈 목록."""
    if kind in ("v5k-s", "v5u-s", "v5aru", "v5r-i"):
        base = {"v5k-s": "v5k", "v5u-s": "v5u"}.get(kind, "v5r")
        dic, forms = endings(base)
        table = dict(forms)
        if kind == "v5k-s":  # 行く
            table.update({"て형": "って", "た형": "った", "진행": "っている", "공손 진행": "っています", "조건형(たら)": "ったら"})
        elif kind == "v5u-s":  # 問う
            table.update({"て형": "うて", "た형": "うた", "진행": "うている", "공손 진행": "うています", "조건형(たら)": "うたら"})
        elif kind == "v5aru":  # くださる
            table.update({"ます형": "います", "공손 부정": "いません", "공손 과거": "いました", "명령형": "い"})
            table.pop("희망")
        else:  # ある
            return dic, [(n, table[n]) for n in ("ます형", "공손 과거", "공손 부정", "て형", "た형", "조건형(たら)", "가정형(ば)")] \
                + [("ない형", "")]
        return dic, list(table.items())
    if kind in _GODAN:
        dic, a, i, te, ta, e, o = _GODAN[kind]
        return dic, _verb(a + "ない", i, te, ta, e + "る", a + "れる", a + "せる", a + "せられる", o + "う", e + "ば", e)
    if kind in ("v1", "v1-s"):
        return "る", _verb("ない", "", "て", "た", "られる", "られる", "させる", "させられる", "よう", "れば",
                          "" if kind == "v1-s" else "ろ")
    if kind in ("vs", "vs-i"):
        return ("" if kind == "vs" else "する"), _verb("しない", "し", "して", "した", "できる", "される", "させる",
                                                      "させられる", "しよう", "すれば", "しろ")
    if kind == "vk":
        return "来る", _verb("来ない", "来", "来て", "来た", "来られる", "来られる", "来させる", "来させられる", "来よう",
                           "来れば", "来い")
    if kind in ("adj-i", "adj-ix"):
        dic, s = ("いい", "よ") if kind == "adj-ix" else ("い", "")
        return dic, [("부정형", s + "くない"), ("과거형", s + "かった"), ("과거 부정", s + "くなかった"), ("て형", s + "くて"),
                     ("부사형", s + "く"), ("조건형(たら)", s + "かったら"), ("가정형(ば)", s + "ければ")]
    if kind == "adj-na":
        return "", [("명사 수식", "な"), ("부사형", "に"), ("서술형", "だ"), ("부정형", "ではない"), ("과거형", "だった"),
                    ("て형", "で"), ("가정형", "なら")]
    return "", []


def verbs_of_noun(word: str, reading: str) -> list[tuple[str, str, str]]:
    """동사의 ます형과 같은 모양의 명사(削り)에서 가능한 동사 (표기, 읽기, 활용 종류). 실제로 있는지는 사전에서 확인한다."""
    if not word or not reading or not any("\u4e00" <= c <= "\u9fff" for c in word):
        return []  # 가나로만 쓴 말은 우연히 모양이 같은 다른 단어가 많다
    found = [(word + "る", reading + "る", "v1")]
    if word[-1] == reading[-1]:
        found += [(word[:-1] + dic, reading[:-1] + dic, kind)
                  for kind, (dic, _, i, *_rest) in _GODAN.items() if i == word[-1]]
        if word[-1] == "き":  # 行き
            found.append((word[:-1] + "く", reading[:-1] + "く", "v5k-s"))
    return found


def _verb(nai, masu, te, ta, can, passive, causative, causative_passive, volitional, ba, imperative):
    return [("ます형", masu + "ます"), ("공손 과거", masu + "ました"), ("공손 부정", masu + "ません"), ("て형", te), ("た형", ta),
            ("ない형", nai), ("과거 부정", nai[:-1] + "かった"), ("진행", te + "いる"), ("공손 진행", te + "います"),
            ("가능형", can), ("수동형", passive), ("사역형", causative), ("사역수동형", causative_passive),
            ("의지형", volitional), ("가정형(ば)", ba), ("조건형(たら)", ta + "ら"), ("희망", masu + "たい"),
            ("명령형", imperative)]


def conjugate(word: str, kind: str) -> list[tuple[str, str]]:
    dic, forms = endings(kind)
    if kind == "vk":  # 来る 와 읽기 くる 를 모두 처리한다
        if word.endswith("くる"):
            stem = word[:-2]
            sound = {"ます형": "き", "공손 과거": "き", "공손 부정": "き", "て형": "き", "た형": "き", "진행": "き", "공손 진행": "き",
                     "조건형(たら)": "き", "희망": "き", "가정형(ば)": "く"}
            return [(n, stem + sound.get(n, "こ") + f[1:]) for n, f in forms]
    if kind == "adj-ix" and word.endswith("良い"):
        dic, forms = "い", endings("adj-i")[1]
    if not forms or not word.endswith(dic):
        return []
    stem = word[: len(word) - len(dic)]
    if kind == "v5r-i":
        return [(n, "ない" if n == "ない형" else stem + f) for n, f in forms]
    if kind == "v1-s":  # くれる → くれ
        return [(n, stem + f) for n, f in forms]
    return [(n, stem + f) for n, f in forms]


KINDS = [*_GODAN, "v5k-s", "v5u-s", "v5aru", "v1", "v1-s", "vs", "vs-i", "vk", "adj-i", "adj-ix", "adj-na"]


def base_candidates(text: str) -> list[tuple[str, str, str]]:
    """활용된 말의 원형 후보 [(원형, 활용 종류, 활용 이름)]. 어미가 긴 것부터 돌려준다."""
    found = []
    for kind in KINDS:
        dic, forms = endings(kind)
        if kind == "vk":
            pairs = [(dic, n, f) for n, f in forms] + [("くる", n, f) for n, f in conjugate("くる", "vk")]
        else:
            pairs = [(dic, n, f) for n, f in forms]
        for base, name, form in pairs:
            if len(form) >= (1 if kind.startswith("v1") or kind == "adj-na" else 2) and text.endswith(form):
                stem = text[: len(text) - len(form)]
                if stem or kind in ("vk", "vs-i", "adj-ix"):
                    found.append((len(form), stem + base, kind, name))
    found.sort(key=lambda x: -x[0])
    return [(b, k, n) for _, b, k, n in found]
