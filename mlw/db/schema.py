"""데이터베이스 마이그레이션.

규칙: 배포된 항목은 절대 고치지 않고 목록 끝에 새 항목만 추가한다.
PRAGMA user_version 이 적용된 마이그레이션 개수이다.
"""

from __future__ import annotations

import sqlite3

from .engine import ERRORS

MIGRATIONS: list[str] = [
    # 1: 1단계 기본 구조
    """
    CREATE TABLE languages (
        code TEXT PRIMARY KEY,
        name_ko TEXT NOT NULL
    );
    INSERT INTO languages VALUES ('ko','한국어'),('en','영어'),('ja','일본어'),('zh','중국어');

    CREATE TABLE sources (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        license TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('sample','dictionary','user','ai')),
        version TEXT NOT NULL DEFAULT ''
    );

    CREATE TABLE dictionary_entries (
        id INTEGER PRIMARY KEY,
        source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
        external_id TEXT NOT NULL,
        language TEXT NOT NULL REFERENCES languages(code),
        headword TEXT NOT NULL,
        alt_form TEXT NOT NULL DEFAULT '',
        reading TEXT NOT NULL DEFAULT '',
        level TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        UNIQUE (source_id, external_id)
    );

    CREATE TABLE word_senses (
        id INTEGER PRIMARY KEY,
        entry_id INTEGER NOT NULL REFERENCES dictionary_entries(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        pos TEXT NOT NULL DEFAULT '',
        meaning_ko TEXT NOT NULL,
        definition TEXT NOT NULL DEFAULT '',
        UNIQUE (entry_id, position)
    );

    CREATE TABLE example_sentences (
        id INTEGER PRIMARY KEY,
        entry_id INTEGER NOT NULL REFERENCES dictionary_entries(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        text TEXT NOT NULL,
        reading TEXT NOT NULL DEFAULT '',
        translation_ko TEXT NOT NULL DEFAULT '',
        UNIQUE (entry_id, position)
    );

    CREATE TABLE word_relations (
        entry_id INTEGER NOT NULL REFERENCES dictionary_entries(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK (kind IN ('synonym','antonym','related')),
        word TEXT NOT NULL,
        PRIMARY KEY (entry_id, kind, word)
    ) WITHOUT ROWID;

    -- 검색 키: 위 표에서 언제든 다시 만들 수 있는 파생 데이터
    CREATE TABLE search_keys (
        id INTEGER PRIMARY KEY,
        entry_id INTEGER NOT NULL REFERENCES dictionary_entries(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK (kind IN ('word','reading','pinyin','meaning','choseong')),
        key TEXT NOT NULL
    );
    CREATE INDEX idx_search_keys_key ON search_keys(key);
    CREATE INDEX idx_search_keys_entry ON search_keys(entry_id);
    CREATE VIRTUAL TABLE search_fts USING fts5(
        key, content='search_keys', content_rowid='id', tokenize='trigram'
    );
    CREATE TRIGGER search_keys_ai AFTER INSERT ON search_keys BEGIN
        INSERT INTO search_fts(rowid, key) VALUES (new.id, new.key);
    END;
    CREATE TRIGGER search_keys_ad AFTER DELETE ON search_keys BEGIN
        INSERT INTO search_fts(search_fts, rowid, key) VALUES ('delete', old.id, old.key);
    END;

    -- 단어장은 사전이 교체·삭제되어도 남도록 표시 내용을 복사해 둔다
    CREATE TABLE vocabulary (
        id INTEGER PRIMARY KEY,
        entry_id INTEGER REFERENCES dictionary_entries(id) ON DELETE SET NULL,
        language TEXT NOT NULL REFERENCES languages(code),
        headword TEXT NOT NULL,
        reading TEXT NOT NULL DEFAULT '',
        meaning_ko TEXT NOT NULL DEFAULT '',
        memo TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        UNIQUE (language, headword, reading)
    );

    CREATE TABLE search_history (
        id INTEGER PRIMARY KEY,
        query TEXT NOT NULL,
        language TEXT NOT NULL DEFAULT '',
        count INTEGER NOT NULL DEFAULT 1,
        searched_at TEXT NOT NULL,
        UNIQUE (query, language)
    );

    CREATE TABLE saved_texts (
        id INTEGER PRIMARY KEY,
        language TEXT REFERENCES languages(code),
        original TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    ) WITHOUT ROWID;
    """,
    # 2: 사전을 별도의 읽기 전용 파일로 옮긴다. 단어장은 사전의 고유 키로 연결한다
    """
    CREATE TABLE vocabulary_new (
        id INTEGER PRIMARY KEY,
        entry_key TEXT NOT NULL DEFAULT '',
        language TEXT NOT NULL REFERENCES languages(code),
        headword TEXT NOT NULL,
        reading TEXT NOT NULL DEFAULT '',
        meaning_ko TEXT NOT NULL DEFAULT '',
        memo TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        UNIQUE (language, headword, reading)
    );
    INSERT INTO vocabulary_new
        SELECT v.id, COALESCE('sample:' || e.external_id, ''), v.language, v.headword, v.reading, v.meaning_ko,
               v.memo, v.created_at
        FROM vocabulary v LEFT JOIN dictionary_entries e ON e.id = v.entry_id;
    DROP TABLE vocabulary;
    ALTER TABLE vocabulary_new RENAME TO vocabulary;
    DROP TRIGGER search_keys_ai;
    DROP TRIGGER search_keys_ad;
    DROP TABLE search_fts;
    DROP TABLE search_keys;
    DROP TABLE word_relations;
    DROP TABLE example_sentences;
    DROP TABLE word_senses;
    DROP TABLE dictionary_entries;
    DROP TABLE sources;
    """,
    # 3: 문장별 해석과 메모. AI 가 만든 것과 사용자가 쓴 것을 따로 보관한다
    """
    CREATE TABLE sentence_notes (
        id INTEGER PRIMARY KEY,
        language TEXT NOT NULL REFERENCES languages(code),
        sentence TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('ai','user')),
        model TEXT NOT NULL DEFAULT '',
        translation TEXT NOT NULL DEFAULT '',
        literal TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        details TEXT NOT NULL DEFAULT '{}',
        updated_at TEXT NOT NULL,
        UNIQUE (language, sentence, kind)
    );
    """,
    # 4: 등록한 자료. document_fts 는 document_parts 에서 언제든 다시 만들 수 있다
    """
    CREATE TABLE documents (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        origin TEXT NOT NULL,
        kind TEXT NOT NULL,
        sha256 TEXT UNIQUE,
        stored TEXT NOT NULL DEFAULT '',
        size INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL CHECK (status IN ('waiting','working','done','error')),
        error TEXT NOT NULL DEFAULT '',
        total INTEGER NOT NULL DEFAULT 0,
        digest TEXT NOT NULL DEFAULT '{}',
        added_at TEXT NOT NULL
    );
    CREATE INDEX idx_documents_status ON documents(status);
    CREATE TABLE document_parts (
        id INTEGER PRIMARY KEY,
        document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        label TEXT NOT NULL,
        original TEXT NOT NULL,
        edited TEXT,
        method TEXT NOT NULL CHECK (method IN ('text','ocr')),
        UNIQUE (document_id, position)
    );
    CREATE VIRTUAL TABLE document_fts USING fts5(
        key, content='', contentless_delete=1, tokenize='unicode61 remove_diacritics 0');
    CREATE TABLE watched_files (
        path TEXT PRIMARY KEY,
        size INTEGER NOT NULL,
        modified INTEGER NOT NULL
    ) WITHOUT ROWID;
    """,
    # 5: 개인 Wiki. wiki_fts, wiki_links, embeddings 는 다시 만들 수 있는 파생 자료이다
    """
    CREATE TABLE wiki_pages (
        id INTEGER PRIMARY KEY,
        uid TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL,
        title_key TEXT NOT NULL UNIQUE,
        category TEXT NOT NULL,
        language TEXT NOT NULL DEFAULT '',
        level TEXT NOT NULL DEFAULT '',
        body TEXT NOT NULL,
        author TEXT NOT NULL CHECK (author IN ('user','auto','ai')),
        origin TEXT UNIQUE,
        source TEXT NOT NULL DEFAULT '',
        document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
        checked INTEGER NOT NULL DEFAULT 0,
        checked_at TEXT NOT NULL DEFAULT '',
        study_count INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE wiki_versions (
        id INTEGER PRIMARY KEY,
        page_id INTEGER NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        author TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_wiki_versions_page ON wiki_versions(page_id);
    CREATE TABLE wiki_tags (
        page_id INTEGER NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
        tag TEXT NOT NULL,
        PRIMARY KEY (page_id, tag)
    ) WITHOUT ROWID;
    CREATE TABLE wiki_links (
        page_id INTEGER NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
        target_key TEXT NOT NULL,
        target TEXT NOT NULL,
        PRIMARY KEY (page_id, target_key)
    ) WITHOUT ROWID;
    CREATE INDEX idx_wiki_links_target ON wiki_links(target_key);
    CREATE TABLE wiki_proposals (
        id INTEGER PRIMARY KEY,
        page_id INTEGER NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
        body TEXT NOT NULL,
        reason TEXT NOT NULL,
        author TEXT NOT NULL CHECK (author IN ('user','auto','ai')),
        created_at TEXT NOT NULL
    );
    CREATE TABLE wiki_dismissed (origin TEXT PRIMARY KEY) WITHOUT ROWID;
    CREATE TABLE wiki_exports (path TEXT PRIMARY KEY, hash TEXT NOT NULL) WITHOUT ROWID;
    CREATE VIRTUAL TABLE wiki_fts USING fts5(
        key, content='', contentless_delete=1, tokenize='unicode61 remove_diacritics 0');
    CREATE TABLE embeddings (
        kind TEXT NOT NULL CHECK (kind IN ('page','part')),
        ref_id INTEGER NOT NULL,
        chunk INTEGER NOT NULL,
        start INTEGER NOT NULL,
        length INTEGER NOT NULL,
        vector BLOB NOT NULL,
        PRIMARY KEY (kind, ref_id, chunk)
    );
    CREATE TRIGGER embeddings_page_update AFTER UPDATE OF title, body ON wiki_pages BEGIN
        DELETE FROM embeddings WHERE kind='page' AND ref_id=new.id;
    END;
    CREATE TRIGGER embeddings_page_delete AFTER DELETE ON wiki_pages BEGIN
        DELETE FROM embeddings WHERE kind='page' AND ref_id=old.id;
    END;
    CREATE TRIGGER embeddings_part_update AFTER UPDATE OF edited ON document_parts BEGIN
        DELETE FROM embeddings WHERE kind='part' AND ref_id=new.id;
    END;
    CREATE TRIGGER embeddings_part_delete AFTER DELETE ON document_parts BEGIN
        DELETE FROM embeddings WHERE kind='part' AND ref_id=old.id;
    END;
    """,
    # 6: 독해, 풀이 기록, AI 선생님, 작문 첨삭
    """
    CREATE TABLE reading_passages (
        id INTEGER PRIMARY KEY,
        builtin_key TEXT UNIQUE,
        kind TEXT NOT NULL CHECK (kind IN ('builtin','ai')),
        model TEXT NOT NULL DEFAULT '',
        language TEXT NOT NULL,
        level TEXT NOT NULL,
        topic TEXT NOT NULL,
        title TEXT NOT NULL,
        sentences TEXT NOT NULL,
        questions TEXT NOT NULL,
        day TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );
    CREATE TABLE study_answers (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL CHECK (kind IN ('grammar','reading')),
        ref TEXT NOT NULL,
        name TEXT NOT NULL,
        language TEXT NOT NULL,
        chosen TEXT NOT NULL,
        correct INTEGER NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_study_answers_ref ON study_answers(kind, ref);
    CREATE TABLE teacher_chats (
        id INTEGER PRIMARY KEY,
        question TEXT NOT NULL,
        sources TEXT NOT NULL,
        answer TEXT,
        created_at TEXT NOT NULL
    );
    CREATE TABLE writings (
        id INTEGER PRIMARY KEY,
        original TEXT NOT NULL,
        language TEXT NOT NULL,
        correction TEXT,
        created_at TEXT NOT NULL
    );
    """,
    # 7: 음성 자료. 번호(id)를 그대로 옮겨야 document_fts 와 어긋나지 않는다
    """
    CREATE TABLE document_parts_new (
        id INTEGER PRIMARY KEY,
        document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        label TEXT NOT NULL,
        original TEXT NOT NULL,
        edited TEXT,
        method TEXT NOT NULL CHECK (method IN ('text','ocr','speech')),
        UNIQUE (document_id, position)
    );
    INSERT INTO document_parts_new SELECT id, document_id, position, label, original, edited, method FROM document_parts;
    DROP TABLE document_parts;
    ALTER TABLE document_parts_new RENAME TO document_parts;
    CREATE TABLE study_answers_new (  -- kind: grammar, reading, dictation. 앞으로 늘어나므로 제한하지 않는다
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        ref TEXT NOT NULL,
        name TEXT NOT NULL,
        language TEXT NOT NULL,
        chosen TEXT NOT NULL,
        correct INTEGER NOT NULL,
        created_at TEXT NOT NULL
    );
    INSERT INTO study_answers_new SELECT id, kind, ref, name, language, chosen, correct, created_at FROM study_answers;
    DROP TABLE study_answers;
    ALTER TABLE study_answers_new RENAME TO study_answers;
    CREATE INDEX idx_study_answers_ref ON study_answers(kind, ref);
    CREATE TABLE audio_segments (
        document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        number INTEGER NOT NULL,
        start REAL NOT NULL,
        stop REAL NOT NULL,
        text TEXT NOT NULL,
        PRIMARY KEY (document_id, position, number)
    ) WITHOUT ROWID;
    """,
    # 8: 복습. review_schedule 의 시각은 UTC, 나머지는 이 컴퓨터의 시각
    """
    ALTER TABLE vocabulary ADD COLUMN source TEXT NOT NULL DEFAULT '';
    ALTER TABLE vocabulary ADD COLUMN lookups INTEGER NOT NULL DEFAULT 0;
    UPDATE vocabulary SET lookups=(SELECT COALESCE(SUM(count),0) FROM search_history WHERE query=headword);
    CREATE TABLE review_schedule (
        vocabulary_id INTEGER PRIMARY KEY REFERENCES vocabulary(id) ON DELETE CASCADE,
        state INTEGER NOT NULL,
        step INTEGER,
        stability REAL NOT NULL,
        difficulty REAL NOT NULL,
        due TEXT NOT NULL,
        last_review TEXT NOT NULL,
        started TEXT NOT NULL
    );
    CREATE INDEX idx_review_due ON review_schedule(due);
    CREATE TABLE learning_history (
        id INTEGER PRIMARY KEY,
        vocabulary_id INTEGER REFERENCES vocabulary(id) ON DELETE SET NULL,
        language TEXT NOT NULL,
        word TEXT NOT NULL,
        mode TEXT NOT NULL,
        rating INTEGER NOT NULL,
        correct INTEGER NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_learning_word ON learning_history(vocabulary_id, id);
    CREATE TABLE study_time (
        day TEXT NOT NULL,
        activity TEXT NOT NULL,
        seconds INTEGER NOT NULL,
        PRIMARY KEY (day, activity)
    ) WITHOUT ROWID;
    """,
    # 9: 보안 기록. 자료의 제목이나 내용은 적지 않는다
    """
    CREATE TABLE audit_logs (
        id INTEGER PRIMARY KEY,
        event TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );
    """,
]


class NewerDatabaseError(RuntimeError):
    """더 새 버전의 프로그램이 만든 데이터베이스."""


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(MIGRATIONS):
        raise NewerDatabaseError(version)
    for number in range(version, len(MIGRATIONS)):
        try:
            conn.executescript(f"BEGIN;\n{MIGRATIONS[number]}\nPRAGMA user_version = {number + 1};\nCOMMIT;")
        except ERRORS:
            if conn.in_transaction:
                conn.rollback()
            raise
