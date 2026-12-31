"""사전 파일. 개인 자료(mlw.db)와 분리된 읽기 전용 SQLite 파일이다.

dictbuild 가 이 모듈의 DictionaryWriter 로 만들고, 프로그램은 Dictionary 로 읽기만 한다.
사전 파일이 없으면 내장 샘플 사전을 메모리에 만들어 쓴다.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

from ..core import japanese, paths, romaji, textutil

FORMAT = 2
FILE_NAME = "mlw_dictionary.db"
_SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample_dictionary.json"

# search_keys.kind
WORD, READING, PINYIN, FORM, MEANING, CHOSEONG, GLOSS = range(7)

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE sources (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, license TEXT NOT NULL, url TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL CHECK (kind IN ('sample','dictionary')), role TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT ''
);
CREATE TABLE entries (
    id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, source_id INTEGER NOT NULL REFERENCES sources(id),
    language TEXT NOT NULL, headword TEXT NOT NULL, alt_form TEXT NOT NULL, reading TEXT NOT NULL,
    forms TEXT NOT NULL, level TEXT NOT NULL, note TEXT NOT NULL, conjugation TEXT NOT NULL, zipf REAL NOT NULL
);
CREATE INDEX idx_entries_word ON entries(headword);
CREATE TABLE korean (
    entry_id INTEGER NOT NULL REFERENCES entries(id), position INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('direct','ambiguous','cognate','sample')),
    word TEXT NOT NULL, pos TEXT NOT NULL, definition TEXT NOT NULL,
    PRIMARY KEY (entry_id, position)
) WITHOUT ROWID;
CREATE TABLE senses (
    entry_id INTEGER NOT NULL REFERENCES entries(id), position INTEGER NOT NULL,
    pos TEXT NOT NULL, definition TEXT NOT NULL,
    PRIMARY KEY (entry_id, position)
) WITHOUT ROWID;
CREATE TABLE relations (
    entry_id INTEGER NOT NULL REFERENCES entries(id), kind TEXT NOT NULL, word TEXT NOT NULL,
    PRIMARY KEY (entry_id, kind, word)
) WITHOUT ROWID;
CREATE TABLE examples (
    id INTEGER PRIMARY KEY, text TEXT NOT NULL, reading TEXT NOT NULL, reading_auto INTEGER NOT NULL,
    ko TEXT NOT NULL, en TEXT NOT NULL, credit TEXT NOT NULL
);
CREATE TABLE entry_examples (
    entry_id INTEGER NOT NULL REFERENCES entries(id), position INTEGER NOT NULL,
    example_id INTEGER NOT NULL REFERENCES examples(id),
    PRIMARY KEY (entry_id, position)
) WITHOUT ROWID;
CREATE TABLE search_keys (
    id INTEGER PRIMARY KEY, entry_id INTEGER NOT NULL REFERENCES entries(id),
    language TEXT NOT NULL, kind INTEGER NOT NULL, rank INTEGER NOT NULL, key TEXT NOT NULL
);
-- 글자를 하나씩 띄어 넣어 한글·한자·가나의 부분 검색을 길이와 관계없이 빠르게 한다
CREATE VIRTUAL TABLE fts_char USING fts5(key, content='', tokenize='unicode61 remove_diacritics 0');
CREATE VIRTUAL TABLE fts_latin USING fts5(key, content='', tokenize='trigram');
CREATE TABLE hanja (
    char TEXT PRIMARY KEY, hun TEXT NOT NULL, pinyin TEXT NOT NULL, onyomi TEXT NOT NULL, kunyomi TEXT NOT NULL,
    simplified TEXT NOT NULL, traditional TEXT NOT NULL, shinjitai TEXT NOT NULL,
    radical INTEGER NOT NULL, strokes INTEGER NOT NULL, components TEXT NOT NULL, similar TEXT NOT NULL,
    meaning_en TEXT NOT NULL, stroke_paths TEXT NOT NULL, rank INTEGER NOT NULL
) WITHOUT ROWID;
CREATE TABLE hanja_keys (key TEXT NOT NULL, char TEXT NOT NULL, PRIMARY KEY (key, char)) WITHOUT ROWID;
"""


def spaced(text: str) -> str:
    return " ".join(text.replace(" ", ""))


def rank_of(zipf: float, position: int = 0) -> int:
    """작을수록 먼저 보인다. zipf 는 0(드묾)~8(매우 흔함)."""
    return int(1000 - zipf * 100) + position * 100


class DictionaryWriter:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        conn.executescript(SCHEMA)
        conn.execute("INSERT INTO meta VALUES ('format', ?)", (str(FORMAT),))
        self._entry_id = self._key_id = self._example_id = 0

    def add_source(self, name: str, license: str, kind: str = "dictionary", url: str = "", role: str = "",
                   version: str = "") -> int:
        return self.conn.execute("INSERT INTO sources(name,license,kind,url,role,version) VALUES (?,?,?,?,?,?)",
                                 (name, license, kind, url, role, version)).lastrowid

    def add_example(self, text: str, reading: str = "", ko: str = "", en: str = "", credit: str = "",
                    reading_auto: bool = False) -> int:
        self._example_id += 1
        self.conn.execute("INSERT INTO examples VALUES (?,?,?,?,?,?,?)",
                          (self._example_id, text, reading, int(reading_auto), ko, en, credit))
        return self._example_id

    def add_entry(self, source_id: int, e: dict) -> int:
        self._entry_id += 1
        eid, lang, zipf = self._entry_id, e["lang"], e.get("zipf", 0.0)
        self.conn.execute(
            "INSERT INTO entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (eid, e["key"], source_id, lang, e["word"], e.get("alt", ""), e.get("reading", ""),
             "、".join(e.get("forms", [])), e.get("level", ""), e.get("note", ""), e.get("conj", ""), zipf))
        self.conn.executemany("INSERT INTO korean VALUES (?,?,?,?,?,?)",
                              [(eid, i, k["kind"], k["word"], k.get("pos", ""), k.get("def", ""))
                               for i, k in enumerate(e.get("ko", []))])
        self.conn.executemany("INSERT INTO senses VALUES (?,?,?,?)",
                              [(eid, i, s.get("pos", ""), s["def"]) for i, s in enumerate(e.get("senses", []))])
        self.conn.executemany("INSERT OR IGNORE INTO relations VALUES (?,?,?)",
                              [(eid, kind, w) for kind, words in e.get("relations", {}).items() for w in words])
        self.conn.executemany("INSERT INTO entry_examples VALUES (?,?,?)",
                              [(eid, i, x) for i, x in enumerate(e.get("examples", []))])
        self._add_keys(eid, lang, self._keys(e, zipf))
        return eid

    @staticmethod
    def _keys(e: dict, zipf: float) -> dict[tuple[int, str], int]:
        keys: dict[tuple[int, str], int] = {}

        def add(kind: int, key: str, position: int = 0) -> None:
            if key:
                rank = rank_of(zipf, position)
                keys[kind, key] = min(rank, keys.get((kind, key), rank))

        n = textutil.normalize
        add(WORD, n(e["word"]))
        add(WORD, n(e.get("alt", "")))
        for f in e.get("forms", []):
            add(WORD, n(f), 1)
        for f in e.get("inflected", []):
            add(FORM, n(f))
        if e["lang"] == "zh":
            add(PINYIN, textutil.normalize_pinyin(e.get("reading", "")))
        elif e["lang"] == "ja":
            for i, r in enumerate([e.get("reading", ""), *e.get("readings", [])]):
                add(READING, n(r), min(i, 1))
        for i, k in enumerate(e.get("ko", [])):
            position = i + (6 if k["kind"] == "cognate" else 0)
            for term in k["word"].replace(";", ",").split(","):
                add(MEANING, n(term), position)
                add(CHOSEONG, textutil.choseong(term), position)
        for i, g in enumerate(e.get("glosses", [])):
            add(GLOSS, n(g), i)
        return keys

    def _add_keys(self, eid: int, lang: str, keys: dict[tuple[int, str], int]) -> None:
        rows, chars, latin = [], [], []
        for (kind, key), rank in keys.items():
            self._key_id += 1
            rows.append((self._key_id, eid, lang, kind, rank, key))
            if kind in (CHOSEONG, GLOSS, FORM):
                continue  # 정확히 일치할 때만 의미가 있는 키
            if key.isascii():
                if len(key) >= 3:
                    latin.append((self._key_id, key))
            else:
                chars.append((self._key_id, spaced(key)))
        self.conn.executemany("INSERT INTO search_keys VALUES (?,?,?,?,?,?)", rows)
        self.conn.executemany("INSERT INTO fts_char(rowid,key) VALUES (?,?)", chars)
        self.conn.executemany("INSERT INTO fts_latin(rowid,key) VALUES (?,?)", latin)

    def finish(self) -> None:
        self.conn.execute("CREATE INDEX idx_search_keys ON search_keys(key, kind, rank)")
        self.conn.execute("INSERT INTO fts_char(fts_char) VALUES ('optimize')")
        self.conn.execute("INSERT INTO fts_latin(fts_latin) VALUES ('optimize')")
        self.conn.commit()
        self.conn.execute("ANALYZE")
        self.conn.commit()


class IncompatibleDictionary(RuntimeError):
    pass


class Dictionary:
    def __init__(self, conn: sqlite3.Connection, is_sample: bool):
        self.conn, self.is_sample, self.path = conn, is_sample, None
        conn.row_factory = sqlite3.Row

    @classmethod
    def open(cls, path: Path) -> "Dictionary":
        # immutable: 읽기 전용 폴더나 USB 에서도 열리고, 사전 파일에 어떤 것도 쓰지 않는다
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True, check_same_thread=False)
        try:
            row = conn.execute("SELECT value FROM meta WHERE key='format'").fetchone()
            if row is None or row[0] != str(FORMAT):
                raise IncompatibleDictionary(str(row and row[0]))
        except Exception:
            conn.close()
            raise
        result = cls(conn, False)
        result.path = path
        return result

    @classmethod
    def sample(cls) -> "Dictionary":
        data = json.loads(_SAMPLE.read_text(encoding="utf-8"))
        conn = sqlite3.connect(":memory:", check_same_thread=False)
        writer = DictionaryWriter(conn)
        meta = data["source"]
        source_id = writer.add_source(meta["name"], meta["license"], "sample", version=meta["version"])
        for e in data["entries"]:
            writer.add_entry(source_id, {
                "key": f"sample:{e['id']}", "lang": e["lang"], "word": e["word"], "alt": e.get("alt", ""),
                "reading": e.get("reading", ""), "level": e.get("level", ""), "note": e.get("note", ""),
                "ko": [{"kind": "sample", "word": s["ko"], "pos": s["pos"]} for s in e["senses"]],
                "senses": [{"pos": s["pos"], "def": s["def"]} for s in e["senses"] if s.get("def")],
                "relations": {k: e[k] for k in ("synonym", "antonym", "related") if k in e},
                "examples": [writer.add_example(x["text"], x.get("reading", ""), x.get("ko", ""))
                             for x in e.get("examples", [])],
            })
        writer.finish()
        return cls(conn, True)

    def close(self) -> None:
        self.conn.close()

    def examples(self, entry_ids: list[int], limit: int = 3) -> list[dict]:
        """여러 표제어의 예문. 앞에 준 표제어를 먼저 쓴다."""
        found: dict[int, dict] = {}
        for entry_id in entry_ids:
            for r in self.conn.execute("""SELECT x.* FROM entry_examples l JOIN examples x ON x.id=l.example_id
                                          WHERE l.entry_id=? ORDER BY (x.ko<>'') DESC, l.position LIMIT 1""", (entry_id,)):
                found.setdefault(r["id"], dict(r))
            if len(found) >= limit:
                break
        return list(found.values())

    def clone(self) -> "Dictionary":
        """다른 스레드에서 쓸 별도 연결."""
        return Dictionary.open(self.path) if self.path else Dictionary.sample()

    def candidates(self, language: str, word: str, limit: int = 8) -> list[dict]:
        """표기(또는 가나 읽기)가 정확히 같은 표제어를 흔한 순서로."""
        return [dict(r) for r in self.conn.execute(
            """SELECT e.id, e.headword, e.alt_form, e.reading, e.level, e.zipf, e.conjugation FROM search_keys k
               JOIN entries e ON e.id=k.entry_id WHERE k.key=? AND k.kind IN (?,?) AND k.language=?
               ORDER BY k.kind, k.rank LIMIT ?""",
            (textutil.normalize(word), WORD, READING, language, limit))]

    def counts(self) -> dict[str, int]:
        return {r["language"]: r["n"] for r in self.conn.execute(
            "SELECT language, COUNT(*) AS n FROM entries GROUP BY language")}

    def sources(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM sources ORDER BY id")]

    def entry(self, entry_id: int) -> dict | None:
        row = self.conn.execute(
            """SELECT e.*, s.name AS source_name, s.license AS source_license, s.kind AS source_kind
               FROM entries e JOIN sources s ON s.id=e.source_id WHERE e.id=?""", (entry_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)

        def rows(sql: str) -> list[dict]:
            return [dict(r) for r in self.conn.execute(sql, (entry_id,))]

        result["korean"] = rows("SELECT kind,word,pos,definition FROM korean WHERE entry_id=? ORDER BY position")
        result["base_verb"] = self.base_verb(result)
        result["senses"] = rows("SELECT pos,definition FROM senses WHERE entry_id=? ORDER BY position")
        result["examples"] = rows("""SELECT x.* FROM entry_examples l JOIN examples x ON x.id=l.example_id
                                     WHERE l.entry_id=? ORDER BY l.position""")
        result["relations"] = {"synonym": [], "antonym": [], "related": []}
        for r in rows("SELECT kind,word FROM relations WHERE entry_id=?"):
            result["relations"][r["kind"]].append(r["word"])
        return result

    def meaning(self, entry_id: int) -> str:
        """목록과 단어장에 쓰는 짧은 뜻. 한국어가 없으면 원어 사전의 뜻풀이."""
        words = [r["word"] for r in self.conn.execute(
            "SELECT word FROM korean WHERE entry_id=? AND kind<>'cognate' ORDER BY position LIMIT 5", (entry_id,))]
        if words:
            return ", ".join(words)
        row = self.conn.execute(
            "SELECT definition FROM senses WHERE entry_id=? ORDER BY position LIMIT 1", (entry_id,)).fetchone()
        return row["definition"] if row else ""

    def base_verb(self, entry: dict) -> dict | None:
        """한국어 뜻이 없는 일본어 명사(削り)가 동사(削る)의 ます형과 같으면 그 동사와 한국어 뜻."""
        if entry["language"] != "ja" or entry["conjugation"] or self.conn.execute(
                "SELECT 1 FROM korean WHERE entry_id=? AND kind<>'cognate' LIMIT 1", (entry["id"],)).fetchone():
            return None
        found = [dict(r) for word, reading, kind in japanese.verbs_of_noun(entry["headword"], entry["reading"])
                 for r in self.conn.execute(
                     """SELECT id, headword, reading, zipf FROM entries e
                        WHERE headword=? AND reading=? AND conjugation=? AND language='ja'
                        AND EXISTS (SELECT 1 FROM korean k WHERE k.entry_id=e.id AND k.kind='direct')""",
                     (word, reading, kind))]
        if not found:
            return None
        verb = max(found, key=lambda v: v["zipf"])
        verb["korean"] = [dict(r) for r in self.conn.execute(
            "SELECT word,pos,definition FROM korean WHERE entry_id=? AND kind='direct' ORDER BY position", (verb["id"],))]
        return verb

    def find(self, key: str, language: str, headword: str, reading: str = "") -> int | None:
        """단어장 항목에 해당하는 표제어. 사전이 바뀌어 키가 없으면 표기와 발음으로 찾는다."""
        row = self.conn.execute("SELECT id FROM entries WHERE key=?", (key,)).fetchone()
        if row is None:
            row = self.conn.execute(
                "SELECT id FROM entries WHERE headword=? AND language=? ORDER BY reading=? DESC, zipf DESC LIMIT 1",
                (headword, language, reading)).fetchone()
        return row["id"] if row else None

    # ---- 한자 ---------------------------------------------------------
    def hanja(self, char: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM hanja WHERE char=?", (char,)).fetchone()
        return dict(row) if row else None

    def search_hanja(self, query: str, limit: int = 120) -> list[dict]:
        """한자가 들어 있으면 그 한자들을, 아니면 훈음·병음·음독·훈독으로 찾는다. 음독·훈독은 알파벳(gaku)으로 써도 된다."""
        direct = [h for c in dict.fromkeys(query) if (h := self.hanja(c))]
        if direct:
            return direct[:limit]
        keys = {textutil.normalize(query).replace(" ", "")}
        if query.strip() and textutil.detect_language(query) == "en":
            keys.add(textutil.normalize_pinyin(query))
        kana = romaji.readings(query)
        found = []
        # 쓴 그대로의 발음(병음과 일본어 발음)을 흔한 순서로 먼저, 긴 소리를 줄여 쓴 것으로 본 발음(ko → こう)을 뒤에 둔다
        for group, most in ((sorted(filter(None, {*keys, *kana[:1]})), limit), (kana[1:], 30)):
            found += [dict(r) for r in self.conn.execute(
                f"""SELECT h.* FROM hanja h WHERE h.char IN
                      (SELECT char FROM hanja_keys WHERE key IN ({','.join('?' * len(group))}))
                    ORDER BY h.rank LIMIT ?""", (*group, most))]
        return list({h["char"]: h for h in found}.values())

    def words_with(self, text: str, language: str, limit: int = 12, exclude: int = 0) -> list[dict]:
        """그 글자나 단어가 들어간 말을 흔한 순서로."""
        text = textutil.normalize(text)
        if not text or text.isascii():
            return []
        rows = [dict(r) for r in self.conn.execute(
            """SELECT e.id, e.headword, e.reading FROM fts_char f
               JOIN search_keys k ON k.id=f.rowid JOIN entries e ON e.id=k.entry_id
               WHERE fts_char MATCH ? AND k.kind=? AND k.language=? AND e.id<>? AND length(k.key)>?
               ORDER BY k.rank LIMIT ?""",
            (f'"{spaced(text)}"', WORD, language, exclude, len(text), limit * 3))]
        return list({r["headword"]: r for r in reversed(rows)}.values())[::-1][:limit]


def candidate_paths() -> list[Path]:
    result = []
    if override := os.environ.get("MLW_DICTIONARY"):
        return [Path(override)]
    if paths.is_frozen():
        result.append(Path(sys.executable).parent / "dictionary" / FILE_NAME)
    else:
        result.append(Path(__file__).resolve().parents[2] / "dictdata" / FILE_NAME)
    result.append(paths.data_dir() / "dictionary" / FILE_NAME)
    return result


def open_best() -> tuple[Dictionary, str]:
    """(사전, 사용자에게 보일 안내). 안내가 비어 있으면 정상."""
    for path in candidate_paths():
        if path.exists():
            try:
                return Dictionary.open(path), ""
            except (sqlite3.Error, IncompatibleDictionary):
                return Dictionary.sample(), f"사전 파일이 손상되었거나 이 버전과 맞지 않아 샘플 사전을 사용합니다: {path}"
    return Dictionary.sample(), "사전 파일(mlw_dictionary.db)이 없어 샘플 단어 36개만 검색됩니다."
