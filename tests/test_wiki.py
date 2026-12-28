import json

import pytest
from test_ui import qapp  # noqa: F401

from mlw.db.database import Database
from mlw.db.wiki import TitleTaken
from mlw.wiki import compare, folder, generate, semantic
from mlw.wiki import text as t


def add_word(db, d, language, word):
    entry = d.entry(d.candidates(language, word, 1)[0]["id"])
    db.add_vocabulary(entry, d.meaning(entry["id"]))


# ---- 글 처리 -----------------------------------------------------------
@pytest.mark.parametrize("raw, clean", [
    ("a/b\\c:d", "a／b＼c：d"), ("  여러   칸 ", "여러 칸"), ("CON", "CON_"), ("com1.txt", "com1.txt_"), ("..", ""),
    ("a\nb", "a b"), ("[[x]]|#^", "［［x］］｜＃＾")])
def test_titles_are_safe_file_names(raw, clean):
    assert t.clean_title(raw) == clean


def test_links_ignore_code_and_duplicates():
    body = "[[가]] [[가|다른 이름]] [[나#절]] `[[코드]]`\n```\n[[코드2]]\n```\n| [[다\\|표]] |"
    assert t.links(body) == ["가", "나", "다"]
    assert t.rename_links("[[가]] [[가#절|이름]] [[가나]] [[가\\|표]]", "가", "라") == "[[라]] [[라#절|이름]] [[가나]] [[라\\|표]]"
    shown = t.to_markdown_links("[[a b|*x*]] `[[y]]`")
    assert shown == "[\\*x\\*](wiki:a%20b) `[[y]]`"


def test_header_round_trip_and_obsidian_lists():
    fields = {"title": '따옴표 " : #', "tags": ["a", "나"], "checked": False}
    assert t.split_header(t.with_header(fields, "본문\n---\n끝")) == (fields, "본문\n---\n끝")
    assert t.split_header("\ufeff---\r\ntags:\r\n  - 하나\r\n  - 둘\r\nx: y\r\n---\r\n글") == ({"tags": ["하나", "둘"], "x": "y"}, "글")
    assert t.split_header("머리말 없음") == ({}, "머리말 없음")


def test_diff_escapes_text():
    html = t.diff_html("같음\n<b>옛</b>", "같음\n<i>새</i>", "#0f0", "#f00")
    assert "&lt;b&gt;" in html and "<i>" not in html


# ---- 저장·이력 ---------------------------------------------------------
def test_every_change_is_kept_and_can_be_restored(db):
    page = db.wiki.create("문서", "처음", tags=["#업무", "두 단어"])
    assert db.wiki.get(page)["tags"] == ["두_단어", "업무"]
    assert not db.wiki.save(page, body="처음")  # 바뀐 것이 없으면 이력을 만들지 않는다
    db.wiki.save(page, body="둘째")
    versions = db.wiki.versions(page)
    assert [v["body"] for v in versions] == ["둘째", "처음"]
    db.wiki.restore(page, versions[1]["id"])
    assert db.wiki.get(page)["body"] == "처음"
    assert [v["body"] for v in db.wiki.versions(page)] == ["처음", "둘째", "처음"]


def test_titles_are_unique_ignoring_case(db):
    db.wiki.create("Apple", "")
    with pytest.raises(TitleTaken):
        db.wiki.create("apple", "")
    with pytest.raises(ValueError):
        db.wiki.create(" .. ", "")


def test_links_follow_a_renamed_page(db):
    a, b = db.wiki.create("가", "본문"), db.wiki.create("나", "[[가|이름]] [[없음]]")
    assert [x["id"] for x in db.wiki.backlinks(a)] == [b]
    assert [x["title"] for x in db.wiki.missing()] == ["없음"]
    db.wiki.save(a, title="다")
    assert db.wiki.get(b)["body"] == "[[다|이름]] [[없음]]"
    assert [x["id"] for x in db.wiki.backlinks(a)] == [b]
    assert db.wiki.graph()[1] == [(a, b)]
    db.wiki.create("없음", "")
    assert db.wiki.missing() == []


def test_search_and_index_rebuild(db):
    page = db.wiki.create("일정", "회의가 [[미뤄졌다|연기되었다]]", tags=["업무"])
    for _ in range(2):
        assert [x["id"] for x in db.wiki.search("연기")] == [x["id"] for x in db.wiki.search("업무")] == [page]
        db.wiki.rebuild_index()
    db.wiki.save(page, body="다른 글")
    assert db.wiki.search("연기") == []
    db.wiki.delete(page)
    assert db.wiki.search("다른") == [] and db.wiki.count() == 0


def test_ai_mark_is_not_lost_when_a_person_edits(db):
    page = db.wiki.create("문서", "AI 글", author="ai")
    db.wiki.save(page, body="AI 글 고침")
    assert db.wiki.get(page)["author"] == "ai"
    assert [v["author"] for v in db.wiki.versions(page)] == ["user", "ai"]


def test_checks(db):
    a, b = db.wiki.create("가", "[[나]] " + "설명 " * 20), db.wiki.create("나", "짧음")
    c = db.wiki.create("다", "설명이 충분히 긴 문서입니다. " * 5)
    assert [x["id"] for x in db.wiki.orphans()] == [c]
    assert [x["id"] for x in db.wiki.thin()] == [b]
    db.conn.execute("UPDATE wiki_pages SET updated_at='2020-01-01T00:00:00' WHERE id IN (?,?)", (a, b))
    db.wiki.mark_checked(b)
    assert [x["id"] for x in db.wiki.stale()] == [a]
    assert db.wiki.get(b)["study_count"] == 1


def test_proposal_changes_nothing_until_approved(db):
    page = db.wiki.create("문서", "원래")
    db.wiki.propose(page, "새 글", "이유", "user")
    assert db.wiki.get(page)["body"] == "원래"
    db.wiki.decide(db.wiki.proposals()[0]["id"], False)
    assert db.wiki.get(page)["body"] == "원래" and db.wiki.proposals() == []
    db.wiki.propose(page, "새 글", "이유", "ai")
    db.wiki.decide(db.wiki.proposals()[0]["id"], True)
    assert db.wiki.get(page)["body"] == "새 글" and db.wiki.get(page)["author"] == "ai"
    assert db.wiki.versions(page)[1]["body"] == "원래"


# ---- 비교 -------------------------------------------------------------
def test_similar_pages_and_conflicting_sentences():
    common = "회의실 예약은 총무팀에 전화로 신청하고 사용한 다음 정리한다. 음식은 휴게실에서 먹는다."
    pages = [{"id": 1, "title": "가", "body": common + " 회의는 오후 3시에 시작합니다."},
             {"id": 2, "title": "나", "body": common + " 회의는 오후 4시에 시작합니다."},
             {"id": 3, "title": "다", "body": "사과는 빨갛고 바나나는 노랗다. 토요일에는 창고 문을 열지 않습니다."},
             {"id": 4, "title": "라", "body": "포도는 보라색이다. 토요일에는 창고 문을 엽니다. 토요일에는 창고 문을 열 수 있습니다."}]
    similar, conflicts = compare.report(pages)
    assert [(a["id"], b["id"]) for a, b, _ in similar] == [(1, 2)]
    found = {(p["id"], q["id"]) for p, _, q, _ in conflicts}
    assert (1, 2) in found and found <= {(1, 2), (3, 4)}
    assert compare.report([]) == ([], [])


def test_unrelated_english_pages_are_not_similar():
    from mlw.study import reading
    pages = [{"id": i, "title": p["title"], "body": " ".join(s for s, _ in p["sentences"])} for i, p in enumerate(reading.builtin())]
    assert compare.report(pages) == ([], [])
    copy = {"id": 99, "title": "사본", "body": pages[4]["body"] + " One more sentence was added."}
    assert [(a["id"], b["id"]) for a, b, _ in compare.similar([*pages, copy])] == [(4, 99)]


# ---- 자동 문서 ---------------------------------------------------------
def test_words_become_linked_pages(db, real):
    for language, word in (("ja", "学校"), ("ja", "学生"), ("zh", "学生"), ("en", "postpone")):
        add_word(db, real, language, word)
    assert generate.create_new(db, real) > 4
    assert generate.create_new(db, real) == 0
    school = db.wiki.by_title("学校")
    assert school["author"] == "auto" and "학교" in school["body"] and school["source"]
    hanja = db.wiki.by_origin("hanja:学")
    assert school["id"] in [x["id"] for x in db.wiki.backlinks(hanja["id"])]
    assert {p["language"] for p in db.wiki.listing("vocabulary") if p["title"].startswith("学生")} == {"ja", "zh"}


def test_word_added_later_links_to_earlier_pages(db, real):
    add_word(db, real, "ja", "学校")
    generate.create_new(db, real)
    before = db.wiki.by_title("学校")
    add_word(db, real, "ja", "大学")
    generate.create_new(db, real)
    assert db.wiki.by_title("学校") == before  # 있던 문서는 고치지 않는다
    hanja = db.wiki.by_origin("hanja:学")
    assert {x["title"] for x in db.wiki.outlinks(hanja["id"]) + db.wiki.backlinks(hanja["id"])} == {"学校", "大学"}


def test_same_spelling_in_another_language_is_not_linked(db, words):
    db.wiki.create("学生", "", "vocabulary", "zh")
    digest = {"words": [{"headword": "学生", "language": x, "reading": "", "meaning": "a|b"} for x in ("ja", "zh")],
              "languages": {"ja": 1}}
    db.conn.execute("INSERT INTO documents(sha256,name,kind,size,stored,origin,digest,status,added_at) "
                    "VALUES ('x','메모.txt','text',1,'','',?,'done','2026-01-01')", (json.dumps(digest),))
    generate.create_new(db, words)
    body = db.wiki.by_title("메모")["body"]
    assert "| 学生 | " in body and "| [[学生]] | " in body and "a\\|b" in body


def test_deleted_automatic_page_does_not_come_back(db, words):
    add_word(db, words, "en", "apple")
    assert generate.create_new(db, words) == 1
    db.wiki.delete(db.wiki.by_title("apple")["id"])
    assert generate.create_new(db, words) == 0


def test_users_page_with_the_same_title_is_untouched(db, words):
    mine = db.wiki.create("apple", "내 글")
    add_word(db, words, "en", "apple")
    generate.create_new(db, words)
    assert db.wiki.get(mine)["body"] == "내 글"
    assert db.wiki.by_title("apple (영어)")


def test_missing_explanation_is_only_proposed(db, words):
    page = db.wiki.create("apple", "")
    assert generate.suggest_missing(db, words) == 1
    assert db.wiki.get(page)["body"] == ""
    assert "사과" in db.wiki.proposals()[0]["body"]


# ---- 폴더 -------------------------------------------------------------
def test_export_never_overwrites_outside_edits(db, tmp_path):
    page = db.wiki.create("문서", "처음 [[다른 문서]]", tags=["업무"])
    db.wiki.create("다른 문서", "x")
    target = tmp_path / "vault"
    assert folder.export(db, target).written == 3
    path = target / "wiki" / "knowledge" / "문서.md"
    fields, body = t.split_header(path.read_text(encoding="utf-8"))
    assert body == "처음 [[다른 문서]]" and fields["tags"] == ["업무"] and fields["ai_generated"] is False
    assert fields["related"] == ["[[다른 문서]]"] and "[[문서]]" in (target / "index.md").read_text(encoding="utf-8")
    assert folder.export(db, target).written == 0

    path.write_text(path.read_text(encoding="utf-8").replace("처음", "밖에서 고침"), encoding="utf-8")
    db.wiki.save(page, body="안에서 고침")
    assert folder.export(db, target).skipped == ["문서.md"]
    assert "밖에서 고침" in path.read_text(encoding="utf-8")

    result = folder.bring_back(db, target)
    assert (result.proposed, result.created) == (1, 0)
    assert db.wiki.get(page)["body"] == "안에서 고침"
    db.wiki.decide(db.wiki.proposals()[0]["id"], True)
    assert db.wiki.get(page)["body"].startswith("밖에서 고침")
    assert folder.export(db, target).skipped == []  # 가져온 다음에는 다시 내보낼 수 있다
    assert folder.bring_back(db, target).proposed == 0


def test_existing_files_in_the_folder_are_kept(db, tmp_path):
    (tmp_path / "index.md").write_text("내 목차", encoding="utf-8")
    assert folder.export(db, tmp_path).skipped == ["index.md"]
    assert (tmp_path / "index.md").read_text(encoding="utf-8") == "내 목차"


def test_import_new_files_as_data(db, tmp_path):
    (tmp_path / "grammar").mkdir()
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / ".obsidian" / "x.md").write_text("설정", encoding="utf-8")
    (tmp_path / "grammar" / "가정법.md").write_text("---\ntags: [문법]\naliases: [z]\n---\n내용 ![x](http://example.com/a.png)", encoding="utf-8")
    (tmp_path / "bad.md").write_bytes(b"\xff\xfe\x00bad")
    result = folder.bring_back(db, tmp_path)
    assert result.created == 1 and result.skipped == ["bad.md"]
    page = db.wiki.by_title("가정법")
    assert page["category"] == "grammar" and page["author"] == "user"
    folder.export(db, tmp_path)
    assert not (tmp_path / "wiki" / "grammar" / "가정법.md").read_text(encoding="utf-8").startswith("---\ntags")
    assert "aliases" in (tmp_path / "grammar" / "가정법.md").read_text(encoding="utf-8")


# ---- 의미 검색 ----------------------------------------------------------
def test_chunks_cover_the_text_in_order():
    text = "문장입니다. " * 200 + "x" * 900
    spans = semantic.chunks(text)
    assert "".join(text[s:s + n] for s, n in spans) == text
    assert max(n for _, n in spans) <= semantic.CHUNK
    assert semantic.chunks(" \n ") == []


def test_model_is_not_loaded_when_memory_is_low(monkeypatch):
    semantic.unload()
    monkeypatch.setattr(semantic.hardware, "available_ram_gb", lambda: 0.5)
    with pytest.raises(semantic.LowMemory):
        semantic.embed(["글"])


def test_vectors_are_dropped_when_the_text_changes(db):
    page = db.wiki.create("문서", "본문")
    row = db.vectors.pending(5)[0]
    db.vectors.store("page", page, row["text"], [(0, 2, b"\0" * 768)])
    assert db.vectors.remaining() == 0 and len(db.vectors.all()) == 1
    db.wiki.mark_checked(page)
    assert db.vectors.remaining() == 0
    db.wiki.save(page, body="새 본문")
    assert db.vectors.all() == [] and db.vectors.remaining() == 1
    db.vectors.store("page", page, row["text"], [(0, 2, b"\0" * 768)])  # 만드는 동안 글이 바뀐 경우
    assert db.vectors.remaining() == 1
    db.vectors.store("page", page, db.vectors.pending(1)[0]["text"], [])
    assert db.vectors.remaining() == 0
    db.vectors.use_model("다른 모델")
    assert db.vectors.remaining() == 1
    db.wiki.delete(page)
    assert db.vectors.remaining() == 0


def test_meaning_across_languages(meaning, db):
    pages = [db.wiki.create(*x) for x in (("하나", "The meeting was postponed until next week."), ("둘", "毎朝公園を走ります。"),
                                          ("셋", "这家餐厅的菜很好吃。"))]
    for row in db.vectors.pending(10):
        db.vectors.store(row["kind"], row["id"], row["text"], meaning.embed_text(row["text"]))
    for query, page in zip(("회의 연기", "아침 달리기 운동", "맛있는 식당"), pages):
        best = meaning.nearest(db.vectors.all(), meaning.embed([query], query=True)[0], 1)[0]
        assert best[1] == page


# ---- 이전 버전 자료 ------------------------------------------------------
def test_upgrade_from_version_4_keeps_data(tmp_path, words):
    from mlw.db import schema
    path = tmp_path / "old.db"
    saved = schema.MIGRATIONS[:]
    schema.MIGRATIONS[:] = saved[:4]
    try:
        old = Database(path)
        old.conn.execute("INSERT INTO vocabulary(entry_key,language,headword,reading,meaning_ko,created_at) VALUES ('k','en','apple','','사과','2026-01-01')")
        old.conn.commit()
        old.close()
    finally:
        schema.MIGRATIONS[:] = saved
    new = Database(path)
    assert new.vocabulary()[0]["headword"] == "apple"
    assert new.conn.execute("PRAGMA user_version").fetchone()[0] == len(saved)
    assert new.wiki.count() == 0
    new.close()


def test_self_test_says_skipped_when_memory_is_low(qapp, tmp_path, monkeypatch):  # noqa: F811
    from mlw import app
    from mlw.core import ollama
    monkeypatch.setattr(ollama, "check_status", lambda port: ollama.OllamaStatus(False))
    monkeypatch.setattr(app, "_ocr_works", lambda: True)
    monkeypatch.setattr(semantic.hardware, "available_ram_gb", lambda: 0.5)
    semantic.unload()
    app.self_test(tmp_path / "r.txt")
    text = (tmp_path / "r.txt").read_text(encoding="utf-8-sig")
    assert "[건너뜀] 뜻으로 찾기" in text and "[실패] 뜻으로" not in text and "모든 항목 정상" not in text
