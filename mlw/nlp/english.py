"""영어: spaCy 구문 분석으로 문장 성분과 절을 찾는다. spaCy 가 없으면 단어 분석만 한다."""

from __future__ import annotations

import re

from ..core.english import base_forms
from ..db.dictionary import FORM, Dictionary
from .base import Analysis, Token, merge

_POS = {"NOUN": "명사", "PROPN": "고유명사", "VERB": "동사", "AUX": "조동사", "ADJ": "형용사", "ADV": "부사", "PRON": "대명사",
        "DET": "한정사", "ADP": "전치사", "CCONJ": "등위접속사", "SCONJ": "종속접속사", "PART": "불변화사", "NUM": "수사",
        "INTJ": "감탄사", "X": "기타"}
_TAG = {"VBD": "과거형", "VBN": "과거분사", "VBG": "현재분사·동명사", "VBZ": "3인칭 단수 현재", "NNS": "복수형", "NNPS": "복수형",
        "JJR": "비교급", "JJS": "최상급", "RBR": "비교급", "RBS": "최상급", "MD": "법조동사", "TO": "to부정사 표시"}
_FUNCTION = {
    "the": "그 (정관사)", "a": "하나의 (부정관사)", "an": "하나의 (부정관사)", "be": "~이다, ~있다", "not": "~않다 (부정)",
    "to": "~에, ~하기 위해", "of": "~의", "that": "저것, ~라는 것, ~하는", "which": "어느, ~하는 (것)", "who": "누구, ~하는 (사람)",
    "have": "가지다 / 완료형 조동사", "do": "하다 / 조동사", "will": "~할 것이다", "would": "~할 것이다, ~하곤 했다", "can": "~할 수 있다",
    "could": "~할 수 있었다", "may": "~일지도 모른다", "might": "~일지도 모른다", "must": "~해야 한다, 틀림없다",
    "should": "~해야 한다", "it": "그것", "and": "그리고", "but": "그러나", "or": "또는", "as": "~로서, ~할 때, ~때문에",
    "by": "~에 의해, ~까지", "for": "~을 위해, ~동안", "with": "~와 함께, ~로", "in": "~안에", "on": "~위에", "at": "~에",
    "from": "~로부터", "if": "만약 ~라면", "than": "~보다", "he": "그", "she": "그녀", "they": "그들", "we": "우리", "I": "나",
    "you": "너, 당신", "this": "이것, 이", "there": "거기, ~이 있다", "his": "그의", "her": "그녀의, 그녀를", "my": "나의", "your": "너의, 당신의",
    "their": "그들의", "our": "우리의", "its": "그것의", "although": "비록 ~이지만", "though": "비록 ~이지만",
    "because": "~때문에", "until": "~까지", "unless": "~하지 않는 한", "while": "~하는 동안, ~인 반면", "since": "~이래로, ~때문에",
    "when": "언제, ~할 때", "where": "어디, ~하는 (곳)", "whose": "누구의", "whom": "누구를", "what": "무엇, ~하는 것",
    "how": "어떻게, 얼마나", "off": "떨어져, 벗어나",
}
_nlp = None


def _load():
    global _nlp
    if _nlp is None:
        import spacy
        _nlp = spacy.load("en_core_web_sm", exclude=["ner"])
    return _nlp


def _entry(words: Dictionary, lemma: str) -> dict | None:
    found = words.candidates("en", lemma, 3)
    return next((e for e in found if e["headword"] == lemma), found[0] if found else None)


def _token(surface: str, lemma: str, pos: str, note: str, space: bool, words: Dictionary) -> Token:
    t = Token(surface, lemma, pos=pos, note=note, space_after=space)
    if e := _entry(words, lemma):
        t.entry_id, t.level, t.meaning = e["id"], e["level"], words.meaning(e["id"])
        t.reading = e["reading"].split(",")[0].strip()
    if lemma in _FUNCTION:
        t.meaning = _FUNCTION[lemma]
    return t


def analyze(text: str, words: Dictionary) -> Analysis:
    a = Analysis("en", text, limits="문장 성분은 자동 분석이라 복잡한 문장에서는 틀릴 수 있습니다. 발음기호는 기본형 기준입니다.")
    try:
        nlp = _load()
    except (ImportError, OSError):
        return _simple(a, words)
    doc = nlp(text)
    for t in doc:
        space = bool(t.whitespace_)
        if t.is_space:
            continue
        if t.is_punct or not re.search(r"\w", t.text):
            a.tokens.append(Token(t.text, is_word=False, space_after=space))
        else:
            a.tokens.append(_token(t.text, t.lemma_, _POS.get(t.pos_, ""), _TAG.get(t.tag_, ""), space, words))
    roles = [""] * len(doc)
    for sentence in doc.sents:
        _roles(sentence.root, roles)
    a.chunks = merge((t.text_with_ws, "" if t.is_punct else roles[t.i]) for t in doc)
    _clauses(a, doc)
    _grammar(a, doc)
    _expressions(a, doc, words)
    return a


def _simple(a: Analysis, words: Dictionary) -> Analysis:
    a.limits = "영어 구문 분석기가 없어 단어만 분석했습니다."
    for m in re.finditer(r"[A-Za-z]+(?:['’][A-Za-z]+)?|\S", a.text):
        surface, low = m[0], m[0].lower()
        space = a.text[m.end():m.end() + 1].isspace()
        if not surface[0].isalnum():
            a.tokens.append(Token(surface, is_word=False, space_after=space))
            continue
        irregular = words.conn.execute(
            """SELECT e.headword FROM search_keys k JOIN entries e ON e.id=k.entry_id
               WHERE k.key=? AND k.kind=? AND k.language='en' ORDER BY k.rank LIMIT 1""", (low, FORM)).fetchone()
        lemma = irregular[0] if irregular else low if _entry(words, low) else next(
            (b for b in base_forms(low) if _entry(words, b)), low)
        a.tokens.append(_token(surface, lemma, "", "", space, words))
    return a


def _roles(root, roles: list[str]) -> None:
    def fill(token, role: str) -> None:
        for t in token.subtree:
            roles[t.i] = role

    roles[root.i] = "V"
    for child in root.children:
        dep = child.dep_
        if dep in ("nsubj", "nsubjpass", "csubj", "csubjpass", "expl"):
            fill(child, "S")
        elif dep in ("aux", "auxpass", "neg", "prt"):
            fill(child, "V")
        elif dep in ("dobj", "dative", "ccomp"):
            fill(child, "O")
        elif dep == "xcomp":  # 연결동사 뒤는 보어, 그 밖에는 목적어 역할
            fill(child, "C" if child.pos_ in ("ADJ", "NOUN") else "O")
        elif dep in ("attr", "acomp", "oprd"):
            fill(child, "C")
        elif dep in ("cc", "mark"):
            fill(child, "K")
        elif dep in ("intj", "parataxis", "discourse"):
            fill(child, "I")
        elif dep == "conj" and child.pos_ in ("VERB", "AUX"):
            _roles(child, roles)
        elif dep != "punct":
            fill(child, "M")


def _text(tokens) -> str:
    items = sorted(tokens, key=lambda t: t.i)
    return "".join(t.text_with_ws for t in items).strip(" ,;")


def _clauses(a: Analysis, doc) -> None:
    for t in doc:
        has_subject = any(c.dep_ in ("nsubj", "nsubjpass", "expl") for c in t.children)
        marks = [c.text.lower() for c in t.children if c.dep_ == "mark"]
        if t.dep_ == "relcl":
            a.clauses.append(("관계절", _text(t.subtree)))
        elif t.dep_ == "acl":
            a.clauses.append(("분사·부정사 수식구", _text(t.subtree)))
        elif t.dep_ == "advcl":
            participle = not has_subject and not marks and any(x.tag_ in ("VBG", "VBN") for x in (t, *t.children))
            to = any(c.tag_ == "TO" for c in t.children)
            a.clauses.append(("분사구문" if participle else "to부정사구(부사적)" if to else "부사절", _text(t.subtree)))
        elif t.dep_ in ("ccomp", "csubj", "csubjpass", "pcomp"):
            a.clauses.append(("명사절" if has_subject else "동명사구", _text(t.subtree)))
        elif t.dep_ == "appos":
            a.clauses.append(("동격", _text(t.subtree)))
        elif t.dep_ == "prep" and t.head.dep_ not in ("prep",):
            a.clauses.append(("전치사구", _text(t.subtree)))
    a.clauses = list(dict.fromkeys(a.clauses))


def _grammar(a: Analysis, doc) -> None:
    for t in doc:
        kids = list(t.children)
        aux = [c for c in kids if c.dep_ in ("aux", "auxpass")]
        verb = _text([*aux, *(c for c in kids if c.dep_ == "neg"), t])
        lemmas = {c.lemma_ for c in aux}
        if any(c.dep_ == "auxpass" for c in kids):
            a.add("수동태", verb, "be + 과거분사. '~되다, ~당하다'.")
        if t.tag_ == "VBN" and any(c.lemma_ == "have" and c.dep_ == "aux" for c in kids):
            past = any(c.text.lower() == "had" for c in aux)
            participle = any(c.tag_ == "VBG" for c in aux)
            name = "완료 분사" if participle else "과거완료" if past else "현재완료"
            a.add(name, verb, {"과거완료": "had + 과거분사. 과거의 어느 때보다 먼저 일어난 일.",
                               "현재완료": "have + 과거분사. 과거의 일이 현재와 이어진다.",
                               "완료 분사": "having + 과거분사. 주절보다 먼저 일어난 일."}[name])
        if t.tag_ == "VBG" and any(c.lemma_ == "be" and c.dep_ == "aux" for c in kids):
            a.add("진행형", verb, "be + ~ing. '~하고 있다', 가까운 미래를 나타내기도 한다.")
        modal = next((c for c in aux if c.tag_ == "MD"), None)
        if modal is not None:
            a.add("법조동사", verb, f"{modal.text.lower()} + 동사원형: {_FUNCTION.get(modal.lemma_, '가능·추측·의무 등을 나타낸다')}.")
            if "have" in lemmas and t.tag_ == "VBN":
                a.add("조동사 + have + 과거분사", verb, "과거의 일에 대한 추측, 후회, 가정을 나타낸다.")
        if any(c.tag_ == "TO" for c in kids) and t.tag_ == "VB":
            head = f"{t.head.text} " if t.head.i < t.i and t.head is not t else ""
            a.add("to부정사", f"{head}to {t.text}", "to + 동사원형. 명사(~하는 것), 형용사(~할), 부사(~하기 위해) 역할을 한다.")
        if t.dep_ == "relcl":
            pronoun = next((x.text for x in t.subtree if x.tag_ in ("WDT", "WP", "WP$", "WRB")), "")
            a.add("관계사" if pronoun else "관계대명사 생략", f"{t.head.text} {_text(t.subtree)}",
                  f"뒤의 절이 앞의 명사 {t.head.text}을(를) 꾸민다.")
        if t.tag_ in ("JJR", "RBR") or t.lemma_ == "more" and t.dep_ == "advmod":
            a.add("비교급", _text([t, *(c for c in kids if c.dep_ == "prep")]) if kids else t.text, "'더 ~한/하게'. 비교 대상은 than 뒤에 온다.")
        if t.tag_ in ("JJS", "RBS"):
            a.add("최상급", t.text, "'가장 ~한/하게'.")
        if t.dep_ == "expl" and t.lower_ == "there":
            a.add("There + be 구문", f"There {t.head.text}", "'~이 있다'. 실제 주어는 be동사 뒤에 온다.")
        if t.dep_ in ("nsubj", "nsubjpass") and not doc.text.rstrip().endswith("?"):
            if any(x.dep_ in ("aux", "auxpass") and x.head is t.head and x.i < t.left_edge.i for x in doc):
                a.add("도치", _text([x for x in t.head.children if x.dep_ in ("aux", "auxpass")] + [t, t.head]),
                      "부정어나 조건의 강조 등으로 조동사가 주어 앞에 왔다.")
        if t.dep_ == "mark" and t.lower_ in ("although", "though", "because", "if", "unless", "while", "since", "when"):
            a.add(f"접속사 {t.lower_}", _text(t.head.subtree), {
                "although": "비록 ~이지만", "though": "비록 ~이지만", "because": "~때문에", "if": "만약 ~라면 / ~인지",
                "unless": "~하지 않는 한", "while": "~하는 동안, ~인 반면", "since": "~이래로, ~때문에", "when": "~할 때"}[t.lower_])


def _expressions(a: Analysis, doc, words: Dictionary) -> None:
    seen = set()

    def add(phrase: str) -> None:
        e = _entry(words, phrase)
        if e and e["headword"].lower() == phrase and e["id"] not in seen:
            seen.add(e["id"])
            a.expressions.append((e["headword"], e["id"], words.meaning(e["id"])))

    for t in doc:  # put the meeting off 처럼 떨어진 구동사도 찾는다
        for c in t.children:
            if c.dep_ in ("prt", "prep") and t.pos_ == "VERB":
                add(f"{t.lemma_} {c.lower_}")
    tokens = [t for t in doc if not t.is_space]
    for size in (4, 3, 2):
        for i in range(len(tokens) - size + 1):
            part = tokens[i:i + size]
            if all(t.is_alpha for t in part) and part[0].pos_ not in ("DET", "PUNCT"):
                add(" ".join([part[0].lemma_.lower(), *(t.lower_ for t in part[1:])]))
