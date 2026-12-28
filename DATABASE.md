# 데이터베이스

개인 자료와 사전을 다른 파일로 나눈다.

## 개인 자료 (스키마 버전 9)

`<사용자 데이터 폴더>\database\mlw.db`. 외래키를 항상 켠다.

| 표 | 내용 |
|---|---|
| languages | 언어 코드 |
| vocabulary | 개인 단어장. 사전이 바뀌어도 남도록 표시 내용을 복사하고 `entry_key`로 사전과 연결한다 |
| search_history | 검색 기록과 횟수 |
| saved_texts | 사용자가 저장한 원문. 고치지 않고 그대로 보관한다 |
| sentence_notes | 문장별 해석과 메모. AI가 만든 것(`ai`)과 사용자가 쓴 것(`user`)을 따로 보관한다 |
| documents | 등록한 자료의 이름, 원래 위치, 해시, 처리 상태, 오류, 요약 정보(JSON) |
| document_parts | 쪽·슬라이드·시트별 글. `original`은 처음 읽은 글, `edited`는 사용자가 고친 글, `method`는 text·ocr·speech |
| audio_segments | 음성 자료의 문장별 시작·끝 시각과 인식한 글 |
| document_fts | 자료 전문 검색. `Documents.rebuild_index`로 다시 만들 수 있다 |
| watched_files | 감시 폴더에서 이미 등록한 파일. 지운 자료를 다시 등록하지 않게 한다 |
| wiki_pages | Wiki 문서와 정보. `author`는 user, auto, ai. `origin`은 자동으로 만든 근거 |
| wiki_versions | 저장할 때마다 남는 이전 내용 |
| wiki_tags, wiki_links | 태그, `[[링크]]`. 링크는 본문에서 다시 만들 수 있다 |
| wiki_proposals | 승인을 기다리는 변경 |
| wiki_dismissed | 사용자가 지운 자동 문서. 다시 만들지 않는다 |
| wiki_exports | 내보낸 파일의 해시. 밖에서 고쳤는지 확인한다 |
| wiki_fts | Wiki 전문 검색. `Wiki.rebuild_index`로 다시 만들 수 있다 |
| embeddings | 의미 검색 벡터. 지워도 다시 만들어진다 |
| reading_passages | 독해 지문과 문제(JSON). `kind`는 builtin, ai. `day`는 자동으로 준비한 날짜 |
| study_answers | 문법·독해·문장 받아쓰기를 푼 기록 |
| review_schedule | 단어의 다음 복습 시각(UTC)과 FSRS 값. 단어를 지우면 함께 지워진다 |
| learning_history | 단어 문제를 푼 기록. 단어를 지워도 남는다 |
| study_time | 날짜와 메뉴별 공부 시간(초) |
| audit_logs | 잠금, 암호 변경, 백업, 복원, 내보내기를 한 시각. 제목이나 파일 이름은 적지 않는다. 최근 1,000개 |
| teacher_chats | AI 선생님에게 한 질문, 찾은 자료, 답 |
| writings | 작문과 AI 첨삭 |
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

## 암호화

암호를 걸면 `mlw.db`를 SQLCipher 4 형식으로 바꾼다. 표의 구조는 같다. 열쇠 정보는 DB 밖의 `security.json`에 있고, 같은 내용을 `database\security-copy.json`에도 둔다.
두 파일이 모두 없으면 암호를 알아도 열 수 없으므로 지우지 않는다. 백업에는 함께 들어간다.

## 요구사항의 표 중 만들지 않은 것

- users: 한 사람이 쓰는 프로그램이고, 잠금 정보는 DB를 열기 전에 필요하므로 `security.json`에 둔다.
