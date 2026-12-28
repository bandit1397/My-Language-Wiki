"""원본 파일을 파이썬 자료로 읽는다. 각 함수는 별도 프로세스에서 실행된다."""

from __future__ import annotations

import bz2
import gzip
import html
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from pathlib import Path

RAW = Path(__file__).resolve().parent.parent / "dictdata" / "raw"
KRDICT_LANG = {"영어": "en", "일본어": "ja", "중국어": "zh"}
_LEVEL_COST = {"초급": 0, "중급": 3, "고급": 6}


# ---- 한국어기초사전 ------------------------------------------------------
def split_equivalent(lang: str, lemma: str) -> list[tuple[str, str]]:
    """대역어를 (표기, 읽기) 목록으로 나눈다. 읽기는 일본어에만 있다."""
    lemma = html.unescape(lemma).strip()
    if lang == "en":
        out = []
        for part in re.split(r"[;,]", re.sub(r"\([^)]*\)", " ", lemma)):
            part = re.sub(r"^(to|an?|the) (?=\S)", "", " ".join(part.split()).lower())
            if part:
                out.append((part, ""))
        return out
    if lang == "zh":
        return [(p.strip(), "") for p in re.split(r"[,，、;；/]", re.sub(r"[(（][^)）]*[)）]", "", lemma)) if p.strip()]
    out = []
    for part in re.split(r"[。、;]", lemma):
        part = part.strip()
        m = re.fullmatch(r"([^【】]+)【([^【】]+)】", part)
        if m:
            out += [(kanji.strip(), reading.strip()) for kanji in m[2].split("・") for reading in m[1].split("・")]
        elif part and "【" not in part:
            out.append((part.replace("・", ""), part.replace("・", "")))
    return out


def krdict(name: str) -> tuple[list, list]:
    """(대역 목록, 한자어 목록)"""
    text = (RAW / name).read_text(encoding="utf-8")
    direct, origins = [], []
    for block in text.split("<LexicalEntry ")[1:]:
        head = block.split("<Sense ", 1)[0]
        word = re.search(r'att="writtenForm" val="([^"]+)"', head)
        if not word:
            continue
        word = html.unescape(word[1])
        get = lambda att, s=head: (m[1] if (m := re.search(rf'att="{att}" val="([^"]*)"', s)) else "")
        pos, level = get("partOfSpeech"), get("vocabularyLevel")
        pos = "" if pos == "품사 없음" else pos
        senses = block.split("<Sense ")[1:]
        first_definition = ""
        for si, sense in enumerate(senses):
            definition = html.unescape(m[1]) if (m := re.search(r'att="definition" val="([^"]*)"', sense)) else ""
            first_definition = first_definition or definition
            for m in re.finditer(r'att="language" val="(영어|일본어|중국어)" />\s*<feat att="lemma" val="([^"]*)"', sense):
                lang = KRDICT_LANG[m[1]]
                for pi, (written, reading) in enumerate(split_equivalent(lang, m[2])):
                    cost = pi * 4 + si * 3 + _LEVEL_COST.get(level, 8)
                    direct.append((lang, written, reading, cost, word, pos, definition))
        origin = get("origin")
        if len(origin) >= 2 and all("\u3400" <= c <= "\u9fff" or "\uf900" <= c <= "\ufaff" for c in origin):
            origins.append((unicodedata.normalize("NFKC", origin), _LEVEL_COST.get(level, 8), word, pos, first_definition))
    return direct, origins


# ---- JMdict --------------------------------------------------------------
_JA_POS = [
    ("adj-i", "い형용사"), ("adj-ix", "い형용사"), ("adj-na", "な형용사"), ("adj-no", "명사(の 수식)"),
    ("adj-pn", "연체사"), ("adj-t", "たる형용사"), ("adj-f", "관형 표현"), ("adj", "형용사"), ("adv-to", "부사(と)"),
    ("adv", "부사"), ("aux-v", "조동사"), ("aux", "조동사"), ("conj", "접속사"), ("cop", "계사"), ("ctr", "조수사"),
    ("exp", "관용 표현"), ("int", "감탄사"), ("n-pref", "접두사"), ("n-suf", "접미사"), ("num", "수사"),
    ("pn", "대명사"), ("pref", "접두사"), ("prt", "조사"), ("suf", "접미사"), ("v1", "2그룹 동사"),
    ("v5", "1그룹 동사"), ("vk", "3그룹 동사"), ("vs-i", "3그룹 동사"), ("vs-s", "3그룹 동사"), ("vs", "する동사"),
    ("vz", "2그룹 동사"), ("vi", "자동사"), ("vt", "타동사"), ("v2", "고어 동사"), ("v4", "고어 동사"), ("n", "명사"),
]
CONJUGATED = re.compile(r"v1(-s)?|v5(aru|b|g|k|k-s|m|n|r|r-i|s|t|u|u-s)|vk|vs-i|vs-s|adj-i|adj-ix|adj-na|vs")


def ja_pos(codes: list[str]) -> str:
    names = []
    for code in codes:
        name = next((ko for prefix, ko in _JA_POS if code == prefix or code.startswith(prefix)), "")
        if name and name not in names:
            names.append(name)
    return "·".join(names)


def jmdict() -> list[dict]:
    text = gzip.open(RAW / "JMdict_e.gz", "rt", encoding="utf-8").read()
    body = text[text.index("<JMdict>"):]
    # 실체 참조(&v5k;)를 약어 그대로 남긴다. 표준 XML 참조는 건드리지 않는다
    body = re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#)([^;\s]+);", r"\1", body)
    out = []
    for block in re.findall(r"<entry>.*?</entry>", body, re.S):
        x = ET.fromstring(block)
        kebs = [(k.findtext("keb"), {i.text for i in k.findall("ke_inf")}) for k in x.findall("k_ele")]
        rebs = [(r.findtext("reb"), [t.text for t in r.findall("re_restr")]) for r in x.findall("r_ele")]
        hidden = {"sK", "oK", "rK", "iK"}
        shown = [k for k, info in kebs if not info & hidden] or [k for k, _ in kebs]
        senses, codes, uk, uk_any, xpos = [], [], False, False, []
        for i, s in enumerate(x.findall("sense")):
            xpos = [p.text for p in s.findall("pos")] or xpos
            misc = {m.text for m in s.findall("misc")}
            uk = uk or (i == 0 and "uk" in misc)
            uk_any = uk_any or "uk" in misc
            glosses = [g.text for g in s.findall("gloss") if g.text]
            if not glosses:
                continue
            info = [t.text for t in s.findall("s_inf") if t.text]
            senses.append((ja_pos(xpos), glosses, info))
            codes += [c for c in xpos if c not in codes]
        conj = next((c for c in codes if CONJUGATED.fullmatch(c)), "")
        pri = [p.text for e in ("k_ele/ke_pri", "r_ele/re_pri") for p in x.findall(e)]
        out.append({
            "seq": x.findtext("ent_seq"), "kebs": [k for k, _ in kebs], "shown": shown,
            "rebs": [r for r, _ in rebs], "restr": {r: t for r, t in rebs if t},
            "senses": senses, "codes": codes, "conj": conj, "uk": uk, "uk_any": uk_any,
            "common": any(p in ("news1", "ichi1", "spec1", "spec2", "gai1") for p in pri),
        })
    return out


# ---- CC-CEDICT -----------------------------------------------------------
_TONES = {"a": "āáǎà", "e": "ēéěè", "i": "īíǐì", "o": "ōóǒò", "u": "ūúǔù", "ü": "ǖǘǚǜ"}


def pinyin_marks(text: str) -> str:
    """'nu:3 er2' → 'nǚ ér'"""
    out = []
    for syllable in text.split():
        m = re.fullmatch(r"([A-Za-z:]+)([1-5])", syllable)
        if not m:
            out.append(syllable)
            continue
        s, tone = m[1].replace("u:", "ü").replace("U:", "Ü").replace("v", "ü"), int(m[2])
        if tone < 5:
            low = s.lower()
            i = (low.find("a") if "a" in low else low.find("e") if "e" in low else low.find("ou") if "ou" in low
                 else max((low.rfind(v) for v in "iouü"), default=-1))
            if i >= 0:
                mark = _TONES[low[i]][tone - 1]
                s = s[:i] + (mark.upper() if s[i].isupper() else mark) + s[i + 1:]
        out.append(s)
    return " ".join(out)


def cedict() -> list[dict]:
    out = []
    data = json.loads((RAW / "cedict.json").read_text(encoding="utf-8"))
    for row in data["all"]:
        trad, simp, pinyin, senses = row[:4]
        senses = [senses] if isinstance(senses, str) else senses
        extra = [*row[4:], None, None]
        if not senses:  # 다른 글자의 이체자라는 정보만 있는 항목
            senses = [f"variant of {v[1]}" + (f"[{v[2]}]" if v[2] else "") for v in (data["variantLookup"][i] for i in extra[0] or [])]
        if not senses:
            continue
        senses = [re.sub(r"\[([^\]]*\d[^\]]*)\]", lambda m: f"[{pinyin_marks(m[1])}]", s) for s in senses]
        out.append({"trad": trad, "simp": simp, "num": pinyin, "pinyin": pinyin_marks(pinyin), "senses": senses,
                    "counters": [data["classifierLookup"][i][1] for i in extra[1] or []]})
    return out


# ---- Open English WordNet -------------------------------------------------
_EN_POS = {"n": "명사", "v": "동사", "a": "형용사", "s": "형용사", "r": "부사"}


def oewn() -> list[dict]:
    z = zipfile.ZipFile(RAW / "oewn.zip")
    synsets, entries, owner = {}, {}, {}
    for name in z.namelist():
        base = name.rsplit("/", 1)[-1]
        if base.startswith("entries-"):
            entries.update(json.loads(z.read(name)))
        elif re.match(r"(noun|verb|adj|adv)\.", base):
            synsets.update(json.loads(z.read(name)))
    for word, by_pos in entries.items():
        for data in by_pos.values():
            for s in data["sense"]:
                owner[s["id"]] = word
    out = []
    for word, by_pos in entries.items():
        senses, examples, syn, ant, forms, ipa = [], [], [], [], [], ""
        for pos, data in by_pos.items():
            forms += data.get("form", [])
            for p in data.get("pronunciation", []):
                if not ipa or p.get("variety") == "US":
                    ipa = p["value"]
            for s in data["sense"]:
                synset = synsets[s["synset"]]
                senses.append((_EN_POS[pos[0]], synset["definition"][0]))
                for x in synset.get("example", []):
                    x = x if isinstance(x, str) else x.get("text", "")
                    if x and re.search(rf"\b{re.escape(word[:max(3, len(word) - 2)])}", x, re.I):
                        examples.append(x)
                if len(senses) <= 4:
                    syn += [m for m in synset["members"] if m != word and m not in syn]
                ant += [owner[a] for a in s.get("antonym", []) if a in owner and owner[a] not in ant]
        out.append({"word": word, "senses": senses, "examples": examples[:3], "synonym": syn[:10], "antonym": ant[:6],
                    "forms": sorted(set(forms) - {word}), "ipa": f"/{ipa}/" if ipa else ""})
    return out


# ---- Tatoeba --------------------------------------------------------------
def tatoeba(lang: str) -> list[tuple[str, str, str, str]]:
    """(문장, 한국어 번역, 영어 번역, 출처). 한국어 번역이 있는 문장이 앞에 온다."""
    def lines(name: str):
        with bz2.open(RAW / name, "rt", encoding="utf-8") as f:
            for line in f:
                yield line.rstrip("\n").split("\t")

    kor = {r[0]: (r[2], r[3]) for r in lines("tatoeba_kor.tsv.bz2")}
    ko_links, en_links = defaultdict(list), {}
    for k, other in lines(f"tatoeba_kor-{lang}.tsv.bz2"):
        if k in kor:
            ko_links[other].append(k)
    if lang != "eng":
        for a, b in lines(f"tatoeba_{lang}-eng.tsv.bz2"):
            en_links.setdefault(a, b)
    own = {r[0]: (r[2], r[3]) for r in lines(f"tatoeba_{lang}.tsv.bz2") if r[0] in ko_links or r[0] in en_links}
    english = {}
    if en_links:
        needed = {en_links[i] for i in own if i in en_links and i not in ko_links}
        english = {r[0]: (r[2], r[3]) for r in lines("tatoeba_eng.tsv.bz2") if r[0] in needed}

    def who(number: str, author: str) -> str:
        return f"#{number} ({author})" if author and author != "\\N" else f"#{number}"

    out = []
    for i, (text, author) in own.items():
        if i in ko_links:
            k = ko_links[i][0]
            out.append((text, kor[k][0], "", f"Tatoeba {who(i, author)}, {who(k, kor[k][1])}"))
        elif en_links[i] in english:
            e = en_links[i]
            out.append((text, "", english[e][0], f"Tatoeba {who(i, author)}, {who(e, english[e][1])}"))
    ideal = 45 if lang == "eng" else 18 if lang == "jpn" else 13
    out.sort(key=lambda r: (not r[1], abs(len(r[0]) - ideal), r[3]))
    return out


# ---- 빈도 -----------------------------------------------------------------
def frequencies(lang: str) -> dict[str, float]:
    import msgpack
    data = msgpack.unpackb(gzip.decompress(zipfile.ZipFile(RAW / "wordfreq.whl").read(
        f"wordfreq/data/large_{lang}.msgpack.gz")), raw=False)
    return {w: round(9 - i / 100, 2) for i, words in enumerate(data[1:]) for w in words}


# ---- 한자 -----------------------------------------------------------------
def unihan() -> dict[str, dict[str, str]]:
    wanted = {"kRSUnicode", "kTotalStrokes", "kMandarin", "kJapaneseOn", "kJapaneseKun", "kDefinition",
              "kSimplifiedVariant", "kTraditionalVariant"}
    z, out = zipfile.ZipFile(RAW / "Unihan.zip"), defaultdict(dict)
    for name in z.namelist():
        for line in z.read(name).decode("utf-8").splitlines():
            parts = line.split("\t")
            if len(parts) == 3 and parts[1] in wanted:
                out[chr(int(parts[0][2:], 16))][parts[1]] = parts[2]
    return dict(out)


def variants(value: str) -> list[str]:
    return [chr(int(v.split("<")[0][2:], 16)) for v in value.split()]


def kanjidic() -> dict[str, dict]:
    out = {}
    for c in ET.parse(gzip.open(RAW / "kanjidic2.xml.gz")).getroot().iter("character"):
        reading = lambda kind: [r.text for r in c.iter("reading") if r.get("r_type") == kind]
        out[c.findtext("literal")] = {
            "on": reading("ja_on"), "kun": reading("ja_kun"),
            "strokes": int(c.findtext("misc/stroke_count") or 0), "freq": int(c.findtext("misc/freq") or 0),
            "grade": int(c.findtext("misc/grade") or 0),
            "meaning": [m.text for m in c.iter("meaning") if not m.get("m_lang")],
        }
    return out


# KRADFILE 은 단독으로 쓰지 않는 부수를 그 부수가 든 다른 글자로 대신 적는다
KRAD_SHAPES = {"化": "亻", "込": "辶", "刈": "刂", "艾": "艹", "尚": "⺌", "忙": "忄", "扎": "扌", "汁": "氵", "犯": "犭",
               "初": "衤", "礼": "礻", "杰": "灬", "老": "耂", "買": "罒", "个": "人", "乞": "𠂉", "邦": "阝(오른쪽)",
               "阡": "阝(왼쪽)", "疔": "疒", "禹": "禸", "并": "丷", "滴": "啇", "｜": "丨", "ノ": "丿", "ハ": "八", "ヨ": "彐"}


def krad() -> dict[str, list[str]]:
    z, out = zipfile.ZipFile(RAW / "kradzip.zip"), {}
    for name, encoding in (("kradfile", "euc-jp"), ("kradfile2", "euc-jp")):
        for line in z.read(name).decode(encoding, "replace").splitlines():
            if " : " in line and not line.startswith("#"):
                char, parts = line.split(" : ")
                out.setdefault(char.strip(), [p for p in parts.split() if p != "\ufffd"])
    return out


def _absolute(d: str) -> list:
    """SVG 경로(M C S 와 소문자)를 절대 좌표 3차 곡선 목록 [시작점, 곡선...]으로 바꾼다."""
    tokens = re.findall(r"[A-Za-z]|-?(?:\d+\.\d*|\.\d+|\d+)", d)
    i, cmd, x, y, cx, cy, out = 0, "", 0.0, 0.0, 0.0, 0.0, []

    def take(n: int) -> list[float]:
        nonlocal i
        values = [float(t) for t in tokens[i:i + n]]
        i += n
        return values

    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
        dx, dy = (x, y) if cmd.islower() else (0.0, 0.0)
        kind = cmd.lower()
        if kind == "m":
            a = take(2)
            x, y = a[0] + dx, a[1] + dy
            cx, cy = x, y
            out.append([round(x, 1), round(y, 1)])
            continue
        if kind == "c":
            a = take(6)
        elif kind == "s":
            a = [2 * x - cx - dx, 2 * y - cy - dy, *take(4)]
        else:
            raise ValueError(f"지원하지 않는 경로 명령: {cmd}")
        p = [a[0] + dx, a[1] + dy, a[2] + dx, a[3] + dy, a[4] + dx, a[5] + dy]
        cx, cy, x, y = p[2:]
        out.append([round(v, 1) for v in p])
    return out


def kanjivg() -> dict[str, str]:
    text = gzip.open(RAW / "kanjivg.xml.gz", "rt", encoding="utf-8").read()
    out = {}
    for m in re.finditer(r'<kanji id="kvg:kanji_([0-9a-f]+)">(.*?)</kanji>', text, re.S):
        char = chr(int(m[1], 16))
        if "\u3400" <= char <= "\u9fff":
            out[char] = json.dumps([_absolute(d) for d in re.findall(r'<path[^>]* d="([^"]+)"', m[2])],
                                   separators=(",", ":"))
    return out


def hanja_names() -> dict[str, list[tuple[str, str]]]:
    """글자 → [(음, '옳을 가'), ...]"""
    out = defaultdict(list)
    for line in (RAW / "hanja.txt").read_text(encoding="utf-8").splitlines():
        parts = line.split(":")
        if len(parts) == 3 and len(parts[1]) == 1 and not line.startswith("#"):
            char = unicodedata.normalize("NFKC", parts[1])
            item = (parts[0], parts[2].strip())
            if item not in out[char]:
                out[char].append(item)
    return dict(out)


# ---- 예문을 단어로 나누기 (프로세스마다 한 묶음씩) ---------------------------
def japanese_tokens(texts: list[str]) -> list[list[str]]:
    from sudachipy import Dictionary, SplitMode
    tokenizer = Dictionary(dict="small").tokenizer()
    skip = {"助詞", "助動詞", "補助記号", "空白"}
    return [[m.dictionary_form() for mode in (SplitMode.C, SplitMode.A) for m in tokenizer.tokenize(text, mode)
             if m.part_of_speech()[0] not in skip] for text in texts]


def chinese_tokens(texts: list[str]) -> list[list[str]]:
    import logging

    import jieba
    jieba.setLogLevel(logging.ERROR)
    return [jieba.lcut(text) for text in texts]
