"""Wiki 문서의 제목·링크·머리말·비교 (데이터베이스와 화면에 의존하지 않는다)."""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
from html import escape

CATEGORIES = {"vocabulary": "단어", "hanja": "한자", "grammar": "문법", "reading": "독해·자료", "english": "영어",
              "japanese": "일본어", "chinese": "중국어", "knowledge": "일반 지식"}
AUTHORS = {"user": "직접 쓰거나 고침", "auto": "사전·자료로 자동 작성", "ai": "AI 생성"}
# 표 안에서는 Obsidian 처럼 [[문서\\|보일 이름]] 으로 쓴다
_LINK = re.compile(r"\[\[([^\[\]|#\n\\]+)(#[^\[\]|\n\\]*)?(?:(\\?\|)([^\[\]\n]+))?\]\]")
_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)


def clean_title(title: str) -> str:
    """Obsidian 파일 이름과 링크에 쓸 수 있는 제목."""
    title = unicodedata.normalize("NFC", re.sub(r"[\x00-\x1f]", " ", title))
    title = title.translate(str.maketrans({"/": "／", "\\": "＼", ":": "：", "*": "＊", "?": "？", '"': "”", "<": "＜",
                                           ">": "＞", "|": "｜", "#": "＃", "^": "＾", "[": "［", "]": "］"}))
    title = re.sub(r"\s+", " ", title).strip(" .")[:120].strip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", title):  # Windows 예약 이름
        title += "_"
    return title


def title_key(title: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", title)).strip().casefold()


def links(body: str) -> list[str]:
    """[[문서]] 링크의 대상. 코드 안의 것은 뺀다."""
    found: dict[str, str] = {}
    for m in _LINK.finditer(_CODE.sub("", body)):
        if target := m[1].strip():
            found.setdefault(title_key(target), target)
    return list(found.values())


def rename_links(body: str, old: str, new: str) -> str:
    key = title_key(old)
    return _LINK.sub(lambda m: f"[[{new}{m[2] or ''}{m[3] + m[4] if m[4] else ''}]]" if title_key(m[1]) == key else m[0], body)


def to_markdown_links(body: str) -> str:
    """화면 표시용으로 [[문서]] 를 보통 링크로 바꾼다."""
    from urllib.parse import quote

    def link(m) -> str:
        shown = re.sub(r"([\\\[\]*_`<>])", r"\\\1", (m[4] or m[1]).strip())
        return f"[{shown}](wiki:{quote(m[1].strip(), safe='')})"
    out, last = [], 0
    for code in _CODE.finditer(body):
        out += [_LINK.sub(link, body[last:code.start()]), code[0]]
        last = code.end()
    return "".join([*out, _LINK.sub(link, body[last:])])


def plain(body: str) -> str:
    """검색·의미 비교용 글."""
    body = _LINK.sub(lambda m: m[4] or m[1], body)
    return re.sub(r"[ \t]+", " ", re.sub(r"[#>*_`|]|^-{3,}$|^\s*-\s", " ", body, flags=re.M)).strip()


def grams(text: str) -> set[str]:
    """겹침을 재는 단위. 한글·한자·가나는 두 글자, 알파벳은 단어와 이어진 두 단어.

    영어를 두 글자씩 자르면 서로 다른 글도 절반 넘게 겹친다.
    """
    text = text.casefold()
    words = re.findall(r"[a-zà-ɏ0-9'’]+", text)
    out = {*(w for w in words if len(w) > 3), *(f"{a} {b}" for a, b in zip(words, words[1:]))}
    for run in re.findall(r"[^\W_]+", re.sub(r"[a-zà-ɏ0-9'’]+", " ", text)):
        out.update(run[i:i + 2] for i in range(len(run) - 1))
    return out


def overlap(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def diff_html(old: str, new: str, added: str, removed: str) -> str:
    """바뀐 줄만 앞뒤 두 줄과 함께. 색만으로 구분하지 않도록 +, - 를 붙인다."""
    rows = []
    for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=2):
        if line.startswith(("---", "+++")):
            continue
        if line.startswith("@@"):
            rows.append("<p>⋯</p>")
            continue
        color = {"+": added, "-": removed}.get(line[0], "")
        style = f' style="background-color:{color};"' if color else ""
        rows.append(f"<div><span{style}>{escape(line)}</span></div>")
    return "".join(rows) or "<p>바뀐 내용이 없습니다.</p>"


# ---- Obsidian 머리말 -----------------------------------------------------
def with_header(fields: dict, body: str) -> str:
    """값을 JSON 표기로 쓴다. JSON 문자열과 목록은 YAML 로도 올바르다."""
    lines = [f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fields.items()]
    return "---\n" + "\n".join(lines) + "\n---\n\n" + body.strip() + "\n"


def split_header(text: str) -> tuple[dict, str]:
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    m = re.match(r"---\n(.*?)\n---\n?", text, re.S)
    if not m:
        return {}, text.strip()
    fields: dict = {}
    current = None
    for line in m[1].split("\n"):
        if item := re.match(r"\s*-\s+(.*)", line):  # Obsidian 이 목록을 여러 줄로 바꿔 쓴 경우
            if isinstance(fields.get(current), list):
                fields[current].append(item[1].strip().strip("\"'"))
            continue
        key, colon, value = line.partition(":")
        if not colon:
            continue
        current, value = key.strip(), value.strip()
        try:
            fields[current] = json.loads(value) if value else []
        except ValueError:
            fields[current] = value.strip("\"'")
    return fields, text[m.end():].strip()
