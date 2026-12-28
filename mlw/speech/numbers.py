"""숫자를 읽는 말로 바꾼다."""

from __future__ import annotations

import re

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
         "eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}


def english(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return _ONES[n // 100] + " hundred" + (" " + english(n % 100) if n % 100 else "")
    for size, name in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand")):
        if n >= size:
            return f"{english(n // size)} {name}" + (" " + english(n % size) if n % size else "")
    return ""


def english_ordinal(n: int) -> str:
    head, _, last = english(n).rpartition(" ")
    last = _ORDINAL.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return f"{head} {last}".strip()


def english_year(n: int) -> str:
    if not 1100 <= n <= 2099 or 2000 <= n <= 2009:
        return english(n)
    high, low = divmod(n, 100)
    return f"{english(high)} " + ("hundred" if not low else "oh " + english(low) if low < 10 else english(low))


def english_text(text: str) -> str:
    """글 속의 숫자와 기호를 단어로."""
    def money(m):
        whole, cents = int(m[2].replace(",", "")), m[3]
        unit = {"$": "dollar", "£": "pound", "€": "euro"}[m[1]]
        if m[4]:  # $3 million
            return f"{_decimal(m[2], m[3])} {m[4]} {unit}s"
        out = f"{english(whole)} {unit}{'' if whole == 1 else 's'}"
        return out + (f" and {english(int(cents.ljust(2, '0')[:2]))} cents" if cents and int(cents) else "")

    def _decimal(whole: str, part: str | None) -> str:
        out = english(int(whole.replace(",", "")))
        return out + (" point " + " ".join(_ONES[int(c)] for c in part) if part else "")

    def clock(m):
        hour, minute = int(m[1]), int(m[2])
        return english(hour) + ("" if not minute else " oh " + english(minute) if minute < 10 else " " + english(minute))

    def plain(m):
        whole, part = m[1], m[2]
        if len(whole.replace(",", "")) > 15:
            return " ".join(_ONES[int(c)] for c in whole if c.isdigit())
        if part is None and re.fullmatch(r"1[1-9]\d\d|20\d\d", whole):
            return english_year(int(whole))
        return _decimal(whole, part)
    number = r"(\d{1,3}(?:,\d{3})+|\d+)"
    text = re.sub(r"([$£€])" + number + r"(?:\.(\d+))?(?: (thousand|million|billion|trillion))?", money, text)
    text = re.sub(r"\b(\d{1,2}):([0-5]\d)\b", clock, text)
    text = re.sub(number + r"(?:st|nd|rd|th)\b", lambda m: english_ordinal(int(m[1].replace(",", ""))), text)
    text = re.sub(number + r"(?:\.(\d+))?", plain, text)
    for symbol, word in (("%", " percent"), ("&", " and "), ("+", " plus "), ("=", " equals "), ("@", " at ")):
        text = text.replace(symbol, word)
    return re.sub(r" {2,}", " ", text)


# ---- 중국어와 일본어 -----------------------------------------------------
_HAN = "零一二三四五六七八九"


def han(n: int, chinese: bool) -> str:
    """12345 → 一万二千三百四十五. 일본어는 一百·一千 대신 百·千 을 쓴다."""
    if n == 0:
        return "零"
    groups, out, unit = [], "", 0
    while n:
        groups.append(n % 10000)
        n //= 10000
    for unit in range(len(groups) - 1, -1, -1):
        group, part, gap = groups[unit], "", False
        if not group:
            continue
        for size, name in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
            digit = group // size % 10
            if not digit:
                gap = gap or bool(part or out)
                continue
            if chinese and gap:
                part += "零"
            gap = False
            skip_one = digit == 1 and (name == "十" and not (part or out) if chinese else name)
            part += ("" if skip_one else _HAN[digit]) + name
        out += part + ("", "万", "亿" if chinese else "億", "兆")[unit]
    return out


def chinese_text(text: str) -> str:
    def digits(value: str) -> str:
        return "".join(_HAN[int(c)] for c in value)

    def number(m):
        whole = m[1].replace(",", "")
        out = digits(whole) if len(whole) > 16 or len(whole) > 1 and whole[0] == "0" else han(int(whole), True)
        return out + ("点" + digits(m[2]) if m[2] else "")
    pattern = r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?"
    text = re.sub(r"(\d{4})(?=年)", lambda m: digits(m[1]), text)
    text = re.sub(pattern + "%", lambda m: "百分之" + number(m), text)
    text = re.sub(r"(?<![\d.])2(?=[个位本张条件只杯瓶辆台家次天年点块份])", "两", text)
    return re.sub(pattern, number, text)


def japanese_text(text: str) -> str:
    def number(m):
        whole = m[1].replace(",", "")
        out = "".join(_HAN[int(c)] for c in whole) if len(whole) > 16 else han(int(whole), False)
        return out + ("点" + "".join(_HAN[int(c)] for c in m[2]) if m[2] else "")
    text = re.sub(r"(\d{1,2}):([0-5]\d)", lambda m: f"{int(m[1])}時" + (f"{int(m[2])}分" if int(m[2]) else ""), text)
    return re.sub(r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?", number, text).replace("%", "パーセント")


_KANA = ["ゼロ", "イチ", "ニ", "サン", "ヨン", "ゴ", "ロク", "ナナ", "ハチ", "キュウ"]


def kana(numeral: str) -> str:
    """한자 숫자를 가타카나로. 三百 → サンビャク"""
    if not re.search("[十百千万億兆]", numeral):
        return "".join(_KANA[_HAN.index(c)] for c in numeral)
    out, digit = "", 0
    for c in numeral:
        if c in _HAN:
            if digit:
                out += _KANA[digit]
            digit = _HAN.index(c)
            continue
        special = {(3, "百"): "サンビャク", (6, "百"): "ロッピャク", (8, "百"): "ハッピャク", (3, "千"): "サンゼン", (8, "千"): "ハッセン"}
        unit = {"十": "ジュウ", "百": "ヒャク", "千": "セン", "万": "マン", "億": "オク", "兆": "チョウ"}[c]
        out += special.get((digit, c)) or (_KANA[digit] if digit else "") + unit
        digit = 0
    return out + (_KANA[digit] if digit else "")


_SHORT = {"イチ": "イッ", "ロク": "ロッ", "ハチ": "ハッ", "ジュウ": "ジュッ", "ヒャク": "ヒャッ", "ビャク": "ビャッ", "ピャク": "ピャッ"}
_KEEP = {"月": {"ヨン": "シ", "ナナ": "シチ", "キュウ": "ク"}, "時": {"ヨン": "ヨ", "ナナ": "シチ", "キュウ": "ク"},
         "年": {"ヨン": "ヨ"}, "円": {"ヨン": "ヨ"}, "人": {"ヨン": "ヨ"}}


def counter(number: str, unit: str) -> tuple[str, str] | None:
    """숫자의 읽기와 뒤의 단위 → 바뀐 읽기. 규칙에 없는 단위이면 None"""
    if unit in _KEEP:
        for old, new in _KEEP[unit].items():
            if number.endswith(old):
                number = number[:-len(old)] + new
                break
        return number, {"月": "ガツ", "時": "ジ", "年": "ネン", "円": "エン", "人": "ニン"}[unit]
    sounds = {"本": ("ホン", "ポン", "ボン"), "杯": ("ハイ", "パイ", "バイ"), "匹": ("ヒキ", "ピキ", "ビキ"), "分": ("フン", "プン", "プン"),
              "階": ("カイ", "カイ", "ガイ"), "回": ("カイ", "カイ", "カイ"), "個": ("コ", "コ", "コ"), "冊": ("サツ", "サツ", "サツ"),
              "歳": ("サイ", "サイ", "サイ"), "才": ("サイ", "サイ", "サイ"), "週間": ("シュウカン",) * 3, "着": ("チャク",) * 3}
    if unit not in sounds:
        return None
    plain, short, three = sounds[unit]
    for old, new in _SHORT.items():
        if number.endswith(old) and not (old == "ロク" and unit in ("冊", "歳", "才", "週間", "着")):
            return number[:-len(old)] + new, short
    if number.endswith("サン") or unit == "分" and number.endswith("ヨン"):
        return number, three
    return number, plain
