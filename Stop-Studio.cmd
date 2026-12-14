@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if exist ".env.studio" goto guided

set "MODE=%~1"
if "%MODE%"=="" if exist ".env" (
  for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
    if /i "%%A"=="STUDIO_MODE" set "MODE=%%B"
  )
)
if "%MODE%"=="" set "MODE=standard"

set "COMPOSE=docker compose"
if /i "%MODE%"=="lite" set "COMPOSE=docker compose -f docker-compose.yml -f docker-compose.lite.yml"
if /i "%MODE%"=="remote" set "COMPOSE=docker compose -f docker-compose.remote.yml"

call scripts\check-studio-owner.cmd
if errorlevel 1 exit /b 1

call :find_other_copies
if defined OTHER_COPIES (
  echo Stopping only this Studio's containers so the other copy keeps running.
  docker stop game-asset-studio-ui game-asset-studio-audio game-asset-studio
) else (
  %COMPOSE% down
)

echo.
echo Spiffy Asset Studio stopped.
pause
exit /b 0

:find_other_copies
rem Containers that Docker Compose counts as part of this project but that are not this
rem Studio's own three (for example a second copy or preview started from another folder
rem with the same name). "down" or "up" here would stop or replace them.
set "OTHER_COPIES="
for /f "usebackq delims=" %%N in (`%COMPOSE% ps -a --format "{{.Name}}" 2^>nul`) do (
  if /i not "%%N"=="game-asset-studio" if /i not "%%N"=="game-asset-studio-ui" if /i not "%%N"=="game-asset-studio-audio" (
    set "OTHER_COPIES=1"
    echo   Another copy's container shares this Docker project: %%N
  )
)
exit /b 0

:guided
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0scripts\setup_studio.ps1" -Action Stop
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
