@echo off
if /i "%~1"=="--node" goto node
if /i "%~1"=="--tui" goto terminal
call "%~dp0AutoScript.cmd" --demo --manage-plugins --sdk-v2 alas --sdk-v2 apas --open %*
exit /b %errorlevel%
:node
call "%~dp0AutoScript.cmd" --manage-plugins --sdk-v2 alas --sdk-v2 apas %*
exit /b %errorlevel%
:terminal
call "%~dp0AutoScript.cmd" --control %*
exit /b %errorlevel%
