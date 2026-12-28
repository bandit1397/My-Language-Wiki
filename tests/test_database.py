import sqlite3

import pytest

from mlw.core.search import search
from mlw.db import schema
from mlw.db.database import Database


def entry(words, query):
    return words.entry(search(words, query)[0].entry_id)


def test_vocabulary_add_duplicate_memo_delete(db, words):
    e = entry(words, "学习")
    assert db.add_vocabulary(e, "공부하다") is True
    assert db.add_vocabulary(e, "공부하다") is False
    item = db.saved_word(e)
    db.set_memo(item["id"], "메모")
    assert db.vocabulary("zh")[0]["memo"] == "메모"
    assert db.vocabulary("en") == []
    db.delete_vocabulary(item["id"])
    assert db.vocabulary() == [] and db.saved_word(e) is None


def test_vocabulary_finds_entry_after_dictionary_change(words):
    found = words.find("old-key:1", "ja", "勉強", "べんきょう")
    assert words.entry(found)["headword"] == "勉強"
    assert words.find("old-key:1", "ja", "없는말") is None


def test_upgrade_from_version_1_keeps_user_data(tmp_path, words):
    path = tmp_path / "v1.db"
    conn = sqlite3.connect(path)
    conn.executescript(schema.MIGRATIONS[0] + """
        PRAGMA user_version = 1;
        INSERT INTO sources VALUES (1,'샘플','x','sample','1');
        INSERT INTO dictionary_entries(id,source_id,external_id,language,headword,reading)
            VALUES (7,1,'en-001','en','apple','/x/');
        INSERT INTO search_keys(entry_id,kind,key) VALUES (7,'word','apple');
        INSERT INTO vocabulary VALUES (3,7,'en','apple','/x/','사과','내 메모','2026-01-01');
        INSERT INTO vocabulary VALUES (4,NULL,'ja','林檎','りんご','사과','','2026-01-02');
        INSERT INTO saved_texts VALUES (1,'en','Keep me.','2026-01-01');
        INSERT INTO search_history(query,searched_at) VALUES ('사과','2026-01-01');
        INSERT INTO settings VALUES ('theme','dark');""")
    conn.close()
    db = Database(path)
    apple = next(v for v in db.vocabulary() if v["headword"] == "apple")
    assert (apple["id"], apple["entry_key"], apple["memo"]) == (3, "sample:en-001", "내 메모")
    assert words.entry(words.find("sample:en-001", "en", "apple"))["headword"] == "apple"
    assert len(db.vocabulary()) == 2 and db.settings() == {"theme": "dark"}
    assert db.saved_texts()[0]["original"] == "Keep me." and len(db.search_history()) == 1
    tables = {r[0] for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "dictionary_entries" not in tables and not any(t.startswith("search_fts") for t in tables)
    assert db.conn.execute("PRAGMA foreign_key_check").fetchall() == []
    db.close()


def test_history_counts_and_clear(db):
    db.record_search("사과")
    db.record_search("apple")
    db.record_search("사과")
    history = db.search_history()
    assert len(history) == 2
    assert {h["query"]: h["count"] for h in history} == {"사과": 2, "apple": 1}
    db.clear_search_history()
    assert db.search_history() == []


def test_saved_text_keeps_original_exactly(db):
    original = "  今日は暑い。\n明日も？ "
    tid = db.save_text(original, "ja")
    assert db.saved_texts()[0]["original"] == original
    db.delete_text(tid)
    assert db.saved_texts() == []
    with pytest.raises(ValueError):
        db.save_text("  \n", None)


def test_persistence(tmp_path):
    path = tmp_path / "a.db"
    first = Database(path)
    first.set_setting("theme", "dark")
    first.save_text("Hello.", "en")
    first.close()
    second = Database(path)
    assert second.settings() == {"theme": "dark"}
    assert len(second.saved_texts()) == 1
    second.close()


def test_foreign_keys_enforced(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.conn.execute("INSERT INTO vocabulary(language,headword,created_at) VALUES ('xx','a','')")


def test_newer_database_is_refused_untouched(tmp_path):
    path = tmp_path / "new.db"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version = 999")
    conn.close()
    with pytest.raises(schema.NewerDatabaseError):
        Database(path)


def test_failed_migration_rolls_back(monkeypatch):
    conn = sqlite3.connect(":memory:")
    monkeypatch.setattr(schema, "MIGRATIONS", ["CREATE TABLE a(x); CREATE TABLE a(x);"])
    with pytest.raises(sqlite3.Error):
        schema.migrate(conn)
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 0


def test_ai_and_user_notes_are_kept_apart(db):
    db.save_sentence_note("en", "Hi.", "ai", "안녕.", model="m", details={"points": [["Hi", "인사"]]})
    db.save_sentence_note("en", "Hi.", "user", "안녕하세요.", note="메모")
    db.save_sentence_note("en", "Hi.", "ai", "안녕!", model="m")
    notes = db.sentence_notes("en", "Hi.")
    assert notes["ai"]["translation"] == "안녕!" and notes["user"]["translation"] == "안녕하세요."
    db.delete_sentence_note("en", "Hi.", "ai")
    assert list(db.sentence_notes("en", "Hi.")) == ["user"]


def test_upgrade_from_version_2_keeps_data(tmp_path, monkeypatch):
    path = tmp_path / "v2.db"
    with monkeypatch.context() as m:
        m.setattr(schema, "MIGRATIONS", schema.MIGRATIONS[:2])
        old = sqlite3.connect(path)
        schema.migrate(old)
        old.execute("INSERT INTO saved_texts(language,original,created_at) VALUES ('zh','你好。','2026-01-01')")
        old.commit()
        old.close()
    new = Database(path)
    assert new.saved_texts()[0]["original"] == "你好。" and new.sentence_notes("zh", "你好。") == {}
    new.close()


def test_upgrade_from_version_5_keeps_every_row(tmp_path, words, monkeypatch):
    path = tmp_path / "mlw.db"
    with monkeypatch.context() as m:
        m.setattr(schema, "MIGRATIONS", schema.MIGRATIONS[:5])
        old = Database(path)
        old.conn.execute("INSERT INTO vocabulary(entry_key,language,headword,reading,meaning_ko,created_at) VALUES ('k','en','apple','','사과','2026-01-01')")
        old.wiki.create("내 문서", "직접 쓴 글", "vocabulary")
        old.set_setting("font_size", "13")
        old.conn.execute("INSERT INTO saved_texts(language, original, created_at) VALUES ('en', 'My  text.', '2026-01-01')")
        old.conn.commit()
        tables = [r[0] for r in old.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '%fts%'")]
        before = {t: [dict(r) for r in old.conn.execute(f'SELECT * FROM "{t}"')] for t in tables}
        assert old.conn.execute("PRAGMA user_version").fetchone()[0] == 5
        old.close()
    new = Database(path)
    assert new.conn.execute("PRAGMA user_version").fetchone()[0] == len(schema.MIGRATIONS)
    assert before["vocabulary"] and before["wiki_pages"] and before["saved_texts"] and before["settings"]
    for t, rows in before.items():  # 새로 생긴 칸은 비교하지 않는다
        after = [dict(r) for r in new.conn.execute(f'SELECT * FROM "{t}"')]
        assert [{k: r[k] for k in old_row} for r, old_row in zip(after, rows, strict=True)] == rows, t
    assert new.study.passages() == [] and new.study.chats() == []
    new.close()


def test_upgrade_from_version_6_keeps_documents_and_answers(tmp_path, monkeypatch):
    path = tmp_path / "mlw.db"
    with monkeypatch.context() as m:
        m.setattr(schema, "MIGRATIONS", schema.MIGRATIONS[:6])
        old = Database(path)
        old.study.record("grammar", "ja/x", "q", "ja", "a", True)
        for number in (1, 2):
            old.conn.execute("INSERT INTO documents(id,name,origin,kind,status,added_at) VALUES (?,?,'','txt','done','')", (number, f"{number}.txt"))
        for part, document, text in ((5, 1, "The deadline is Friday."), (9, 2, "Meeting notes")):
            old.conn.execute("INSERT INTO document_parts VALUES (?,?,0,'1부분',?,?,'text')", (part, document, text, "고친 글" if part == 9 else None))
        old.conn.commit()
        old.documents.rebuild_index()
        before = {t: [tuple(r) for r in old.conn.execute(f"SELECT * FROM {t}")] for t in ("documents", "document_parts", "study_answers")}
        old.close()
    new = Database(path)
    assert {t: [tuple(r) for r in new.conn.execute(f"SELECT * FROM {t}")] for t in before} == before
    assert [h["document_id"] for h in new.documents.search("deadline")] == [1]
    new.study.record("dictation", "text:1", "q", "ja", "a", False)
    new.documents.delete(1)
    assert new.documents.search("deadline") == [] and [p["id"] for p in new.documents.parts(2)] == [9]
    assert new.conn.execute("PRAGMA foreign_key_check").fetchall() == []
    new.close()


def test_upgrade_from_version_7_keeps_vocabulary(tmp_path, monkeypatch):
    path = tmp_path / "mlw.db"
    with monkeypatch.context() as m:
        m.setattr(schema, "MIGRATIONS", schema.MIGRATIONS[:7])
        old = Database(path)
        old.conn.execute("INSERT INTO vocabulary(entry_key,language,headword,reading,meaning_ko,memo,created_at) VALUES ('k','en','apple','','사과','내 메모','2026-01-01')")
        old.conn.commit()
        for _ in range(3):
            old.record_search("apple")
        before = dict(old.conn.execute("SELECT * FROM vocabulary").fetchone())
        old.close()
    new = Database(path)
    after = new.vocabulary()[0]
    assert {k: after[k] for k in before} == before and (after["lookups"], after["source"]) == (3, "")
    assert [w["headword"] for w in new.reviews.new()] == ["apple"] and new.reviews.due() == []
    new.close()
