@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Check fixed names across ALL projects, including stopped containers.
rem A missing folder label is not proof that this checkout owns a container.
set "FIXED=game-asset-studio game-asset-studio-ui game-asset-studio-audio"
set "LOCAL_NAMES="
set "LIST_OK="
set "FOREIGN="
rem One snapshot for both the fixed-name guard and Compose membership.
rem The first colon separates the name. Keep the entire path including its drive.
for /f "tokens=1,* delims=:" %%N in ('docker ps -a --format "{{.Names}}:{{.Label \"com.docker.compose.project.working_dir\"}}" ^&^& echo #ok') do (
  if "%%N"=="#ok" (
    set "LIST_OK=1"
  ) else if /i "%%O"=="%CD%" (
    call :add_local %%N
  ) else (
    for %%F in (%FIXED%) do if "%%N"=="%%F" (
      echo Cannot confirm this folder owns %%F. Use the original Studio folder.
      set "FOREIGN=1"
    )
  )
)
if not defined LIST_OK goto failed
if defined FOREIGN exit /b 1
endlocal & set "LOCAL_NAMES=%LOCAL_NAMES%"
exit /b 0

:add_local
set "LOCAL_NAMES=%LOCAL_NAMES% %1"
exit /b 0

:failed
echo Could not verify Studio container ownership. Check Docker Desktop.
exit /b 1
