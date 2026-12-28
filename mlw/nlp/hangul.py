"""외국어 발음을 한글로 적은 참고 표기. 실제 소리와 다를 수 있다."""

from __future__ import annotations

import re
import unicodedata

_KANA = dict(zip(
    "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをがぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽぁぃぅぇぉゔ",
    "아이우에오카키쿠케코사시스세소타치츠테토나니누네노하히후헤호마미무메모야유요라리루레로와오가기구게고자지즈제조다지즈데도바비부베보파피푸페포아이우에오부"))
_SMALL = {"ゃ": 2, "ゅ": 17, "ょ": 12}  # ㅑ ㅠ ㅛ 의 중성 번호


def _with_final(char: str, final: int) -> str:
    code = ord(char) - 0xAC00
    return chr(0xAC00 + code + final) if 0 <= code < 11172 and code % 28 == 0 else ""


def kana(text: str) -> str:
    out: list[str] = []
    for c in text:
        if "ァ" <= c <= "ヶ":
            c = chr(ord(c) - 0x60)
        if c in _SMALL and out and 0 <= ord(out[-1]) - 0xAC00 < 11172:
            initial = (ord(out[-1]) - 0xAC00) // 588
            vowel = {2: 0, 17: 13, 12: 8}[_SMALL[c]] if initial in (12, 13, 14) else _SMALL[c]
            out[-1] = chr(0xAC00 + initial * 588 + vowel * 28)
        elif c == "ん" and out and (joined := _with_final(out[-1], 4)):
            out[-1] = joined
        elif c == "っ" and out and (joined := _with_final(out[-1], 19)):
            out[-1] = joined
        elif c == "ー":
            out.append("-")
        else:
            out.append({"ん": "응", "っ": ""}.get(c, _KANA.get(c, c)))
    return "".join(out)


_INITIAL = {"zh": "ㅈ", "ch": "ㅊ", "sh": "ㅅ", "b": "ㅂ", "p": "ㅍ", "m": "ㅁ", "f": "ㅍ", "d": "ㄷ", "t": "ㅌ", "n": "ㄴ",
            "l": "ㄹ", "g": "ㄱ", "k": "ㅋ", "h": "ㅎ", "j": "ㅈ", "q": "ㅊ", "x": "ㅅ", "r": "ㄹ", "z": "ㅉ", "c": "ㅊ",
            "s": "ㅆ", "": "ㅇ"}
_FINAL = {"a": "아", "o": "오", "e": "어", "ai": "아이", "ei": "에이", "ao": "아오", "ou": "어우", "an": "안", "en": "언",
          "ang": "앙", "eng": "엉", "er": "얼", "i": "이", "ia": "야", "ie": "예", "iao": "야오", "iu": "유", "ian": "옌",
          "in": "인", "iang": "양", "ing": "잉", "iong": "융", "u": "우", "ua": "와", "uo": "워", "uai": "와이", "ui": "우이",
          "uan": "완", "un": "운", "uang": "왕", "ong": "웅", "v": "위", "ve": "웨", "van": "위안", "vn": "윈"}
_WHOLE = {"yi": "이", "ya": "야", "ye": "예", "yao": "야오", "you": "유", "yan": "옌", "yin": "인", "yang": "양", "ying": "잉",
          "yong": "융", "yo": "요", "wu": "우", "wa": "와", "wo": "워", "wai": "와이", "wei": "웨이", "wan": "완", "wen": "원",
          "wang": "왕", "weng": "웡", "yu": "위", "yue": "웨", "yuan": "위안", "yun": "윈"}
_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_PLAIN = {2: 0, 7: 5, 12: 8, 17: 13}  # ㅈ·ㅉ·ㅊ 뒤의 ㅑㅖㅛㅠ → ㅏㅔㅗㅜ


def pinyin_syllable(syllable: str) -> str:
    """국립국어원 중국어 외래어 표기법에 따른 한글 (성조 없음)."""
    s = unicodedata.normalize("NFD", syllable.lower()).replace("u\u0308", "v")
    s = re.sub(r"[^a-z]", "", s)
    if s in _WHOLE:
        return _WHOLE[s]
    initial = next((i for i in ("zh", "ch", "sh") if s.startswith(i)), s[:1] if s[:1] in _INITIAL else "")
    final = s[len(initial):]
    if final == "i" and initial in ("zh", "ch", "sh", "r", "z", "c", "s"):
        return {"zh": "즈", "ch": "츠", "sh": "스", "r": "르", "z": "쯔", "c": "츠", "s": "쓰"}[initial]
    if initial in ("j", "q", "x") and final.startswith("u"):
        final = "v" + final[1:]
    hangul = _FINAL.get(final)
    if hangul is None:
        return syllable
    code = ord(hangul[0]) - 0xAC00
    vowel, tail = code % 588 // 28, code % 28
    cho = _CHO.index(_INITIAL[initial])
    if _INITIAL[initial] in "ㅈㅉㅊ":
        vowel = _PLAIN.get(vowel, vowel)
    return chr(0xAC00 + cho * 588 + vowel * 28 + tail) + hangul[1:]


def pinyin(text: str) -> str:
    return " ".join(pinyin_syllable(s) if re.search(r"[A-Za-z]", s) else s for s in text.split())
