"""단어 복습 일정, 학습 기록, 학습 시간과 그 집계."""

from __future__ import annotations

import datetime as dt
import sqlite3

from ..study import srs

KINDS = {"grammar": "문법 문제", "reading": "독해 문제", "dictation": "문장 받아쓰기"}
_JOIN = """SELECT v.*, s.vocabulary_id AS scheduled, s.state, s.step, s.stability, s.difficulty, s.due, s.last_review
           FROM vocabulary v LEFT JOIN review_schedule s ON s.vocabulary_id=v.id"""


def _day(days: int = 0) -> str:
    return (dt.date.today() + dt.timedelta(days=days)).isoformat()


class Reviews:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def _all(self, sql: str, values=()) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, values)]

    def _one(self, sql: str, values=()):
        return self.conn.execute(sql, values).fetchone()[0]

    # ---- 복습할 단어 -----------------------------------------------------
    def due(self, language: str = "") -> list[dict]:
        """오늘 안에 복습할 단어. 오래 밀린 것부터."""
        when = srs.now()
        return self._all(_JOIN + """ WHERE (?='' OR v.language=?) AND s.due < CASE s.state WHEN 2 THEN ? ELSE ? END ORDER BY s.due""",
                         (language, language, srs.stamp(srs.day_end(when)), srs.stamp(when + srs.AHEAD)))

    def new(self, language: str = "", limit: int = -1) -> list[dict]:
        """아직 한 번도 복습하지 않은 단어. 먼저 등록한 것부터."""
        return self._all(_JOIN + " WHERE (?='' OR v.language=?) AND s.vocabulary_id IS NULL ORDER BY v.id LIMIT ?", (language, language, limit))

    def started_today(self) -> int:
        return self._one("SELECT COUNT(*) FROM review_schedule WHERE started>=?", (_day(),))

    def today(self, language: str, per_day: int) -> list[dict]:
        return self.due(language) + self.new(language, max(0, per_day - self.started_today()))

    def everything(self, language: str = "") -> list[dict]:
        return self._all(_JOIN + " WHERE ?='' OR v.language=? ORDER BY v.id DESC", (language, language))

    def hard(self, language: str = "", limit: int = 50) -> list[dict]:
        """최근 다섯 번 가운데 틀린 적이 있는 단어. 많이 틀린 것부터."""
        return self._all(f"""WITH recent AS (SELECT vocabulary_id, correct, ROW_NUMBER() OVER (PARTITION BY vocabulary_id ORDER BY id DESC) AS n
                                             FROM learning_history WHERE vocabulary_id IS NOT NULL),
                                  bad AS (SELECT vocabulary_id, SUM(correct=0) AS wrong FROM recent WHERE n<=5 GROUP BY vocabulary_id HAVING wrong>0)
                             SELECT w.*, bad.wrong FROM bad JOIN ({_JOIN}) w ON w.id=bad.vocabulary_id
                             WHERE ?='' OR w.language=? ORDER BY bad.wrong DESC, w.id LIMIT ?""", (language, language, limit))

    def schedule(self, vocabulary_id: int) -> dict | None:
        rows = self._all("SELECT * FROM review_schedule WHERE vocabulary_id=?", (vocabulary_id,))
        return rows[0] if rows else None

    def record(self, vocabulary_id: int, mode: str, rating: int, retry: bool = False) -> bool:
        """답을 기록하고, 복습할 때가 된 단어면 다음 일정을 정한다. 일정이 바뀌면 True.

        때가 되기 전에 연습해서 맞힌 것은 일정에 넣지 않는다. 틀린 것은 잊었다는 뜻이므로 넣는다.
        retry: 같은 연습에서 방금 틀린 단어를 다시 푼 것. 답을 막 보았으므로 정답률에는 넣지 않는다.
        """
        when, row = srs.now(), self.schedule(vocabulary_id)
        word = self.conn.execute("SELECT language, headword FROM vocabulary WHERE id=?", (vocabulary_id,)).fetchone()
        if word is None:  # 연습하는 동안 지운 단어
            return False
        with self.conn:
            if not retry:
                self.conn.execute("INSERT INTO learning_history(vocabulary_id,language,word,mode,rating,correct,created_at) VALUES (?,?,?,?,?,?,?)",
                                  (vocabulary_id, word["language"], word["headword"], mode, rating, int(rating > 1),
                                   dt.datetime.now().isoformat(timespec="seconds")))
            if not (retry or rating == 1 or srs.is_due(row, when)):
                return False
            s = srs.review(row, rating, when)
            self.conn.execute("""INSERT INTO review_schedule(vocabulary_id,state,step,stability,difficulty,due,last_review,started)
                                 VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(vocabulary_id) DO UPDATE SET state=excluded.state, step=excluded.step,
                                 stability=excluded.stability, difficulty=excluded.difficulty, due=excluded.due, last_review=excluded.last_review""",
                              (vocabulary_id, *s.values(), _day()))
        return True

    def words(self) -> dict[int, dict]:
        """단어장 항목마다 학습 횟수, 정답 수, 처음과 마지막 학습일."""
        return {r["vocabulary_id"]: r for r in self._all(
            """SELECT vocabulary_id, COUNT(*) AS total, SUM(correct) AS right, MIN(created_at) AS first, MAX(created_at) AS last
               FROM learning_history WHERE vocabulary_id IS NOT NULL GROUP BY vocabulary_id""")}

    # ---- 학습 시간 -------------------------------------------------------
    def add_time(self, activity: str, seconds: int) -> None:
        with self.conn:
            self.conn.execute("""INSERT INTO study_time(day,activity,seconds) VALUES (?,?,?)
                                 ON CONFLICT(day,activity) DO UPDATE SET seconds=seconds+excluded.seconds""", (_day(), activity, seconds))

    def daily_seconds(self, days: int) -> list[tuple[str, int]]:
        """오늘까지 days 일. 기록이 없는 날은 0."""
        found = {r["day"]: r["s"] for r in self._all("SELECT day, SUM(seconds) AS s FROM study_time WHERE day>=? GROUP BY day", (_day(1 - days),))}
        return [(d, found.get(d, 0)) for d in (_day(i) for i in range(1 - days, 1))]

    def activities(self, days: int = 30) -> list[dict]:
        return self._all("SELECT activity, SUM(seconds) AS seconds FROM study_time WHERE day>=? GROUP BY activity ORDER BY 2 DESC", (_day(1 - days),))

    # ---- 집계 ------------------------------------------------------------
    def streak(self) -> int:
        """이어서 공부한 날 수. 1분 이상 공부했거나 문제를 푼 날. 오늘 아직 안 했으면 어제까지 센다."""
        days = {r[0] for r in self.conn.execute(
            """SELECT day FROM study_time GROUP BY day HAVING SUM(seconds)>=60 UNION SELECT DISTINCT substr(created_at,1,10) FROM learning_history
               UNION SELECT DISTINCT substr(created_at,1,10) FROM study_answers""")}
        at = 0 if _day() in days else -1
        count = 0
        while _day(at - count) in days:
            count += 1
        return count

    def forecast(self, days: int = 14) -> list[tuple[str, int]]:
        """앞으로 복습할 단어 수. 밀린 것은 오늘에 넣는다. 새로 배울 단어와 다시 틀릴 단어는 알 수 없어 넣지 않는다."""
        out = {_day(i): 0 for i in range(days)}
        for r in self.conn.execute("SELECT due FROM review_schedule"):
            day = max(_day(), dt.datetime.fromisoformat(r[0]).astimezone().date().isoformat())
            if day in out:
                out[day] += 1
        return list(out.items())

    def levels(self) -> list[int]:
        """srs.LEVELS 순서의 단어 수."""
        out = [0, 0, 0, 0]
        for row in self._all(_JOIN):
            out[srs.level(row)] += 1
        return out

    def reviewed_today(self) -> int:
        return self._one("SELECT COUNT(DISTINCT vocabulary_id) FROM learning_history WHERE created_at>=?", (_day(),))

    def by_language(self) -> dict[str, dict]:
        """언어마다 단어 연습과 그 밖의 문제 수."""
        out: dict[str, dict] = {}
        for name, sql in (("words", "SELECT language, COUNT(*) AS n FROM learning_history GROUP BY 1"),
                          ("answers", "SELECT language, COUNT(*) AS n FROM study_answers GROUP BY 1"),
                          ("vocabulary", "SELECT language, COUNT(*) AS n FROM vocabulary GROUP BY 1")):
            for r in self._all(sql):
                out.setdefault(r["language"], {"words": 0, "answers": 0, "vocabulary": 0})[name] = r["n"]
        return out

    def by_mode(self) -> list[dict]:
        """문제 유형별 (유형, 푼 수, 맞은 수). 플래시카드는 스스로 매긴 것이라 뺀다."""
        return self._all("""SELECT mode, COUNT(*) AS total, SUM(correct) AS right FROM learning_history WHERE mode<>'flash' GROUP BY mode
                            UNION ALL SELECT kind, COUNT(*), SUM(correct) FROM study_answers GROUP BY kind ORDER BY 2 DESC""")

    def by_topic(self) -> list[dict]:
        """독해 분야별 지문 수와 정답 수. 지운 지문은 빠진다."""
        return self._all("""SELECT p.topic, COUNT(DISTINCT p.id) AS passages, COUNT(*) AS total, SUM(a.correct) AS right
                            FROM study_answers a JOIN reading_passages p ON a.kind='reading' AND a.ref=CAST(p.id AS TEXT)
                            GROUP BY p.topic ORDER BY 2 DESC, 3 DESC""")

    def goal_days(self, minutes: int, days: int = 7) -> int:
        return sum(s >= minutes * 60 for _, s in self.daily_seconds(days))
