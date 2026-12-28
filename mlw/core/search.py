"""통합 검색: 정확 → 앞부분 → 부분 → 오타 유사 순으로 찾는다."""

from __future__ import annotations

import difflib
import sqlite3
from dataclasses import dataclass

from . import textutil

EXACT, PREFIX, PARTIAL, FUZZY = "정확", "앞부분 일치", "부분 일치", "비슷한 단어"
_KIND_RANK = {"word": 0, "reading": 1, "pinyin": 1, "meaning": 2, "choseong": 3}


@dataclass
class Hit:
    entry_id: int
    language: str
    headword: str
    reading: str
    meaning: str
    match: str


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search(conn: sqlite3.Connection, query: str, language: str = "", limit: int = 50) -> list[Hit]:
    norm = textutil.normalize(query)
    if not norm:
        return []
    if textutil.is_choseong_query(query.strip()):
        # NFKC 정규화는 'ㅎ'을 다른 코드(조합용 자모)로 바꾸므로 원래 입력으로 판별한다
        targets = [(textutil.choseong(query), ("choseong",))]
    else:
        targets = [(norm, ("word", "reading", "meaning"))]
        pinyin = textutil.normalize_pinyin(query)
        if pinyin and textutil.detect_language(query) == "en":
            targets.append((pinyin, ("pinyin",)))

    found: dict[int, tuple] = {}  # entry_id -> (순위, 일치 방식)
    for key, kinds in targets:
        marks = ",".join("?" * len(kinds))
        sql = f"""SELECT k.entry_id, k.kind, k.key FROM search_keys k
                  JOIN dictionary_entries e ON e.id=k.entry_id
                  WHERE k.kind IN ({marks}) AND (?='' OR e.language=?) AND """
        base = (*kinds, language, language)
        upper = key[:-1] + chr(min(ord(key[-1]) + 1, 0x10FFFF))
        queries = [(sql + "k.key >= ? AND k.key < ? ORDER BY length(k.key) LIMIT 300", (*base, key, upper))]
        if len(key) >= 3:
            phrase = '"' + key.replace('"', '""') + '"'
            queries.append((sql + "k.id IN (SELECT rowid FROM search_fts WHERE search_fts MATCH ?) LIMIT 300",
                            (*base, phrase)))
        elif len(key) == 2 or not key.isascii():  # 알파벳 한 글자의 부분 검색은 의미가 없다
            queries.append((sql + "k.key LIKE ? ESCAPE '\\' LIMIT 300", (*base, f"%{_like(key)}%")))
        for statement, params in queries:
            for row in conn.execute(statement, params):
                text = row["key"]
                tier, label = ((0, EXACT) if text == key else (1, PREFIX) if text.startswith(key) else (2, PARTIAL))
                rank = (tier, _KIND_RANK[row["kind"]], len(text), row["entry_id"])
                if row["entry_id"] not in found or rank < found[row["entry_id"]][0]:
                    found[row["entry_id"]] = (rank, label)

    if not found and len(norm) >= 3:
        for entry_id, score in _fuzzy(conn, targets, language):
            found[entry_id] = ((3, -score, 0, entry_id), FUZZY)

    ordered = sorted(found.items(), key=lambda item: item[1][0])[:limit]
    return [_hit(conn, entry_id, label) for entry_id, (_, label) in ordered]


def _fuzzy(conn: sqlite3.Connection, targets: list, language: str) -> list[tuple[int, float]]:
    best: dict[int, float] = {}
    for key, kinds in targets:
        if kinds == ("choseong",):
            continue
        marks = ",".join("?" * len(kinds))
        matcher = difflib.SequenceMatcher(autojunk=False)
        matcher.set_seq2(key)
        for row in conn.execute(
            f"""SELECT k.entry_id, k.key FROM search_keys k JOIN dictionary_entries e ON e.id=k.entry_id
                WHERE k.kind IN ({marks}) AND (?='' OR e.language=?) AND length(k.key) BETWEEN ? AND ?""",
            (*kinds, language, language, len(key) - 2, len(key) + 2),
        ):
            matcher.set_seq1(row["key"])
            if matcher.real_quick_ratio() >= 0.7 and matcher.quick_ratio() >= 0.7:
                score = matcher.ratio()
                if score >= 0.7 and score > best.get(row["entry_id"], 0):
                    best[row["entry_id"]] = score
    return sorted(best.items(), key=lambda x: -x[1])[:10]


def _hit(conn: sqlite3.Connection, entry_id: int, label: str) -> Hit:
    e = conn.execute("SELECT * FROM dictionary_entries WHERE id=?", (entry_id,)).fetchone()
    meaning = "; ".join(r["meaning_ko"] for r in conn.execute(
        "SELECT meaning_ko FROM word_senses WHERE entry_id=? ORDER BY position", (entry_id,)))
    return Hit(entry_id, e["language"], e["headword"], e["reading"], meaning, label)
