import sqlite3

import pytest

from mlw.core.search import search
from mlw.db import schema
from mlw.db.database import Database


def entry_id(db, query):
    return search(db.conn, query)[0].entry_id


def test_sample_load_is_idempotent(db):
    before = db.counts()["entries"]
    assert before > 30
    assert db.load_sample_dictionary() == 0
    assert db.counts()["entries"] == before


def test_vocabulary_add_duplicate_memo_delete(db):
    eid = entry_id(db, "学习")
    assert db.add_vocabulary(eid) is True
    assert db.add_vocabulary(eid) is False
    item = db.vocabulary()[0]
    db.set_memo(item["id"], "메모")
    assert db.vocabulary("zh")[0]["memo"] == "메모"
    assert db.vocabulary("en") == []
    db.delete_vocabulary(item["id"])
    assert db.vocabulary() == []


def test_vocabulary_survives_dictionary_update(db):
    db.add_vocabulary(entry_id(db, "apple"))
    db.conn.execute("UPDATE sources SET version='old'")
    assert db.load_sample_dictionary() > 30
    item = db.vocabulary()[0]
    assert item["headword"] == "apple"
    assert db.entry(item["entry_id"])["headword"] == "apple"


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


def test_index_rebuild_after_damage(db):
    db.conn.execute("DELETE FROM search_keys")
    assert search(db.conn, "viron") == []
    db.rebuild_search_index()
    assert search(db.conn, "viron")[0].headword == "environment"
    db.conn.execute("INSERT INTO search_fts(search_fts, rank) VALUES ('integrity-check', 1)")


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
