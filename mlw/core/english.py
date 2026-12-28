"""영어 규칙 변화형의 원형 후보. 불규칙형은 사전 파일에 들어 있다."""

from __future__ import annotations


def base_forms(word: str) -> list[str]:
    """가능성이 높은 순서의 원형 후보. 실제 단어인지는 호출한 쪽에서 사전으로 확인한다."""
    out: list[str] = []

    def add(stem: str, *endings: str) -> None:
        if len(stem) >= 2:
            out.extend(stem + e for e in endings)

    if word.endswith("ies"):
        add(word[:-3], "y", "ie")
    if word.endswith("ied"):
        add(word[:-3], "y", "ie")
    if word.endswith("es"):
        add(word[:-1], "")
        add(word[:-2], "")
    elif word.endswith("s") and not word.endswith("ss"):
        add(word[:-1], "")
    for suffix in ("ing", "ed", "est", "er"):
        if word.endswith(suffix):
            stem = word[: -len(suffix)]
            if len(stem) > 2 and stem[-1] == stem[-2] and stem[-1] not in "aeiou":
                if stem[-1] in "ls":  # called → call, controlled → control
                    add(stem, "")
                add(stem[:-1], "")
            if suffix in ("est", "er") and stem.endswith("i"):
                add(stem[:-1], "y")
            add(stem, "", "e")
    if word.endswith("ying"):
        add(word[:-4] + "ie", "")
    return list(dict.fromkeys(out))
