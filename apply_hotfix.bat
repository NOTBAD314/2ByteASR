@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0"
set "ZIP=%~1"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\apply_hotfix.ps1" -ZipPath "%ZIP%" -Root "%ROOT%"
if errorlevel 1 (
  echo.
  echo [FAILED] Hotfix application failed. Review the error above.
  pause
  exit /b 1
)
echo.
echo Hotfix completed. You can start 2ByteASR now.
pause
exit /b 0
