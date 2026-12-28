import datetime as dt

import pytest

from mlw.core import hardware
from mlw.core.llm import ExplainError
from mlw.study import plan, quiz, srs
from mlw.ui.charts import scale

NOW = dt.datetime(2026, 12, 28, 3, 0, tzinfo=dt.timezone.utc)


def add(db, words, language, *names):
    for name in names:
        e = words.entry(words.candidates(language, name)[0]["id"])
        db.add_vocabulary(e, words.meaning(e["id"]))
    return {v["headword"]: v for v in db.reviews.everything()}


@pytest.fixture
def clock(monkeypatch):
    """복습 시각만 앞으로 옮긴다."""
    class Clock:
        at = srs.now()

        def skip(self, **kw):
            self.at += dt.timedelta(**kw)
    c = Clock()
    monkeypatch.setattr(srs, "now", lambda: c.at)
    return c


# ---- 복습 일정 --------------------------------------------------------------
def test_intervals_grow_when_right_and_shrink_when_wrong():
    row, when, days = None, NOW, []
    for _ in range(6):
        row = srs.review(row, 3, when)
        due = dt.datetime.fromisoformat(row["due"])
        days.append((due - when).total_seconds() / 86400)
        when = due
    assert days[0] < 0.02 and days == sorted(days) and days[-1] > 60 and srs.level(row) == 3
    forgot = srs.review(row, 1, when)
    assert forgot["stability"] < row["stability"] / 2 and srs.level(forgot) == 1
    assert dt.datetime.fromisoformat(forgot["due"]) - when == dt.timedelta(minutes=10)


def test_matches_the_official_implementation():
    from fsrs import Card, Rating, Scheduler
    card, row, when = Card(card_id=1), None, NOW
    official = Scheduler(enable_fuzzing=False)
    for rating in (3, 3, 4, 1, 3, 2, 3):
        card, _ = official.review_card(card, Rating(rating), when)
        row = srs.review(row, rating, when)
        assert row["due"] == card.due.isoformat(timespec="seconds") and row["stability"] == card.stability
        when = card.due + dt.timedelta(hours=5)


def test_interval_text():
    assert srs.interval(None, 1, NOW) == "1분" and srs.interval(None, 3, NOW) == "10분" and srs.interval(None, 4, NOW).endswith("일")


def test_day_ends_at_local_midnight():
    end = srs.day_end(NOW).astimezone()
    assert (end.hour, end.minute) == (0, 0) and end > NOW


# ---- 기록 -------------------------------------------------------------------
def test_today_has_due_words_and_limited_new_words(db, real, clock):
    v = add(db, real, "en", "postpone", "bring", "abandon")
    r = db.reviews
    assert [x["headword"] for x in r.today("", 2)] == ["postpone", "bring"]
    r.record(v["postpone"]["id"], "flash", 4)
    assert r.started_today() == 1 and [x["headword"] for x in r.today("", 2)] == ["bring"]  # 오늘 몫 하나가 남았다
    assert r.due() == [] and r.today("ja", 5) == []
    clock.skip(days=30)
    assert [x["headword"] for x in r.due()] == ["postpone"] and [x["headword"] for x in r.due("ja")] == []


def test_early_practice_does_not_change_the_schedule_unless_wrong(db, real, clock):
    word = add(db, real, "en", "postpone")["postpone"]["id"]
    r = db.reviews
    assert r.record(word, "flash", 4)
    before = r.schedule(word)
    clock.skip(days=1)
    assert not r.record(word, "meaning", 3) and r.schedule(word) == before
    assert r.record(word, "meaning", 1) and r.schedule(word)["stability"] < before["stability"]
    assert r.words()[word]["total"] == 3 and r.words()[word]["right"] == 2


def test_retry_is_not_counted_in_accuracy(db, real):
    word = add(db, real, "en", "postpone")["postpone"]["id"]
    db.reviews.record(word, "word", 1)
    db.reviews.record(word, "word", 3, retry=True)
    assert db.reviews.words()[word]["total"] == 1 and db.reviews.schedule(word)["step"] == 1


def test_hard_words_recover(db, real):
    word = add(db, real, "en", "postpone")["postpone"]["id"]
    db.reviews.record(word, "word", 1)
    assert [w["headword"] for w in db.reviews.hard()] == ["postpone"] and db.reviews.hard("ja") == []
    for _ in range(5):
        db.reviews.record(word, "word", 3)
    assert db.reviews.hard() == []


def test_deleting_a_word_keeps_history(db, real):
    word = add(db, real, "en", "postpone")["postpone"]["id"]
    db.reviews.record(word, "word", 3)
    db.delete_vocabulary(word)
    assert db.reviews.schedule(word) is None and db.reviews.by_language()["en"]["words"] == 1 and db.reviews.words() == {}
    assert not db.reviews.record(word, "word", 3)


def test_time_streak_and_goals(db):
    r, today = db.reviews, dt.date.today()
    assert r.streak() == 0
    for back, seconds in ((1, 1900), (2, 600), (3, 30), (4, 900)):
        db.conn.execute("INSERT INTO study_time VALUES (?,?,?)", ((today - dt.timedelta(days=back)).isoformat(), "독해 학습", seconds))
    assert r.streak() == 2  # 오늘 아직 안 했어도 이어진 것으로 보고, 30초는 세지 않는다
    r.add_time("듣기 학습", 60)
    r.add_time("듣기 학습", 15)
    assert r.streak() == 3 and r.daily_seconds(3) == [((today - dt.timedelta(days=2)).isoformat(), 600), ((today - dt.timedelta(days=1)).isoformat(), 1900),
                                                      (today.isoformat(), 75)]
    assert r.goal_days(30) == 1 and r.goal_days(10) == 3


def test_forecast_puts_overdue_in_today(db, real, clock):
    v = add(db, real, "en", "postpone", "bring")
    for w in v.values():
        db.reviews.record(w["id"], "flash", 4)
    db.conn.execute("UPDATE review_schedule SET due='2020-01-01T00:00:00+00:00' WHERE vocabulary_id=?", (v["bring"]["id"],))
    out = db.reviews.forecast()
    assert len(out) == 14 and out[0] == (dt.date.today().isoformat(), 1) and sum(n for _, n in out) == 2


def test_summaries(db):
    assert db.reviews.by_mode() == [] and db.reviews.by_topic() == [] and db.reviews.levels() == [0, 0, 0, 0]
    p = db.study.add_passage({"language": "en", "level": "B1", "topic": "환경", "title": "T", "sentences": [], "questions": []}, "builtin")
    for ok in (True, False):
        db.study.record("reading", str(p), "q", "en", "a", ok)
    assert db.reviews.by_topic() == [{"topic": "환경", "passages": 1, "total": 2, "right": 1}]
    assert db.reviews.by_mode() == [{"mode": "reading", "total": 2, "right": 1}]


# ---- 문제 -------------------------------------------------------------------
@pytest.fixture
def maker(db, real):
    add(db, real, "en", "postpone", "bring", "abandon", "shelve")
    add(db, real, "ja", "食べる", "勉強", "急ぐ")
    add(db, real, "zh", "学习", "会议")
    return quiz.Maker(real, db.reviews.everything(), seed=1)


def by_name(maker):
    return {v["headword"]: v for v in maker.pool}


def test_choices_have_one_answer(maker):
    for v in maker.pool:
        for mode in ("meaning", "word", "example", "listen"):
            q = maker.make(v, mode)
            assert len(set(q.options)) == 4 and q.options.count(q.answer) == 1 and q.check(q.answer), (v["headword"], mode)
            assert sum(q.check(o) for o in q.options) == 1


def test_synonyms_are_not_wrong_options(maker):
    v = by_name(maker)["postpone"]
    for _ in range(20):  # 단어장에 있는 shelve 는 postpone 의 유의어라 보기에 나오면 안 된다
        assert "shelve" not in maker.make(v, "word").options and "shelve" not in maker.make(v, "example").options
    q = maker.make(v, "synonym")
    assert q.answer in ("defer", "put off", "hold over", "prorogue", "remit", "set back", "shelve", "put over") and q.answer in q.options
    assert maker.make(by_name(maker)["食べる"], "synonym") is None


@pytest.mark.parametrize("word, text, found", [
    ("postpone", "We postponed it.", "postponed"), ("bring", "She brought tea.", "brought"), ("食べる", "朝ご飯を食べました。", "食べ"),
    ("会议", "会议室里没有人开会。", None), ("会议", "明天的会议很重要。", "会议"), ("学习", "他們在學習漢語。", "學習"), ("bring", "Bringing it is hard.", "Bringing"), ("bring", "Umbringing is not a word.", None)])
def test_word_is_found_in_sentences(maker, word, text, found):
    at = maker.find(text, by_name(maker)[word])
    assert (at and text[at[0]:at[1]]) == found


def test_typed_answers(maker):
    q = maker.make(by_name(maker)["食べる"], "dictation")
    assert q.check("食べる") and q.check(" たべる ") and q.check("タベル") and not q.check("飲む") and not q.check("")
    q = maker.make(by_name(maker)["学习"], "dictation")
    assert q.check("学习") and q.check("學習")
    q = maker.make(by_name(maker)["postpone"], "blank")
    assert quiz.GAP in q.text and q.answer.lower() not in q.text.lower() and q.check(q.answer.upper()) and q.check("postpone")


def test_new_words_start_with_cards_and_sound_can_be_missing(maker, db):
    v = by_name(maker)["postpone"]
    assert maker.make(v).mode == "flash"
    db.reviews.record(v["id"], "flash", 3)
    v = next(x for x in db.reviews.everything() if x["headword"] == "postpone")
    silent = quiz.Maker(maker.words, maker.pool, sound=False, seed=2)
    assert not {silent.make(v).mode for _ in range(60)} & set(quiz.SOUND)
    assert len({maker.make(v).mode for _ in range(60)}) >= 6


def test_word_missing_from_the_dictionary(real):
    v = {"id": 1, "entry_key": "x", "language": "en", "headword": "zorbify", "reading": "", "meaning_ko": "조르브하다", "scheduled": 1, "source": "We zorbify it."}
    m = quiz.Maker(real, [v], seed=1)
    assert m.make(v, "blank").text == f"We {quiz.GAP} it." and len(m.make(v, "meaning").options) == 4 and m.make(v, "synonym") is None


def test_grammar_questions_put_weak_ones_first():
    out = quiz.grammar_questions("ja", 5, ["ja/~ば~ほど"], seed=1)
    assert len(out) == 5 and out[0].grammar == "ja/~ば~ほど" and all(q.answer in q.options and q.language == "ja" for q in out)


# ---- 계획 -------------------------------------------------------------------
FACTS = {"due": 0, "new": 0, "new_per_day": 10, "hard": [], "grammar": [], "reading_total": 0, "reading_right": 0, "reading_today": 1,
         "vocabulary": 5, "minutes_today": 30, "goal_minutes": 30, "goal_reviews": 20}


def test_plan_follows_the_record():
    assert plan.suggest(FACTS) == []
    tasks = [t for t, *_ in plan.suggest({**FACTS, "due": 7, "hard": ["bring"], "reading_total": 10, "reading_right": 3, "minutes_today": 10})]
    assert tasks == ["단어 7개 복습하기", "틀린 단어 집중 복습하기", "한 단계 쉬운 지문 읽기", "오늘 20분 더 공부하기"]


def test_ai_plan_drops_score_predictions():
    class Fake:
        def __init__(self, text):
            self.text = text

        def ask(self, messages, schema, limit):
            assert "기록" in messages[1]["content"]
            return self.text
    good = '{"plan":[{"task":"틀린 단어를 매일 본다","reason":"정답률이 낮다"},{"task":"이러면 토익 850점","reason":"예상"},{"task":"x"}]}'
    assert plan.ask(Fake(good), "기록") == [("틀린 단어를 매일 본다", "정답률이 낮다")]
    for bad in ('{"plan":[{"task":"합격할 수 있다","reason":"a"}]}', '{"plan":3}', "글"):
        with pytest.raises(ExplainError):
            plan.ask(Fake(bad), "기록")


def test_chart_scale():
    assert scale(1) == (1, 1) and scale(3) == (1, 3) and scale(69) == (20, 4) and scale(4200)[0] * scale(4200)[1] >= 4200


def test_idle_time_is_readable():
    assert 0 <= hardware.idle_seconds() < 60 * 60 * 24 * 50
