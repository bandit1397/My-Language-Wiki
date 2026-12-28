"""학습 기록으로 오늘 할 일을 제안한다. 시험 점수는 예측하지 않는다."""

from __future__ import annotations

import re

from ..core.llm import ExplainError, LocalAI, clean, load_json

_SCHEMA = {"type": "object", "required": ["plan"], "properties": {"plan": {"type": "array", "minItems": 1, "maxItems": 5, "items": {
    "type": "object", "required": ["task", "reason"], "properties": {"task": {"type": "string"}, "reason": {"type": "string"}}}}}}
_SCORE = re.compile(r"\d+\s*점|합격|예상\s*점수|점수를? 예측")


def suggest(f: dict) -> list[tuple[str, str, str]]:
    """규칙으로 정한 할 일 [(할 일, 이유, 열 메뉴)]."""
    out = []
    if f["due"]:
        out.append((f"단어 {f['due']}개 복습하기", "잊기 전에 다시 볼 때가 된 단어입니다.", "복습 및 시험"))
    if f["hard"]:
        out.append(("틀린 단어 집중 복습하기", "최근에 틀린 단어: " + ", ".join(f["hard"][:5]), "복습 및 시험"))
    if f["grammar"]:
        out.append(("문법 다시 보기", "많이 틀린 문법: " + ", ".join(f["grammar"][:3]), "문법 백과사전"))
    if f["reading_total"] >= 10 and f["reading_right"] / f["reading_total"] < 0.6:
        out.append(("한 단계 쉬운 지문 읽기", f"독해 문제를 {f['reading_total']}개 중 {f['reading_right']}개 맞혔습니다.", "독해 학습"))
    elif not f["reading_today"]:
        out.append(("오늘의 지문 읽기", "오늘 푼 독해 문제가 없습니다.", "독해 학습"))
    if f["new"] and f["due"] < f["goal_reviews"]:
        out.append((f"새 단어 {min(f['new'], f['new_per_day'])}개 익히기", "복습할 단어가 많지 않아 새 단어를 배울 여유가 있습니다.", "복습 및 시험"))
    if not f["vocabulary"]:
        out.append(("단어장에 단어 넣기", "복습하려면 단어장에 단어가 있어야 합니다.", "통합사전"))
    if f["minutes_today"] < f["goal_minutes"]:
        out.append((f"오늘 {f['goal_minutes'] - f['minutes_today']}분 더 공부하기", f"하루 목표 {f['goal_minutes']}분 중 {f['minutes_today']}분을 했습니다.", "듣기 학습"))
    return out


def ask(ai: LocalAI, report: str) -> list[tuple[str, str]]:
    """작업 스레드에서 부른다. AI 가 쓴 [(할 일, 이유)]."""
    data = load_json(ai.ask([
        {"role": "system", "content": "너는 한국인의 외국어 학습을 돕는 선생님이다. <기록>에 있는 숫자와 이름만 근거로 쓴다. "
                                      "기록에 없는 사실을 지어내지 않는다. 시험 점수나 합격 가능성을 예측하지 않는다."},
        {"role": "user", "content": f"<기록>\n{report}\n</기록>\n앞으로 일주일 동안 할 일을 3~5개 제안하라.\n"
                                    "task: 할 일(한국어 한 문장)\nreason: 기록에서 찾은 이유(한국어 한 문장)"}], _SCHEMA, 600))
    rows = data.get("plan") if isinstance(data, dict) else None
    out = [(clean(x.get("task"), 200), clean(x.get("reason"), 300)) for x in (rows if isinstance(rows, list) else []) if isinstance(x, dict)]
    out = [x for x in out if all(x) and not _SCORE.search(" ".join(x))][:5]
    if not out:
        raise ExplainError("AI의 답에 쓸 만한 계획이 없어 버렸습니다. 다시 시도해 주세요.")
    return out
