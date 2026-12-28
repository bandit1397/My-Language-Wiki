# My Language Wiki (MLW)

인터넷이 없는 Windows 컴퓨터에서 쓰는 영어·일본어·중국어 학습 및 지식관리 프로그램입니다.
모든 자료는 사용자 컴퓨터 안에만 저장합니다.

**현재 버전 0.1.0 (1단계).** 전체 계획 10단계 중 첫 단계이며, 사전에는 개발용 샘플 단어 36개만 들어 있습니다.

## 지금 되는 기능

- 통합 검색: 단어, 한국어 뜻, 초성(ㅎㄱ), 병음(xuexi), 히라가나, 간체·번체, 부분 일치, 오타 유사 검색
- 단어 상세: 뜻, 발음, 예문, 용법, 관련 단어, 출처
- 개인 단어장: 등록, 메모, 삭제, 언어별 보기
- 검색 기록
- 문장 입력, 언어 감지, 문장 나누기, 저장·불러오기·삭제
- 로컬 AI(Ollama) 연결 상태 표시 (AI 분석은 3단계)
- 밝은/다크 모드, 글자·한자 크기, 발음·번역 숨기기, 전체 화면, 단축키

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
powershell -ExecutionPolicy Bypass -File scripts\build.ps1   # 배포용 폴더와 zip 만들기
```

## 단축키

| 키 | 기능 |
|---|---|
| Ctrl+F | 검색창으로 이동 |
| Ctrl+1 / 2 / 3 / 4 | 홈 / 통합사전 / 문장 분석 / 개인 단어장 |
| Ctrl+, | 환경설정 |
| Ctrl+S | (문장 분석) 글 저장 |
| Ctrl+D | 밝은 모드·다크 모드 전환 |
| Ctrl+I | 오른쪽 정보 패널 |
| Ctrl++ / Ctrl+- | 글자 크기 |
| F11 | 전체 화면 |

## 문서

[요구사항 원문](docs/REQUIREMENTS.md) · [계획](PROJECT_PLAN.md) · [구조](ARCHITECTURE.md) · [데이터베이스](DATABASE.md) ·
[보안](SECURITY.md) · [작업 목록](TASKS.md) · [진행 기록](PROGRESS.md) · [테스트](TEST_PLAN.md) ·
[변경 이력](CHANGELOG.md) · [라이선스](LICENSES.md)
