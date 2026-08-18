@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0"

echo ============================================
echo  2ByteASR model cache cleanup
echo ============================================
echo.
echo This removes Hugging Face .cache folders and the model registry file.
echo Downloaded model files are preserved and will not be downloaded again.
echo.
set /p "CONFIRM=Clean the model cache? [y/N]: "
if /i not "%CONFIRM%"=="y" (
  echo Cancelled.
  exit /b 0
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$root='%ROOT%models'; if (Test-Path $root) { Get-ChildItem $root -Recurse -Directory -Filter .cache -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force; Remove-Item (Join-Path $root '.twobyteasr-models.json') -Force -ErrorAction SilentlyContinue; Write-Host '[OK] Model cache cleaned.' } else { Write-Host '[INFO] models directory does not exist; nothing to clean.' }"
if errorlevel 1 (
  echo [FAILED] Model cache cleanup failed.
  pause
  exit /b 1
)
echo.
echo Run download_models.bat to verify or repair the model files.
pause
exit /b 0
