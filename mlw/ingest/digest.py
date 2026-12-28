"""등록한 글의 요약 정보. AI 없이 빈도와 사전으로 만든다."""

from __future__ import annotations

import math
import re
from collections import Counter

from ..core.textutil import detect_language, normalize, split_sentences
from ..db.dictionary import Dictionary
from ..nlp.analyzer import analyze

MAX_SENTENCES = 300  # 긴 문서는 앞·중간·뒤에서 고르게 골라 분석한다
_SKIP_POS = {"조사", "조동사", "한정사", "전치사", "대명사", "고유명사", "수사", "접속사", "양사", "어기조사", "개사"}


def key_sentences(sentences: list[str], count: int = 3) -> list[str]:
    """문서 전체에 자주 나오는 글자 묶음을 많이 가진 문장을 고른다. 언어와 관계없이 작동한다."""
    def grams(s: str) -> set[str]:
        words = re.findall(r"[A-Za-z]{4,}", s.lower())
        wide = re.findall(r"[가-힣\u3040-\u30ff\u3400-\u9fff]+", s)
        return {*words, *(w[i:i + 2] for w in wide for i in range(len(w) - 1))}

    candidates = [(i, s, grams(s)) for i, s in enumerate(dict.fromkeys(sentences)) if 12 <= len(s) <= 220]
    if len(candidates) <= count:
        return [s for _, s, _ in candidates]
    frequency = Counter(g for _, _, items in candidates for g in items)
    chosen: list[tuple[int, str]] = []
    covered: set[str] = set()
    pool = candidates
    while pool and len(chosen) < count:
        best = max(pool, key=lambda c: sum(math.log(frequency[g]) for g in c[2] - covered) / (4 + len(c[2]) ** 0.7))
        chosen.append(best[:2])
        covered |= best[2]
        pool = [c for c in pool if c is not best]
    return [s for _, s in sorted(chosen)]


def _sample(items: list, limit: int) -> list:
    if len(items) <= limit:
        return items
    return [items[i * len(items) // limit] for i in range(limit)]


def _difficulty(language: str, seen: dict[int, dict]) -> str:
    """단어 등급을 바탕으로 한 어림값. 공식 난이도가 아니다."""
    pattern = {"ja": r"JLPT N(\d)", "zh": r"^HSK (\d)급"}.get(language)
    if pattern:
        levels = [int(m[1]) for e in seen.values() if (m := re.search(pattern, e["level"]))]
        if len(levels) < 10:
            return ""
        levels.sort(reverse=language == "ja")  # 쉬운 것부터
        level = levels[min(len(levels) - 1, int(len(levels) * 0.85))]
        return f"JLPT N{level} 정도" if language == "ja" else f"HSK {level}급 정도"
    if len(seen) < 10:
        return ""
    rare = sum(e["zipf"] < 4 for e in seen.values()) / len(seen)
    return "쉬움" if rare < 0.12 else "보통" if rare < 0.3 else "어려움"


def make(texts: list[str], words: Dictionary, cancelled=lambda: False) -> dict:
    sentences = [s for t in texts for s in split_sentences(t)]
    languages = Counter(filter(None, (detect_language(s) for s in sentences)))
    result = {"sentences": len(sentences), "characters": sum(len(re.findall(r"\w", t)) for t in texts),
              "languages": dict(languages.most_common()), "key_sentences": key_sentences(_sample(sentences, 2000)),
              "words": [], "grammar": [], "difficulty": {}, "partial": False}
    for language in ("en", "ja", "zh"):
        mine = [s for s in sentences if detect_language(s) == language and len(s) > 3]
        chosen = _sample(mine, MAX_SENTENCES)
        result["partial"] |= len(chosen) < len(mine)
        count: Counter[int] = Counter()
        seen: dict[int, dict] = {}
        grammar: Counter[str] = Counter()
        example: dict[str, str] = {}
        for s in chosen:
            if cancelled():
                return result
            a = analyze(s, language, words)
            for t in a.tokens:
                if not t.entry_id or t.pos in _SKIP_POS or (len(t.surface) < 3 and language == "en"):
                    continue
                count[t.entry_id] += 1
                if t.entry_id not in seen:
                    row = words.conn.execute("SELECT key,language,headword,reading,level,zipf FROM entries WHERE id=?",
                                             (t.entry_id,)).fetchone()
                    seen[t.entry_id] = dict(row)
            for p in a.grammar:
                grammar[p.name] += 1
                example.setdefault(p.name, s)
        if level := _difficulty(language, seen):
            result["difficulty"][language] = level
        # 너무 흔한 단어를 빼고, 이 글에 자주 나오면서 드문 단어를 앞에 둔다
        study = [i for i in seen if 1.5 <= seen[i]["zipf"] < 5.3]
        study.sort(key=lambda i: -(1 + math.log(count[i])) * (6.5 - seen[i]["zipf"]))
        for i in study[:30]:
            e = seen[i]
            result["words"].append({"entry_key": e["key"], "language": language, "headword": e["headword"],
                                    "reading": e["reading"], "level": e["level"], "meaning": words.meaning(i),
                                    "count": count[i]})
        result["grammar"] += [{"language": language, "name": n, "count": c, "example": example[n]}
                              for n, c in grammar.most_common(12)]
    return result


def search_key(text: str) -> str:
    """전문 검색용. 한글·한자·가나는 한 글자씩 띄워 짧은 말도 찾게 한다."""
    return re.sub(r"\s+", " ", re.sub(r"([가-힣ㄱ-ㆎ\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff])", r" \1 ", normalize(text))).strip()


def search_query(text: str) -> str:
    """FTS5 질의. 띄어 쓴 말은 모두 들어 있어야 한다."""
    phrases = []
    for word in normalize(text).split():
        tokens = re.findall(r"\w+", search_key(word))
        if tokens:
            phrases.append('"' + " ".join(tokens) + '"' + ("*" if re.match(r"[a-z0-9]", tokens[-1]) else ""))
    return " ".join(phrases)


def markdown(title: str, document: dict, parts: list[dict]) -> str:
    """Markdown 문서. 암호화되지 않은 평문이다."""
    d = document["digest"]
    lines = [f"# {title}", "", f"- 원본: {document['name']}", f"- 등록일: {document['added_at'][:10]}"]
    if d.get("difficulty"):
        lines.append("- 난이도(추정): " + ", ".join(d["difficulty"].values()))
    if d.get("key_sentences"):
        lines += ["", "## 자동으로 고른 핵심 문장", "", *(f"> {s}\n" for s in d["key_sentences"])]
    if d.get("words"):
        lines += ["", "## 단어", "", "| 단어 | 발음 | 뜻 |", "|---|---|---|"]
        lines += ["| " + " | ".join(str(w[k]).replace("|", "\\|").replace("\n", " ") for k in ("headword", "reading", "meaning")) + " |"
                  for w in d["words"]]
    lines += ["", "## 본문", ""]
    for p in parts:
        note = {"ocr": " (글자 인식 결과, 틀릴 수 있음)", "speech": " (음성 인식 결과, 틀릴 수 있음)"}.get(p["method"], "") \
            if p["edited"] is None else ""
        lines += [f"### {p['label']}{note}", "", p["body"], ""]
    return "\n".join(lines).rstrip() + "\n"
