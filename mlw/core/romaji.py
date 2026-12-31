"""알파벳으로 쓴 일본어 발음(로마자)을 히라가나로 바꾼다. (외부 라이브러리 불필요)

헵번식(shi, tsu, fu)과 자판 입력식(si, tu, hu)을 모두 받는다. 'tokyo', 'ramen'처럼 긴 소리를 빼고 쓴
단어는 とうきょう, らーめん 같은 후보를 만들고, 실제로 사전에 있는지는 검색이 확인한다.
"""

from __future__ import annotations

import itertools
import re

MAX_LENGTH = 40
MAX_GUESSES = 300

_ROWS = {
    "": "あいうえお", "k": "かきくけこ", "g": "がぎぐげご", "s": "さしすせそ", "z": "ざじずぜぞ", "t": "たちつてと",
    "d": "だぢづでど", "n": "なにぬねの", "h": "はひふへほ", "b": "ばびぶべぼ", "p": "ぱぴぷぺぽ", "m": "まみむめも",
    "r": "らりるれろ",
}
_GLIDES = {"ky": "き", "gy": "ぎ", "sy": "し", "sh": "し", "zy": "じ", "jy": "じ", "j": "じ", "ty": "ち", "ch": "ち",
           "cy": "ち", "dy": "ぢ", "ny": "に", "hy": "ひ", "by": "び", "py": "ぴ", "my": "み", "ry": "り"}


def _table() -> dict[str, str]:
    table = {c + v: kana for c, row in _ROWS.items() for v, kana in zip("aiueo", row)}
    for c, kana in _GLIDES.items():
        table.update({c + "a": kana + "ゃ", c + "u": kana + "ゅ", c + "o": kana + "ょ", c + "e": kana + "ぇ"})
    table.update(shi="し", chi="ち", ji="じ", tsu="つ", fu="ふ", ya="や", yu="ゆ", yo="よ", wa="わ", wo="を",
                 fa="ふぁ", fi="ふぃ", fe="ふぇ", fo="ふぉ", wi="うぃ", we="うぇ", va="ゔぁ", vi="ゔぃ", vu="ゔ",
                 ve="ゔぇ", vo="ゔぉ", tsa="つぁ", tse="つぇ", tso="つぉ", thi="てぃ", dhi="でぃ")
    return table


_TABLE = _table()
_OTHER = {"ti": "てぃ", "di": "でぃ", "ji": "ぢ", "zu": "づ", "du": "どぅ", "tu": "とぅ"}  # 같은 철자의 다른 글자
_LONG = {"a": "あー", "i": "いー", "u": "うー", "e": "いー", "o": "うおー"}  # 줄여 쓴 긴 소리로 볼 수 있는 글자
_MACRON = str.maketrans({"â": "ā", "î": "ī", "û": "ū", "ê": "ē", "ô": "ō", "’": "'", "‘": "'"})


def _units(text: str) -> list[list[str]] | None:
    """소리마다 가능한 글자들. 첫 번째가 쓴 그대로의 글자이다. 일본어 발음으로 읽을 수 없으면 None."""
    text = text.casefold().translate(_MACRON)
    for long, spelled in (("ā", "aa"), ("ī", "ii"), ("ū", "uu"), ("ē", "ei"), ("ō", "ou")):
        text = text.replace(long, spelled)
    units: list[list[str]] = []
    i = 0
    vowel = ""  # 바로 앞 소리의 모음
    while i < len(text):
        c, rest = text[i], text[i + 1:i + 2]
        if c == " ":
            i, vowel = i + 1, ""
            continue
        if c == "-" and units:
            units.append(["ー"])
            i, vowel = i + 1, ""
            continue
        if c == "n" and (rest in ("", "'", " ", "-") or rest not in "aiueoy"):
            units.append(["ん"])
            # nn 은 뒤에 모음이 있으면 ん+な행(onna), 없으면 ん 하나(honn)로 쓴 것이다
            double = rest == "n" and (text[i + 2:i + 3] == "" or text[i + 2:i + 3] not in "aiueoy")
            i, vowel = i + (2 if rest == "'" or double else 1), ""
            continue
        if c == "m" and rest and rest in "bpm":  # shimbun
            units.append(["ん"])
            i, vowel = i + 1, ""
            continue
        if c not in "aiueon" and (rest == c or text[i:i + 3] == "tch"):
            units.append(["っ"])
            i, vowel = i + 1, ""
            continue
        for size in (3, 2, 1):
            piece = text[i:i + size]
            if len(piece) == size and piece in _TABLE:
                break
        else:
            return None
        options = [_TABLE[piece]]
        if piece in _OTHER:
            options.append(_OTHER[piece])
        if size == 1 and (piece == vowel or vowel + piece in ("ou", "ei")):
            options.append("ー")  # koohii
            if piece != vowel:  # Ōsaka → おおさか, onēsan → おねえさん
                options.append(_TABLE[vowel])
            following = ""
        else:
            following = piece[-1]
            after = text[i + size:i + size + 1]
            if not after or after not in (following, "-") and following + after not in ("ou", "ei"):
                options += [options[0] + long for long in _LONG[following]]
        units.append(options)
        i, vowel = i + size, following
    return units or None


def readings(text: str) -> list[str]:
    """히라가나 읽기 후보. 첫 번째는 쓴 그대로이고 나머지는 고친 곳이 적은 순서의 추측이다. 바꿀 수 없으면 빈 목록."""
    text = text.strip()
    if not text or len(text) > MAX_LENGTH or not re.fullmatch(r"[A-Za-zāīūēōâîûêôĀĪŪĒŌÂÎÛÊÔ'’‘ \-]+", text):
        return []
    units = _units(text)
    if units is None:
        return []
    direct = [u[0] for u in units]
    found = dict.fromkeys(["".join(direct)])
    if direct[-1] == "わ" and len(direct) > 2:  # konnichiwa → こんにちは
        found["".join(direct[:-1]) + "は"] = None
    places = [i for i, u in enumerate(units) if len(u) > 1]
    for changes in (1, 2, 3):
        for chosen in itertools.combinations(places, changes):
            for options in itertools.product(*(units[i][1:] for i in chosen)):
                if len(found) >= MAX_GUESSES:
                    return list(found)
                guess = direct.copy()
                for i, option in zip(chosen, options):
                    guess[i] = option
                found["".join(guess)] = None
    return list(found)
