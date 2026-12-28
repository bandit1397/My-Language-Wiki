"""원본을 mlw_dictionary.db 로 변환한다.

    .venv\\Scripts\\python -m dictbuild.build
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
import sys
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

from mlw.core.textutil import kata_to_hira, normalize, normalize_pinyin
from mlw.db.dictionary import FILE_NAME, DictionaryWriter

from . import readers as r

OUT = r.RAW.parent / FILE_NAME
_ZH_POS = {"n": "명사", "v": "동사", "a": "형용사", "d": "부사", "c": "접속사", "p": "개사", "q": "양사", "r": "대명사",
           "m": "수사", "u": "조사", "y": "어기조사", "e": "감탄사", "f": "방위사", "t": "시간사", "l": "관용 표현",
           "i": "성어"}


def korean_choices(items: list, limit: int = 8) -> list[tuple]:
    """같은 한국어 단어는 가장 가까운 것 하나만 남기고 가까운 순서로 정렬한다."""
    best = {}
    for cost, word, pos, definition in sorted(items):
        best.setdefault(word, (cost, word, pos, definition))
    return list(best.values())[:limit]


class Korean:
    """한국어기초사전을 거꾸로 찾는다."""

    def __init__(self, parts: list, simplify):
        self.simplify = simplify
        self.direct, self.origin = defaultdict(list), defaultdict(list)
        for direct, origins in parts:
            for lang, written, reading, cost, word, pos, definition in direct:
                key = (lang, normalize(written), normalize(reading))
                self.direct[key].append((cost, word, pos, definition))
            for origin, cost, word, pos, definition in origins:
                self.origin[simplify(origin)].append((cost, word, pos, definition))

    def lookup(self, lang: str, keys: list[tuple[str, str]], hanja: list[str], ambiguous: bool = False) -> list[dict]:
        items = [x for w, rd in keys for x in self.direct.get((lang, normalize(w), normalize(rd)), ())]
        kind = "ambiguous" if ambiguous else "direct"
        out = [{"kind": kind, "word": w, "pos": p, "def": d} for _, w, p, d in korean_choices(items)]
        have = {x["word"] for x in out}
        cognates = [x for h in hanja if len(h) >= 2 for x in self.origin.get(self.simplify(h), ())]
        out += [{"kind": "cognate", "word": w, "pos": p, "def": d}
                for _, w, p, d in korean_choices(cognates, 3) if w not in have]
        return out


def attach_examples(writer: DictionaryWriter, sentences: list, tokens, reading, limit: int) -> dict[str, list[int]]:
    """단어 → 예문 번호. 필요한 문장만 저장한다."""
    result: dict[str, list[int]] = defaultdict(list)
    for (text, ko, en, credit), words in zip(sentences, tokens):
        wanted = [w for w in dict.fromkeys(words) if len(result[w]) < limit]
        if wanted:
            example = writer.add_example(text, reading(text), ko, en, credit, reading_auto=True)
            for w in wanted:
                result[w].append(example)
    return result


def gloss_keys(senses: list[str]) -> list[str]:
    out = []
    for sense in senses[:6]:
        for g in re.split(r"[;,]", re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", sense)):
            g = re.sub(r"^(to|an?|the) (?=\S)", "", " ".join(g.split()).lower())
            if 1 < len(g) <= 30 and g not in out:
                out.append(g)
    return out[:10]


def build_english(writer, sources, korean, entries, freq, ipa_extra, sentences) -> None:
    lemma_of = defaultdict(list)
    words = {e["word"].lower() for e in entries}
    for e in entries:
        for f in e["forms"]:
            lemma_of[f.lower()].append(e["word"].lower())

    def lemmas(token: str) -> list[str]:
        found = ([token] if token in words else []) + lemma_of.get(token, [])
        if not found:
            from mlw.core.english import base_forms
            found = [b for b in base_forms(token) if b in words][:1]
        return found

    def tokenize(sentence: tuple) -> list[str]:
        text = sentence[0]
        tokens = re.findall(r"[a-z]+(?:'[a-z]+)?", text.lower().replace("’", "'"))
        out = [x for t in tokens for x in lemmas(t)]
        for n in (2, 3):  # look for, put up with 같은 여러 단어 표현
            for i in range(len(tokens) - n + 1):
                for first in lemmas(tokens[i]) or [tokens[i]]:
                    phrase = " ".join([first, *tokens[i + 1:i + n]])
                    if phrase in words:
                        out.append(phrase)
        return out

    examples = attach_examples(writer, sentences, map(tokenize, sentences), lambda _: "", 4)
    for e in entries:
        word = e["word"]
        ids = examples.get(word.lower(), []) if word == word.lower() else []
        ids = ids + [writer.add_example(x, credit="Open English WordNet") for x in e["examples"][:max(0, 3 - len(ids))]]
        writer.add_entry(sources["oewn"], {
            "key": f"oewn:{word}", "lang": "en", "word": word, "reading": e["ipa"] or ipa_extra.get(word.lower(), ""),
            "zipf": freq.get(word, 0.0) if " " not in word else min((freq.get(w, 0.0) for w in word.lower().split()), default=0) / 2,
            "ko": korean.lookup("en", [(word, "")], []) if word == word.lower() or word.lower() not in words else [],
            "inflected": e["forms"], "note": f"불규칙 변화: {', '.join(e['forms'])}" if e["forms"] else "",
            "senses": [{"pos": p, "def": d} for p, d in e["senses"]], "examples": ids,
            "relations": {"synonym": e["synonym"], "antonym": e["antonym"]},
        })


def build_japanese(writer, sources, korean, entries, freq, levels, sentences, tokens) -> None:
    from sudachipy import Dictionary as Sudachi, SplitMode
    tokenizer = Sudachi(dict="small").tokenizer()
    known = {w for e in entries for w in (*e["kebs"], *e["rebs"])}

    def reading(text: str) -> str:
        return "".join(kata_to_hira(m.reading_form()) if re.search("[\u3400-\u9fff々]", m.surface()) else m.surface()
                       for m in tokenizer.tokenize(text, SplitMode.C))

    examples = attach_examples(writer, sentences, [[w for w in t if w in known] for t in tokens], reading, 3)
    for e in entries:
        kana_only = e["uk"] or not e["kebs"]
        head = e["shown"][0] if e["shown"] else e["rebs"][0]
        zipf = max((freq.get(w, 0.0) for w in (e["shown"] or e["rebs"][:1])), default=0.0)
        if kana_only and len(e["rebs"][0]) > 1:
            zipf = max(zipf, freq.get(e["rebs"][0], 0.0))
        zipf = max(zipf, 3.5) if e["common"] else min(zipf, 4.5) * 0.8
        pairs = [(k, rb) for rb in e["rebs"] for k in e["kebs"] if k in e["restr"].get(rb, [k])]
        if kana_only:
            pairs += [(rb, rb) for rb in e["rebs"]]
        if "adj-na" in e["codes"]:
            pairs += [(k + "だ", rb + "だ") for k, rb in pairs]
        if "vs" in e["codes"]:
            pairs += [(k + "する", rb + "する") for k, rb in pairs]
        level = [x["level"] for w in (*e["kebs"], *e["rebs"][:1 if kana_only or e['uk_any'] and e['common'] else 0])
                 for x in levels.get(w, []) if x["reading"] in e["rebs"] or w in e["rebs"]]
        ids = [x for w in dict.fromkeys([head, *e["shown"], *(e["rebs"][:1] if kana_only else [])])
               for x in examples.get(w, [])]
        senses = [{"pos": p, "def": "; ".join(g) + (f" ({'; '.join(i)})" if i else "")} for p, g, i in e["senses"]]
        writer.add_entry(sources["jmdict"], {
            "key": f"jmdict:{e['seq']}", "lang": "ja", "word": head,
            "reading": e["rebs"][0] if e["kebs"] else "",
            "forms": [w for w in dict.fromkeys(e["kebs"]) if w != head], "readings": e["rebs"][1:] if e["kebs"] else [],
            "zipf": zipf, "conj": e["conj"], "senses": senses, "examples": list(dict.fromkeys(ids))[:3],
            "level": f"JLPT N{max(level)} 추정" if level else "",
            "note": "보통 가나로 쓰는 단어입니다." if e["uk"] and e["kebs"] else "",
            "ko": korean.lookup("ja", pairs, e["shown"]),
            "glosses": gloss_keys([g for _, gs, _ in e["senses"][:3] for g in gs]),
            "relations": {"related": e["rebs"][1:4] if not e["kebs"] else []},
        })


def build_chinese(writer, sources, korean, entries, freq, hsk, sentences, tokens) -> None:
    from pypinyin import Style, pinyin
    simp_of, readings = {}, defaultdict(set)
    for e in entries:
        simp_of[e["simp"]] = e["simp"]
        simp_of.setdefault(e["trad"], e["simp"])
        if e["num"].islower():
            readings[e["simp"]].add(normalize_pinyin(e["num"]) + "".join(re.findall(r"\d", e["num"])))

    def reading(text: str) -> str:
        joined = " ".join(p[0] for p in pinyin(text, style=Style.TONE))
        return re.sub(r"\s+([，。？！、：；,.?!])", r"\1", joined)

    examples = attach_examples(writer, sentences,
                               [[simp_of[w] for w in t if w in simp_of] for t in tokens], reading, 3)
    levels = {h["s"]: h for h in hsk}
    for e in entries:
        simp, proper = e["simp"], not e["num"].islower()
        h = levels.get(simp) if not proper else None
        forms_ok = h and any(normalize_pinyin(f["i"]["n"]) == normalize_pinyin(e["num"]) for f in h["f"])
        level, pos = [], ""
        note = f"양사: {', '.join(dict.fromkeys(e['counters']))}" if e["counters"] else ""
        if forms_ok:
            old = [x[1] for x in h["l"] if x[0] == "o"]
            new = [x[1] for x in h["l"] if x[0] == "n"]
            level = [f"HSK {x}급" for x in old[:1]] + [f"신 HSK {'7~9' if x == '7' else x}급" for x in new[:1]]
            pos = "·".join(dict.fromkeys(_ZH_POS[p[0]] for p in h["p"] if p[0] in _ZH_POS))
        skip = proper and readings[simp]
        variant = bool(re.match(r"(old |archaic |erhua |Japanese )?variant of |see |used in ", e["senses"][0]))
        skip = skip or variant
        main = (not proper or not readings[simp]) and not variant
        writer.add_entry(sources["cedict"], {
            "key": f"cedict:{e['trad']}|{e['simp']}|{e['num']}", "lang": "zh", "word": simp,
            "alt": e["trad"] if e["trad"] != simp else "", "reading": e["pinyin"],
            "zipf": freq.get(simp, 0.0) * (1.0 if main else 0.5) + (0.3 if forms_ok and main else 0),
            "level": " · ".join(level), "note": note,
            "ko": [] if skip else korean.lookup("zh", [(simp, ""), (e["trad"], "")], [e["trad"]],
                                                ambiguous=len(readings[simp]) > 1),
            "senses": [{"pos": pos if i == 0 else "", "def": s} for i, s in enumerate(e["senses"])],
            "glosses": gloss_keys(e["senses"]), "examples": examples.get(simp, []) if main else [],
        })


def build_hanja(writer, unihan, kanjidic, krad, strokes, names, shin, cedict, hsk) -> int:
    import numpy as np
    pinyins = defaultdict(list)
    for e in cedict:
        if len(e["simp"]) == 1 and e["num"].islower():
            for c in {e["simp"], e["trad"]}:
                if e["pinyin"] not in pinyins[c]:
                    pinyins[c].append(e["pinyin"])
    hsk_chars = {c for h in hsk for c in h["s"]}
    shin_of = {t: s for s, ts in shin.items() for t in ts if t != s}
    chars = [c for c in sorted(set(kanjidic) | set(names) | set(pinyins)) if c in unihan and "\u3400" <= c <= "\u9fff"]

    def rank(c: str) -> int:
        k = kanjidic.get(c, {})
        return (k.get("freq") or 3000) + (0 if c in hsk_chars else 1500) + (0 if names.get(c) else 1500)

    ranks = {c: rank(c) for c in chars}
    radical_of, stroke_of = {}, {}
    for c in chars:
        u = unihan[c]
        radical_of[c] = int(re.match(r"\d+", u.get("kRSUnicode", "0"))[0])
        stroke_of[c] = kanjidic.get(c, {}).get("strokes") or int(u.get("kTotalStrokes", "0").split()[0])

    # 모양이 비슷한 한자: 구성 요소가 많이 겹치고 획수가 비슷한 글자
    common = [c for c in chars if ranks[c] < 4500 and krad.get(c)]
    parts = sorted({p for c in common for p in krad[c]})
    index = {p: i for i, p in enumerate(parts)}
    m = np.zeros((len(common), len(parts)), dtype=np.float32)
    for i, c in enumerate(common):
        m[i, [index[p] for p in krad[c]]] = 1
    weight = np.array([ranks[c] for c in common]) / 50000  # 점수가 비슷하면 흔한 글자를 먼저
    size, st = m.sum(1), np.array([stroke_of[c] for c in common])
    similar = {}
    for i, c in enumerate(common):
        inter = m @ m[i]
        score = inter / (size + size[i] - inter) - np.abs(st - st[i]) * 0.03
        # 두 요소 이상 겹치거나, 한쪽이 다른 쪽에 통째로 들어 있는 경우만 (持·待·侍 / 大·太)
        score[(inter < 2) & (inter < np.minimum(size, size[i]))] = -1
        score -= weight
        score[i] = -1
        similar[c] = "".join(common[j] for j in np.argsort(-score, kind="stable")[:6] if score[j] >= 0.38)

    keys = set()
    for c in chars:
        u, k = unihan[c], kanjidic.get(c, {})
        on, kun = k.get("on", []), k.get("kun", [])
        py = pinyins.get(c) or u.get("kMandarin", "").split()
        simp = [v for v in r.variants(u.get("kSimplifiedVariant", "")) if v != c]
        trad = [v for v in r.variants(u.get("kTraditionalVariant", "")) if v != c]
        hun = names.get(c, [])
        if c in shin and not any(t for _, t in hun):  # 신자체는 정자의 훈음을 쓴다
            hun = [x for t in shin[c] for x in names.get(t, [])] or hun
        text = ", ".join(dict.fromkeys(t or s for s, t in hun))
        writer.conn.execute(
            "INSERT INTO hanja VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (c, text, ", ".join(py), "、".join(on), "、".join(kun), "".join(simp), "".join(trad), shin_of.get(c, ""),
             radical_of[c], stroke_of[c], " ".join(r.KRAD_SHAPES.get(p, p) for p in krad.get(c, [])), similar.get(c, ""),
             "; ".join(k.get("meaning", [])) or u.get("kDefinition", ""), strokes.get(c, ""), ranks[c]))
        for sound, t in hun:
            keys.add((sound, c))
            for item in t.split(","):
                item = item.replace(" ", "")
                keys.add((item, c))
                keys.add((item[:-1], c))
                for alt in item[:-1].split("/"):
                    keys.add((alt, c))
        keys |= {(normalize_pinyin(p), c) for p in py}
        keys |= {(normalize(x).strip("-"), c) for x in on}
        for x in kun:
            x = normalize(x).strip("-")
            keys |= {(x.replace(".", ""), c), (x.split(".")[0], c)}
    writer.conn.executemany("INSERT INTO hanja_keys VALUES (?,?)", sorted(k for k in keys if k[0]))
    return len(chars)


def main() -> int:
    start = time.time()
    step = lambda text: print(f"[{time.time() - start:5.1f}s] {text}", flush=True)
    with ProcessPoolExecutor(4) as pool:
        kr = [pool.submit(r.krdict, f"krdict_{i:03}.xml") for i in range(1, 12)]
        jobs = {f.__name__: pool.submit(f) for f in
                (r.jmdict, r.cedict, r.oewn, r.unihan, r.kanjidic, r.krad, r.kanjivg, r.hanja_names)}
        sentence_jobs = {lang: pool.submit(r.tatoeba, lang) for lang in ("eng", "jpn", "cmn")}
        freq = {lang: pool.submit(r.frequencies, lang) for lang in ("en", "ja", "zh")}
        kr = [j.result() for j in kr]
        data = {k: j.result() for k, j in jobs.items()}
        sentences = {k: j.result() for k, j in sentence_jobs.items()}
        freq = {k: j.result() for k, j in freq.items()}
        step("원본 읽기 완료")
        tokens = {}
        for lang, function in (("jpn", r.japanese_tokens), ("cmn", r.chinese_tokens)):
            texts = [s[0] for s in sentences[lang]]
            size = len(texts) // 4 + 1
            tokens[lang] = [t for part in pool.map(function, [texts[i:i + size] for i in range(0, len(texts), size)])
                            for t in part]
        step("예문 나누기 완료")

    shin = {}
    for line in (r.RAW / "JPShinjitai.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            key, values = line.split("\t")
            shin[key] = [v for v in values.split() if len(v) == 1]
    simple = {c: r.variants(u["kSimplifiedVariant"])[0] for c, u in data["unihan"].items() if "kSimplifiedVariant" in u}

    def simplify(text: str) -> str:
        text = unicodedata.normalize("NFKC", text)
        text = "".join(next((v for v in shin.get(c, ()) if v != c), c) for c in text)
        return "".join(simple.get(c, c) for c in text)

    korean = Korean(kr, simplify)
    hsk = json.loads((r.RAW / "hsk.json").read_text(encoding="utf-8"))
    jlpt = json.loads((r.RAW / "jlpt.json").read_text(encoding="utf-8"))
    ipa = {}
    for line in (r.RAW / "ipa_en_US.txt").read_text(encoding="utf-8").splitlines():
        word, value = line.split("\t")
        ipa[word] = value.split(",")[0].replace("ɫ", "l").replace("ɹ", "r")

    part = OUT.with_suffix(".part")
    part.unlink(missing_ok=True)
    conn = sqlite3.connect(part)
    conn.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-200000;")
    writer = DictionaryWriter(conn)
    today = dt.date.today().isoformat()
    sources = {key: writer.add_source(name, license, url=url, role=role, version=today) for key, name, license, url, role in (
        ("oewn", "Open English WordNet 2026", "CC BY 4.0", "https://en-word.net", "영어 표제어, 영어 뜻풀이, 유의어"),
        ("jmdict", "JMdict", "CC BY-SA 4.0", "https://www.edrdg.org/", "일본어 표제어, 영어 뜻"),
        ("cedict", "CC-CEDICT", "CC BY-SA 4.0", "https://cc-cedict.org/", "중국어 표제어, 영어 뜻"),
        ("krdict", "국립국어원 한국어기초사전", "CC BY-SA 2.0 KR", "https://krdict.korean.go.kr/", "한국어 뜻 (외국어 대역을 거꾸로 연결)"),
        ("tatoeba", "Tatoeba", "CC BY 2.0 FR", "https://tatoeba.org/", "예문과 번역 (일본어·중국어 예문의 읽기는 자동 생성)"),
        ("kanjidic", "KANJIDIC2 / KRADFILE", "CC BY-SA 4.0", "https://www.edrdg.org/", "음독, 훈독, 획수, 구성 요소"),
        ("unihan", "Unihan Database", "Unicode License v3", "https://www.unicode.org/", "부수, 간체·번체 관계, 병음"),
        ("hanja", "libhangul hanja.txt", "BSD 3-Clause (c) 2005,2006 Choe Hwanjin", "https://github.com/libhangul/libhangul", "한국 훈음"),
        ("kanjivg", "KanjiVG", "CC BY-SA 3.0 (c) Ulrich Apel", "https://kanjivg.tagaini.net/", "획순 (일본식 자형)"),
        ("opencc", "OpenCC", "Apache-2.0", "https://github.com/BYVoid/OpenCC", "신자체와 정자 대응"),
        ("wordfreq", "wordfreq 3 (Robyn Speer)", "CC BY-SA 4.0", "https://github.com/rspeer/wordfreq", "검색 결과 순서를 정하는 사용 빈도"),
        ("ipa", "ipa-dict", "MIT", "https://github.com/open-dict-data/ipa-dict", "영어 발음기호 보충"),
        ("hsk", "complete-hsk-vocabulary", "MIT", "https://github.com/drkameleon/complete-hsk-vocabulary", "HSK 등급"),
        ("jlpt", "Jonathan Waller JLPT Resources", "CC BY", "https://www.tanos.co.uk/jlpt/", "JLPT 등급 추정 (비공식)"),
    )}
    build_english(writer, sources, korean, data["oewn"], freq["en"], ipa, sentences["eng"])
    step("영어")
    build_japanese(writer, sources, korean, data["jmdict"], freq["ja"], jlpt, sentences["jpn"], tokens["jpn"])
    step("일본어")
    build_chinese(writer, sources, korean, data["cedict"], freq["zh"], hsk, sentences["cmn"], tokens["cmn"])
    step("중국어")
    n = build_hanja(writer, data["unihan"], data["kanjidic"], data["krad"], data["kanjivg"], data["hanja_names"], shin,
                    data["cedict"], hsk)
    step(f"한자 {n:,}자")
    writer.conn.execute("INSERT INTO meta VALUES ('built', ?)", (today,))
    writer.finish()
    conn.close()
    part.replace(OUT)
    step(f"완료: {OUT} {OUT.stat().st_size / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
