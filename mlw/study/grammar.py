"""문법 백과사전. 내장 자료(data/grammar_*.txt)를 읽고 한국어로 찾는다.

자료는 개발할 때 AI(Claude)로 쓴 것이고 전문가의 감수를 받지 않았다. 화면에 이 사실(SOURCE)을 표시한다.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ..core.textutil import normalize

SOURCE = "My Language Wiki 내장 문법 자료. 개발할 때 AI로 작성했고 전문가의 감수를 받지 않았습니다. 등급은 추정입니다."
FOLDER = Path(__file__).resolve().parent.parent / "data"
FORMS = ("긍정", "부정", "과거", "의문")
_FIELDS = {"뜻": 1, "공식": 1, "조건": 1, "위치": 1, "상황": 1, "예외": 1, "검색": 1, "분석": 1,
           "예": 2, "유사": 2, "실수": 3, "문제": 5, **{f: 2 for f in FORMS}}


@dataclass
class Item:
    language: str
    title: str
    level: str
    concept: str
    texts: dict[str, str] = field(default_factory=dict)  # 뜻, 공식 등 한 줄짜리
    rows: dict[str, list[list[str]]] = field(default_factory=dict)  # 예, 유사, 실수, 문제, 부정 등

    @property
    def key(self) -> str:
        return f"{self.language}/{self.title}"


@lru_cache(maxsize=1)
def items() -> tuple[Item, ...]:
    out: list[Item] = []
    for language in ("en", "ja", "zh"):
        for n, line in enumerate((FOLDER / f"grammar_{language}.txt").read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            if line[0] == "@":
                out.append(Item(language, *line[1:].split("|")))
                continue
            name, *values = line.split("|")
            if _FIELDS.get(name) != len(values):
                raise ValueError(f"grammar_{language}.txt {n}행의 형식이 다릅니다")
            if _FIELDS[name] == 1:
                out[-1].texts[name] = values[0]
            else:
                out[-1].rows.setdefault(name, []).append(values)
    return tuple(out)


def get(key: str) -> Item | None:
    return next((x for x in items() if x.key == key), None)


def related(item: Item) -> list[Item]:
    """같은 뜻을 나타내는 다른 문법. 다른 언어가 먼저 나온다."""
    found = [x for x in items() if item.concept and x.concept == item.concept and x is not item]
    return sorted(found, key=lambda x: x.language == item.language)


def for_point(language: str, name: str, text: str = "") -> Item | None:
    """문장 분석에서 찾은 문법 요소에 해당하는 항목."""
    name = text.split("……")[0] if name == "접속 표현" else name
    for x in items():
        if x.language == language and (x.title == name or name in x.texts.get("분석", "").split(", ")):
            return x
    return None


def _flat(text: str) -> str:
    return re.sub(r"[^\w]", "", normalize(text))


def _grams(text: str) -> set[str]:
    return {text[i:i + 2] for i in range(len(text) - 1)}


def search(query: str, language: str = "", least: float = 0.5) -> list[Item]:
    """한국어 뜻("하면 할수록")이나 원어("ば ほど", "so that")로 찾는다. 긴 질문 안에 든 표현도 찾는다."""
    q = _flat(query)
    if not q:
        return [x for x in items() if not language or x.language == language]
    grams, scored = _grams(q), []
    for x in items():
        if language and x.language != language:
            continue
        best = 0.0
        title = _flat(x.title)
        parts = [p for p in (_flat(p) for p in re.split(r"[~/・()（）…+·\s]+|,", x.title)) if len(p) > 1 or re.match(r"[\u3400-\u9fff]", p)]
        foreign = [p for p in parts if not re.search("[가-힣]", p)]
        if q in title or (len(title) > 1 and title in q):
            best = 3.0
        elif foreign and all(p in q for p in foreign) and sum(map(len, foreign)) > 1:
            best = 2.5
        for phrase in x.texts.get("검색", "").split(","):
            p = _flat(phrase)
            if not p:
                continue
            if p == q:
                best = max(best, 3.0)
            elif len(p) > 2 and p in q:
                best = max(best, 1.5 + len(p) / 20)
            elif len(q) > 1 and q in p:
                best = max(best, 1.2)
            elif grams and len(p) > 2:
                shared = len(grams & _grams(p))
                best = max(best, 2 * shared / (len(grams) + len(p) - 1))
        if best < 1 and len(q) > 1 and q in _flat(x.texts["뜻"]):
            best = 1.0
        if best >= least:
            scored.append((best, x))
    return [x for _, x in sorted(scored, key=lambda s: -s[0])]


def options(quiz: list[str], seed: str) -> list[str]:
    """정답 위치를 섞은 보기. 같은 문제는 늘 같은 순서이다."""
    out = quiz[1:4]
    random.Random(seed + quiz[0]).shuffle(out)
    return out


def summary(item: Item) -> str:
    """AI 선생님에게 근거로 줄 짧은 글."""
    t = item.texts
    out = [f"뜻: {t['뜻']}", f"공식: {t['공식']}", f"조건: {t.get('조건', '')}"]
    out += [f"비교: {a} - {b}" for a, b in item.rows.get("유사", [])]
    out += [f"틀리기 쉬운 예: {a} → {b} ({c})" for a, b, c in item.rows.get("실수", [])[:1]]
    out += [f"예문: {a} ({b})" for a, b in item.rows["예"][:2]]
    return "\n".join(out)


def markdown(item: Item) -> str:
    """Wiki 문서로 만들 때의 글."""
    t = item.texts
    out = [f"- {k}: {t[k]}" for k in ("뜻", "공식", "조건", "위치", "상황", "예외") if t.get(k)]
    out += ["", "## 예문", "", *(f"- {a} — {b}" for a, b in item.rows["예"])]
    for f in FORMS:
        out += [f"- ({f}형) {a} — {b}" for a, b in item.rows.get(f, [])]
    if item.rows.get("유사"):
        out += ["", "## 비슷한 문법", "", *(f"- {a}: {b}" for a, b in item.rows["유사"])]
    if item.rows.get("실수"):
        out += ["", "## 자주 틀리는 사례", "", *(f"- {a} → {b} ({c})" for a, b, c in item.rows["실수"])]
    return "\n".join([*out, "", "## 내 정리", ""])
