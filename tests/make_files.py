"""시험용 문서를 코드로 만든다. 모두 가상 내용이다."""
import struct
import zipfile
import zlib


def package(path, files):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return path


W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def docx(path, paragraphs):
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    return package(path, {"word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>"})


def text_pdf(path, pages):
    """영문 글이 들어 있는 최소한의 PDF."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(len(pages)))}] >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, lines in enumerate(pages):
        content = ("BT /F1 12 Tf 14 TL 50 700 Td " + " ".join(f"({x}) Tj T*" for x in lines) + " ET").encode()
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents {5 + 2 * i} 0 R "
                       "/Resources << /Font << /F1 3 0 R >> >> >>".encode())
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content))
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, o)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, xref)
    path.write_bytes(out)
    return path


def hwp(path, lines, flags=1):
    """한글 5.0 구조(OLE 복합 문서)의 최소 파일."""
    records = b""
    for line in lines:
        data = line.encode("utf-16-le") + b"\r\0"
        records += struct.pack("<I", 67 | len(data) << 20) + data
    packer = zlib.compressobj(wbits=-15)
    section = packer.compress(records) + packer.flush() if flags & 1 else records
    header = b"HWP Document File".ljust(32, b"\0") + struct.pack("<II", 0x05000300, flags)
    return ole(path, header.ljust(4096, b"\0"), section.ljust(4096, b"\0"))


def ole(path, header, section):
    def entry(name, kind, left, right, child, start, size):
        raw = (name + "\0").encode("utf-16-le")
        return (raw.ljust(64, b"\0") + struct.pack("<HBBIII", len(raw), kind, 1, left, right, child) + bytes(36)
                + struct.pack("<IQ", start, size))
    none, end = 0xFFFFFFFF, 0xFFFFFFFE
    a, b = -(-len(header) // 512), -(-len(section) // 512)
    directory = (entry("Root Entry", 5, none, none, 1, end, 0) + entry("BodyText", 1, none, 2, 3, 0, 0)
                 + entry("FileHeader", 2, none, none, none, 2, len(header))
                 + entry("Section0", 2, none, none, none, 2 + a, len(section)))
    fat = [0xFFFFFFFD, end, *(i + 3 for i in range(a - 1)), end, *(i + 3 + a for i in range(b - 1)), end]
    head = (bytes.fromhex("D0CF11E0A1B11AE1") + bytes(16) + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + bytes(6)
            + struct.pack("<IIIIIIIII", 0, 1, 1, 0, 4096, end, 0, end, 0) + struct.pack("<I", 0) + b"\xff" * 432)
    path.write_bytes(head + struct.pack(f"<{len(fat)}I", *fat).ljust(512, b"\xff") + directory
                     + header.ljust(a * 512, b"\0") + section.ljust(b * 512, b"\0"))
    return path
