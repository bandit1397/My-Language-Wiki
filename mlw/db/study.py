"""독해 지문, 문제 풀이 기록, AI 선생님 대화, 작문 첨삭."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3

NAMES = {"en": "영어", "ja": "일본어", "zh": "중국어"}


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Study:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # ---- 지문 ---------------------------------------------------------
    @staticmethod
    def _passage(row: sqlite3.Row | None) -> dict | None:
        return row and {**dict(row), "sentences": json.loads(row["sentences"]), "questions": json.loads(row["questions"])}

    def add_passage(self, p: dict, kind: str, day: str = "") -> int:
        with self.conn:
            return self.conn.execute(
                """INSERT INTO reading_passages(builtin_key,kind,model,language,level,topic,title,sentences,questions,day,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (p.get("key"), kind, p.get("model", ""), p["language"], p["level"], p["topic"], p["title"],
                 json.dumps(p["sentences"], ensure_ascii=False), json.dumps(p["questions"], ensure_ascii=False), day, _now())).lastrowid

    def passage(self, passage_id: int) -> dict | None:
        return self._passage(self.conn.execute("SELECT * FROM reading_passages WHERE id=?", (passage_id,)).fetchone())

    def passages(self) -> list[dict]:
        """목록용. 지문과 문제는 넣지 않는다."""
        return [dict(r) for r in self.conn.execute(
            """SELECT p.id,p.kind,p.language,p.level,p.topic,p.title,p.day,p.created_at,json_array_length(p.questions) AS total,
                      (SELECT COUNT(DISTINCT a.name) FROM study_answers a WHERE a.kind='reading' AND a.ref=CAST(p.id AS TEXT)) AS solved
               FROM reading_passages p ORDER BY p.id DESC""")]

    def used_builtin(self) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT builtin_key FROM reading_passages WHERE builtin_key IS NOT NULL")}

    def made_on(self, day: str) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT language FROM reading_passages WHERE day=?", (day,))}

    def recent_topics(self, language: str, limit: int) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT topic FROM reading_passages WHERE language=? ORDER BY id DESC LIMIT ?", (language, limit))]

    def passage_texts(self, language: str) -> list[str]:
        return [" ".join(t for t, _ in json.loads(r[0])) for r in self.conn.execute(
            "SELECT sentences FROM reading_passages WHERE language=? ORDER BY id DESC LIMIT 300", (language,))]

    def delete_passage(self, passage_id: int) -> None:
        """풀이 기록은 남긴다. 지운 내장 지문은 나중에 다시 나올 수 있다."""
        with self.conn:
            self.conn.execute("DELETE FROM reading_passages WHERE id=?", (passage_id,))

    # ---- 풀이 기록 ------------------------------------------------------
    def record(self, kind: str, ref: str, name: str, language: str, chosen: str, correct: bool) -> None:
        with self.conn:
            self.conn.execute("INSERT INTO study_answers(kind,ref,name,language,chosen,correct,created_at) VALUES (?,?,?,?,?,?,?)",
                              (kind, ref, name, language, chosen, int(correct), _now()))

    def chosen(self, kind: str, ref: str) -> dict[str, str]:
        """문제마다 마지막으로 고른 보기."""
        return {r["name"]: r["chosen"] for r in self.conn.execute(
            "SELECT name,chosen FROM study_answers WHERE kind=? AND ref=? ORDER BY id", (kind, ref))}

    def score(self, kind: str, ref: str) -> tuple[int, int]:
        """(맞은 횟수, 푼 횟수)"""
        r = self.conn.execute("SELECT COALESCE(SUM(correct),0), COUNT(*) FROM study_answers WHERE kind=? AND ref=?", (kind, ref)).fetchone()
        return r[0], r[1]

    def solved_today(self, kind: str) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM study_answers WHERE kind=? AND created_at>=?",
                                 (kind, dt.date.today().isoformat())).fetchone()[0]

    def weak_grammar(self, limit: int = 5) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            """SELECT ref, language, COUNT(*)-SUM(correct) AS wrong, COUNT(*) AS total FROM study_answers WHERE kind='grammar'
               GROUP BY ref HAVING wrong>0 ORDER BY wrong DESC, total LIMIT ?""", (limit,))]

    def report(self) -> str:
        """AI 선생님에게 줄 학습 기록 요약."""
        out = [f"많이 틀린 문법: {r['ref'].partition('/')[2]} ({NAMES.get(r['language'], '')}, {r['total']}번 중 {r['wrong']}번 틀림)"
               for r in self.weak_grammar()]
        today = dt.date.today().isoformat()
        for kind, name in (("grammar", "문법 문제"), ("reading", "독해 문제"), ("dictation", "받아쓰기")):
            r = self.conn.execute("SELECT COUNT(*), COALESCE(SUM(correct),0) FROM study_answers WHERE kind=? AND created_at>=?",
                                  (kind, today)).fetchone()
            if r[0]:
                out.append(f"오늘 푼 {name}: {r[0]}개 중 {r[1]}개 맞음")
        words = [r[0] for r in self.conn.execute("SELECT headword FROM vocabulary WHERE created_at>=? LIMIT 20", (today,))]
        if words:
            out.append("오늘 등록한 단어: " + ", ".join(words))
        return "\n".join(out) or "아직 푼 문제나 오늘 등록한 단어의 기록이 없습니다."

    # ---- 대화와 작문 -----------------------------------------------------
    def add_chat(self, question: str, sources: list[dict]) -> int:
        with self.conn:
            return self.conn.execute("INSERT INTO teacher_chats(question,sources,created_at) VALUES (?,?,?)",
                                     (question, json.dumps(sources, ensure_ascii=False), _now())).lastrowid

    def set_answer(self, chat_id: int, answer: dict) -> None:
        with self.conn:
            self.conn.execute("UPDATE teacher_chats SET answer=? WHERE id=?", (json.dumps(answer, ensure_ascii=False), chat_id))

    def chats(self, limit: int = 30) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM teacher_chats ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{**dict(r), "sources": json.loads(r["sources"]), "answer": json.loads(r["answer"]) if r["answer"] else None}
                for r in reversed(rows)]

    def clear_chats(self) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM teacher_chats")

    def add_writing(self, original: str, language: str) -> int:
        with self.conn:
            return self.conn.execute("INSERT INTO writings(original,language,created_at) VALUES (?,?,?)",
                                     (original, language, _now())).lastrowid

    def set_correction(self, writing_id: int, correction: dict) -> None:
        with self.conn:
            self.conn.execute("UPDATE writings SET correction=? WHERE id=?", (json.dumps(correction, ensure_ascii=False), writing_id))

    def writings(self) -> list[dict]:
        return [{**dict(r), "correction": json.loads(r["correction"]) if r["correction"] else None}
                for r in self.conn.execute("SELECT * FROM writings ORDER BY id DESC")]

    def delete_writing(self, writing_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM writings WHERE id=?", (writing_id,))
