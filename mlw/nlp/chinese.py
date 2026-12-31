"""중국어: 사전과 사용 빈도로 단어를 나누고 pypinyin 으로 발음을, spaCy 로 문장 성분을 찾는다."""

from __future__ import annotations

import re
import unicodedata

from ..core.textutil import normalize_pinyin
from ..db.dictionary import WORD, Dictionary
from . import compound
from .base import Analysis, Token

_HAN = re.compile(r"[\u3400-\u9fff]")
_NUMBER = set("一二三四五六七八九十两几半百千万每这那哪某各")
MEASURES = set("个本张条只件位名次杯瓶辆台座家口头匹棵朵支把双对套种份顿场遍篇封块元岁天年点层间所栋部首")
_POS = {"NN": "명사", "NR": "고유명사", "NT": "시간명사", "PN": "대명사", "VV": "동사", "VA": "형용사", "VC": "동사(是)",
        "VE": "동사(有)", "AD": "부사", "JJ": "형용사", "P": "개사", "BA": "개사(把)", "LB": "개사(被)", "SB": "개사(被)",
        "CC": "접속사", "CS": "접속사", "CD": "수사", "OD": "서수사", "M": "양사", "DT": "지시대명사", "DEC": "조사(的)",
        "DEG": "조사(的)", "DER": "조사(得)", "DEV": "조사(地)", "AS": "동태조사", "SP": "어기조사", "LC": "방위사",
        "IJ": "감탄사", "ON": "의성어", "FW": "외국어", "MSP": "조사", "ETC": "조사"}
_FIXED = {
    "了": ("조사", "~했다 (완료) / 상황의 변화"), "过": ("조사", "~한 적이 있다 (경험)"), "着": ("조사", "~하고 있다 (지속)"),
    "的": ("조사", "~의, ~한 (관형어 표시)"), "地": ("조사", "~하게 (부사어 표시)"), "得": ("조사", "~하는 정도가 (보어 연결)"),
    "把": ("개사", "~을/를 (목적어를 동사 앞으로)"), "被": ("개사", "~에게 (~당하다)"), "吗": ("어기조사", "~입니까?"),
    "呢": ("어기조사", "~는요? / 지속의 어감"), "吧": ("어기조사", "~하자, ~지요?"), "是": ("동사", "~이다"),
    "不": ("부사", "~하지 않다 (부정)"), "没": ("부사", "~하지 않았다 (부정)"), "很": ("부사", "매우, 아주"),
    "在": ("개사·동사", "~에(서), ~에 있다 / ~하고 있다"), "比": ("개사", "~보다"), "也": ("부사", "~도, 역시"),
    "都": ("부사", "모두"), "和": ("접속사·개사", "~와/과"),
}
_LINKS = [
    ("虽然", ("但是", "可是", "不过", "但", "却"), "비록 ~이지만"), ("因为", ("所以", "因此"), "~때문에 그래서"),
    ("如果", ("就", "那么", "那"), "만약 ~라면"), ("要是", ("就", "那"), "만약 ~라면"), ("不但", ("而且", "还", "也"), "~뿐만 아니라 ~도"),
    ("不仅", ("而且", "还", "也"), "~뿐만 아니라 ~도"), ("只要", ("就",), "~하기만 하면"), ("只有", ("才",), "~해야만 비로소"),
    ("一边", ("一边",), "~하면서 ~하다"), ("既", ("又", "也"), "~이기도 하고 ~이기도 하다"), ("无论", ("都", "也"), "~을 막론하고"),
    ("不管", ("都", "也"), "~에 관계없이"), ("除了", ("以外", "还", "都", "也"), "~을 제외하고, ~외에도"),
    ("即使", ("也",), "설령 ~라도"), ("尽管", ("但是", "可是", "还是"), "비록 ~이지만"), ("连", ("都", "也"), "~조차도"),
    ("先", ("然后", "再"), "먼저 ~하고 나서"), ("越", ("越",), "~할수록 ~하다"), ("与其", ("不如",), "~하느니 차라리"),
]
_RESULT = set("完好到见懂会错清住掉光成走开死满够")
_DIRECTION = ("上来", "上去", "下来", "下去", "进来", "进去", "出来", "出去", "回来", "回去", "过来", "过去", "起来", "上", "下",
              "进", "出", "回", "起", "来", "去")
_nlp = None


def _load():
    global _nlp
    if _nlp is None:
        import spacy
        _nlp = spacy.load("zh_core_web_sm", exclude=["ner"], config={"nlp": {"tokenizer": {"segmenter": "char"}}})
    return _nlp


def segment(text: str, words: Dictionary) -> list[str]:
    """흔한 단어로 이루어진 나누기를 고른다 (단어 빈도의 곱이 가장 큰 경로)."""
    n = len(text)
    pieces = {text[i:j] for i in range(n) for j in range(i + 1, min(n, i + 8) + 1)
              if all(_HAN.match(c) for c in text[i:j])}
    zipf: dict[str, float] = {}
    ordered = sorted(pieces)
    for start in range(0, len(ordered), 400):
        part = ordered[start:start + 400]
        for key, value in words.conn.execute(
                f"""SELECT k.key, MAX(e.zipf) FROM search_keys k JOIN entries e ON e.id=k.entry_id
                    WHERE k.key IN ({','.join('?' * len(part))}) AND k.kind=? AND k.language='zh' GROUP BY k.key""",
                (*part, WORD)):
            zipf[key] = value
    best: list[tuple[float, int]] = [(0.0, 0)] + [(-1e9, 0)] * n
    for i in range(n):
        if best[i][0] <= -1e9:
            continue
        run = re.match(r"[A-Za-z0-9.]+", text[i:])
        ends = [i + run.end()] if run else [j for j in range(i + 1, min(n, i + 8) + 1)
                                            if j == i + 1 or text[i:j] in zipf]
        for j in ends:
            word = text[i:j]
            cost = 9 - max(zipf.get(word, 0.0), 1.0)
            if j - i > 1 and not run:
                # 把门·本书처럼 문법 단어와 뒤의 명사가 우연히 한 단어로 붙는 것을 막는다
                after_number = i > 0 and text[i - 1] in _NUMBER
                if word[0] in "把被" and zipf.get(word, 0) < 4.6 or after_number and word[0] in MEASURES and zipf.get(word, 0) < 5.6:
                    cost += 3
            if (score := best[i][0] - cost) > best[j][0]:
                best[j] = (score, i)
    out, j = [], n
    while j:
        i = best[j][1]
        out.append(text[i:j])
        j = i
    return out[::-1]


def _tone(syllable: str) -> int:
    marks = {"\u0304": 1, "\u0301": 2, "\u030c": 3, "\u0300": 4}
    return next((marks[c] for c in unicodedata.normalize("NFD", syllable) if c in marks), 5)


def readings(parts: list[str], words: Dictionary) -> list[str]:
    from pypinyin import Style, pinyin
    out = []
    for i, word in enumerate(parts):
        if not _HAN.search(word):
            out.append("")
            continue
        previous, following = parts[i - 1] if i else "", parts[i + 1] if i + 1 < len(parts) else ""
        neutral = {"了": "le", "着": "zhe", "的": "de", "吗": "ma", "呢": "ne", "吧": "ba"}
        if word in neutral and _HAN.search(previous):
            out.append(neutral[word])
        elif word in ("得", "地") and _HAN.search(previous) and _HAN.search(following):
            out.append("de")
        else:
            out.append(" ".join(p[0] for p in pinyin(word, style=Style.TONE)))
    return out


def analyze(text: str, words: Dictionary) -> Analysis:
    a = Analysis("zh", text, limits="문장 성분과 품사는 자동 추정이라 틀릴 수 있습니다.")
    parts = segment(text, words)
    sounds = readings(parts, words)
    tags, roles = _parse(parts)
    simplified, traditional = [], []
    for i, (word, sound) in enumerate(zip(parts, sounds)):
        if not re.search(r"\w", word):
            a.tokens.append(Token(word, is_word=False))
            simplified.append(word)
            traditional.append(word)
            continue
        found = words.candidates("zh", word)
        best = max(found, key=lambda e: (normalize_pinyin(e["reading"]) == normalize_pinyin(sound), e["zipf"]), default=None)
        t = Token(word, word, sound, _POS.get(tags[i], ""))
        if best:
            t.entry_id, t.level, t.meaning = best["id"], best["level"], words.meaning(best["id"])
            if len(word) > 1:  # 여러 글자 단어는 사전의 발음(경성 포함)을 따른다
                t.reading = best["reading"]
        after_number = i > 0 and parts[i - 1][-1] in _NUMBER and word in MEASURES
        if after_number:
            t.pos = "양사"
            t.meaning = f"{t.meaning} (수를 세는 단위)" if t.meaning else "수를 세는 단위"
        elif word in _FIXED and not (word in "过得地着" and i == 0):
            t.pos, t.meaning = _FIXED[word]
        simplified.append(best["headword"] if best else word)
        traditional.append((best["alt_form"] or best["headword"]) if best else word)
        a.tokens.append(t)
    for i in range(len(parts) - 1):
        # 同学站起来(서다)처럼 뒷말이 명사가 아니면 합치지 않는다
        if tags[i] in ("NN", "NR") and tags[i + 1] == "NN" and (c := compound.combine(parts[i], parts[i + 1], words)):
            a.compounds.append(c)
            a.tokens[i + 1].meaning = f"{c.tail_meaning} (앞말에 붙은 뜻)"
            a.tokens[i + 1].entry_id = c.tail_id or a.tokens[i + 1].entry_id
            traditional[i + 1] = c.tail_traditional
    a.simplified, a.traditional = "".join(simplified), "".join(traditional)
    for i, word in enumerate(parts):
        if word == "得" and a.tokens[i].pos == "조사" and i + 1 < len(parts):  # 동사 + 得 + 보어
            roles[i] = ""
            for j in range(i + 1, len(parts)):
                if not a.tokens[j].is_word or roles[j] not in ("D", "V"):
                    break
                roles[j] = "C"
                if tags[j] in ("VA", "VV"):
                    break
    a.chunks = [(w, roles[i]) for i, w in enumerate(parts)]
    _grammar(a, parts, words)
    _sandhi(a)
    return a


def _parse(parts: list[str]) -> tuple[list[str], list[str]]:
    try:
        nlp = _load()
    except (ImportError, OSError):
        return [""] * len(parts), [""] * len(parts)
    from spacy.tokens import Doc
    doc = Doc(nlp.vocab, words=parts, spaces=[False] * len(parts))
    for _, pipe in nlp.pipeline:
        doc = pipe(doc)
    names = {"nsubj": "S", "nsubjpass": "S", "top": "T", "dobj": "O", "attr": "C", "amod": "A", "nummod": "A", "det": "A",
             "nmod:assmod": "A", "acl": "A", "clf": "A", "advmod": "D", "nmod:prep": "D", "nmod:tmod": "D", "case": "D",
             "neg": "D", "cc": "K", "mark": "K", "aux:ba": "D", "auxpass": "D"}
    roles = []
    for token in doc:
        if token.is_punct:
            roles.append("")
        elif token.tag_ in ("VV", "VA", "VC", "VE", "AS", "DER") or token.dep_ == "ROOT":
            roles.append("V")
        elif token.tag_ in ("CS", "CC"):
            roles.append("K")
        else:
            roles.append(names.get(token.dep_, "D" if token.tag_ in ("AD", "P", "NT", "BA", "LB", "SB") else ""))
    return [t.tag_ for t in doc], roles


def _grammar(a: Analysis, parts: list[str], words: Dictionary) -> None:
    text, count = a.simplified, len(parts)
    simple = [a.tokens[i].surface if not a.tokens[i].is_word else p for i, p in enumerate(parts)]
    if "把" in simple and simple.index("把") + 1 < count and a.tokens[simple.index("把")].pos != "양사":
        a.add("把자문", text[text.index("把"):], "주어 + 把 + 목적어 + 동사 + 기타 성분. 목적어를 어떻게 처리했는지 강조하며, 동사 뒤에 결과·방향 등이 와야 한다.")
    if "被" in simple:
        a.add("被자문", text[text.index("被"):], "주어 + 被 + (행위자) + 동사 + 기타 성분. '~에게 ~당하다'.")
    if (m := re.search(r"是[^，。？！]+的(?=[。？！]|$)", text)):
        a.add("是……的 구문", m[0], "이미 일어난 일의 시간·장소·방식·행위자를 강조한다. 단순히 '~의 것이다'라는 뜻일 수도 있다.")
    if "比" in simple[1:-1]:
        a.add("비교문", text[max(0, text.index("比") - 4):], "A + 比 + B + 형용사. 'A가 B보다 ~하다'. 정도부사 很은 쓰지 않는다.")
    for i, word in enumerate(simple):
        before = simple[i - 1] if i else ""
        after = simple[i + 1] if i + 1 < count else ""
        verb_before = i > 0 and a.tokens[i - 1].is_word
        if word == "了" and verb_before:
            last = i + 1 == count or not a.tokens[i + 1].is_word
            a.add("문장 끝의 了" if last else "동사 뒤의 了", before + word,
                  "상황이 바뀌었거나 동작이 끝났음을 나타낸다." if last else "동작의 완료를 나타낸다.")
        elif word == "过" and verb_before:
            a.add("경험의 过", before + word, "'~한 적이 있다'. 부정은 没 + 동사 + 过.")
        elif word == "着" and verb_before:
            a.add("지속의 着", before + word, "동작이나 상태가 계속됨을 나타낸다.")
        elif word == "的" and verb_before and after and a.tokens[i + 1].is_word:
            a.add("구조조사 的", before + word + after, "앞말이 뒤의 명사를 꾸민다. 관형어 + 的 + 명사.")
        elif word == "地" and verb_before and after:
            a.add("구조조사 地", before + word + after, "앞말이 뒤의 동사를 꾸민다. 부사어 + 地 + 동사.")
        elif word == "得" and verb_before and after:
            if after in _RESULT or after in _DIRECTION:
                a.add("가능보어", before + word + after, "동사 + 得 + 결과/방향. '~할 수 있다'. 부정은 得 대신 不.")
            else:
                a.add("정도보어", before + word + after + (simple[i + 2] if i + 2 < count and a.tokens[i + 2].is_word else ""), "동사 + 得 + 상태. 동작의 정도나 모습을 평가한다.")
        elif word == "不" and verb_before and after and (after in _RESULT or after in _DIRECTION) and a.tokens[i - 1].pos == "동사":
            a.add("가능보어의 부정", before + word + after, "동사 + 不 + 결과/방향. '~할 수 없다'.")
        if i and a.tokens[i].pos == "양사":
            a.add("양사", before + word + after, "중국어는 수사·지시대명사와 명사 사이에 양사를 넣는다. 수사 + 양사 + 명사.")
        if before and a.tokens[i - 1].pos == "동사" and len(word) == 1 and word in _RESULT and a.tokens[i].pos != "명사":
            a.add("결과보어", before + word, f"동사 {before} 뒤의 {word}이(가) 동작의 결과를 나타낸다.")
        if len(word) >= 2 and a.tokens[i].pos == "동사" and word[1:] in _DIRECTION and words.candidates("zh", word[0], 1):
            a.add("방향보어", word, f"동사 {word[0]} 뒤의 {word[1:]}이(가) 방향이나 결과를 나타낸다.")
        if len(word) == 2 and a.tokens[i].pos == "동사" and word[1] in _RESULT and words.candidates("zh", word[0], 1):
            a.add("결과보어", word, f"동사 {word[0]} 뒤의 {word[1]}이(가) 동작의 결과를 나타낸다.")
    for first, seconds, meaning in _LINKS:
        i = text.find(first)
        if i >= 0:
            second = next((s for s in seconds if text.find(s, i + len(first)) >= 0), "")
            # 只有五公里 의 只有 는 '겨우'이다. 才 가 있을 때만 접속 표현으로 본다
            if second or (len(first) > 1 and first != "只有"):
                a.add("접속 표현", f"{first}……{second}" if second else first, meaning)
    predicates = [t.surface for t in a.tokens if t.pos == "동사"]
    if re.search(r"[去来到][^，。？！]*[去来买看学吃喝找玩做见]", text) and len(predicates) > 1 and any(v in ("去", "来", "到") for v in predicates[:-1]):
        a.add("연동문일 가능성", " … ".join(predicates), "한 주어에 동사가 둘 이상 이어진다. 앞 동사가 방식·장소, 뒤 동사가 목적인 경우가 많다.")
    if any(v in ("让", "叫", "请", "使") for v in predicates) and len(predicates) > 1:
        verb = next(v for v in predicates if v in ("让", "叫", "请", "使"))
        a.add("겸어문일 가능성", text[text.index(verb):], "앞 동사의 목적어가 뒤 동사의 주어를 겸한다. '~에게 ~하게 하다'. 请이 '~해 주세요'의 뜻이면 해당하지 않는다.")


def _sandhi(a: Analysis) -> None:
    """성조 변화: 표기는 원래 성조로 두고 읽을 때의 변화를 알려 준다."""
    syllables = []
    for t in a.tokens:
        if t.is_word and t.reading:
            chars = [c for c in t.surface if _HAN.match(c)]
            parts = t.reading.split()
            if len(chars) == len(parts):
                syllables += list(zip(chars, parts))
                continue
        syllables.append(("", ""))
    for (c1, s1), (c2, s2) in zip(syllables, syllables[1:]):
        if not s1 or not s2:
            continue
        if c1 == "不" and _tone(s2) == 4:
            a.add("성조 변화", c1 + c2, "不는 4성 앞에서 2성(bú)으로 읽는다.")
        elif c1 == "一" and _tone(s2) in (1, 2, 3, 4):
            a.add("성조 변화", c1 + c2, f"一는 {'4성 앞에서 2성(yí)' if _tone(s2) == 4 else '1·2·3성 앞에서 4성(yì)'}으로 읽는다. 순서를 셀 때는 1성 그대로 읽는다.")
        elif _tone(s1) == 3 and _tone(s2) == 3:
            a.add("성조 변화", c1 + c2, "3성이 이어지면 앞의 3성을 2성처럼 읽는다.")
