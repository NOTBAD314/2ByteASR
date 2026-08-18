@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\install_shortcut.ps1"
if errorlevel 1 (
  echo.
  echo [FAILED] The desktop or taskbar launcher was not installed.
  pause
  exit /b 1
)

echo.
echo [OK] The desktop shortcut is ready and can be pinned to the taskbar.
pause
exit /b 0
