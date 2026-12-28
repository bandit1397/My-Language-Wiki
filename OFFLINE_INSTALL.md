# 인터넷이 없는 컴퓨터에 설치하기

## 준비물

- Windows 10(1809 이상) 또는 11, 64비트
- `MyLanguageWiki-0.8.0-win64.zip` (개발 컴퓨터의 `dist` 폴더에 생성됨)
- USB 등 파일을 옮길 방법과 디스크 여유 공간 4GB (AI를 쓰면 8GB 추가)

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
- **selftest의 음성 항목이 "건너뜀":** 빈 메모리가 부족합니다. 다른 프로그램을 끄고 다시 실행하세요. 음성 기능은 빈 메모리가 1.1GB 이상일 때 작동합니다.
- **소리가 안 나거나 녹음이 안 됨:** Windows의 소리 설정에서 스피커와 마이크를 확인하고, 설정 > 개인 정보 > 마이크에서 데스크톱 앱의 사용을 허용하세요. 회사 정책으로 막혀 있으면 담당자에게 문의하세요.
- **MP3·동영상을 읽지 못함:** Windows N 에디션이나 서버에는 미디어 기능이 없습니다. WAV 파일은 읽을 수 있습니다.
- **그 외:** `selftest.bat` 결과와 `%LOCALAPPDATA%\MyLanguageWiki\logs\app.log`를 확인하세요. 로그에 학습 원문은 들어 있지 않습니다.

## 내 자료 위치와 백업

- 기본 위치: `%LOCALAPPDATA%\MyLanguageWiki`
- 휴대용: exe 옆에 빈 `portable.txt`를 만들면 exe 옆의 `MyLanguageWikiData`에 저장합니다.
- 등록한 자료: 원본의 사본이 위 폴더의 `documents`에 저장됩니다. 원본만큼 디스크를 더 씁니다.
- 백업: 프로그램을 끄고 위 폴더를 복사합니다. 암호화되지 않으므로 보관에 주의하세요.
- 새 버전: 프로그램을 끄고 프로그램 폴더만 교체합니다. 사전은 프로그램 폴더의 `dictionary`에 들어 있어 함께 바뀌고, 단어장은 그대로 남습니다. `MyLanguageWikiData`는 지우지 마세요.

## 로컬 AI (선택 사항)

사전, 한자, 단어장, 단어·문법 분석은 AI 없이 됩니다. AI는 문장 해석, AI 선생님의 답변, 작문 첨삭, 새 독해 지문, 학습 계획 제안에 씁니다.

> 아래 절차 중 모델 복사 도구는 시험했지만, **인터넷이 없는 컴퓨터에 설치해 끝까지 실행하는 것은 아직 시험하지 않았습니다.**
> 사무실 컴퓨터에 프로그램을 설치해도 되는지 먼저 담당자에게 확인하세요.

**필요한 메모리:** 모델 크기보다 약 1.4GB 많은 메모리가 비어 있어야 합니다. qwen3:4b는 약 3.7GB입니다.
전체 메모리가 아니라 *지금 비어 있는* 메모리입니다. 부족하면 프로그램이 AI를 실행하지 않고 알려 줍니다.

인터넷이 되는 컴퓨터에서:

1. https://ollama.com/download 에서 Windows용 설치 파일을 받아 USB에 넣습니다.
2. 이 저장소 폴더에서 모델을 USB로 복사합니다. (`E:`는 USB 드라이브)

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\export_model.ps1 -Model qwen3:4b -To E:\ollama-models
   ```

사무실 컴퓨터에서:

1. Ollama를 설치하고 작업 표시줄 아이콘에서 종료합니다.
2. USB의 `ollama-models` 안에 있는 `blobs`와 `manifests` 폴더를 `%USERPROFILE%\.ollama\models`에 복사합니다.
3. Ollama를 다시 켭니다. My Language Wiki 위쪽에 "로컬 AI: 켜짐 (모델 1개)"이 나오면 됩니다.
4. [SECURITY.md](SECURITY.md)의 "Ollama 클라우드 끄기"도 적용하세요.
