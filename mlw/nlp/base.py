from __future__ import annotations

from dataclasses import dataclass, field

# 문장 성분 부호 → 화면 이름
ROLES = {
    "S": "주어", "T": "주제", "V": "동사·서술어", "O": "목적어", "C": "보어", "M": "수식어", "A": "관형어",
    "D": "부사어", "K": "접속 표현", "I": "독립·삽입", "": "",
}


@dataclass
class Token:
    surface: str
    lemma: str = ""
    reading: str = ""  # 일본어 히라가나, 중국어 병음, 영어 발음기호(기본형 기준)
    pos: str = ""
    meaning: str = ""
    note: str = ""  # 활용·성조 변화 등
    level: str = ""
    entry_id: int | None = None
    is_word: bool = True  # 문장부호가 아니면 True
    ruby: list[tuple[str, str]] = field(default_factory=list)  # 일본어: [(글자, 읽기)]
    space_after: bool = False


@dataclass
class Point:
    """규칙으로 찾은 문법 요소."""
    name: str
    text: str
    explanation: str


@dataclass
class Analysis:
    language: str
    text: str
    tokens: list[Token] = field(default_factory=list)
    chunks: list[tuple[str, str]] = field(default_factory=list)  # (글자, 성분 부호)
    grammar: list[Point] = field(default_factory=list)
    expressions: list[tuple[str, int, str]] = field(default_factory=list)  # (표현, 표제어 번호, 뜻)
    compounds: list = field(default_factory=list)  # 중국어: 사전에 없는 말을 앞말과 뒷말로 푼 것 (compound.Compound)
    clauses: list[tuple[str, str]] = field(default_factory=list)  # (종류, 글자)
    traditional: str = ""
    simplified: str = ""
    limits: str = ""  # 이 분석의 한계를 사용자에게 알리는 말

    def add(self, name: str, text: str, explanation: str) -> None:
        if all((p.name, p.text) != (name, text) for p in self.grammar):
            self.grammar.append(Point(name, text, explanation))


def merge(pairs) -> list[tuple[str, str]]:
    """이웃한 같은 성분을 합친다."""
    out: list[list[str]] = []
    for text, role in pairs:
        if out and out[-1][1] == role:
            out[-1][0] += text
        else:
            out.append([text, role])
    return [(t.strip(), r) for t, r in out if t.strip()]
