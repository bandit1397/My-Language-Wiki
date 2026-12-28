# 데이터베이스

SQLite 파일 하나: `<사용자 데이터 폴더>\database\mlw.db`. 외래키를 항상 켠다.

## 현재 표 (스키마 버전 1)

| 표 | 내용 |
|---|---|
| languages | 언어 코드 |
| sources | 자료 출처, 라이선스, 종류(sample / dictionary / user / ai) |
| dictionary_entries | 표제어, 번체, 발음, 추정 난이도, 용법 |
| word_senses | 품사, 한국어 뜻, 원어 뜻풀이 |
| example_sentences | 예문, 발음, 해석 |
| word_relations | 유의어, 반의어, 관련어 |
| search_keys, search_fts | 검색 색인. 위 표에서 다시 만들 수 있다 |
| vocabulary | 개인 단어장. 사전이 바뀌어도 남도록 표시 내용을 복사해 둔다 |
| search_history | 검색 기록과 횟수 |
| saved_texts | 사용자가 저장한 원문. 고치지 않고 그대로 보관한다 |
| settings | 설정 |

## 마이그레이션

`PRAGMA user_version`이 적용된 개수이다. 각 항목은 하나의 트랜잭션이며 실패하면 되돌린다.
더 새로운 버전의 DB는 열지 않는다.

## 요구사항의 표 중 이후 단계에서 만들 것

쓰지 않는 빈 표를 미리 만들지 않는다.

| 단계 | 표 |
|---|---|
| 2 | pronunciations, word_forms, 한자 관련 표 |
| 4 | documents, document_versions, document_chunks |
| 5 | wiki_pages, wiki_links, embeddings, tags |
| 6 | grammar_entries, grammar_examples, reading_passages, questions, answers |
| 8 | learning_history, review_schedule, user_answers, mistakes |
| 9 | users(잠금 정보), audit_logs |
