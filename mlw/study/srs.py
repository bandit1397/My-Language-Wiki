"""복습 시기 계산. FSRS 공식 구현(py-fsrs)을 기본값으로 쓴다."""

from __future__ import annotations

import datetime as dt

from fsrs import Card, Rating, Scheduler, State

MATURE = 21  # 일. 이만큼 지나도 90% 기억할 것으로 계산되면 숙달로 본다
AHEAD = dt.timedelta(minutes=20)  # 배우는 중인 단어는 이만큼 미리 보여 준다
RATINGS = {1: "다시", 2: "어려움", 3: "알맞음", 4: "쉬움"}
LEVELS = ("새 단어", "배우는 중", "익히는 중", "숙달")
_scheduler = Scheduler(enable_fuzzing=False)  # 화면에 보여 준 간격과 실제 간격을 같게 한다


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def stamp(when: dt.datetime) -> str:
    """DB 에서 글자 순서로 비교할 수 있게 늘 같은 형식의 UTC 로 적는다."""
    return when.astimezone(dt.timezone.utc).isoformat(timespec="seconds")


def day_end(when: dt.datetime) -> dt.datetime:
    """이 컴퓨터의 시각으로 오늘이 끝나는 때."""
    return dt.datetime.combine(when.astimezone().date() + dt.timedelta(days=1), dt.time()).astimezone(dt.timezone.utc)


def _card(row: dict | None) -> Card:
    if row is None:
        return Card(card_id=0)
    return Card(0, State(row["state"]), row["step"], row["stability"], row["difficulty"], dt.datetime.fromisoformat(row["due"]),
                dt.datetime.fromisoformat(row["last_review"]))


def review(row: dict | None, rating: int, when: dt.datetime) -> dict:
    """평가를 반영한 새 일정."""
    card, _ = _scheduler.review_card(_card(row), Rating(rating), when)
    return {"state": int(card.state), "step": card.step, "stability": card.stability, "difficulty": card.difficulty,
            "due": stamp(card.due), "last_review": stamp(when)}


def is_due(row: dict | None, when: dt.datetime) -> bool:
    return row is None or row["due"] < stamp(day_end(when) if row["state"] == State.Review else when + AHEAD)


def interval(row: dict | None, rating: int, when: dt.datetime) -> str:
    """이 평가를 누르면 언제 다시 나오는지."""
    minutes = round((dt.datetime.fromisoformat(review(row, rating, when)["due"]) - when).total_seconds() / 60)
    if minutes < 60:
        return f"{max(1, minutes)}분"
    if minutes < 1440:
        return f"{round(minutes / 60)}시간"
    days = round(minutes / 1440)
    return f"{days}일" if days < 60 else f"{round(days / 30)}개월"


def level(row: dict | None) -> int:
    """LEVELS 의 번호."""
    if row is None or row["state"] is None:
        return 0
    if row["state"] != State.Review:
        return 1
    return 3 if row["stability"] >= MATURE else 2
