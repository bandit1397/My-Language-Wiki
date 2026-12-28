"""문서끼리 비교: 많이 겹치는 문서와 어긋나 보이는 설명 찾기.

AI 를 쓰지 않는 어림 판단이다. 화면 스레드 밖에서 부른다 (데이터베이스를 쓰지 않는다).
"""

from __future__ import annotations

import re
from zlib import crc32

from ..core.textutil import split_sentences
from . import text as t

MAX_PAGES = 1500
MAX_SENTENCES = 3000
MAX_CHECKED = 3000
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
_NOT = re.compile(r"않|없|못|아니|(?<![가-힣])안 |ない|ません|なかった|不|没|沒|\bnot\b|n['’]t\b|\bnever\b|\bno\b", re.I)


def close_pairs(sets: list[set[str]], least: float) -> list[tuple[int, int, float]]:
    """겹침 비율이 least 이상인 짝. 해시한 표로 가장 유력한 후보를 추리고 그것만 정확히 계산한다."""
    import numpy as np
    size = 4096
    table = np.zeros((len(sets), size), np.float32)
    for i, items in enumerate(sets):
        table[i, [crc32(x.encode()) % size for x in items]] = 1
    count = table.sum(1)
    candidates = []
    for i in range(len(sets) - 1):
        if not sets[i]:
            continue
        shared = table[i + 1:] @ table[i]
        ratio = shared / np.maximum(count[i + 1:] + count[i] - shared, 1)
        for j in np.flatnonzero(ratio >= least - 0.1) + i + 1:
            candidates.append((float(ratio[j - i - 1]), i, int(j)))
    candidates.sort(reverse=True)
    found = [(i, j, score) for _, i, j in candidates[:MAX_CHECKED] if (score := t.overlap(sets[i], sets[j])) >= least]
    return sorted(found, key=lambda x: -x[2])


def similar(pages: list[dict], least: float = 0.55, limit: int = 50) -> list[tuple[dict, dict, float]]:
    pages = pages[:MAX_PAGES]
    sets = [t.grams(t.plain(p["body"])[:5000]) for p in pages]
    sets = [s if len(s) >= 20 else set() for s in sets]
    return [(pages[i], pages[j], score) for i, j, score in close_pairs(sets, least)[:limit]]


def conflicts(pages: list[dict], limit: int = 50) -> list[tuple[dict, str, dict, str]]:
    """거의 같은 문장인데 숫자나 부정 표현이 다른 짝. 실제 모순인지는 사용자가 판단한다."""
    rows = []
    for p in pages[:MAX_PAGES]:
        for s in dict.fromkeys(split_sentences(t.plain(p["body"]))):
            if 8 <= len(s) <= 300:
                rows.append((p, s, sorted(_NUMBER.findall(s)), bool(_NOT.search(s))))
        if len(rows) >= MAX_SENTENCES:
            break
    rows = rows[:MAX_SENTENCES]
    pairs = close_pairs([t.grams(_NOT.sub("", _NUMBER.sub("", r[1]))) for r in rows], 0.6)
    found = []
    for i, j, _ in pairs:
        (p, s, numbers, negative), (q, other, numbers2, negative2) = rows[i], rows[j]
        if p["id"] != q["id"] and (negative != negative2 or (numbers and numbers2 and numbers != numbers2)):
            found.append((p, s, q, other))
    return found[:limit]


def report(pages: list[dict]) -> tuple[list, list]:
    return similar(pages), conflicts(pages)
