# 라이선스

법률 자문이 아닙니다. 확인일은 2026-12-28이며, "미확인" 항목은 도입하기 전에 확인합니다.

## 현재 배포본에 들어 있는 것

| 구성 요소 | 라이선스 | 비고 |
|---|---|---|
| Python 3.13 | PSF License | |
| PySide6 / Qt 6 (Essentials) | LGPLv3 / GPL / 상용 중 선택 | LGPLv3로 사용. 폴더 방식 배포라 Qt DLL을 교체할 수 있다. 소스: https://code.qt.io |
| SQLite | Public Domain | |
| NSIS 설치 프로그램 틀 | zlib/libpng | 설치 파일에만 들어간다. 압축은 zlib 방식 |
| 화면 아이콘, 프로그램 아이콘 | 이 프로젝트에서 직접 그림 | 외부 아이콘을 쓰지 않는다 |
| PyInstaller 부트로더 | GPL + 배포 예외 | 만든 프로그램의 라이선스를 제한하지 않는다 |
| 샘플 사전 | 이 프로젝트에서 작성 | |
| 문법 자료 98항목, 독해 지문 12편 | 이 프로젝트에서 작성 | 개발할 때 AI(Claude)로 새로 썼다. 기출문제나 교재를 옮기지 않았다. 전문가 감수 전 |
| SudachiPy, SudachiDict-small | Apache-2.0 | 일본어 분석. 사전에 UniDic 등 다른 자료가 들어 있어 공개 배포 전에 동봉된 고지를 확인 |
| pypinyin | MIT | 중국어 병음 |
| spaCy, thinc, spacy-pkuseg 등 | MIT | 영어·중국어 구문 분석 |
| en_core_web_sm, zh_core_web_sm 3.8.0 | MIT | 분석 모델. OntoNotes 5 등으로 학습 (모델에 동봉된 LICENSES_SOURCES) |
| pypdfium2 (PDFium) | BSD-3-Clause / Apache-2.0 | PDF 읽기. AGPL인 PyMuPDF 대신 선택 |
| olefile | BSD | 한글(HWP) 파일 구조 읽기. HWP 본문 해석은 직접 작성 |
| RapidOCR, PP-OCR 모델 | Apache-2.0 | 글자 인식. 한국어 모델은 `dictbuild.fetch`로 받음 |
| ONNX Runtime | MIT | 인식 모델 실행 |
| OpenCV (headless) | Apache-2.0 | FFmpeg 파일은 배포본에서 뺀다 |
| multilingual-e5-small (8비트 ONNX) | MIT | 의미 검색. 원본은 intfloat. Xenova의 변환본을 사용하며, 변환 저장소에는 라이선스 표시가 없어 원본 모델의 조건을 따른다 |
| tokenizers (Hugging Face) | Apache-2.0 | 의미 검색 모델의 글자 처리 |
| Kokoro-82M v1.0과 목소리 6개 | Apache-2.0 | 음성 만들기. onnx-community의 ONNX 변환본을 받아 저장 형식만 바꿨다 |
| misaki 영어 발음 사전 | Apache-2.0 | 자료만 합쳐서 사용 |
| Whisper small (OpenAI) | MIT | 음성 인식. Systran의 CTranslate2 변환본을 받아 8비트로 바꿨다 |
| CTranslate2 | MIT | 음성 인식 실행. NVIDIA용 DLL은 배포본에서 뺀다. 함께 들어 있는 Intel OpenMP DLL의 조건은 공개 배포 전에 확인 |
| sounddevice, PortAudio | MIT | 녹음과 재생. Steinberg ASIO가 든 DLL은 배포본에서 뺀다 |
| cffi, pycparser | MIT-0, BSD-3-Clause | sounddevice와 cryptography가 사용 |
| py-fsrs (Open Spaced Repetition) | MIT | 복습 시기 계산 |
| cryptography (OpenSSL 포함) | Apache-2.0 또는 BSD-3-Clause, OpenSSL은 Apache-2.0 | 파일과 백업의 암호화, 암호 해시(Argon2id) |
| sqlcipher3 | zlib/libpng | 암호화한 DB 열기 |
| SQLCipher Community (Zetetic) | BSD-3-Clause | sqlcipher3 안에 들어 있다. 저작권 고지를 함께 배포해야 한다: Copyright (c) Zetetic LLC. OpenSSL(Apache-2.0)도 들어 있다 |
| typing-extensions | PSF-2.0 | py-fsrs 등이 사용 |
| Pillow | MIT-CMU | 그림 읽기 |
| pyclipper / Shapely (GEOS) | MIT / BSD (GEOS는 LGPL-2.1) | RapidOCR이 사용. 폴더 방식이라 DLL을 교체할 수 있다 |
| Microsoft Visual C++ 런타임 DLL 3개 | Microsoft 재배포 조건 | ONNX Runtime에 필요 |
| NumPy, pydantic, requests, Jinja2 등 | BSD / MIT / Apache-2.0 | spaCy가 사용. 전문은 `licenses` 폴더에 있다 |

이 프로젝트 자체의 라이선스는 아직 정하지 않았다.
배포본의 `licenses` 폴더에 라이브러리의 라이선스 전문을 넣는다. (`scripts/collect_licenses.py`가 모으고, 패키지에 없는 것은 `scripts/licenses`에 둔다)
다른 사람에게 배포본을 나눠 주기 전에 남은 일: 위 표의 "확인" 항목, 사전 자료의 표시 조건, 이 프로젝트의 라이선스 결정.

### 사전 파일 (mlw_dictionary.db)

여러 자료를 변환·결합한 파일이다. 동일조건변경허락(SA) 자료가 들어 있으므로 다른 사람에게 줄 때는 이 출처 표시를 함께 주고,
각 자료의 조건을 지켜야 한다. 프로그램의 환경설정 화면에도 같은 출처가 나온다.

| 자료 | 라이선스 | 쓰임 |
|---|---|---|
| Open English WordNet 2026 | CC BY 4.0 | 영어 표제어와 뜻풀이 |
| JMdict, KANJIDIC2, KRADFILE (EDRDG) | CC BY-SA 4.0 | 일본어 사전, 한자 정보 |
| CC-CEDICT | CC BY-SA 4.0 | 중국어 사전. 공식 사이트가 자동 접속을 금지해 GitHub 재배포본(edvardsr/cc-cedict)을 사용 |
| 국립국어원 한국어기초사전 | CC BY-SA 2.0 KR | 한국어 뜻. 재배포가 금지된 발음 음성은 쓰지 않음 |
| Tatoeba | CC BY 2.0 FR (문장별로 다를 수 있음) | 예문. 문장 번호와 작성자를 함께 표시 |
| Unihan | Unicode License v3 | 부수, 획수, 간체·번체 |
| libhangul hanja.txt | BSD 3-Clause, (c) 2005,2006 Choe Hwanjin | 한국 훈음 |
| KanjiVG | CC BY-SA 3.0, (c) Ulrich Apel | 획순 |
| OpenCC | Apache-2.0 | 신자체 대응 |
| wordfreq 3 (Robyn Speer) | 자료 CC BY-SA 4.0 | 사용 빈도 |
| ipa-dict | MIT | 영어 발음기호 보충 |
| complete-hsk-vocabulary | MIT | HSK 등급 |
| Jonathan Waller JLPT Resources (tanos.co.uk) | CC BY | JLPT 등급 추정 |

EDRDG·CC-CEDICT·한국어기초사전의 조건은 원문 페이지나 배포 저장소의 설명으로 확인했다. Unihan, KanjiVG, OpenCC, wordfreq,
Open English WordNet은 알려진 라이선스를 적은 것으로, 공개 배포 전에 원문을 다시 확인한다.

사전을 만들 때만 쓰는 도구(배포본에 없음): jieba(MIT), msgpack(Apache-2.0), onnx(Apache-2.0).

## 도입 검토

| 구성 요소 | 라이선스 | 판단 |
|---|---|---|
| Wiktionary | 미확인 | 어원 자료로 검토할 때 확인 |
| Qwen3 4B | Apache-2.0 | 기본으로 고르는 AI 모델. 배포본에는 들어 있지 않음 |
| EXAONE 3.5 2.4B | EXAONE 1.1 - NC | **비상업·연구 전용.** 결과물도 상업적으로 쓸 수 없어 업무용으로 쓰면 안 된다. 기본값에서 제외 |
| Gemma 3 | 미확인 | 개발 컴퓨터에 설치되어 있음 |
| BGE-M3 | MIT | 의미 검색 후보였으나 2.27GB라 쓰지 않음 |
| PyMuPDF | AGPL 또는 상용 | 배포 시 소스 공개 의무가 있어 쓰지 않는다 |
