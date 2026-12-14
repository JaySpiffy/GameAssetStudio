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
  echo.
  echo Not starting: starting now could stop or replace the other copy listed above.
  echo Give that copy its own project name, for example set COMPOSE_PROJECT_NAME=my-preview
  echo in its .env file, or stop it first. Your models and projects have not been changed.
  pause
  exit /b 1
)

if /i "%MODE%"=="lite" (
  echo Starting Spiffy Asset Studio in LITE mode ^(12 GB VRAM / 16-32 GB RAM^)...
) else if /i "%MODE%"=="remote" (
  echo Starting Spiffy Asset Studio in REMOTE mode ^(CPU UI -^> remote ComfyUI^)...
) else (
  echo Starting Spiffy Asset Studio in STANDARD mode...
)
%COMPOSE% up -d

set "START_RESULT=%ERRORLEVEL%"
if not "%START_RESULT%"=="0" (
  echo Docker Compose failed. Review the error above; setup is not ready.
  exit /b %START_RESULT%
)

echo.
echo Containers started. Use Setup Diagnostics to check services, dependencies and installed models.
echo Neural audio weights require a separate explicit setup step; built-in procedural audio needs no model download.
echo Studio Dashboard: http://127.0.0.1:8190
if /i not "%MODE%"=="remote" echo ComfyUI Engine:   http://127.0.0.1:8188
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
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0scripts\setup_studio.ps1" -Action Start
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
