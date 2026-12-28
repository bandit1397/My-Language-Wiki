"""들은 글과 원문을 비교한다. 발음 점수가 아니라 글이 얼마나 같은지만 본다."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from . import numbers


@dataclass
class Result:
    units: list[tuple[str, bool | None]]  # (원문 조각, 맞았는지). 문장부호는 None
    extra: list[str]  # 원문에 없는데 들어간 말
    right: int
    total: int

    @property
    def perfect(self) -> bool:
        return self.total > 0 and self.right == self.total and not self.extra


def _simplify(text: str, words) -> str:
    """번체를 사전의 간체 표기로."""
    if words is None:
        return text
    from ..nlp.chinese import segment
    out = []
    for word in segment(text, words):
        found = words.candidates("zh", word) if re.match(r"[\u3400-\u9fff]", word) else []
        same = [e for e in found if len(e["headword"]) == len(word)]
        out.append(word if not same or any(e["headword"] == word for e in same) else max(same, key=lambda e: e["zipf"])["headword"])
    return "".join(out)


def _units(text: str, language: str, words, by_sound: bool) -> list[tuple[str, tuple[str, ...]]]:
    """[(보여 줄 조각, 비교할 값들)]"""
    text = unicodedata.normalize("NFKC", text)
    if language == "ja":
        from .g2p import japanese_kana
        return [(s, tuple(k) or (tuple(s.casefold()) if re.search(r"\w", s) else ())) for s, k in japanese_kana(text)]
    if language == "zh":
        text = _simplify(numbers.chinese_text(text), words)
        if not by_sound:
            pieces = re.findall(r"[A-Za-z0-9']+|.", text)
            return [(p, (p.casefold(),) if re.search(r"\w", p) else ()) for p in pieces]
        from .g2p import chinese_pinyin, syllable
        out = []
        for word, sounds in chinese_pinyin(text, words):
            if len(sounds) == len(word):
                out += [(c, (re.sub("[→↗↓↘]", "", syllable(s)) or c,)) for c, s in zip(word, sounds)]
            else:
                out.append((word, (word.casefold(),) if re.search(r"\w", word) else ()))
        return out
    pieces = re.findall(r"[^\W_]+(?:['’.,:][^\W_]+)*%?|\s+|.", text, re.S)
    out = []
    for p in pieces:
        key = numbers.english_text(p.replace("’", "'")) if language == "en" else p
        out.append((p, tuple(re.findall(r"[^\W_]+(?:'[^\W_]+)*", key.casefold())) if re.search(r"\w", p) else ()))
    return out


def compare(expected: str, said: str, language: str, words=None, by_sound: bool = False) -> Result:
    want, got = _units(expected, language, words, by_sound), _units(said, language, words, by_sound)
    a = [(key, i) for i, (_, keys) in enumerate(want) for key in keys]
    b = [(key, i) for i, (_, keys) in enumerate(got) for key in keys]
    missed, extra = set(), []
    for kind, i, j, k, m in SequenceMatcher(None, [x for x, _ in a], [x for x, _ in b], autojunk=False).get_opcodes():
        if kind == "equal":
            continue
        missed.update(n for _, n in a[i:j])
        if kind == "insert":  # 일부만 어긋난 말의 앞뒤는 이미 틀림으로 나온다
            extra += list(dict.fromkeys(got[n][0] for _, n in b[k:m]))
            if language == "ja" and a:  # 가나 한두 글자가 더 들어간 것은 그 자리의 말이 다른 것이다
                missed.add(a[min(i, len(a) - 1)][1])
                extra = []
    units = [(text, None if not keys else i not in missed) for i, (text, keys) in enumerate(want)]
    judged = [ok for _, ok in units if ok is not None]
    return Result(units, extra, sum(judged), len(judged))
