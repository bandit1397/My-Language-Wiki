# 구조

```
mlw/
  app.py            시작, 오류 처리, --self-test
  core/             화면과 무관한 기능
    netguard.py     외부 네트워크 차단
    paths.py        사용자 데이터 위치
    search.py       통합 검색
    japanese.py     일본어 활용표와 활용형의 원형 찾기
    english.py      영어 규칙 변화형의 원형 찾기
    textutil.py     정규화, 초성, 병음, 언어 감지, 문장 분리
    ollama.py       로컬 AI 상태
    explain.py      로컬 AI 해석: 메모리 확인, 요청, 응답 검사, 취소
    hardware.py     컴퓨터 사양
    applog.py       원문을 남기지 않는 오류 기록
  nlp/              AI 없이 하는 문장 분석
    japanese.py     SudachiPy + 조사·조동사·문형 규칙
    chinese.py      사전과 빈도로 단어 나누기, pypinyin, spaCy, 문법 규칙
    english.py      spaCy 구문 분석, 절과 구, 문법 규칙
    hangul.py       한글 발음 표기 (참고용)
  db/
    schema.py       개인 자료의 마이그레이션
    database.py     개인 자료 읽기·쓰기
    dictionary.py   사전 파일의 구조, 쓰기(만들 때만), 읽기
  data/             내장 샘플 사전 (사전 파일이 없을 때와 시험용)
  ui/               PySide6 화면 (pages/ 에 메뉴별 화면)
dictbuild/          사전 원본 내려받기와 변환. 개발 컴퓨터에서만 쓰며 배포본에 넣지 않는다
scripts/            배포본 만들기
tests/
```

의존 방향은 `ui → core/search → db/dictionary → core/textutil`, `ui → db/database`이다.

## 두 개의 데이터베이스

- `mlw.db`: 개인 자료. 읽고 쓴다.
- `mlw_dictionary.db`: 사전. 읽기 전용(immutable)으로 연다. 통째로 교체할 수 있고, 단어장은 `jmdict:1358280` 같은 고유 키로 연결한다.
  키가 사라지면 표기와 발음으로 다시 찾는다.

사전을 찾는 순서: 환경변수 `MLW_DICTIONARY` → exe 옆 `dictionary\` (개발 중에는 `dictdata\`) → 사용자 데이터 폴더의 `dictionary\`.
없거나 손상되면 샘플 사전으로 실행하고 홈 화면에 알린다.

## 검색 순서

1. 입력을 정규화한다: 전각·반각, 대소문자, 가타카나→히라가나. 병음은 성조와 공백을 없앤다.
2. 정확히 일치하는 키 → 활용형의 원형 → 앞부분 일치 → 부분 일치(FTS5) 순으로 모은다.
3. 결과가 거의 없으면 글자 조각이 많이 겹치는 키를 골라 유사도를 계산한다.
4. 같은 단계에서는 사용 빈도(wordfreq)가 높은 단어가 먼저 나온다.

부분 검색 색인은 두 가지이다. 한글·한자·가나는 한 글자씩 나눠 1글자부터, 알파벳은 3글자 단위로 색인한다.
개발 컴퓨터(SSD 여부 미확인)에서 느린 검색도 두 번째부터 0.5초 이내임을 시험한다.

## 한국어 뜻의 종류 (`korean.kind`)

| 값 | 뜻 | 화면 표시 |
|---|---|---|
| direct | 한국어기초사전이 이 단어를 대역어로 적은 경우 | 한국어 뜻 |
| ambiguous | 위와 같지만 발음이 여러 개인 중국어 단어 | 주의 문구와 함께 |
| cognate | 한자가 같은 한국어 한자어 | 뜻이 아니라 별도 항목, "뜻은 다를 수 있음" |
| sample | 내장 샘플 | |

## 언어 추가

`languages` 표에 마이그레이션으로 행을 추가하고 `database.LANGUAGES`, `theme.FONTS`, `textutil.detect_language`를 확장한다.

## 스레드

개인 자료의 SQLite 연결은 화면 스레드에서만 쓴다. 문장 분석은 사전을 따로 하나 더 열어(`Dictionary.clone`) 작업 스레드에서 한다.
Ollama 확인과 AI 해석도 각각 별도 스레드에서 하고 Qt 신호로 결과를 전달한다.

## 문장 분석과 AI의 역할

- 단어, 발음, 품사, 활용, 문장 성분, 문법 항목은 분석기와 규칙으로 찾는다. AI에 맡기지 않는다.
- AI는 해석, 직역, 짧은 해설, 예문만 만든다. 원문에 없는 표현을 설명한 항목은 버린다.
- AI 결과(`kind='ai'`)와 사용자가 쓴 해석(`kind='user'`)은 따로 저장한다. 고쳐도 AI의 원래 답이 남는다.
- 모델을 올리기 전에 `모델 크기 + 1.2GB`가 비어 있는지 확인한다. 이 확인을 없애지 않는다. CPU로만 실행하고 코어 하나를 남긴다.
