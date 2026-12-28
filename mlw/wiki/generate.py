"""단어장·한자·자료에서 Wiki 문서를 만든다. 사전과 등록한 자료에 있는 내용만 쓴다 (AI 없음)."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from ..db.database import LANGUAGES
from . import text as t


_HAN = re.compile(r"[\u3400-\u9fff]")


def _cell(value: str) -> str:
    return " ".join(value.replace("|", "\\|").split())


def word_body(entry: dict, link=lambda title: title) -> str:
    """사전 표제어의 설명. link 는 있는 문서일 때만 [[ ]] 를 붙인다."""
    out = []
    if entry["reading"]:
        out.append(f"발음: {entry['reading']}")
    korean = [k["word"] for k in entry["korean"] if k["kind"] != "cognate"]
    out += ["", "## 뜻", ""]
    if korean:
        out.append("- " + ", ".join(dict.fromkeys(korean[:8])))
    out += [f"- {s['definition']}" for s in entry["senses"][:4]]
    if entry["examples"]:
        out += ["", "## 예문", ""]
        for e in entry["examples"][:3]:
            out.append(f"- {_cell(e['text'])}" + (f" — {_cell(e['ko'] or e['en'])}" if e["ko"] or e["en"] else ""))
    related = [(name, [link(w.split("(")[0].strip()) for w in entry["relations"][kind][:8]])
               for kind, name in (("synonym", "비슷한 말"), ("antonym", "반대말"), ("related", "관련 단어")) if entry["relations"][kind]]
    if related:
        out += ["", "## 관련 단어", "", *(f"- {name}: {', '.join(items)}" for name, items in related)]
    return "\n".join(out).strip()


def hanja_title(words, char: str) -> str:
    h = words.hanja(char)
    hun = h["hun"].replace("/", ",").split(",")[0].strip() if h else ""
    return t.clean_title(f"{char} ({hun})" if hun else char)


def hanja_body(words, char: str, pages=()) -> str:
    h = words.hanja(char)
    rows = [("훈음", h["hun"]), ("병음", h["pinyin"]), ("음독", h["onyomi"]), ("훈독", h["kunyomi"]),
            ("획수", str(h["strokes"] or "")), ("간체", h["simplified"]), ("번체", h["traditional"]), ("신자체", h["shinjitai"])]
    out = [f"- {k}: {v}" for k, v in rows if v and v != char]
    if pages:
        out += ["", "## 이 한자가 들어간 내 단어", "", *(f"- [[{p}]]" for p in pages)]
    return "\n".join(out)


def document_body(document: dict, link=lambda title, language: title) -> str:
    d = document["digest"]
    out = []
    if d.get("key_sentences"):
        out += ["## 자동으로 고른 핵심 문장", "", *(f"> {' '.join(s.split())}\n" for s in d["key_sentences"])]
    if d.get("words"):
        out += ["## 단어", "", "| 단어 | 발음 | 뜻 |", "|---|---|---|"]
        out += [f"| {link(w['headword'], w['language']).replace('|', chr(92) + '|')} | {_cell(w['reading'])} | {_cell(w['meaning'])} |" for w in d["words"]]
    if d.get("grammar"):
        out += ["", "## 문법", "", *(f"- **{g['name']}**: {_cell(g['example'])}" for g in d["grammar"])]
    out += ["", "## 내 정리", "", ""]
    return "\n".join(out).strip()


def _origin(v: dict) -> str:
    return f"word:{v['entry_key'] or v['language'] + ':' + v['headword']}"


def create_new(db, words, limit: int = 40) -> int:
    """아직 문서가 없는 단어·한자·자료의 문서를 만든다. 있는 문서는 고치지 않는다. 한 번에 limit 개까지."""
    wiki, done, made = db.wiki, db.wiki.origins(), 0
    vocabulary = db.vocabulary()
    planned: dict[str, str] = {}  # 이번에 만들 제목 → 언어

    def free(title: str, extra: str) -> str:
        title = t.clean_title(title) or "제목 없음"
        names = [title, f"{title} ({extra})"]
        n = 2
        while names[0] in planned or wiki.by_title(names[0]):
            names.pop(0)
            if not names:
                names, n = [f"{title} ({extra}) {n}"], n + 1
        return names[0]

    def link(title: str, language: str) -> str:
        """같은 글자의 다른 언어 단어로 잇지 않는다."""
        clean = t.clean_title(title)
        for name in (clean, f"{clean} ({LANGUAGES[language]})"):
            page = wiki.by_title(name)
            if planned.get(name) == language or (page and page["language"] in ("", language)):
                return f"[[{name}]]" if name == title else f"[[{name}|{_cell(title)}]]"
        return title

    new_words = []
    for v in vocabulary:
        if _origin(v) not in done:
            title = free(v["headword"], LANGUAGES[v["language"]])
            planned[title] = v["language"]
            new_words.append((v, title))

    # 내 단어 두 개 이상에 나오는 한자만 문서로 만든다
    shared: dict[str, list[dict]] = defaultdict(list)
    for v in vocabulary:
        if v["language"] in ("ja", "zh"):
            for char in dict.fromkeys(_HAN.findall(v["headword"])):
                shared[char].append(v)
    for char, users in shared.items():
        if len(users) < 2 or f"hanja:{char}" in done or not words.hanja(char):
            continue
        if made >= limit:
            return made
        # 먼저 만든 단어 문서에는 이 한자로 가는 링크가 없으므로 여기서 잇는다
        pages = [p["title"] for v in users if (p := wiki.by_origin(_origin(v)))]
        wiki.create(free(hanja_title(words, char), "한자"), hanja_body(words, char, pages), "hanja", author="auto",
                    origin=f"hanja:{char}", source="한자사전")
        made += 1

    for v, title in new_words:
        if made >= limit:
            return made
        language = v["language"]
        entry_id = words.find(v["entry_key"], language, v["headword"], v["reading"])
        entry = words.entry(entry_id) if entry_id else None
        body = word_body(entry, lambda x: link(x, language)) if entry else f"## 뜻\n\n- {v['meaning_ko']}"
        chars = [p["title"] for c in dict.fromkeys(_HAN.findall(v["headword"])) if language != "en"
                 and (p := wiki.by_origin(f"hanja:{c}"))]
        if chars:
            body += "\n\n## 한자\n\n" + "\n".join(f"- [[{c}]]" for c in chars)
        if v["memo"]:
            body += f"\n\n## 내 메모\n\n{v['memo']}"
        wiki.create(title, body, "vocabulary", language, entry["level"] if entry else "", author="auto", origin=_origin(v),
                    source=entry["source_name"] if entry else "내 단어장")
        made += 1

    for d in db.documents.all():
        if d["status"] != "done" or f"document:{d['sha256']}" in done:
            continue
        if made >= limit:
            return made
        languages = [k for k in d["digest"].get("languages", {}) if k in LANGUAGES]
        level = ", ".join(d["digest"].get("difficulty", {}).values())
        wiki.create(free(Path(d["name"]).stem, "자료"), document_body(d, link), "reading", languages[0] if languages else "ko",
                    level, author="auto", origin=f"document:{d['sha256']}", source=d["name"], document_id=d["id"])
        made += 1
    return made


def suggest_missing(db, words) -> int:
    """내용이 부족한 문서에 사전 설명을 붙이자고 제안한다. 바로 고치지 않는다."""
    made = 0
    for page in db.wiki.thin():
        p = db.wiki.get(page["id"])
        found = next((c for lang in ([p["language"]] if p["language"] in LANGUAGES else LANGUAGES)
                      for c in words.candidates(lang, p["title"], 1) if c["headword"] == p["title"]), None)
        if found:
            body = f"{p['body'].rstrip()}\n\n{word_body(words.entry(found['id']))}".strip()
            db.wiki.propose(p["id"], body, "사전 설명 보완", "auto")
            made += 1
    return made


def merged(a: dict, b: dict) -> str:
    """a 의 글에 b 에만 있는 줄을 붙인다."""
    have = {" ".join(x.split()) for x in a["body"].splitlines()}
    extra = [x for x in b["body"].splitlines() if x.strip() and " ".join(x.split()) not in have]
    return a["body"].rstrip() + (f"\n\n## {b['title']}에서 가져온 내용\n\n" + "\n".join(extra) if extra else "")
