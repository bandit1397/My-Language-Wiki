# CLAUDE.md

인터넷이 없는 사무실 Windows PC에서 쓰는 개인용 외국어 학습·지식관리 프로그램. 사용자는 개발 초보자이므로 한국어로 쉽게 설명한다.

새 대화를 시작하면 PROGRESS.md → TASKS.md 순서로 읽는다. 요구사항 원문은 docs/REQUIREMENTS.md 이며 수정하지 않는다.

## 명령

- 테스트: `.venv\Scripts\python -m pytest -q` (UI와 나머지를 나눠 동시에 실행 가능: `tests/test_ui.py tests/test_library.py`)
- 사전 만들기: `python -m dictbuild.fetch` 후 `python -m dictbuild.build` (약 2분 30초). 결과는 `dictdata/`(Git 제외)
- 실행: `run.bat`
- 배포본: `powershell -ExecutionPolicy Bypass -File scripts\build.ps1` (배포본 자체 점검 포함). 설치 파일은 이어서 `scripts\build_installer.ps1`

## 반드시 지킬 것

1. 실행 중 외부 네트워크를 쓰지 않는다. `mlw/core/netguard.py`를 우회하거나 완화하지 않는다. Ollama는 127.0.0.1만 쓴다.
2. 실제 사용자 데이터(`%LOCALAPPDATA%\MyLanguageWiki`)를 읽거나 고치지 않는다. 개발·시험은 `MLW_DATA_DIR` 임시 폴더나 `:memory:` DB와 가상 데이터만 쓴다.
3. 저장소가 공개(PUBLIC)이다. 사용자 데이터, 개인정보, 재배포 조건을 확인하지 않은 사전을 커밋하지 않는다.
4. 원본과 AI 생성물을 구분한다. AI 생성물은 화면에 반드시 표시한다. (`sources.kind`)
5. 미구현 기능에 작동하는 것처럼 보이는 버튼을 두지 않는다. 테스트하지 않은 것을 완료로 적지 않는다.
6. 로그에 사용자 원문과 예외 메시지를 남기지 않는다. `applog.log_exception`을 쓴다.
7. 화면에 넣는 문자열은 `theme.span`으로 이스케이프한다.
8. 사전 파일은 읽기 전용이고 개인 자료와 분리한다. 구조를 바꾸면 `dictionary.FORMAT`을 올린다. `mlw/db/schema.py`의 배포된 마이그레이션은 고치지 않고 끝에 추가한다.
9. AI가 없어도 사전, 단어장, 저장된 문서는 작동해야 한다. AI 모듈은 선택 의존성으로 둔다.
10. 새 의존성은 (a) 오프라인 작동 (b) PyInstaller 포함 가능 (c) 라이선스를 확인하고 LICENSES.md에 적는다.
11. AI 모델을 올리기 전에 빈 메모리를 확인한다. `llm.check_memory`를 우회하지 않는다. AI를 쓰는 기능은 모두 `llm.LocalAI.ask`를 거친다. 개발 중에도 메모리가 부족하면 모델을 실행하지 않는다(컴퓨터가 다운된 적이 있음).
12. 기준 사양은 RAM 8GB, 4코어, GPU 2GB이다. 오래 걸리는 일은 UI 스레드 밖에서 한다.

단계가 끝나면 PROGRESS.md, TASKS.md, CHANGELOG.md를 갱신한다.
