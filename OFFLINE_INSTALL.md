# 인터넷이 없는 컴퓨터에 설치하기

## 준비물

- Windows 10(1809 이상) 또는 11, 64비트
- `MyLanguageWiki-0.2.0-win64.zip` (개발 컴퓨터의 `dist` 폴더에 생성됨)
- USB 등 파일을 옮길 방법과 디스크 여유 공간 1GB

사무실 컴퓨터에 USB나 외부 프로그램을 쓰는 것이 허용되는지 먼저 담당자에게 확인하세요.

## 순서

1. zip 파일을 USB에 복사하고 사무실 컴퓨터에서 압축을 풉니다.
2. `MyLanguageWiki` 폴더 **전체**를 원하는 위치에 둡니다. 예: `D:\MyLanguageWiki`
3. `selftest.bat`을 두 번 누릅니다. 메모장에 "모든 항목 정상"이 나와야 합니다.
4. `MyLanguageWiki.exe`를 실행합니다.

파이썬, 관리자 권한, 인터넷이 모두 필요 없습니다.

## 문제가 생기면

- **"Windows의 PC 보호" 화면:** 코드 서명이 없어서 나올 수 있습니다. 회사 정책으로 차단된 경우에는 담당자에게 문의하세요.
- **selftest에서 글꼴이 실패:** Windows에 해당 언어 글꼴이 없습니다. 담당자에게 일본어·중국어 글꼴 설치를 요청하세요.
- **그 외:** `selftest.bat` 결과와 `%LOCALAPPDATA%\MyLanguageWiki\logs\app.log`를 확인하세요. 로그에 학습 원문은 들어 있지 않습니다.

## 내 자료 위치와 백업

- 기본 위치: `%LOCALAPPDATA%\MyLanguageWiki`
- 휴대용: exe 옆에 빈 `portable.txt`를 만들면 exe 옆의 `MyLanguageWikiData`에 저장합니다.
- 백업: 프로그램을 끄고 위 폴더를 복사합니다. 암호화되지 않으므로 보관에 주의하세요.
- 새 버전: 프로그램을 끄고 프로그램 폴더만 교체합니다. 사전은 프로그램 폴더의 `dictionary`에 들어 있어 함께 바뀌고, 단어장은 그대로 남습니다. `MyLanguageWikiData`는 지우지 마세요.

## 로컬 AI (지금은 필요 없음)

2단계까지는 AI를 사용하는 기능이 없습니다. 3단계에서 Ollama 설치 파일과 모델을 USB로 옮기는 방법을 시험한 뒤 이 문서에 추가합니다.
