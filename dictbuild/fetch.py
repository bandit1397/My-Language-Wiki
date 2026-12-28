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
import zipfile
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


DATA = RAW.parent
_KOKORO = "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/1939ad2a8e416c0acfeecc08a694d14ef25f2231/"
_WHISPER = "https://huggingface.co/Systran/faster-whisper-small/resolve/536b0662742c02347bc0e980a01041f333bce120/"
_E5 = "https://huggingface.co/Xenova/multilingual-e5-small/resolve/761b726dd34f/"
# 모델 파일: 위치 → (주소, SHA-256). 버전을 고정하고 해시가 다르면 쓰지 않는다
MODELS = {
    # 글자 인식 (Apache-2.0). RapidOCR 패키지에 없는 한국어만 따로 받는다. 해시는 RapidOCR 이 공개한 값
    "ocr/korean_PP-OCRv5_rec_mobile.onnx": (
        "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/rec/korean_PP-OCRv5_rec_mobile.onnx",
        "cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b"),
    # 의미 검색 (MIT, intfloat/multilingual-e5-small 의 8비트 ONNX 변환본). 해시는 처음 받아 시험한 파일의 값
    "embedding/model.onnx": (_E5 + "onnx/model_int8.onnx", "4d24e2bc01a447951524466ef533e52944bf48509e6552810bcee1a2711cb02c"),
    "embedding/tokenizer.json": (_E5 + "tokenizer.json", "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
    # 음성 만들기 (Kokoro-82M, Apache-2.0). 해시는 처음 받아 시험한 파일의 값
    "voice/tokenizer.json": (_KOKORO + "tokenizer.json", "77a02c8e164413299b4b4c403b14f8e0e1c1b727db4d46a09d6327b861060a34"),
    "voice/af_heart.bin": (_KOKORO + "voices/af_heart.bin", "d583ccff3cdca2f7fae535cb998ac07e9fcb90f09737b9a41fa2734ec44a8f0b"),
    "voice/am_michael.bin": (_KOKORO + "voices/am_michael.bin", "1d1f21dd8da39c30705cd4c75d039d265e9bc4a2a93ed09bc9e1b1225eb95ba1"),
    "voice/jf_alpha.bin": (_KOKORO + "voices/jf_alpha.bin", "56b479360aad9f367aeb8cef908f9201cf48b4555e488c5f4590c9dfcd978bb6"),
    "voice/jm_kumo.bin": (_KOKORO + "voices/jm_kumo.bin", "09e959d239724c734d65661f06f14cdabcddfd476bfaaad905a937099ae9e64f"),
    "voice/zf_xiaoxiao.bin": (_KOKORO + "voices/zf_xiaoxiao.bin", "03adb5d5e3ddd88b047954e974e651cb0a4b524c985057e5d872e962c7be1169"),
    "voice/zm_yunxi.bin": (_KOKORO + "voices/zm_yunxi.bin", "7243892fb4e560d47014090ddf010f8b8b790f3c6b029ff82b2ac06aa4e27c8b"),
    # 음성 인식 (Whisper small, MIT)
    "whisper/config.json": (_WHISPER + "config.json", "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828"),
    "whisper/tokenizer.json": (_WHISPER + "tokenizer.json", "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
    "whisper/vocabulary.txt": (_WHISPER + "vocabulary.txt", "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
    # 아래 셋은 그대로 쓰지 않고 BUILT 에서 바꾼다
    "raw/kokoro.onnx": (_KOKORO + "onnx/model.onnx", "8fbea51ea711f2af382e88c833d9e288c6dc82ce5e98421ea61c058ce21a34cb"),
    "raw/whisper-small.bin": (_WHISPER + "model.bin", "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
    "raw/misaki.whl": ("https://files.pythonhosted.org/packages/82/ec/0ee4110ddb54278b8f21c40a140370ae8f687036c4edf578316602697c56/misaki-0.9.4-py3-none-any.whl",
                       "90e2eeb169786c014c429e5058d2ea6bcd02d651f2a24450ba6c9ffc0f8da15a"),
}


def _english(wheel: Path, target: Path) -> None:
    """misaki 의 영어 발음 사전 둘을 합친다. 사람이 확인한 쪽(gold)을 우선한다."""
    with zipfile.ZipFile(wheel) as z:
        silver, gold = (json.loads(z.read(f"misaki/data/us_{x}.json")) for x in ("silver", "gold"))
    target.write_text(json.dumps({**silver, **gold}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _voice(source: Path, target: Path) -> None:
    from .kokoro16 import convert
    convert(source, target)


def _whisper(source: Path, target: Path) -> None:
    from .whisper8 import convert
    convert(source, target)


BUILT = {"voice/english.json": ("raw/misaki.whl", _english), "voice/model.onnx": ("raw/kokoro.onnx", _voice),
         "whisper/model.bin": ("raw/whisper-small.bin", _whisper)}


def build_model(name: str) -> None:
    target, (source, make) = DATA / name, BUILT[name]
    if target.exists():
        return
    fetch_model(source)
    part = target.with_name(target.name + ".part")
    make(DATA / source, part)
    part.replace(target)


def fetch_model(name: str) -> None:
    target, (url, expected) = DATA / name, MODELS[name]
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    with _open(url) as r, part.open("wb") as f:  # 큰 파일을 메모리에 올리지 않는다
        shutil.copyfileobj(gzip.GzipFile(fileobj=r) if r.headers.get("Content-Encoding") == "gzip" else r, f, 1 << 20)
    with part.open("rb") as f:
        actual = hashlib.file_digest(f, "sha256").hexdigest()
    if actual != expected:
        part.unlink()
        raise ValueError("모델 파일의 해시가 다릅니다")
    part.replace(target)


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
    for name in [n for n in MODELS if not n.startswith("raw/")] + list(BUILT):
        try:
            build_model(name) if name in BUILT else fetch_model(name)
        except Exception as exc:
            failed = True
            print(f"{name}: 실패 {type(exc).__name__}: {exc}")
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
