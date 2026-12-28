# My Language Wiki (MLW)

인터넷이 없는 Windows 컴퓨터에서 쓰는 영어·일본어·중국어 학습 및 지식관리 프로그램입니다.
모든 자료는 사용자 컴퓨터 안에만 저장합니다.

**현재 버전 0.5.0 (5단계).** AI 해석의 실제 모델 시험은 아직 남아 있습니다.

## 지금 되는 기능

- 통합사전: 영어 약 12.8만, 일본어 약 22만, 중국어 약 12.6만 표제어
  - 검색: 단어, 한국어 뜻, 초성(ㅎㄱ), 병음(xuexi), 히라가나, 간체·번체, 활용형(食べました, went), 부분 일치, 오타 유사 검색
  - 한국어 뜻(국립국어원 한국어기초사전), 영어 뜻풀이, 발음, 예문, 유의어·반의어, 일본어 활용표, 시험 등급 참고
- 한자사전: 훈음, 병음, 음독·훈독, 부수·획수, 간체·번체·신자체, 구성 요소, 비슷한 한자, 획순 애니메이션
- 개인 단어장: 등록, 메모, 삭제, 언어별 보기
- 검색 기록
- 문장 분석 (AI 없이 작동): 후리가나·병음·발음기호, 끊어 읽기와 문장 성분 색 표시, 단어표, 숙어, 문법, 절과 구, 간체·번체
- 해석: 내 해석과 메모 쓰기, 로컬 AI(Ollama) 해석과 해설(선택 사항, "AI 생성" 표시). 메모리가 부족하면 실행하지 않음
- 글 저장·불러오기·삭제
- 자료 등록: PDF, Word, Excel, PowerPoint, 한글(HWP·HWPX), 텍스트, Markdown, 그림, 화면 캡처, 폴더 감시
  - 스캔한 PDF와 그림의 글자 인식(한국어·영어·일본어·중국어), 틀린 글자 고치기
  - 자동으로 고른 핵심 문장, 공부할 만한 단어, 문법, 난이도 추정, 자료 안에서 찾기, Markdown으로 저장
- 나의 지식 Wiki: Markdown 문서, `[[문서 제목]]` 양방향 링크, 태그, 변경 이력과 복구, 전체 목차
  - 단어장·한자·등록한 자료를 자동으로 문서로 정리 (AI 없이 사전 내용으로)
  - 점검: 비슷한 문서, 어긋나 보이는 설명, 없는 문서, 연결되지 않은 문서, 내용이 부족한 문서, 90일 넘은 문서
  - 합치기와 보완은 제안으로만 만들고, 바뀔 내용을 보고 승인해야 반영
  - 뜻으로 찾기: 한국어로 찾아도 영어·일본어·중국어 글이 나옴 (어림이라 틀릴 수 있음)
  - Obsidian에서 열 수 있는 폴더로 내보내고, 고친 내용을 다시 가져오기
- 지식 그래프: 문서의 연결을 그림으로 보기
- 밝은/다크 모드, 글자·한자 크기, 발음·번역 숨기기, 전체 화면, 단축키

한국어 뜻이 없는 단어도 많습니다. 자주 쓰는 단어와 시험 단어는 대부분 있고, 없으면 영어 뜻풀이를 보여 줍니다.
되지 않는 기능은 메뉴에 "아직 만들지 않은 기능"으로 표시됩니다. 상태는 [TASKS.md](TASKS.md)에 있습니다.

## 인터넷이 없는 컴퓨터에서 사용하기

[OFFLINE_INSTALL.md](OFFLINE_INSTALL.md)를 보세요. 파이썬 설치가 필요 없는 폴더를 USB로 옮겨 실행합니다.

## 개발 환경에서 실행하기

Python 3.13 (64비트)이 필요합니다. PowerShell에서 실행합니다.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.\run.bat                              # 실행
.venv\Scripts\python -m pytest         # 테스트

# 사전 만들기 (처음 한 번, 인터넷 필요. 원본 약 0.6GB, 결과 약 0.3GB)
.venv\Scripts\python -m pip install -r requirements-dict.txt
.venv\Scripts\python -m dictbuild.fetch
.venv\Scripts\python -m dictbuild.build

powershell -ExecutionPolicy Bypass -File scripts\build.ps1   # 배포용 폴더와 zip 만들기
```

## 단축키

| 키 | 기능 |
|---|---|
| Ctrl+F | 검색창으로 이동 |
| Ctrl+1 ~ 8 | 홈 / 통합사전 / 문장 분석 / 개인 단어장 / 한자사전 / 자료 등록 / 나의 지식 Wiki / 지식 그래프 |
| Ctrl+, | 환경설정 |
| Ctrl+S | (문장 분석) 글 저장, (Wiki) 문서 저장 |
| Ctrl+Enter | (문장 분석) 분석 시작 |
| Ctrl+D | 밝은 모드·다크 모드 전환 |
| Ctrl+I | 오른쪽 정보 패널 |
| Ctrl++ / Ctrl+- | 글자 크기 |
| F11 | 전체 화면 |

## 문서

[요구사항 원문](docs/REQUIREMENTS.md) · [계획](PROJECT_PLAN.md) · [구조](ARCHITECTURE.md) · [데이터베이스](DATABASE.md) ·
[보안](SECURITY.md) · [작업 목록](TASKS.md) · [진행 기록](PROGRESS.md) · [테스트](TEST_PLAN.md) ·
[변경 이력](CHANGELOG.md) · [라이선스](LICENSES.md)
