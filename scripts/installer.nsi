; 설치 프로그램. build_installer.ps1 이 부른다. 관리자 권한과 인터넷이 필요 없다.
; 내 자료(%LOCALAPPDATA%\MyLanguageWiki)는 설치할 때도 지울 때도 건드리지 않는다.
Unicode true
!include MUI2.nsh
!include FileFunc.nsh
!include LogicLib.nsh

!define NAME "My Language Wiki"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MyLanguageWiki"
Name "${NAME}"
OutFile "${OUT}"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\MyLanguageWiki"
InstallDirRegKey HKCU "${KEY}" "InstallLocation"
SetCompressor zlib
ManifestDPIAware true
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1042 "ProductName" "${NAME}"
VIAddVersionKey /LANG=1042 "FileDescription" "${NAME} 설치"
VIAddVersionKey /LANG=1042 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1042 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1042 "LegalCopyright" "LICENSES.md 참고"

!define MUI_ABORTWARNING
!define MUI_ICON "app.ico"
!define MUI_UNICON "app.ico"
!define MUI_WELCOMEPAGE_TEXT "인터넷이 없어도 되는 외국어 학습 프로그램을 설치합니다.$\r$\n$\r$\n관리자 권한은 필요 없습니다. 회사 컴퓨터라면 프로그램을 설치해도 되는지 먼저 담당자에게 확인하세요.$\r$\n$\r$\n이미 설치되어 있으면 프로그램만 새것으로 바꾸고, 단어장과 등록한 자료는 그대로 둡니다. My Language Wiki가 켜져 있으면 먼저 끄세요."
!define MUI_FINISHPAGE_RUN "$INSTDIR\MyLanguageWiki.exe"
!define MUI_FINISHPAGE_RUN_TEXT "지금 실행"
!define MUI_FINISHPAGE_SHOWREADME ""
!define MUI_FINISHPAGE_SHOWREADME_TEXT "바탕 화면에 바로 가기 만들기"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION DesktopShortcut
!define MUI_UNCONFIRMPAGE_TEXT_TOP "프로그램만 지웁니다. 단어장과 등록한 자료는 지우지 않습니다."
!insertmacro MUI_PAGE_WELCOME
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE CheckFolder
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Korean"

; 프로그램이 켜져 있으면 실행 파일을 열 수 없다
!macro StopIfRunning
  ${If} ${FileExists} "$INSTDIR\MyLanguageWiki.exe"
    ClearErrors
    FileOpen $0 "$INSTDIR\MyLanguageWiki.exe" a
    ${If} ${Errors}
      MessageBox MB_OK|MB_ICONSTOP "My Language Wiki가 켜져 있습니다. 끄고 다시 시도해 주세요." /SD IDOK
      SetErrorLevel 3
      Quit
    ${EndIf}
    FileClose $0
  ${EndIf}
!macroend

; 프로그램이 만든 것만 지운다. portable.txt 와 MyLanguageWikiData 는 남는다
!macro RemoveProgram
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\dictionary"
  RMDir /r "$INSTDIR\licenses"
  Delete "$INSTDIR\MyLanguageWiki.exe"
  Delete "$INSTDIR\selftest.bat"
  Delete "$INSTDIR\사용방법.txt"
  Delete "$INSTDIR\사용설명서.html"
  Delete "$INSTDIR\LICENSES.md"
!macroend

; 다른 파일이 든 폴더를 골랐으면 그 안에 새 폴더를 만든다
Function CheckFolder
  ${IfNot} ${FileExists} "$INSTDIR\MyLanguageWiki.exe"
    ${DirState} "$INSTDIR" $0
    ${If} $0 == 1
      StrCpy $INSTDIR "$INSTDIR\MyLanguageWiki"
      MessageBox MB_OKCANCEL "고른 폴더에 다른 파일이 있어 이 폴더에 설치합니다.$\r$\n$INSTDIR" /SD IDOK IDOK +2
      Abort
    ${EndIf}
  ${EndIf}
FunctionEnd

Function DesktopShortcut
  CreateShortcut "$DESKTOP\${NAME}.lnk" "$INSTDIR\MyLanguageWiki.exe"
FunctionEnd

Section
  !insertmacro StopIfRunning
  ${If} ${FileExists} "$INSTDIR\MyLanguageWiki.exe"  ; 다른 프로그램의 폴더를 비우지 않는다
    !insertmacro RemoveProgram
  ${EndIf}
  ClearErrors
  SetOutPath "$INSTDIR"
  File /r "${SOURCE}\*.*"
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONSTOP "파일을 모두 복사하지 못했습니다. 디스크 여유 공간을 확인하고 다시 설치해 주세요. 내 자료는 그대로입니다." /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\${NAME}"
  CreateShortcut "$SMPROGRAMS\${NAME}\${NAME}.lnk" "$INSTDIR\MyLanguageWiki.exe"
  CreateShortcut "$SMPROGRAMS\${NAME}\사용 설명서.lnk" "$INSTDIR\사용설명서.html"
  CreateShortcut "$SMPROGRAMS\${NAME}\설치 점검.lnk" "$INSTDIR\selftest.bat"
  WriteRegStr HKCU "${KEY}" "DisplayName" "${NAME}"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\MyLanguageWiki.exe"
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  WriteRegDWORD HKCU "${KEY}" "EstimatedSize" $0
SectionEnd

Section Uninstall
  ; 엉뚱한 폴더에서 실행되면 아무것도 지우지 않는다
  ${IfNot} ${FileExists} "$INSTDIR\MyLanguageWiki.exe"
    MessageBox MB_OK|MB_ICONSTOP "이 폴더에 My Language Wiki가 없습니다." /SD IDOK
    Quit
  ${EndIf}
  !insertmacro StopIfRunning
  !insertmacro RemoveProgram
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$DESKTOP\${NAME}.lnk"
  RMDir /r "$SMPROGRAMS\${NAME}"
  DeleteRegKey HKCU "${KEY}"
  MessageBox MB_OK "프로그램을 지웠습니다.$\r$\n단어장과 등록한 자료는 남아 있습니다. 필요 없으면 직접 지우세요.$\r$\n$\r$\n$LOCALAPPDATA\MyLanguageWiki" /SD IDOK
SectionEnd
