@echo off
setlocal
pushd "%~dp0"
if errorlevel 1 exit /b 1
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "python=%~dp0..\.venv\Scripts\python.exe"
if exist "%~dp0AutoScript.python.local" set /p "python="<"%~dp0AutoScript.python.local"
if not exist "%python%" goto missing
if "%~1"=="" (
  "%python%" -B -m autoscript_host --demo --open
) else (
  "%python%" -B -m autoscript_host %*
)
set "rc=%errorlevel%"
popd
if not "%rc%"=="0" pause
exit /b %rc%
:missing
echo Run pwsh -File tools\setup-local.ps1 first.
popd
pause
exit /b 1
