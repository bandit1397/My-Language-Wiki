import zipfile
from pathlib import Path

import make_files as make
import pytest
from PIL import Image, ImageDraw, ImageFont

from mlw.core import hardware
from mlw.db.database import Database
from mlw.ingest import digest, extract, ocr
from mlw.ingest.extract import ExtractError, kind_of, parts


def read(path, reader=None, start=0):
    return list(parts(path, kind_of(path), reader, start))


def body(path):
    return "\n".join(p.text for p in read(path))


@pytest.mark.parametrize("text,encoding", [
    ("안녕하세요. 반갑습니다.", "cp949"), ("こんにちは。元気ですか。", "cp932"), ("你好，我们是学生，他在这里。", "gb18030"),
    ("안녕 hello 你好", "utf-8"), ("안녕 hello", "utf-8-sig"), ("안녕 hello", "utf-16"),
])
def test_text_encodings(tmp_path, text, encoding):
    (tmp_path / "a.txt").write_bytes(text.encode(encoding))
    assert body(tmp_path / "a.txt") == text


def test_binary_renamed_to_txt(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"MZ\0\0\x90")
    with pytest.raises(ExtractError):
        read(tmp_path / "a.txt")


def test_docx(tmp_path):
    path = make.package(tmp_path / "a.docx", {
        "word/document.xml": f"""<w:document {make.W}><w:body>
          <w:p><w:r><w:t>첫 </w:t></w:r><w:r><w:t>문단</w:t><w:tab/><w:t>끝</w:t></w:r></w:p>
          <w:p><w:r><w:ruby><w:rt><w:r><w:t>かい</w:t></w:r></w:rt><w:rubyBase><w:r><w:t>会</w:t></w:r></w:rubyBase></w:ruby></w:r></w:p>
          <w:p><w:del><w:r><w:delText>지운 글</w:delText></w:r></w:del></w:p>
          <w:tbl><w:tr><w:tc><w:p><w:r><w:t>표 안</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>""",
        "word/footnotes.xml": f"<w:footnotes {make.W}><w:p><w:r><w:t>각주</w:t></w:r></w:p></w:footnotes>"})
    assert body(path).split("\n") == ["첫 문단\t끝", "会", "", "표 안", "각주"]


def test_xlsx_and_pptx(tmp_path):
    r = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    path = make.package(tmp_path / "a.xlsx", {
        "xl/workbook.xml": f'<workbook {r}><sheets><sheet name="단어" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/sharedStrings.xml": "<sst><si><t>apple</t><rPh><t>읽기</t></rPh></si><si><r><t>사</t></r><r><t>과</t></r></si></sst>",
        "xl/worksheets/sheet1.xml": '<worksheet><sheetData><row><c t="s"><v>0</v></c><c t="s"><v>1</v></c><c><v>3</v></c>'
                                    '<c t="inlineStr"><is><t>직접</t></is></c></row></sheetData></worksheet>'})
    assert [(p.label, p.text) for p in read(path)] == [("단어", "apple\t사과\t3\t직접")]
    slide = '<p:sld xmlns:p="p" xmlns:a="a"><a:p><a:r><a:t>{}</a:t></a:r></a:p></p:sld>'
    path = make.package(tmp_path / "a.pptx", {f"ppt/slides/slide{i}.xml": slide.format(f"장 {i}") for i in (10, 2, 1)})
    assert [p.text for p in read(path)] == ["장 1", "장 2", "장 10"]


def test_hwpx_and_hwp(tmp_path):
    xml = '<hs:sec xmlns:hs="s" xmlns:hp="p"><hp:p><hp:run><hp:t>안녕<hp:lineBreak/>하세요</hp:t></hp:run></hp:p></hs:sec>'
    assert body(make.package(tmp_path / "a.hwpx", {"Contents/section0.xml": xml})) == "안녕\n하세요"
    assert body(make.hwp(tmp_path / "a.hwp", ["첫 줄입니다.", "日本語も読む。"])) == "첫 줄입니다.\n日本語も読む。"
    assert body(make.hwp(tmp_path / "b.hwp", ["압축 없음"], flags=0)) == "압축 없음"
    for flags, message in ((3, "암호"), (5, "배포용")):
        with pytest.raises(ExtractError, match=message):
            read(make.hwp(tmp_path / "c.hwp", ["x"], flags=flags))


def test_hwp_control_characters():
    data = "앞".encode("utf-16-le") + b"\x09\0" + b"\0" * 14 + "뒤".encode("utf-16-le") + b"\x0b\0" + b"ab" * 7 + "끝".encode("utf-16-le")
    assert extract._hwp_text(data) == "앞\t뒤끝"


def test_pdf_text_and_scanned_pages(tmp_path):
    path = make.text_pdf(tmp_path / "a.pdf", [["The committee postponed the long", "meeting until Friday."], [], ["Third page has enough text."]])
    found = read(path, lambda image: "스캔한 글자입니다")
    assert [(p.label, p.method) for p in found] == [("1쪽", "text"), ("2쪽", "ocr"), ("3쪽", "text")]
    assert found[0].text == "The committee postponed the long meeting until Friday."
    assert [p.position for p in read(path, lambda image: "", start=2)] == [2]


@pytest.mark.parametrize("name", ["a.pdf", "a.docx", "a.xlsx", "a.pptx", "a.hwpx", "a.hwp", "a.png"])
@pytest.mark.parametrize("data", [b"", b"garbage" * 500, b"PK\x03\x04broken", b"%PDF-1.4 broken", bytes.fromhex("D0CF11E0A1B11AE1") + b"x" * 600])
def test_broken_files_give_a_message(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(ExtractError):
        read(tmp_path / name, lambda image: "")


def test_unsafe_and_unsupported(tmp_path, monkeypatch):
    evil = '<!DOCTYPE x [<!ENTITY a "aaaa">]><w:document>&a;</w:document>'
    with pytest.raises(ExtractError, match="안전하지"):
        read(make.package(tmp_path / "a.docx", {"word/document.xml": evil}))
    monkeypatch.setattr(extract, "MAX_UNPACKED", 1000)
    with pytest.raises(ExtractError, match="너무 커지는"):
        read(make.docx(tmp_path / "b.docx", ["가" * 5000]))
    for name in ("a.doc", "a.exe", "a.mid", "noext"):
        with pytest.raises(ExtractError):
            kind_of(Path(name))


def test_unwrap_and_split():
    assert extract.unwrap("彼は会議を延期せざるを得なかったの\nです。\n次の文。") == "彼は会議を延期せざるを得なかったのです。\n次の文。"
    assert extract.unwrap("제목\n\n1. 항목 하나\n2. 항목 둘") == "제목\n\n1. 항목 하나\n2. 항목 둘"
    chunks = extract.split_long("\n".join(["가" * 1000] * 7) + "\n" + "나" * 7000)
    assert max(len(t) for _, t in chunks) <= extract.PART_CHARS + 5
    assert "".join(t for _, t in chunks).replace("\n", "") == "가" * 7000 + "나" * 7000


# ---- 글자 인식 (실제 모델) -------------------------------------------------
def draw(lines):
    fonts = Path("C:/Windows/Fonts")
    page = Image.new("RGB", (1000, 60 + 90 * len(lines)), "white")
    d = ImageDraw.Draw(page)
    for i, (font, text) in enumerate(lines):
        d.text((40, 30 + i * 90), text, fill="black", font=ImageFont.truetype(str(fonts / font), 36))
    return page


def test_ocr_reads_four_languages():
    if not ocr.korean_model().exists():
        pytest.skip("한국어 인식 모델이 없음 (python -m dictbuild.fetch)")
    lines = [("malgun.ttf", "회의는 다음 주 금요일에 시작합니다."), ("segoeui.ttf", "The meeting was postponed."),
             ("YuGothM.ttc", "カタカナを読む練習をします。"), ("msyh.ttc", "会议推迟到下星期五了。"), ("malgun.ttf", "자료를 PDF로 저장했다.")]
    page = draw(lines)
    first = ocr.recognize(page)
    assert first.split("\n") == [t for _, t in lines]
    assert ocr.recognize(page) == first
    assert ocr.recognize(Image.new("RGB", (400, 400), "white")) == ""
    ocr.unload()


def test_ocr_refuses_when_memory_is_short(monkeypatch):
    ocr.unload()
    monkeypatch.setattr(hardware, "available_ram_gb", lambda: 0.2)
    with pytest.raises(ExtractError, match="메모리"):
        ocr.recognize(Image.new("RGB", (50, 50)))


# ---- 요약 정보와 저장 ------------------------------------------------------
def test_digest(real):
    text = ("The committee postponed the negotiation because the budget was insufficient. " * 2
            + "彼は会議を延期せざるを得なかった。" + "我把苹果吃完了。" + "한국어 문장도 있습니다.")
    d = digest.make([text], real)
    assert d["languages"] == {"en": 2, "ja": 1, "zh": 1, "ko": 1} and not d["partial"]
    heads = {w["headword"]: w for w in d["words"]}
    assert heads["negotiation"]["count"] == 2 and "延期" in heads
    assert {"把자문", "~ざるを得ない"} <= {g["name"] for g in d["grammar"]}
    assert digest.make([""], real)["words"] == []


def test_search_edit_delete_and_rebuild(db):
    docs = db.documents
    number = docs.add("a.txt", "C:/a.txt", "txt")
    docs.save_part(number, 0, 2, "1부분", "会议推迟到下星期。 The Meeting 회의는 연기되었다.", "text")
    docs.save_part(number, 1, 2, "2부분", "인식한 굴자", "ocr")
    for query in ("会议", "회의", "의는", "meet", "MEETING", "연기 회의", "推迟"):
        assert [h["position"] for h in docs.search(query)] == [0], query
    for query in ("", "\"", "없는말", "* OR", "회의 없는말"):
        assert docs.search(query) == []
    part = docs.parts(number)[1]
    docs.edit_part(part["id"], "인식한 글자")
    assert docs.search("글자") and not docs.search("굴자")
    assert docs.parts(number)[1]["original"] == "인식한 굴자"
    docs.rebuild_index()
    assert docs.search("글자") and docs.search("会议")
    docs.edit_part(part["id"], None)
    assert docs.parts(number)[1]["body"] == "인식한 굴자"
    docs.delete(number)
    assert docs.search("会议") == [] and docs.all() == []


def test_interrupted_work_waits_again(tmp_path):
    first = Database(tmp_path / "a.db")
    number = first.documents.add("a", "a", "txt")
    first.documents.set_status(number, "working")
    first.close()
    second = Database(tmp_path / "a.db")
    assert second.documents.next_waiting()["id"] == number
    second.close()


def test_markdown():
    document = {"name": "a.txt", "added_at": "2026-12-28T00:00:00", "digest": {"words": [
        {"headword": "a|b", "reading": "", "meaning": "뜻"}], "key_sentences": ["핵심"], "difficulty": {}}}
    text = digest.markdown("제목", document, [{"label": "1쪽", "method": "ocr", "edited": None, "body": "글"}])
    assert "a\\|b" in text and "글자 인식 결과" in text and text.startswith("# 제목\n")


def test_zip_is_closed_after_reading(tmp_path):
    path = make.docx(tmp_path / "a.docx", ["글"])
    read(path)
    path.unlink()
    assert not path.exists() and zipfile.is_zipfile(make.docx(path, ["글"]))
