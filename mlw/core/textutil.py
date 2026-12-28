"""다국어 문자열 정규화, 언어 감지, 문장 분리. (외부 라이브러리 불필요)"""

from __future__ import annotations

import re
import unicodedata

CHOSEONG = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"

_KANA = re.compile(r"[\u3040-\u30ff]")
_HANGUL = re.compile(r"[\uac00-\ud7a3\u3131-\u318e]")
_HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_LATIN = re.compile(r"[A-Za-z]")


def kata_to_hira(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def normalize(text: str) -> str:
    """검색 키 정규화: 전각/반각 통일, 소문자, 가타카나→히라가나, 공백 정리."""
    text = unicodedata.normalize("NFKC", text).casefold().strip()
    return kata_to_hira(re.sub(r"\s+", " ", text))


def normalize_pinyin(text: str) -> str:
    """'xué xí', 'xue2 xi2', 'xuexi' → 'xuexi'. ü 와 v 는 같은 글자로 본다."""
    text = unicodedata.normalize("NFD", text.casefold())
    text = text.replace("u\u0308", "v").replace("u:", "v")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z]", "", text)


def choseong(text: str) -> str:
    """한글 음절을 초성으로 바꾼다. 한글이 아닌 글자와 공백은 버린다."""
    out = []
    for c in text:
        code = ord(c) - 0xAC00
        if 0 <= code < 11172:
            out.append(CHOSEONG[code // 588])
        elif c in CHOSEONG:
            out.append(c)
    return "".join(out)


def is_choseong_query(text: str) -> bool:
    compact = text.replace(" ", "")
    return bool(compact) and all(c in CHOSEONG for c in compact)


def detect_language(text: str) -> str | None:
    """ko/en/ja/zh 추정. 한자만 있으면 일본어일 수도 있으나 zh 로 추정한다."""
    kana = len(_KANA.findall(text))
    hangul = len(_HANGUL.findall(text))
    han = len(_HAN.findall(text))
    latin = len(_LATIN.findall(text))
    if hangul and hangul >= kana + han and hangul * 3 >= latin:
        return "ko"
    if kana:
        return "ja"
    if han:
        return "zh"
    if latin:
        return "en"
    return "ko" if hangul else None


_ABBREVIATIONS = {
    "mr.", "mrs.", "ms.", "dr.", "prof.", "st.", "vs.", "etc.", "e.g.", "i.e.", "a.m.", "p.m.", "no.",
    "inc.", "ltd.", "co.", "corp.", "jr.", "sr.", "u.s.", "u.k.",
}
_CLOSERS = "\"'”’」』）)】》"


def split_sentences(text: str) -> list[str]:
    """문장 분리. 닫는 따옴표·괄호는 앞 문장에 붙인다."""
    sentences: list[str] = []
    for line in text.splitlines():
        start = i = 0
        while i < len(line):
            c = line[i]
            end = i + 1
            if c in "。！？!?.…":
                while end < len(line) and line[end] in "。！？!?.…":
                    end += 1
                while end < len(line) and line[end] in _CLOSERS:
                    end += 1
                if _is_boundary(line, start, i, end):
                    if piece := line[start:end].strip():
                        sentences.append(piece)
                    start = end
            i = end
        if tail := line[start:].strip():
            sentences.append(tail)
    return sentences


def _is_boundary(line: str, start: int, i: int, end: int) -> bool:
    c = line[i]
    # 「行く！」と言った 처럼 인용문 뒤에 문장이 이어지는 경우
    if line[end - 1] in "」』" and end < len(line):
        return False
    if c in "。！？":
        return True
    if c == "…":
        return end >= len(line) or line[end].isspace()
    if end < len(line) and not line[end].isspace():
        return False  # 3.14, example.com
    if c == "." and end == i + 1:
        words = line[start:end].split()
        last = words[-1].lower().lstrip("\"'“‘(") if words else ""
        if last in _ABBREVIATIONS or re.fullmatch(r"[a-z]\.", last) and last != "i.":
            return end >= len(line)
    return True
