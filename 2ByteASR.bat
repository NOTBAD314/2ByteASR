@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0"
set "PACKAGED=%ROOT%dist\2ByteASR\2ByteASR.exe"
set "LAUNCHER=%ROOT%2ByteASR.exe"
set "PYW=%ROOT%.venv-main\Scripts\pythonw.exe"

if exist "%PACKAGED%" (
  start "2ByteASR" "%PACKAGED%" %*
  exit /b 0
)

if exist "%LAUNCHER%" (
  start "2ByteASR" "%LAUNCHER%" %*
  exit /b 0
)

if not exist "%PYW%" (
  echo [FAILED] The main Python environment is missing: .venv-main
  echo Run setup_2byteasr.bat first ^(or setup_environment.bat for environments only^).
  pause
  exit /b 1
)

echo [DEV] Developer / source mode: launching quick_start.py via pythonw.
start "2ByteASR-dev" "%PYW%" "%ROOT%quick_start.py" %*
exit /b 0
