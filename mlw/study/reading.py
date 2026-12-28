"""독해 지문. 내장 지문을 읽고, 사용자가 켠 경우 로컬 AI 로 새 지문을 만든다.

AI 가 만든 지문과 문제는 형식을 검사하고, 문제는 정답을 숨긴 채 다시 풀게 해 답이 같은 것만 남긴다.
그래도 틀릴 수 있으므로 화면에 AI 생성임을 표시한다.
"""

from __future__ import annotations

import random
import re
from functools import lru_cache

from ..core.llm import ExplainError, LocalAI, clean, load_json, quote
from ..core.textutil import detect_language
from ..wiki.text import grams, overlap
from .grammar import FOLDER

TOPICS = ("정치", "경제", "사회", "문화", "문학", "역사", "과학", "기술", "인공지능", "교육", "스포츠", "여행", "환경", "국제관계",
          "심리학", "비즈니스", "직장생활", "일상생활")
LEVELS = {"zh": ("HSK 3~4급", "HSK 1~2급", "HSK 5급"), "en": ("TOEIC 850점", "TOEIC 600점", "TOEIC 950점"),
          "ja": ("JLPT N2", "JLPT N4", "JLPT N3", "JLPT N1")}
NAMES = {"en": "영어", "ja": "일본어", "zh": "중국어(간체)"}
QUESTIONS = 5
TOO_SIMILAR = 0.5
SOURCE = "My Language Wiki 내장 지문. 개발할 때 AI로 작성했고 전문가의 감수를 받지 않았습니다. 난이도는 목표이며 공식 판정이 아닙니다."
_HANGUL = re.compile("[가-힣]")
_KANA = re.compile("[ぁ-ゖァ-ヺ]")
MIXED = "(AI의 해석에 일본어가 섞여 있어 뺐습니다)"
# 보기는 순서를 섞으므로 "1번은 틀리다" 같은 설명은 맞지 않게 된다. "3번 문장"은 지문의 번호라 괜찮다
_OPTION_NUMBER = re.compile(r"[1-4]\s*번(?!\s*문장)|(?:보기|옵션|선택지)\s*[1-4]")
_ALL_OR_NONE = re.compile(r"\b(?:all|none|both|neither) of (?:the above|these|them)\b|以上|上記|上述|すべて正しい|都(?:对|是|不是)$", re.I)


@lru_cache(maxsize=1)
def builtin() -> tuple[dict, ...]:
    """질문: {question, answer, options(정답 포함, 섞음), evidence, reason, wrong}"""
    out: list[dict] = []
    for line in (FOLDER / "readings.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("@"):
            key, language, level, topic, title = line[1:].split("|")
            out.append({"key": key, "language": language, "level": level, "topic": topic, "title": title,
                        "sentences": [], "questions": []})
        elif line.startswith("문|"):
            _, text, korean = line.split("|")
            out[-1]["sentences"].append([text, korean])
        elif line.startswith("문제|"):
            _, question, answer, a, b, c, evidence, reason, wrong = line.split("|")
            out[-1]["questions"].append(_question(question, answer, [answer, a, b, c], int(evidence), reason, wrong))
    return tuple(out)


def _question(question: str, answer: str, options: list[str], evidence: int, reason: str, wrong: str) -> dict:
    random.Random(question).shuffle(options)
    return {"question": question, "answer": answer, "options": options, "evidence": evidence, "reason": reason, "wrong": wrong}


# ---- AI 로 만들기 -------------------------------------------------------
_TEXT = {"type": "string"}


def _passage_schema(count: int) -> dict:
    return {"type": "object", "required": ["title", "sentences"], "properties": {
        "title": _TEXT, "sentences": {"type": "array", "minItems": count, "maxItems": count, "items": {
            "type": "object", "required": ["text", "korean"], "properties": {"text": _TEXT, "korean": _TEXT}}}}}


_QUESTION_SCHEMA = {"type": "object", "required": ["questions"], "properties": {"questions": {
    "type": "array", "minItems": QUESTIONS, "maxItems": QUESTIONS, "items": {
        "type": "object", "required": ["question", "options", "answer", "evidence", "reason", "wrong"], "properties": {
            "question": _TEXT, "options": {"type": "array", "minItems": 4, "maxItems": 4, "items": _TEXT},
            "answer": {"type": "integer", "minimum": 1, "maximum": 4}, "evidence": {"type": "integer"},
            "reason": _TEXT, "wrong": _TEXT}}}}}
_ANSWER_SCHEMA = {"type": "object", "required": ["answers"], "properties": {
    "answers": {"type": "array", "items": {"type": "integer"}}}}


def similarity(text: str, others: list[str]) -> float:
    mine = grams(text)
    return max((overlap(mine, grams(o)) for o in others), default=0.0)


def check_passage(content: str, language: str, count: int) -> dict:
    data = load_json(content)
    sentences, seen = [], set()
    items = data.get("sentences")
    for x in items if isinstance(items, list) else []:
        text, korean = (clean(x.get("text"), 500), clean(x.get("korean"), 500)) if isinstance(x, dict) else ("", "")
        if text and _HANGUL.search(korean) and not _HANGUL.search(text) and text not in seen:
            seen.add(text)
            sentences.append([text, MIXED if _KANA.search(korean) else korean])
    whole = " ".join(t for t, _ in sentences)
    if len(sentences) < max(3, count * 0.7) or detect_language(whole) != language:
        raise ExplainError("AI가 만든 지문이 조건에 맞지 않아 버렸습니다. 다시 시도하거나 다른 모델을 사용해 주세요.")
    return {"title": clean(data.get("title"), 100) or sentences[0][0][:30], "sentences": sentences[:count]}


def check_questions(content: str, count: int) -> list[dict]:
    """형식이 맞는 문제만. 보기가 겹치거나 근거 문장이 없는 문제는 버린다."""
    out = []
    items = load_json(content).get("questions")
    for x in items if isinstance(items, list) else []:
        if not isinstance(x, dict) or not isinstance(x.get("options"), list):
            continue
        choices = [clean(o, 200) for o in x["options"]]
        answer, evidence, question = x.get("answer"), x.get("evidence"), clean(x.get("question"), 300)
        reason, wrong = (clean(x.get(k), 500) for k in ("reason", "wrong"))
        if (question and len(choices) == 4 and all(choices) and len({c.casefold() for c in choices}) == 4
                and type(answer) is int and 1 <= answer <= 4 and type(evidence) is int and 1 <= evidence <= count
                and not any(_ALL_OR_NONE.search(c) for c in choices) and _HANGUL.search(reason) and all(question != q["question"] for q in out)):
            out.append(_question(question, choices[answer - 1], choices, evidence,
                                 *("" if _OPTION_NUMBER.search(s) else s for s in (reason, wrong))))
    return out


def _system(language: str) -> dict:
    return {"role": "system", "content": f"너는 한국인을 위한 {NAMES[language]} 독해 교재를 만드는 편집자이다. 기출문제를 베끼지 않고 새로 쓴다. "
                                         "확실하지 않은 사실, 실제 인물과 회사의 이야기는 쓰지 않는다."}


def _numbered(sentences: list) -> str:
    return "\n".join(f"{i}. {quote(t)}" for i, (t, _) in enumerate(sentences, 1))


def generate(ai: LocalAI, language: str, level: str, topic: str, count: int, previous: list[str], words: list[str] = ()) -> dict:
    """작업 스레드에서 부른다. previous 는 지금까지의 지문 글."""
    name = NAMES[language]
    for attempt in range(2):
        passage = check_passage(ai.ask([_system(language), {"role": "user", "content":
            f"주제: {topic}\n수준: {level}\n{name}로 이야기가 이어지는 독해 지문을 정확히 {count}문장으로 써라.\n"
            f"title: {name} 제목\nsentences: text는 {name} 한 문장, korean은 그 문장의 한국어 해석"
            + (f"\n가능하면 다음 단어를 자연스럽게 넣어라: {quote(', '.join(words))}" if words else "")
            + ("\n흔한 이야기를 피하고 구체적인 상황으로 써라." if attempt else "")}], _passage_schema(count), 1400), language, count)
        if similarity(" ".join(t for t, _ in passage["sentences"]), previous) < TOO_SIMILAR:
            break
    else:
        raise ExplainError("AI가 이전 지문과 비슷한 글만 만들어 버렸습니다. 다른 주제로 다시 시도해 주세요.")
    text = _numbered(passage["sentences"])
    drafts = check_questions(ai.ask([_system(language), {"role": "user", "content":
        f"<지문>\n{text}\n</지문>\n이 지문만 읽고 풀 수 있는 객관식 문제 {QUESTIONS}개를 만들어라.\n"
        f"question과 options 4개는 {name}, 정답은 하나뿐이어야 한다. '모두 맞다' 같은 보기는 쓰지 않는다.\nanswer: 정답 번호(1~4)\nevidence: 정답의 근거가 되는 문장 번호\n"
        "reason: 정답인 이유(한국어 한 문장)\nwrong: 나머지 보기가 틀린 이유(한국어 한두 문장). 보기는 번호가 아니라 내용으로 가리킨다"}], _QUESTION_SCHEMA, 1500),
        len(passage["sentences"]))
    return {**passage, "language": language, "level": level, "topic": topic, "model": ai.model,
            "questions": verify(ai, language, text, drafts), "drafts": len(drafts)}


def verify(ai: LocalAI, language: str, text: str, questions: list[dict]) -> list[dict]:
    """정답을 알려 주지 않고 다시 풀게 해 답이 같은 문제만 남긴다."""
    if not questions:
        return []
    listed = "\n".join(f"문제 {i}. {quote(q['question'])}\n" + "\n".join(f"  {n}) {quote(o)}" for n, o in enumerate(q["options"], 1))
                       for i, q in enumerate(questions, 1))
    answers = load_json(ai.ask([
        {"role": "system", "content": "너는 시험 문제를 검토하는 사람이다. 지문에 적힌 내용만으로 답을 고른다. 답이 없거나 둘 이상이면 0을 적는다."},
        {"role": "user", "content": f"<지문>\n{text}\n</지문>\n{listed}\nanswers: 문제 순서대로 정답 번호 {len(questions)}개"}],
        _ANSWER_SCHEMA, 100)).get("answers")
    if not isinstance(answers, list) or len(answers) != len(questions):
        return []
    return [q for q, a in zip(questions, answers) if type(a) is int and 1 <= a <= 4 and q["options"][a - 1] == q["answer"]]
