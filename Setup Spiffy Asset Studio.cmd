@echo off
setlocal
cd /d "%~dp0" || exit /b 1
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0scripts\setup_studio.ps1"
if errorlevel 1 (
  echo Setup could not finish. Review the message above and retry.
  pause
  exit /b 1
)
exit /b 0
