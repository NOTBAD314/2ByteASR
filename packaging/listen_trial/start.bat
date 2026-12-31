@echo off
rem 2ByteASR listen-check trial. Double-click to start. Everything the program writes goes to "data"
rem and "labels" next to this file; the daily program, its settings and its memory are not touched.
rem Uses program\2ByteASR.exe when it is there, else the source tree of the machine it was built on.
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
set "TRIAL=%~dp0"
if "%TRIAL:~-1%"=="\" set "TRIAL=%TRIAL:~0,-1%"

rem Nothing set for another copy of the program may reach this one, and no key either.
for /f "delims==" %%V in ('set TWOBYTEASR_ 2^>nul') do set "%%V="
for /f "delims==" %%V in ('set 2BYTEASR_ 2^>nul') do set "%%V="
for /f "delims==" %%V in ('set 2^>nul ^| findstr /R /I "^[^=]*API_KEY= ^[^=]*_TOKEN= ^[^=]*_SECRET="') do set "%%V="

rem Where the program keeps the user's things.
set "DATA=%TRIAL%\data"
for %%D in (local roaming temp cache models) do if not exist "%DATA%\%%D" mkdir "%DATA%\%%D"
if not exist "%TRIAL%\labels" mkdir "%TRIAL%\labels"
if not exist "%DATA%\temp" goto :readonly
set "2BYTEASR_USER_DATA_ROOT=%DATA%\local"
set "LOCALAPPDATA=%DATA%\local"
set "APPDATA=%DATA%\roaming"
set "TEMP=%DATA%\temp"
set "TMP=%DATA%\temp"
set "2BYTEASR_MODEL_ROOT=%DATA%\models"
set "HF_HOME=%DATA%\cache\huggingface"
set "HF_HUB_CACHE=%DATA%\cache\huggingface\hub"
set "HF_MODULES_CACHE=%DATA%\cache\huggingface\modules"
set "MODELSCOPE_CACHE=%DATA%\cache\modelscope"
set "TORCH_HOME=%DATA%\cache\torch"
set "UV_CACHE_DIR=%DATA%\cache\uv"
set "XDG_CACHE_HOME=%DATA%\cache"

rem No update check, no download, no first-run pages, no search of the disks for models.
set "TWOBYTEASR_DISABLE_UPDATE_CHECK=1"
set "TWOBYTEASR_SKIP_FIRST_RUN_WIZARD=1"
set "TWOBYTEASR_SKIP_COMMUNITY_POPUP=1"
set "TWOBYTEASR_BUNNY_RESIDENT=0"
set "2BYTEASR_DISABLE_DRIVE_SCAN=1"
set "HF_HUB_OFFLINE=1"
set "TRANSFORMERS_OFFLINE=1"

if exist "%TRIAL%\program\2ByteASR.exe" (
  start "" /D "%TRIAL%\program" "%TRIAL%\program\2ByteASR.exe" --listen-trial "%TRIAL%"
  exit /b 0
)
set "SRC=@SOURCE_TREE@"
set "PY=@PYTHONW@"
if not exist "%SRC%\quick_start.py" goto :missing
if not exist "%PY%" goto :missing
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
start "" /D "%SRC%" "%PY%" -X utf8 quick_start.py --listen-trial "%TRIAL%"
exit /b 0

:missing
echo.
echo   program\2ByteASR.exe is not in this folder, so the trial cannot start.
echo   Copy the whole trial folder again, including "program".
echo.
pause
exit /b 1

:readonly
echo.
echo   This folder cannot be written to, so your answers could not be saved.
echo   Copy the whole trial folder to a place you can write to, then try again.
echo.
pause
exit /b 1
