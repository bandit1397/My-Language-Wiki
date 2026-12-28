"""사전 원본을 내려받는다. 인터넷이 되는 개발 컴퓨터에서만 실행한다.

    .venv\\Scripts\\python -m dictbuild.fetch

받은 파일은 dictdata/raw 에 두고 Git 에 올리지 않는다. 이미 받은 파일은 건너뛴다.
받은 날짜와 SHA-256 은 dictdata/raw/manifest.json 에 남는다.
"""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import shutil
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RAW = Path(__file__).resolve().parent.parent / "dictdata" / "raw"
_GH = "https://raw.githubusercontent.com/"
_TATOEBA = "https://downloads.tatoeba.org/exports/per_language/"

FILES = {
    "JMdict_e.gz": "http://www.edrdg.org/pub/Nihongo/JMdict_e.gz",
    "kanjidic2.xml.gz": "http://www.edrdg.org/kanjidic/kanjidic2.xml.gz",
    "kradzip.zip": "http://www.edrdg.org/pub/Nihongo/kradzip.zip",
    # CC-CEDICT 공식 사이트는 자동 접속을 금지하므로 같은 라이선스로 재배포된 사본을 쓴다
    "cedict.json": _GH + "edvardsr/cc-cedict/HEAD/data/dictionary.json",
    "oewn.zip": "https://github.com/globalwordnet/english-wordnet/releases/download/2026-edition/english-wordnet-2026-json.zip",
    "ipa_en_US.txt": _GH + "open-dict-data/ipa-dict/master/data/en_US.txt",
    "Unihan.zip": "https://www.unicode.org/Public/UCD/latest/ucd/Unihan.zip",
    "hanja.txt": _GH + "libhangul/libhangul/main/data/hanja/hanja.txt",
    "JPShinjitai.txt": _GH + "BYVoid/OpenCC/master/data/dictionary/JPShinjitaiCharacters.txt",
    "kanjivg.xml.gz": "https://github.com/KanjiVG/kanjivg/releases/download/r20260714/kanjivg-20260714.xml.gz",
    "hsk.json": _GH + "drkameleon/complete-hsk-vocabulary/HEAD/complete.min.json",
    "jlpt.json": _GH + "Bluskyo/JLPT_Vocabulary/HEAD/data/vocab/results/JLPT_vocab_ALL.json",
    "wordfreq.whl": "pypi:wordfreq",
    **{f"krdict_{i:03}.xml": f"{_GH}spellcheck-ko/korean-dict-nikl/HEAD/krdict/{i:03}.xml" for i in range(1, 12)},
    **{f"tatoeba_{lang}.tsv.bz2": f"{_TATOEBA}{lang}/{lang}_sentences_detailed.tsv.bz2"
       for lang in ("kor", "eng", "jpn", "cmn")},
    **{f"tatoeba_kor-{lang}.tsv.bz2": f"{_TATOEBA}kor/kor-{lang}_links.tsv.bz2" for lang in ("eng", "jpn", "cmn")},
    # 한국어 번역이 없는 문장은 영어 번역을 쓴다
    **{f"tatoeba_{lang}-eng.tsv.bz2": f"{_TATOEBA}{lang}/{lang}-eng_links.tsv.bz2" for lang in ("jpn", "cmn")},
}


# 글자 인식 모델 (Apache-2.0). RapidOCR 패키지에 없는 한국어만 따로 받는다. 해시는 RapidOCR 이 공개한 값
OCR = Path(__file__).resolve().parent.parent / "dictdata" / "ocr" / "korean_PP-OCRv5_rec_mobile.onnx"
OCR_URL = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/rec/korean_PP-OCRv5_rec_mobile.onnx"
OCR_SHA256 = "cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b"


def fetch_ocr() -> None:
    if OCR.exists():
        return
    OCR.parent.mkdir(parents=True, exist_ok=True)
    with _open(OCR_URL) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != OCR_SHA256:
        raise ValueError("글자 인식 모델의 해시가 다릅니다")
    OCR.write_bytes(data)


def _open(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "dictionary-builder", "Accept-Encoding": "gzip"})
    return urllib.request.urlopen(request, timeout=60)


def _pypi_wheel(package: str) -> str:
    with _open(f"https://pypi.org/pypi/{package}/json") as r:
        body = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return next(u["url"] for u in json.loads(body)["urls"] if u["filename"].endswith(".whl"))


def fetch(name: str, url: str) -> dict | None:
    target = RAW / name
    if target.exists():
        return None
    if url.startswith("pypi:"):
        url = _pypi_wheel(url[5:])
    part = target.with_name(name + ".part")
    with _open(url) as r, part.open("wb") as f:
        source = gzip.GzipFile(fileobj=r) if r.headers.get("Content-Encoding") == "gzip" and not name.endswith(".gz") else r
        shutil.copyfileobj(source, f, 1 << 20)
    with part.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    part.replace(target)
    return {"url": url, "sha256": digest, "bytes": target.stat().st_size, "date": dt.date.today().isoformat()}


def main() -> int:
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    failed = False
    try:
        fetch_ocr()
    except Exception as exc:
        failed = True
        print(f"OCR 모델: 실패 {type(exc).__name__}: {exc}")
    with ThreadPoolExecutor(6) as pool:
        jobs = {name: pool.submit(fetch, name, url) for name, url in FILES.items()}
        for name, job in jobs.items():
            try:
                if info := job.result():
                    manifest[name] = info
                    print(f"{name}: {info['bytes'] / 1e6:.1f} MB")
            except Exception as exc:
                failed = True
                print(f"{name}: 실패 {type(exc).__name__}: {exc}")
    path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
