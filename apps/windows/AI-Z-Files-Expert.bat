@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
set "TARGET=%~1"
powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%launch_aifm.ps1" -Target "%TARGET%"
endlocal
