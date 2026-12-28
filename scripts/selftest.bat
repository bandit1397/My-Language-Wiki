@echo off
cd /d "%~dp0"
echo Checking... please wait.
start /wait "" "MyLanguageWiki.exe" --self-test "%TEMP%\mlw_selftest.txt"
notepad "%TEMP%\mlw_selftest.txt"
