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
  docker compose -f docker-compose.yml -f docker-compose.lite.yml down
) else if /i "%MODE%"=="remote" (
  docker compose -f docker-compose.remote.yml down
) else (
  docker compose down
)

echo.
echo Game Asset Studio stopped.
pause
