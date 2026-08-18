@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0"
set "PYW=%ROOT%.venv-main\Scripts\pythonw.exe"
set "LAUNCHER=%ROOT%2ByteASR.exe"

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

start "2ByteASR" "%PYW%" "%ROOT%quick_start.py" %*
exit /b 0
