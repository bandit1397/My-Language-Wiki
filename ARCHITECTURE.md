# 구조

```
mlw/
  app.py            시작, 오류 처리, --self-test
  core/             화면·DB와 무관한 기능
    netguard.py     외부 네트워크 차단
    paths.py        사용자 데이터 위치
    search.py       통합 검색
    textutil.py     정규화, 초성, 병음, 언어 감지, 문장 분리
    ollama.py       로컬 AI 상태
    hardware.py     컴퓨터 사양
    applog.py       원문을 남기지 않는 오류 기록
  db/
    schema.py       마이그레이션
    database.py     모든 읽기·쓰기
  data/             내장 샘플 사전
  ui/               PySide6 화면 (pages/ 에 메뉴별 화면)
scripts/            배포본 만들기
tests/
```

의존 방향은 `ui → db → core`이다. (`core/search.py`는 SQLite 연결만 받는다.)

## 검색 순서

1. 입력을 정규화한다: 전각·반각, 대소문자, 가타카나→히라가나. 병음은 성조와 공백을 없앤다.
2. `search_keys`에서 정확·앞부분 일치를 찾고, 부분 일치는 3글자 이상이면 FTS5, 짧으면 LIKE로 찾는다.
3. 결과가 없으면 길이가 비슷한 키와 비교해 오타를 찾는다.

2번의 LIKE와 3번은 전체를 훑는다. 샘플 사전에서는 문제가 없지만 수십만 항목에서는 느릴 수 있어 2단계에서 측정하고 개선한다.

## 언어 추가

`languages` 표에 마이그레이션으로 행을 추가하고 `database.LANGUAGES`, `theme.FONTS`, `textutil.detect_language`를 확장한다.

## 스레드

SQLite 연결은 화면 스레드에서만 쓴다. Ollama 확인은 별도 스레드에서 하고 Qt 신호로 결과를 전달한다.
