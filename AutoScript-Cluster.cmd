@echo off
setlocal
pushd "%~dp0"
if errorlevel 1 exit /b 1
set "PYTHONUTF8=1"
set "python=%~dp0..\.venv\Scripts\python.exe"
if exist "%~dp0.venv\Scripts\python.exe" set "python=%~dp0.venv\Scripts\python.exe"
if exist "%~dp0AutoScript.python.local" set /p "python="<"%~dp0AutoScript.python.local"
if not exist "%python%" (
  echo Run setup-local.ps1 or create the project .venv first.
  popd
  exit /b 1
)
"%python%" -B tools\cluster_demo.py %*
set "rc=%errorlevel%"
popd
exit /b %rc%
