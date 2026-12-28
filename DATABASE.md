# 데이터베이스

개인 자료와 사전을 다른 파일로 나눈다.

## 개인 자료 (스키마 버전 2)

`<사용자 데이터 폴더>\database\mlw.db`. 외래키를 항상 켠다.

| 표 | 내용 |
|---|---|
| languages | 언어 코드 |
| vocabulary | 개인 단어장. 사전이 바뀌어도 남도록 표시 내용을 복사하고 `entry_key`로 사전과 연결한다 |
| search_history | 검색 기록과 횟수 |
| saved_texts | 사용자가 저장한 원문. 고치지 않고 그대로 보관한다 |
| sentence_notes | 문장별 해석과 메모. AI가 만든 것(`ai`)과 사용자가 쓴 것(`user`)을 따로 보관한다 |
| documents | 등록한 자료의 이름, 원래 위치, 해시, 처리 상태, 오류, 요약 정보(JSON) |
| document_parts | 쪽·슬라이드·시트별 글. `original`은 처음 읽은 글, `edited`는 사용자가 고친 글, `method`는 글자 인식 여부 |
| document_fts | 자료 전문 검색. `Documents.rebuild_index`로 다시 만들 수 있다 |
| watched_files | 감시 폴더에서 이미 등록한 파일. 지운 자료를 다시 등록하지 않게 한다 |
| settings | 설정 |

## 사전 (형식 2, 읽기 전용)

`mlw_dictionary.db`. 구조는 `mlw/db/dictionary.py`에 있다.

| 표 | 내용 |
|---|---|
| meta | 형식 번호, 만든 날짜 |
| sources | 출처, 라이선스, 역할 |
| entries | 표제어, 번체, 발음, 다른 표기, 시험 등급, 활용 종류, 사용 빈도 |
| korean | 한국어 뜻과 그 근거 종류 |
| senses | 원어 사전의 뜻풀이 |
| relations | 유의어, 반의어, 관련어 |
| examples, entry_examples | 예문과 번역, 문장별 출처 |
| search_keys, fts_char, fts_latin | 검색 색인 |
| hanja, hanja_keys | 한자 정보, 획순, 한자 검색 키 |

사전은 고치지 않고 `dictbuild`로 다시 만들어 교체한다. 색인이 손상된 경우에도 같다.

## 마이그레이션

`PRAGMA user_version`이 적용된 개수이다. 각 항목은 하나의 트랜잭션이며 실패하면 되돌린다.
더 새로운 버전의 DB는 열지 않는다.

## 요구사항의 표 중 이후 단계에서 만들 것

쓰지 않는 빈 표를 미리 만들지 않는다.

| 단계 | 표 |
|---|---|
| 4 | documents, document_versions, document_chunks |
| 5 | wiki_pages, wiki_links, embeddings, tags |
| 6 | grammar_entries, grammar_examples, reading_passages, questions, answers |
| 8 | learning_history, review_schedule, user_answers, mistakes |
| 9 | users(잠금 정보), audit_logs |
