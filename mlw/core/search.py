"""통합 검색: 정확 → 활용형 → 앞부분 → 부분 → 오타 유사 순으로 찾는다."""

from __future__ import annotations

import difflib
from dataclasses import dataclass

from ..db.dictionary import (CHOSEONG, FORM, GLOSS, MEANING, PINYIN, READING, WORD, Dictionary, spaced)
from . import english, japanese, romaji, textutil

EXACT, INFLECTED, PREFIX, PARTIAL, FUZZY = "정확", "활용형", "앞부분 일치", "부분 일치", "비슷한 단어"
ROMAJI = "알파벳 발음"
_KIND_ORDER = {WORD: 0, READING: 1, PINYIN: 1, FORM: 1, MEANING: 1, CHOSEONG: 1, GLOSS: 3}


@dataclass
class Hit:
    entry_id: int
    language: str
    headword: str
    reading: str
    meaning: str
    match: str


def search(d: Dictionary, query: str, language: str = "", limit: int = 60) -> list[Hit]:
    norm = textutil.normalize(query)[:100]
    if not norm:
        return []
    found: dict[int, tuple[tuple, str]] = {}

    def add(rows, tier: int, label: str) -> None:
        for entry_id, kind, rank in rows:
            score = (tier, _KIND_ORDER[kind], rank)
            if entry_id not in found or score < found[entry_id][0]:
                found[entry_id] = (score, label)

    if textutil.is_choseong_query(query.strip()):
        # NFKC 정규화는 'ㅎ'을 다른 코드(조합용 자모)로 바꾸므로 원래 입력으로 판별한다
        targets = [(textutil.choseong(query), (CHOSEONG,), (CHOSEONG,))]
    else:
        targets = [(norm, (WORD, READING, FORM, MEANING, GLOSS), (WORD, READING, MEANING))]
        if textutil.detect_language(query) == "en" and (pinyin := textutil.normalize_pinyin(query)):
            targets.append((pinyin, (PINYIN,), (PINYIN,)))

    for key, kinds, _ in targets:
        add(_exact(d, key, kinds, language, limit), 0, EXACT)
    _inflected(d, norm, language, add)
    kana = romaji.readings(query) if language in ("", "ja") else []
    if kana:
        _romaji(d, kana, language, limit, any(score[:2] == (0, 0) for score, _ in found.values()), add)
    if len(found) < limit:
        for key, _, kinds in targets:
            add(_prefix(d, key, kinds, language, limit), 2, PREFIX)
            if kinds != (CHOSEONG,):
                add(_partial(d, key, kinds, language, limit), 3, PARTIAL)
    if all(score[0] >= 3 for score, _ in found.values()) and len(found) < 3:
        for key, _, kinds in targets:
            if kinds != (CHOSEONG,):
                add(_fuzzy(d, key, kinds, language), 4, FUZZY)

    ordered = sorted(found.items(), key=lambda item: item[1][0])[:limit]
    return [_hit(d, entry_id, label) for entry_id, (_, label) in ordered]


def _where(kinds: tuple, language: str) -> tuple[str, tuple]:
    sql = f"k.kind IN ({','.join('?' * len(kinds))})"
    return (sql + " AND k.language=?", (*kinds, language)) if language else (sql, kinds)


def _exact(d: Dictionary, key: str, kinds: tuple, language: str, limit: int) -> list:
    where, params = _where(kinds, language)
    return [tuple(r) for r in d.conn.execute(
        f"""SELECT k.entry_id, k.kind, k.rank FROM search_keys k WHERE k.key=? AND {where}
            ORDER BY k.rank LIMIT ?""", (key, *params, limit * 2))]


def _prefix(d: Dictionary, key: str, kinds: tuple, language: str, limit: int) -> list:
    if key[-1] == "\U0010ffff":
        return []
    where, params = _where(kinds, language)
    upper = key[:-1] + chr(ord(key[-1]) + 1)
    return [tuple(r) for r in d.conn.execute(
        f"""SELECT k.entry_id, k.kind, k.rank FROM search_keys k WHERE k.key>? AND k.key<? AND {where}
            ORDER BY k.rank LIMIT ?""", (key, upper, *params, limit))]


def _fts(key: str) -> tuple[str, str] | None:
    """(표 이름, 검색어). 알파벳은 3글자부터 부분 검색한다."""
    text = key if key.isascii() else spaced(key)
    if key.isascii() and len(key) < 3 or not any(c.isalnum() for c in text):
        return None
    return ("fts_latin" if key.isascii() else "fts_char"), '"' + text.replace('"', '""') + '"'


def _partial(d: Dictionary, key: str, kinds: tuple, language: str, limit: int) -> list:
    target = _fts(key)
    if target is None:
        return []
    table, phrase = target
    where, params = _where(kinds, language)
    return [tuple(r) for r in d.conn.execute(
        f"""SELECT k.entry_id, k.kind, k.rank FROM {table} f CROSS JOIN search_keys k ON k.id=f.rowid
            WHERE {table} MATCH ? AND {where} ORDER BY k.rank LIMIT ?""", (phrase, *params, limit))]


def _inflected(d: Dictionary, norm: str, language: str, add) -> None:
    kind = textutil.detect_language(norm)
    if kind == "en" and " " not in norm and language in ("", "en"):
        for base in english.base_forms(norm):
            add(_exact(d, base, (WORD,), "en", 3), 1, f"{INFLECTED}: {base}")
    elif kind == "ja" and len(norm) >= 2 and language in ("", "ja"):
        seen = set()
        for base, conj, name in japanese.base_candidates(norm):
            if len(seen) >= 5:
                break
            rows = d.conn.execute(
                """SELECT k.entry_id, k.kind, k.rank FROM search_keys k JOIN entries e ON e.id=k.entry_id
                   WHERE k.key=? AND k.kind IN (?,?) AND k.language='ja' AND e.conjugation=? ORDER BY k.rank LIMIT 3""",
                (textutil.normalize(base), WORD, READING, conj)).fetchall()
            rows = [tuple(r) for r in rows if r[0] not in seen]
            seen.update(r[0] for r in rows)
            add(rows, 1, f"{INFLECTED}: {name}")


def _romaji(d: Dictionary, kana: list[str], language: str, limit: int, is_word: bool, add) -> None:
    """알파벳으로 쓴 일본어 발음. is_word 는 같은 철자의 영어 단어가 있는지(make, tokyo)이며, 그때는 조금만 보인다."""
    def rows(keys: list[str], most: int) -> list[tuple]:
        return [(r[0], READING, r[1], r[2]) for r in d.conn.execute(
            f"""SELECT k.entry_id, k.rank, k.key FROM search_keys k WHERE k.key IN ({','.join('?' * len(keys))})
                AND k.kind IN (?,?) AND k.language='ja' ORDER BY k.rank LIMIT ?""", (*keys, WORD, READING, most))]

    direct, guesses = kana[0], kana[1:]
    few = is_word and language != "ja"
    add([r[:3] for r in rows([direct], limit)], 0, f"{ROMAJI}: {direct}")
    if few and len(direct) < 2:  # go, to, no
        return
    if guesses:
        for r in rows(guesses, 5 if few else 20):
            # 쓴 그대로의 드문 단어보다 긴 소리를 줄여 쓴 흔한 단어를 먼저 보인다 (kohi → コーヒー)
            add([(r[0], r[1], r[2] + 200)], 1 if few else 0, f"{ROMAJI}: {r[3]}")
    if few:
        return
    _inflected(d, direct, "ja", add)
    if len(direct) >= 3 or language == "ja":
        add(_prefix(d, direct, (WORD, READING), "ja", limit), 2, PREFIX)


def _fuzzy(d: Dictionary, key: str, kinds: tuple, language: str) -> list:
    """글자 조각이 많이 겹치는 후보를 고른 뒤 실제 유사도로 거른다."""
    if len(key) < 3 or len(key) > 40:
        return []
    if key.isascii():
        table, grams = "fts_latin", {key[i:i + 3] for i in range(len(key) - 2)}
    else:
        table, grams = "fts_char", set(key.replace(" ", ""))
    grams = sorted(g for g in grams if any(c.isalnum() for c in g))
    if not grams:
        return []
    where, params = _where(kinds, language)
    match = " OR ".join('"' + g.replace('"', '""') + '"' for g in grams)
    rows = list(d.conn.execute(
        f"""SELECT k.entry_id, k.kind, k.rank, k.key FROM
              (SELECT rowid FROM {table} WHERE {table} MATCH ? ORDER BY rank LIMIT 1500) f
            CROSS JOIN search_keys k ON k.id=f.rowid
            WHERE {where} AND length(k.key) BETWEEN ? AND ?""", (match, *params, len(key) - 2, len(key) + 2)))
    if key.isascii():  # 앞 두 글자가 같은 단어도 본다 (짧은 단어는 겹치는 조각이 없을 수 있다)
        rows += d.conn.execute(
            f"""SELECT k.entry_id, k.kind, k.rank, k.key FROM search_keys k
                WHERE k.key>=? AND k.key<? AND {where} AND length(k.key) BETWEEN ? AND ? ORDER BY k.rank LIMIT 1500""",
            (key[:2], key[0] + chr(ord(key[1]) + 1), *params, len(key) - 1, len(key) + 1))
    matcher = difflib.SequenceMatcher(autojunk=False)
    matcher.set_seq2(key)
    best = {}
    for entry_id, kind, rank, text in map(tuple, rows):
        matcher.set_seq1(text)
        if matcher.real_quick_ratio() >= 0.72 and matcher.quick_ratio() >= 0.72 and (score := matcher.ratio()) >= 0.72:
            # 유사도가 비슷하면 흔한 단어를 먼저 보인다
            value = int((1 - score) * 3000) + rank
            if entry_id not in best or value < best[entry_id][2]:
                best[entry_id] = (entry_id, kind, value)
    return sorted(best.values(), key=lambda r: r[2])[:10]


def _hit(d: Dictionary, entry_id: int, label: str) -> Hit:
    e = dict(d.conn.execute("SELECT id, language, headword, reading, conjugation FROM entries WHERE id=?", (entry_id,)).fetchone())
    if verb := d.base_verb(e):
        meaning = f"(동사 {verb['headword']}) " + ", ".join(k["word"] for k in verb["korean"][:5])
    else:
        meaning = d.meaning(entry_id)
    return Hit(entry_id, e["language"], e["headword"], e["reading"], meaning, label)
