"""사전에 없는 중국어 기관·장소 이름(服务局)을 '앞말 + 뒷말'로 풀어 준다.

사전에 있는 뜻이 아니라 두 단어의 뜻을 나란히 놓은 것이다. 화면에도 그렇게 표시한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..db.dictionary import Dictionary

# 뒷말 → (병음, 앞말에 붙었을 때의 뜻). 한 글자 단어의 사전 뜻은 다른 용법(局: 한 판)이 먼저 나올 때가 많아 따로 적는다
TAILS = {
    "中心": ("zhōng xīn", "센터"), "局": ("jú", "국(기관)"), "站": ("zhàn", "역, 정류장, 거점"), "部": ("bù", "부(부서)"),
    "所": ("suǒ", "소(기관, 시설)"), "店": ("diàn", "가게, 점"), "厂": ("chǎng", "공장"), "室": ("shì", "실(방)"),
    "院": ("yuàn", "원(기관, 시설)"), "馆": ("guǎn", "관(건물, 시설)"), "场": ("chǎng", "장(장소)"),
    "处": ("chù", "처(부서), ~하는 곳"), "科": ("kē", "과(부서)"),
}
_SIMPLE = str.maketrans("廠館場處", "厂馆场处")
_FULL = str.maketrans("厂馆场处", "廠館場處")
_HAN = re.compile(r"[\u3400-\u9fff]{3,10}")


@dataclass
class Compound:
    word: str
    reading: str
    head: str
    head_id: int
    head_meaning: str
    tail: str
    tail_id: int | None
    tail_meaning: str
    tail_traditional: str

    @property
    def meaning(self) -> str:
        return f"{self.head_meaning} + {self.tail_meaning}"


def combine(head: str, tail: str, words: Dictionary) -> Compound | None:
    """앞말이 두 글자 이상의 사전에 있는 단어이고, 합친 말이 사전에 없을 때만."""
    known = TAILS.get(tail.translate(_SIMPLE))
    if known is None or len(head) < 2 or not _HAN.fullmatch(head + tail) or words.candidates("zh", head + tail, 1):
        return None
    found = words.candidates("zh", head, 4)
    if not found:
        return None
    first = max(found, key=lambda e: e["zipf"])
    full = tail.translate(_FULL)
    # 간체가 같은 다른 글자(侷 좁다)가 아니라 뒷말로 쓰는 글자(局)의 표제어를 고른다
    second = next((e for e in words.candidates("zh", tail) if (e["alt_form"] or e["headword"]) == full
                   and e["reading"] == known[0]), None)
    return Compound(head + tail, f"{first['reading']} {known[0]}", head, first["id"], _short(words, first["id"]),
                    tail, second and second["id"], known[1], full)


def split(word: str, words: Dictionary) -> Compound | None:
    """검색한 말 하나를 앞말과 뒷말로 나눈다."""
    word = word.strip()
    if not _HAN.fullmatch(word):
        return None
    return next((c for size in (2, 1) if (c := combine(word[:-size], word[-size:], words))), None)


def _short(words: Dictionary, entry_id: int) -> str:
    """앞말의 뜻 하나. 이름에는 명사가 어울리므로 '~하다'보다 명사를 먼저 고른다."""
    korean = [r["word"] for r in words.conn.execute(
        "SELECT word FROM korean WHERE entry_id=? AND kind<>'cognate' ORDER BY position", (entry_id,))]
    return next((w for w in korean if not w.endswith("다")), korean[0] if korean else words.meaning(entry_id))
