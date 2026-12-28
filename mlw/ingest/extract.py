"""파일 형식별 텍스트 추출.

원본은 읽기만 한다. 부분(쪽, 슬라이드, 시트) 단위로 내보내 중단한 곳부터 다시 할 수 있다.
"""

from __future__ import annotations

import posixpath
import re
import struct
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from ..speech.decode import SUFFIXES as AUDIO

KINDS = {
    ".txt": "txt", ".md": "md", ".markdown": "md", ".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx", ".pptx": "pptx",
    ".hwp": "hwp", ".hwpx": "hwpx", ".jpg": "image", ".jpeg": "image", ".png": "image", ".bmp": "image",
    ".webp": "image", ".tif": "image", ".tiff": "image", **dict.fromkeys(AUDIO, "audio"),
}
KIND_NAMES = {"txt": "텍스트", "md": "Markdown", "pdf": "PDF", "docx": "Word", "xlsx": "Excel", "pptx": "PowerPoint",
              "hwp": "한글", "hwpx": "한글", "image": "그림", "audio": "음성·동영상"}
OLD_FORMATS = {".doc": "docx", ".xls": "xlsx", ".ppt": "pptx"}
MAX_FILE = 500 * 1024**2
MAX_UNPACKED = 200 * 1024**2  # 압축을 풀면 커지는 악성 파일을 막는다
MAX_PIXELS = 80_000_000
PART_CHARS = 3000


class ExtractError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 안내. 파일 내용은 넣지 않는다."""


@dataclass
class Part:
    position: int
    total: int
    label: str
    text: str
    method: str = "text"  # text: 파일에 들어 있던 글, ocr: 그림에서 인식한 글, speech: 소리에서 인식한 글
    segments: tuple = ()  # 음성: (시작 초, 끝 초, 글)


def kind_of(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in OLD_FORMATS:
        raise ExtractError(f"옛 형식({suffix})은 읽을 수 없습니다. {OLD_FORMATS[suffix]} 형식으로 다시 저장해 주세요.")
    if suffix not in KINDS:
        raise ExtractError("지원하지 않는 파일 형식입니다.")
    return KINDS[suffix]


def parts(path: Path, kind: str, ocr=None, start: int = 0, cancelled=lambda: False) -> Iterator[Part]:
    """start 번째 부분부터 차례로 내보낸다. ocr(PIL 그림) → 글"""
    try:
        if kind == "pdf":
            yield from _pdf(path, ocr, start)
            return
        if kind == "image":
            yield from _images(path, ocr, start)
            return
        if kind == "audio":
            yield from _speech(path, start, cancelled)
            return
        reader = {"txt": _plain, "md": _plain, "docx": _docx, "xlsx": _xlsx, "pptx": _pptx, "hwpx": _hwpx, "hwp": _hwp}[kind]
        items = [(label, text) for label, text in reader(path) if text.strip()]
        for i, (label, text) in enumerate(items):
            if i >= start:
                yield Part(i, len(items), label, text)
    except ExtractError:
        raise
    except MemoryError:
        raise ExtractError("메모리가 부족해 파일을 읽지 못했습니다.") from None
    except (OSError, ValueError, KeyError, IndexError, struct.error, zlib.error, zipfile.BadZipFile, EOFError,
            NotImplementedError, RuntimeError, ElementTree.ParseError):
        raise ExtractError("파일이 손상되었거나 암호가 걸려 있어 읽을 수 없습니다.") from None


# ---- 공통 --------------------------------------------------------------
def split_long(text: str) -> list[tuple[str, str]]:
    """긴 글을 문단 경계에서 나눈다."""
    chunks, current, size = [], [], 0
    for line in text.splitlines():
        for piece in [line[i:i + PART_CHARS] for i in range(0, len(line), PART_CHARS)] or [""]:
            if size + len(piece) > PART_CHARS and current:
                chunks.append("\n".join(current))
                current, size = [], 0
            current.append(piece)
            size += len(piece) + 1
    chunks.append("\n".join(current))
    chunks = [c.strip("\n") for c in chunks if c.strip()]
    return [(f"{i}부분", c) for i, c in enumerate(chunks, 1)]


def unwrap(text: str) -> str:
    """PDF·그림의 줄바꿈 때문에 끊어진 문장을 잇는다."""
    lines = [x.strip() for x in text.replace("\r\n", "\n").replace("\r", "\n").replace("\ufffe", "-").split("\n")]
    longest = max((len(x) for x in lines), default=0)
    out: list[str] = []
    joining = False
    for line in lines:
        if not line:
            joining = False
            out.append("")
            continue
        if joining and not re.match(r"[-•·○●■□▶*※①-⑳]|\(?\d{1,3}[.)]\s", line):
            before = out[-1]
            if re.search(r"[A-Za-z]-$", before) and line[0].islower():
                out[-1] = before[:-1] + line
            elif re.search(r"[\u3040-\u30ff\u3400-\u9fff、，]$", before) and re.match(r"[\u3040-\u30ff\u3400-\u9fff]", line):
                out[-1] = before + line
            else:
                out[-1] = f"{before} {line}"
        else:
            out.append(line)
        joining = len(line) > max(12, longest * 0.6) and not re.search(r"[.!?。！？:：][\"'”’」』）)]*$", line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def decode(data: bytes) -> str:
    """글자 코드를 추정한다. UTF-8 이 아니면 결과가 가장 자연스러운 것을 고른다."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    best, best_score = "", None
    for encoding in ("cp949", "cp932", "gb18030", "big5"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        wide = [c for c in text if ord(c) > 0x7F]
        hangul = [c for c in wide if "가" <= c <= "힣"]
        # 다른 언어를 cp949 로 잘못 읽으면 실제로 거의 쓰지 않는 음절(KS X 1001 밖)이 나온다
        odd = sum(len(c.encode("euc_kr", "ignore")) != 2 for c in hangul)
        common = len(hangul) - odd + sum("ぁ" <= c <= "ん" or c in "、。，！？的是不了我一在有他这這我們们学學" for c in wide)
        rare = odd + sum("\uff61" <= c <= "\uff9f" or "\ue000" <= c <= "\uf8ff" for c in wide)
        score = (common - 2 * rare) / max(1, len(wide))
        if best_score is None or score > best_score + 1e-9:
            best, best_score = text, score
    if best_score is None:
        raise ExtractError("글자 코드를 알 수 없는 파일입니다. 메모장에서 UTF-8로 다시 저장해 주세요.")
    return best


def _plain(path: Path) -> list[tuple[str, str]]:
    data = path.read_bytes()
    if b"\0" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ExtractError("텍스트 파일이 아닙니다.")
    return split_long(decode(data))


# ---- 압축된 XML 문서 ----------------------------------------------------
class _Package:
    def __init__(self, path: Path):
        self.zip = zipfile.ZipFile(path)
        self.names = self.zip.namelist()
        self.left = MAX_UNPACKED

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.zip.close()

    def xml(self, name: str) -> ElementTree.Element:
        with self.zip.open(name) as f:
            data = f.read(self.left + 1)
        self.left -= len(data)
        if self.left < 0:
            raise ExtractError("압축을 풀면 너무 커지는 파일이라 읽지 않았습니다.")
        if b"<!DOCTYPE" in data[:2000] or b"<!ENTITY" in data:
            raise ExtractError("안전하지 않은 내용이 있어 읽지 않았습니다.")
        return ElementTree.fromstring(data)

    def numbered(self, pattern: str) -> list[str]:
        found = [(int(m[1]), n) for n in self.names if (m := re.fullmatch(pattern, n))]
        return [n for _, n in sorted(found)]


def _tag(element) -> str:
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else ""


def _paragraphs(root, skip=frozenset()) -> list[str]:
    """p 요소마다 한 줄. 표 안의 문단도 나온 순서대로 넣는다."""
    lines: list[list[str]] = []

    def walk(node, line):
        name = _tag(node)
        if name in skip:
            return
        if name == "p":
            line = []
            lines.append(line)
        elif line is not None:
            if name == "t":
                line.append(node.text or "")
                for child in node:  # hwpx 는 글 중간에 태그가 들어간다
                    if _tag(child) in ("lineBreak", "tab", "nbSpace", "fwSpace"):
                        line.append("\n" if _tag(child) == "lineBreak" else " ")
                    line.append(child.tail or "")
                return
            if name == "tab":
                line.append("\t")
            elif name in ("br", "cr"):
                line.append("\n")
        for child in node:
            walk(child, line)

    walk(root, None)
    return ["".join(x) for x in lines]


def _docx(path: Path) -> list[tuple[str, str]]:
    with _Package(path) as z:
        # rt: 후리가나, delText: 변경 추적에서 지운 글, Fallback: 같은 글상자의 중복
        lines = _paragraphs(z.xml("word/document.xml"), {"rt", "delText", "Fallback", "instrText"})
        for name in ("word/footnotes.xml", "word/endnotes.xml"):
            if name in z.names:
                lines += _paragraphs(z.xml(name), {"rt", "delText", "Fallback", "instrText"})
    return split_long("\n".join(lines))


def _pptx(path: Path) -> list[tuple[str, str]]:
    with _Package(path) as z:
        return [(f"슬라이드 {i}", "\n".join(filter(str.strip, _paragraphs(z.xml(n), {"Fallback"}))))
                for i, n in enumerate(z.numbered(r"ppt/slides/slide(\d+)\.xml"), 1)]


def _hwpx(path: Path) -> list[tuple[str, str]]:
    with _Package(path) as z:
        lines = []
        for name in z.numbered(r"Contents/section(\d+)\.xml"):
            lines += _paragraphs(z.xml(name))
    return split_long("\n".join(lines))


def _xlsx(path: Path) -> list[tuple[str, str]]:
    def string(node) -> str:
        return "".join(t.text or "" for r in node for t in ([r] if _tag(r) == "t" else r if _tag(r) == "r" else [])
                       if _tag(t) == "t")

    out = []
    with _Package(path) as z:
        shared = [string(si) for si in z.xml("xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in z.names else []
        targets = {r.get("Id"): r.get("Target", "") for r in z.xml("xl/_rels/workbook.xml.rels")}
        sheets = [s for s in z.xml("xl/workbook.xml").iter() if _tag(s) == "sheet"]
        for sheet in sheets:
            relation = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), "")
            target = targets.get(relation, "")
            name = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
            if name not in z.names:
                continue
            rows = []
            for row in (r for r in z.xml(name).iter() if _tag(r) == "row"):
                cells = []
                for c in row:
                    value = next((v.text or "" for v in c if _tag(v) == "v"), "")
                    if c.get("t") == "s" and value:
                        value = shared[int(value)]
                    elif c.get("t") == "inlineStr":
                        value = "".join(string(v) for v in c if _tag(v) == "is")
                    if value.strip():
                        cells.append(value)
                if cells:
                    rows.append("\t".join(cells))
            title = sheet.get("name", "")
            pieces = split_long("\n".join(rows))
            out += [(title if len(pieces) == 1 else f"{title} {label}", text) for label, text in pieces]
    return out


# ---- 한글(HWP 5) ---------------------------------------------------------
def _hwp(path: Path) -> list[tuple[str, str]]:
    import olefile
    if not olefile.isOleFile(str(path)):
        raise ExtractError("한글 5.0 이후 형식이 아닙니다. 한글에서 hwpx로 다시 저장해 주세요.")
    with olefile.OleFileIO(str(path)) as ole:
        header = ole.openstream("FileHeader").read()
        if not header.startswith(b"HWP Document File"):
            raise ExtractError("한글 문서가 아닙니다.")
        flags = struct.unpack_from("<I", header, 36)[0]
        if flags & 2:
            raise ExtractError("암호가 걸린 한글 문서입니다. 암호를 풀고 다시 등록해 주세요.")
        if flags & 4:
            raise ExtractError("배포용 한글 문서는 읽을 수 없습니다. PDF로 저장해 등록해 주세요.")
        sections = sorted((x for x in ole.listdir() if x[0] == "BodyText" and re.fullmatch(r"Section\d+", x[-1])),
                          key=lambda x: int(x[-1][7:]))
        lines, left = [], MAX_UNPACKED
        for section in sections:
            data = ole.openstream(section).read()
            if flags & 1:
                data = zlib.decompressobj(-15).decompress(data, left)
            left -= len(data)
            if left <= 0:
                raise ExtractError("압축을 풀면 너무 커지는 파일이라 읽지 않았습니다.")
            lines += _hwp_lines(data)
    return split_long("\n".join(lines))


def _hwp_lines(data: bytes) -> list[str]:
    lines, at = [], 0
    while at + 4 <= len(data):
        head = struct.unpack_from("<I", data, at)[0]
        at += 4
        size = head >> 20
        if size == 0xFFF:
            size = struct.unpack_from("<I", data, at)[0]
            at += 4
        if head & 0x3FF == 67:  # HWPTAG_PARA_TEXT
            lines.append(_hwp_text(data[at:at + size]))
        at += size
    return lines


def _hwp_text(data: bytes) -> str:
    out, i, units = [], 0, len(data) // 2
    while i < units:
        code = data[2 * i] | data[2 * i + 1] << 8
        if code >= 32:
            j = i
            while j < units and (data[2 * j] | data[2 * j + 1] << 8) >= 32:
                j += 1
            out.append(data[2 * i:2 * j].decode("utf-16-le", "replace"))
            i = j
        elif code in (0, 10, 13) or 24 <= code <= 31:
            out.append({10: "\n", 24: "-", 30: " ", 31: " "}.get(code, ""))
            i += 1
        else:  # 표·그림 등은 8글자 자리를 차지한다
            out.append("\t" if code == 9 else "")
            i += 8
    return "".join(out).rstrip()


# ---- PDF 와 그림 ---------------------------------------------------------
def _pdf(path: Path, ocr, start: int) -> Iterator[Part]:
    import pypdfium2 as pdfium
    try:
        document = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        raise ExtractError("암호가 걸린 PDF입니다. 암호를 풀고 다시 등록해 주세요." if "assword" in str(exc)
                           else "PDF 파일이 손상되어 읽을 수 없습니다.") from None
    try:
        total = len(document)
        for i in range(start, total):
            page = document[i]
            try:
                text_page = page.get_textpage()
                text = text_page.get_text_bounded()
                text_page.close()
                method = "text"
                if ocr and len(re.findall(r"\w", text)) < 10:  # 글이 없는 쪽은 스캔한 그림으로 본다
                    width, height = page.get_size()
                    scale = min(200 / 72, 3000 / max(width, height, 1))
                    recognized = ocr(page.render(scale=scale).to_pil())
                    if len(recognized) > len(text.strip()):
                        text, method = recognized, "ocr"
            finally:
                page.close()
            yield Part(i, total, f"{i + 1}쪽", unwrap(text), method)
    finally:
        document.close()


def _images(path: Path, ocr, start: int) -> Iterator[Part]:
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        image = Image.open(path)
    except UnidentifiedImageError:
        raise ExtractError("그림 파일이 손상되어 읽을 수 없습니다.") from None
    except Image.DecompressionBombError:
        raise ExtractError("그림이 너무 큽니다.") from None
    with image:
        total = min(getattr(image, "n_frames", 1), 500)
        for i in range(start, total):
            image.seek(i)
            if image.width * image.height > MAX_PIXELS:
                raise ExtractError("그림이 너무 큽니다.")
            frame = ImageOps.exif_transpose(image).convert("RGBA")
            frame.thumbnail((3000, 3000))
            page = Image.new("RGB", frame.size, "white")  # 투명한 바탕을 흰색으로
            page.paste(frame, mask=frame.getchannel("A"))
            yield Part(i, total, f"{i + 1}쪽" if total > 1 else "그림", unwrap(ocr(page)), "ocr")


# ---- 음성과 동영상 --------------------------------------------------------
BLOCK = 300  # 초. 이만큼씩 끊어 저장하므로 중간에 꺼도 이어서 할 수 있다


def cuts(audio, rate: int) -> list[int]:
    """약 5분마다 나누되, 앞뒤 5초 안에서 가장 조용한 곳을 고른다."""
    import numpy as np
    out, step = [0], rate // 5
    for middle in range(BLOCK * rate, len(audio) - 30 * rate, BLOCK * rate):
        area = np.abs(audio[middle - 5 * rate:middle + 5 * rate].astype(np.int32))
        loud = area[:len(area) // step * step].reshape(-1, step).mean(axis=1)
        out.append(middle - 5 * rate + int(loud.argmin()) * step + step // 2)
    return [*out, len(audio)]


def clock(seconds: float) -> str:
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes // 60}:{minutes % 60:02}:{rest:02}" if minutes >= 60 else f"{minutes}:{rest:02}"


def _speech(path: Path, start: int, cancelled) -> Iterator[Part]:
    from ..core.lowmemory import LowMemory
    from ..speech import decode, recognize
    from ..speech.sound import SoundError
    if not recognize.available():
        raise ExtractError("음성 인식 파일이 없어 소리를 글로 바꿀 수 없습니다.")
    try:
        audio = decode.read(path, cancelled)
        edges = cuts(audio, decode.RATE)
        for i in range(start, len(edges) - 1):
            _, found = recognize.transcribe(audio[edges[i]:edges[i + 1]], cancelled=cancelled)
            offset = edges[i] / decode.RATE
            rows = tuple((round(s.start + offset, 2), round(s.end + offset, 2), s.text.replace("\n", " ")) for s in found)
            yield Part(i, len(edges) - 1, f"{clock(offset)}~{clock(edges[i + 1] / decode.RATE)}", "\n".join(x[2] for x in rows), "speech", rows)
    except InterruptedError:
        return
    except SoundError as exc:
        raise ExtractError(str(exc)) from None
    except LowMemory:
        raise ExtractError("메모리가 부족해 음성 인식을 시작하지 않았습니다. 다른 프로그램을 끄고 [다시 시도]를 눌러 주세요.") from None
