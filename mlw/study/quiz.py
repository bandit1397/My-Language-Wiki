"""단어장과 문법 자료로 복습 문제를 만든다. 사전에 있는 내용만 쓰고 AI 는 쓰지 않는다."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

from ..core import english, textutil
from ..db.dictionary import FORM
from . import grammar

MODES = {"flash": "플래시카드", "meaning": "뜻 맞히기", "word": "원어 맞히기", "blank": "빈칸 채우기", "example": "예문 완성",
         "listen": "발음 듣고 맞히기", "dictation": "단어 받아쓰기", "synonym": "유의어 선택"}
SOUND = ("listen", "dictation")
TYPED = ("blank", "dictation")
GAP = "＿＿＿"


@dataclass
class Question:
    mode: str
    language: str
    title: str
    text: str
    answer: str
    vocabulary: dict | None = None
    options: list[str] = field(default_factory=list)
    accept: list[str] = field(default_factory=list)
    note: str = ""  # 문제와 함께 보여 줄 해석이나 뜻
    options_language: str = "ko"
    after: str = ""  # 답을 본 뒤에 보여 줄 설명
    grammar: str = ""

    @property
    def typed(self) -> bool:
        return self.mode in TYPED

    def check(self, given: str) -> bool:
        if not self.typed:
            return given == self.answer
        return _plain(given) in {_plain(x) for x in (self.answer, *self.accept)}


def _plain(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", textutil.normalize(text))


def _glosses(meaning: str) -> set[str]:
    return {re.sub(r"\(.*?\)|\s", "", x) for x in re.split("[,;、]", meaning)} - {""}


def _forms(text: str) -> list[str]:
    return [x for x in re.split(r"[;,、\s]+", text or "") if x]


class Maker:
    def __init__(self, words, pool: list[dict], sound: bool = True, seed=None):
        self.words, self.pool, self.sound, self.random = words, pool, sound, random.Random(seed)
        self.ranges = {r[0]: (r[1], r[2]) for r in words.conn.execute("SELECT language, MIN(id), MAX(id) FROM entries GROUP BY language")}

    def make(self, v: dict, mode: str = "") -> Question | None:
        """이 단어로 만들 수 없는 유형이면 None. mode 가 비면 만들 수 있는 유형 가운데 고른다."""
        if mode:
            return getattr(self, "_" + mode)(v)
        if v.get("scheduled") is None:  # 처음 보는 단어는 카드로 익힌다
            return self._flash(v)
        modes = [m for m in MODES if self.sound or m not in SOUND]
        self.random.shuffle(modes)
        return next(q for m in (*modes, "flash") if (q := getattr(self, "_" + m)(v)))

    # ---- 자료 -----------------------------------------------------------
    def _entry(self, v: dict) -> dict | None:
        found = self.words.find(v["entry_key"], v["language"], v["headword"], v["reading"])
        return self.words.entry(found) if found else None

    def _others(self, v: dict, field_: str, count: int = 3) -> list[str] | None:
        """틀린 보기. 뜻이 겹치거나 유의어인 단어는 정답이 될 수 있어 뺀다."""
        e = self._entry(v)
        synonyms = e["relations"]["synonym"] if e else []
        meanings, taken, out = _glosses(v["meaning_ko"]), {_plain(x) for x in (v["headword"], *synonyms)}, []

        def use(headword: str, meaning: str) -> None:
            value = headword if field_ == "headword" else meaning
            if value and _plain(headword) not in taken and not meanings & _glosses(meaning) and value not in out:
                taken.add(_plain(headword))
                out.append(value)
        for x in self.random.sample(self.pool, min(len(self.pool), 30)):
            if x["language"] == v["language"] and len(out) < count:
                use(x["headword"], x["meaning_ko"])
        low, high = self.ranges.get(v["language"], (1, 0))
        for least in (3.0, 0.0):  # 흔한 단어부터
            for _ in range(30):
                if len(out) >= count or low > high:
                    break
                row = self.words.conn.execute(
                    """SELECT e.id, e.headword FROM entries e WHERE e.id>=? AND e.language=? AND e.zipf>=?
                       AND EXISTS (SELECT 1 FROM korean k WHERE k.entry_id=e.id AND k.kind<>'cognate') LIMIT 1""",
                    (self.random.randint(low, high), v["language"], least)).fetchone()
                if row:
                    use(row["headword"], self.words.meaning(row["id"]))
        return out[:count] if len(out) >= count else None

    def _choices(self, answer: str, others: list[str]) -> list[str]:
        out = [answer, *others]
        self.random.shuffle(out)
        return out

    def find(self, text: str, v: dict) -> tuple[int, int] | None:
        """글에서 이 단어가 쓰인 자리. 활용한 꼴도 찾는다."""
        head, language = v["headword"], v["language"]
        if language == "en":
            if not re.fullmatch(r"[A-Za-z'-]+", head):
                m = re.search(rf"(?<!\w){re.escape(head)}(?!\w)", text, re.I)
                return m and m.span()
            for m in re.finditer(r"[A-Za-z]+(?:['-][A-Za-z]+)*", text):
                word = m[0].casefold()
                if self._is_form(word, head.casefold()):
                    return m.span()
        elif language == "ja":
            from sudachipy import SplitMode

            from ..nlp import japanese
            for mode in (SplitMode.C, SplitMode.A):
                for m in japanese._load().tokenize(text, mode):
                    if head in (m.dictionary_form(), m.surface()):
                        return m.begin(), m.end()
        elif language == "zh":
            from ..nlp.chinese import segment
            at, forms = 0, {head, *_forms((self._entry(v) or {}).get("alt_form", ""))}
            for piece in segment(text, self.words):
                if piece in forms:
                    return at, at + len(piece)
                at += len(piece)
        return None

    def _is_form(self, word: str, head: str) -> bool:
        """word 가 head 의 활용형인지. 불규칙 활용은 사전에서 찾는다."""
        if word == head:
            return True
        irregular = [r[0].casefold() for r in self.words.conn.execute(
            """SELECT e.headword FROM search_keys k JOIN entries e ON e.id=k.entry_id
               WHERE k.key=? AND k.kind=? AND k.language='en'""", (word, FORM))]
        if irregular or word.endswith(("er", "est")) and self.words.candidates("en", word, 1):  # better 는 bet 의 활용형이 아니다
            return head in irregular
        return head in english.base_forms(word)[:4]

    def _sentence(self, v: dict) -> tuple[str, str, str] | None:
        """(빈칸을 낸 문장, 빈칸의 말, 해석). 해석이 있는 예문을 먼저 쓴다."""
        e = self._entry(v)
        found = [(x["text"], x["ko"] or x["en"]) for x in (e["examples"] if e else [])]
        self.random.shuffle(found)
        found.sort(key=lambda x: not x[1])
        for text, translation in [*found, (v.get("source", ""), "")]:
            if text and (at := self.find(text, v)):
                return text[:at[0]] + GAP + text[at[1]:], text[at[0]:at[1]], translation
        return None

    # ---- 유형 -----------------------------------------------------------
    def _flash(self, v: dict) -> Question:
        return Question("flash", v["language"], "뜻을 떠올려 보세요", v["headword"], v["meaning_ko"], v)

    def _meaning(self, v: dict) -> Question | None:
        others = v["meaning_ko"] and self._others(v, "meaning_ko")
        return Question("meaning", v["language"], "알맞은 뜻을 고르세요", v["headword"], v["meaning_ko"], v,
                        self._choices(v["meaning_ko"], others)) if others else None

    def _word(self, v: dict) -> Question | None:
        others = v["meaning_ko"] and self._others(v, "headword")
        return Question("word", v["language"], "뜻에 맞는 단어를 고르세요", "", v["headword"], v,
                        self._choices(v["headword"], others), note=v["meaning_ko"], options_language=v["language"]) if others else None

    def _listen(self, v: dict) -> Question | None:
        q = self._meaning(v)
        if q:
            q.mode, q.title, q.text = "listen", "소리를 듣고 뜻을 고르세요", ""
        return q

    def _dictation(self, v: dict) -> Question:
        e = self._entry(v)
        accept = _forms(e["alt_form"]) if e else []
        if v["language"] == "ja":
            accept += _forms(v["reading"])
        return Question("dictation", v["language"], "소리를 듣고 단어를 적으세요", "", v["headword"], v, accept=accept, note=v["meaning_ko"])

    def _blank(self, v: dict) -> Question | None:
        if not (s := self._sentence(v)):
            return None
        return Question("blank", v["language"], "빈칸에 들어갈 말을 적으세요", s[0], s[1], v, accept=[v["headword"]],
                        note=s[2] or f"빈칸의 뜻: {v['meaning_ko']}")

    def _example(self, v: dict) -> Question | None:
        s = self._sentence(v)
        others = s and self._others(v, "headword")
        return Question("example", v["language"], "빈칸에 어울리는 단어를 고르세요 (보기는 기본형)", s[0], v["headword"], v,
                        self._choices(v["headword"], others), note=s[2], options_language=v["language"]) if others else None

    def _synonym(self, v: dict) -> Question | None:
        """유의어 자료가 있는 언어(영어)만 된다."""
        e = self._entry(v)
        synonyms = [s for s in (e["relations"]["synonym"] if e else []) if _plain(s) != _plain(v["headword"])]
        if not synonyms:
            return None

        meanings = _glosses(v["meaning_ko"])

        def close(word: str) -> tuple:
            """한국어 뜻이 겹치고 비슷하게 쓰이는 단어. 흔하기만 한 다의어(table 등)를 피한다."""
            found = self.words.candidates(v["language"], word, 1)
            return (bool(found and meanings & _glosses(self.words.meaning(found[0]["id"]))),
                    -abs((found[0]["zipf"] if found else 0) - e["zipf"]))
        answer = max(synonyms, key=close)
        others = self._others(v, "headword")
        return Question("synonym", v["language"], "뜻이 비슷한 단어를 고르세요", v["headword"], answer, v,
                        self._choices(answer, others), options_language=v["language"], after="유의어: " + ", ".join(synonyms[:8])) if others else None


def grammar_questions(language: str, count: int, weak: list[str], seed=None) -> list[Question]:
    """문법 선택. 많이 틀린 문법(weak)을 앞에 넣는다."""
    items = [x for x in grammar.items() if (not language or x.language == language) and x.rows.get("문제")]
    random.Random(seed).shuffle(items)
    items.sort(key=lambda x: x.key not in weak)
    out = []
    for item in items[:count]:
        quiz = item.rows["문제"][0]
        out.append(Question("grammar", item.language, "빈칸에 알맞은 문법을 고르세요", quiz[0], quiz[1], options=grammar.options(quiz, str(seed)),
                            options_language=item.language, after=f"{item.title}: {quiz[4]}", grammar=item.key))
    return out
