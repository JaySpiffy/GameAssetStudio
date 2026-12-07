@echo off
setlocal
cd /d "%~dp0"

set "MODE=%~1"
if "%MODE%"=="" if exist ".env" (
  for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
    if /i "%%A"=="STUDIO_MODE" set "MODE=%%B"
  )
)
if "%MODE%"=="" set "MODE=standard"

if /i "%MODE%"=="lite" (
  echo Starting Game Asset Studio in LITE mode ^(12 GB VRAM / 16-32 GB RAM^)...
  docker compose -f docker-compose.yml -f docker-compose.lite.yml up -d
) else if /i "%MODE%"=="remote" (
  echo Starting Game Asset Studio in REMOTE mode ^(CPU UI -^> remote ComfyUI^)...
  docker compose -f docker-compose.remote.yml up -d
) else (
  echo Starting Game Asset Studio in STANDARD mode...
  docker compose up -d
)

echo.
echo Studio Dashboard: http://127.0.0.1:8190
if /i not "%MODE%"=="remote" echo ComfyUI Engine:   http://127.0.0.1:8188
pause
