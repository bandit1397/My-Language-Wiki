"""일본어: SudachiPy 형태소 분석 + 조사·조동사 규칙."""

from __future__ import annotations

import re

from ..core.textutil import kata_to_hira
from ..db.dictionary import Dictionary
from .base import Analysis, Token, merge

_POS = {"名詞": "명사", "代名詞": "대명사", "動詞": "동사", "形容詞": "い형용사", "形状詞": "な형용사", "副詞": "부사",
        "連体詞": "연체사", "接続詞": "접속사", "感動詞": "감탄사", "助詞": "조사", "助動詞": "조동사", "接頭辞": "접두사",
        "接尾辞": "접미사", "記号": "기호"}
_VERB_GROUP = (("五段", "1그룹"), ("上一段", "2그룹"), ("下一段", "2그룹"), ("カ行変格", "3그룹"), ("サ行変格", "3그룹"))
_FORM = (("未然形", "미연형"), ("連用形", "연용형"), ("終止形", "종지형"), ("連体形", "연체형"), ("仮定形", "가정형"),
         ("命令形", "명령형"), ("意志推量形", "의지형"), ("語幹", "어간"))
PARTICLES = {
    "は": "~은/는 (주제)", "が": "~이/가 (주어), 문장 끝에서는 '~지만'", "を": "~을/를 (목적어)", "に": "~에, ~에게, ~하러",
    "で": "~에서, ~(으)로", "へ": "~(으)로 (방향)", "と": "~와/과, ~라고", "から": "~부터, ~때문에", "まで": "~까지",
    "より": "~보다", "の": "~의, ~것", "も": "~도", "や": "~(이)나, ~와", "か": "~까? (의문)", "ね": "~네요, ~지요 (공감)",
    "よ": "~요 (알림·강조)", "て": "~하고, ~해서", "ば": "~하면", "ながら": "~하면서", "けれど": "~지만", "けど": "~지만",
    "ので": "~때문에", "のに": "~인데도", "だけ": "~만, ~뿐", "しか": "~밖에", "ばかり": "~만, ~한 지 얼마 안 됨",
    "ほど": "~정도, ~만큼", "くらい": "~정도", "ぐらい": "~정도", "など": "~등", "でも": "~라도, ~든지", "し": "~하고, ~하니까",
    "たり": "~하거나", "こそ": "~야말로", "さえ": "~조차", "すら": "~조차", "って": "~라고, ~라는 것은", "な": "~하지 마, ~구나",
    "わ": "~요 (어조)", "ぞ": "~다 (강조)", "とも": "~하더라도", "つつ": "~하면서", "しも": "~도 (강조)", "ずつ": "~씩",
}
AUXILIARIES = {
    "ます": "~합니다 (정중)", "です": "~입니다 (정중)", "だ": "~이다", "た": "~했다 (과거·완료)", "ない": "~하지 않다 (부정)",
    "ぬ": "~하지 않다 (부정)", "れる": "~되다, ~할 수 있다, ~하시다", "られる": "~되다, ~할 수 있다, ~하시다",
    "せる": "~하게 하다 (사역)", "させる": "~하게 하다 (사역)", "たい": "~하고 싶다", "たがる": "~하고 싶어 하다",
    "う": "~하자, ~하겠지", "よう": "~하자 / ~인 것 같다", "まい": "~하지 않겠다", "らしい": "~인 것 같다, ~답다",
    "そう": "~해 보인다 / ~라고 한다", "べし": "~해야 한다", "ちゃう": "~해 버리다", "てる": "~하고 있다", "とく": "~해 두다",
}
_AFTER_TE = {
    "いる": ("진행·상태", "~하고 있다, ~해 있다"), "ある": ("결과 상태", "~해져 있다"), "しまう": ("완료·유감", "~해 버리다"),
    "おく": ("준비", "~해 두다"), "みる": ("시도", "~해 보다"), "くる": ("변화·이동", "~해 오다, ~하기 시작하다"),
    "いく": ("변화·이동", "~해 가다, 점점 ~하다"), "もらう": ("수혜", "(상대가) ~해 주다, ~해 받다"),
    "くれる": ("수혜", "(상대가 나에게) ~해 주다"), "あげる": ("수혜", "(내가 상대에게) ~해 주다"),
    "いただく": ("겸양·수혜", "~해 받다 (정중)"), "くださる": ("존경·수혜", "~해 주시다"), "ほしい": ("희망", "~해 주기를 바라다"),
}
# 표층 문자열로 찾는 문형: (정규식, 이름, 설명)
_PATTERNS = [
    (r"とは限(?:ら|りま)", "~とは限らない", "반드시 ~라고는 할 수 없다. 必ずしも와 자주 함께 쓴다. (N2 수준)"),
    (r"なければ(?:なら|なりま|いけ)", "~なければならない", "~해야 한다 (의무). (N4 수준)"),
    (r"てはいけ|ではいけ|てはなら", "~てはいけない", "~하면 안 된다 (금지). (N4 수준)"),
    (r"ても(?:いい|よ)|でもいい", "~てもいい", "~해도 된다 (허가). (N4 수준)"),
    (r"たことが(?:あ|な)", "~たことがある", "~한 적이 있다 (경험). (N4 수준)"),
    (r"ことができ", "~ことができる", "~할 수 있다 (가능). (N4 수준)"),
    (r"ことにな", "~ことになる", "~하게 되다 (결정된 결과). (N4 수준)"),
    (r"ことに(?:し|す)", "~ことにする", "~하기로 하다 (자기 결정). (N4 수준)"),
    (r"ように(?:な|し|す)", "~ようになる / ~ようにする", "~하게 되다 / ~하도록 하다. (N4 수준)"),
    (r"かもしれ", "~かもしれない", "~일지도 모른다 (추측). (N4 수준)"),
    (r"はず", "~はずだ", "~일 것이다 (근거 있는 확신). (N4 수준)"),
    (r"ざるを得", "~ざるを得ない", "~하지 않을 수 없다. (N2 수준)"),
    (r"わけに(?:は|も)", "~わけにはいかない", "(사정상) ~할 수는 없다. (N2 수준)"),
    (r"わけでは|わけじゃ", "~わけではない", "~인 것은 아니다 (부분 부정). (N3 수준)"),
    (r"に(?:つい)て", "~について", "~에 대하여. (N3 수준)"),
    (r"によって|により", "~によって", "~에 의해, ~에 따라. (N3 수준)"),
    (r"にとって", "~にとって", "~에게 있어서. (N3 수준)"),
    (r"に(?:対し|たいし)", "~に対して", "~에 대해, ~에 비해. (N3 수준)"),
    (r"ば.+ほど", "~ば~ほど", "~하면 ~할수록. (N3 수준)"),
    (r"だけでなく|ばかりでなく|ばかりか", "~だけでなく", "~뿐만 아니라. (N3 수준)"),
    (r"にもかかわらず", "~にもかかわらず", "~에도 불구하고. (N2 수준)"),
    (r"からといって", "~からといって", "~라고 해서 (반드시 ~은 아니다). (N2 수준)"),
    (r"お.{1,6}になり|お.{1,6}になる", "お~になる", "~하시다 (존경어). (N4 수준)"),
    (r"お.{1,6}(?:します|しました|いたし)", "お~する", "(제가) ~해 드리다 (겸양어). (N4 수준)"),
]
_tokenizer = None


def _load():
    global _tokenizer
    if _tokenizer is None:
        from sudachipy import Dictionary as Sudachi
        _tokenizer = Sudachi(dict="small").tokenizer()
    return _tokenizer


def furigana(surface: str, reading: str) -> list[tuple[str, str]]:
    """읽기를 한자 부분에만 붙인다. 食べ + たべ → [(食, た), (べ, "")]"""
    if not re.search(r"[\u3400-\u9fff々]", surface):
        return [(surface, "")]
    hira, head, tail = kata_to_hira(surface), 0, 0
    while head < len(surface) and head < len(reading) and hira[head] == reading[head] and hira[head] < "\u3400":
        head += 1
    while tail < len(surface) - head and tail < len(reading) - head and hira[-1 - tail] == reading[-1 - tail] \
            and hira[-1 - tail] < "\u3400":
        tail += 1
    end, r_end = len(surface) - tail, len(reading) - tail
    parts = [(surface[:head], ""), (surface[head:end], reading[head:r_end]), (surface[end:], "")]
    return [p for p in parts if p[0]]


def _common(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def analyze(text: str, words: Dictionary) -> Analysis:
    from sudachipy import SplitMode
    a = Analysis("ja", text, limits="문장 성분은 조사를 기준으로 추정한 것입니다.")
    morphemes = list(_load().tokenize(text, SplitMode.C))
    kinds = []
    for i, m in enumerate(morphemes):
        pos = m.part_of_speech()
        surface, lemma, reading = m.surface(), m.dictionary_form(), kata_to_hira(m.reading_form())
        if pos[0] in ("補助記号", "空白"):
            a.tokens.append(Token(surface, is_word=False, ruby=[(surface, "")]))
            kinds.append("")
            continue
        t = Token(surface, lemma, reading if re.search("[ぁ-ゖ]", reading) else "", _POS.get(pos[0], pos[0]),
                  ruby=furigana(surface, reading))
        previous = morphemes[i - 1].surface() if i else ""
        if pos[0] == "助詞":
            t.meaning = PARTICLES.get(surface, PARTICLES.get(lemma, ""))
        elif pos[0] == "助動詞":
            t.meaning = AUXILIARIES.get(lemma, "")
        helper = pos[0] in ("動詞", "形容詞") and previous in ("て", "で") and lemma in _AFTER_TE
        if helper:
            name, meaning = _AFTER_TE[lemma]
            t.meaning, t.note = meaning, "보조 동사"
            a.add(f"~て{lemma}", previous + surface, f"{meaning} ({name})")
        elif not t.meaning:
            found = words.candidates("ja", lemma)
            if found:
                kana = lemma == surface or not re.search(r"[\u3400-\u9fff]", lemma)
                best = max(found, key=lambda e: (_common(e["reading"] or e["headword"], reading), not kana or
                                                 e["headword"] == lemma, e["zipf"]))
                t.entry_id, t.level, t.meaning = best["id"], best["level"], words.meaning(best["id"])
        if pos[0] in ("動詞", "形容詞", "助動詞") and not helper:
            group = next((ko for ja, ko in _VERB_GROUP if pos[4].startswith(ja)), "") if pos[0] == "動詞" else ""
            form = next((ko for ja, ko in _FORM if pos[5].startswith(ja)), "")
            t.note = " ".join(filter(None, (group, form)))
        a.tokens.append(t)
        kinds.append("aux" if pos[0] in ("助詞", "助動詞", "接尾辞") or helper else "word")

    _chunks(a, kinds, morphemes)
    _grammar(a, morphemes)
    _reasons(a, morphemes)
    _expressions(a, morphemes, words)
    return a


def _reasons(a: Analysis, morphemes) -> None:
    """ので·のに 는 분석기가 둘로 나누므로 이어서 알려 준다."""
    for first, second in zip(morphemes, morphemes[1:]):
        if first.surface() == "の" and first.part_of_speech()[1] == "準体助詞":
            if second.surface() == "で" and second.part_of_speech()[0] == "助動詞":
                a.add("~ので", "ので", "~때문에, ~므로. から보다 부드럽고 객관적인 이유. (N4 수준)")
            elif second.surface() == "に":
                a.add("~のに", "のに", "~인데도 (뜻밖·불만) 또는 ~하는 데에 (목적). (N4 수준)")


def _chunks(a: Analysis, kinds: list[str], morphemes) -> None:
    groups: list[list[int]] = []
    for i, kind in enumerate(kinds):
        prefix = groups and kind == "word" and morphemes[groups[-1][-1]].part_of_speech()[0] == "接頭辞"
        compound = (groups and kind == "word" and i and kinds[i - 1] == "word"
                    and morphemes[i].part_of_speech()[0] == "名詞" == morphemes[i - 1].part_of_speech()[0])
        suru = (groups and kind == "word" and i and morphemes[i].dictionary_form() in ("する", "できる")
                and morphemes[i - 1].part_of_speech()[0] == "名詞")
        if groups and (kind != "word" or prefix or compound or suru):
            groups[-1].append(i)
        else:
            groups.append([i])
    pairs = []
    last_word = max((i for i, g in enumerate(groups) if any(kinds[j] == "word" for j in g)), default=-1)
    for n, g in enumerate(groups):
        heads = [j for j in g if kinds[j]]
        text = "".join(a.tokens[j].surface for j in g)
        if not heads:
            pairs.append((text, ""))
            continue
        first, end = morphemes[heads[0]].part_of_speech()[0], heads[-1]
        final, final_pos = morphemes[end].surface(), morphemes[end].part_of_speech()
        case = final if final_pos[0] == "助詞" else ""
        verbal = any(morphemes[j].part_of_speech()[0] in ("動詞", "形容詞", "助動詞") for j in heads)
        if n == last_word:
            role = "V"
        elif first == "接続詞":
            role = "K"
        elif first == "感動詞":
            role = "I"
        elif verbal:
            role = "A" if not case and final_pos[5].startswith("連体形") else "V"
        elif case in ("は", "も"):
            role = "T"
        elif case == "が":
            role = "S"
        elif case == "を":
            role = "O"
        elif case == "の" or first == "連体詞":
            role = "A"
        else:
            role = "D"
        pairs.append((text, role))
    # 의미 단위가 보이도록 문절을 합치지 않는다
    a.chunks = [(t, r) for t, r in pairs]


def _grammar(a: Analysis, morphemes) -> None:
    lemmas = [(m.dictionary_form(), m.part_of_speech()[0], m.surface()) for m in morphemes]
    for i, (lemma, pos, surface) in enumerate(lemmas):
        if pos != "助動詞":
            continue
        # 앞의 동사부터 이어진 활용 전체
        j = i
        while j and lemmas[j][1] == "助動詞":
            j -= 1
        k = i
        while k + 1 < len(lemmas) and lemmas[k + 1][1] == "助動詞":
            k += 1
        span = "".join(x[2] for x in lemmas[j:k + 1])
        previous = lemmas[i - 1][0] if i else ""
        if lemma in ("れる", "られる"):
            if previous in ("せる", "させる"):
                a.add("사역수동형", span, "억지로 ~하게 되다, ~함을 당하다. 동사 + (さ)せ + られる.")
            else:
                a.add("수동·가능·존경의 (ら)れる", span, "문맥에 따라 '~되다/당하다', '~할 수 있다', '~하시다'로 해석한다.")
        elif lemma in ("せる", "させる") and not (i + 1 < len(lemmas) and lemmas[i + 1][0] in ("れる", "られる")):
            a.add("사역형", span, "~하게 하다, ~시키다.")
        elif lemma == "ない":
            a.add("부정형", span, "~하지 않다.")
        elif lemma == "た":
            a.add("과거·완료형", span, "~했다. 명사 앞에서는 '~한'.")
        elif lemma in ("たい", "らしい", "そう", "よう", "まい", "べし"):
            a.add(f"~{lemma}", span, AUXILIARIES[lemma])
    for pattern, name, explanation in _PATTERNS:
        if m := re.search(pattern, a.text):
            a.add(name, m[0], explanation)


def _expressions(a: Analysis, morphemes, words: Dictionary) -> None:
    """두 단어 이상이 모여 사전에 오른 표현."""
    n, i = len(morphemes), 0
    while i < n:
        for size in range(min(7, n - i), 1, -1):
            part = morphemes[i:i + size]
            if any(m.part_of_speech()[0] in ("補助記号", "空白") for m in part):
                continue
            surface = "".join(m.surface() for m in part)
            base = "".join(m.surface() for m in part[:-1]) + part[-1].dictionary_form()
            if len(surface) < 3:
                continue
            content = sum(m.part_of_speech()[0] not in ("助詞", "助動詞", "接尾辞") for m in part)
            # 활용 어미가 우연히 다른 단어의 읽기와 같은 것(ました=真下)을 빼려고 표기가 같을 때만 인정한다
            for e in words.candidates("ja", surface) + words.candidates("ja", base):
                if e["headword"] in (surface, base) and (content or size > 2):
                    a.expressions.append((e["headword"], e["id"], words.meaning(e["id"])))
                    i += size - 1
                    break
            else:
                continue
            break
        i += 1
