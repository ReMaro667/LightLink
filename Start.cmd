@echo off
setlocal
cd /d "%~dp0"
set "PY=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\pythonw.exe"
if not exist "%PY%" set "PY=pythonw.exe"
if exist ".tools\winenv\Scripts\pythonw.exe" set "PY=%CD%\.tools\winenv\Scripts\pythonw.exe"
where codex.exe >nul 2>nul
if errorlevel 1 for /f "delims=" %%i in ('dir /b /ad /o:d "%LOCALAPPDATA%\OpenAI\Codex\bin"') do if exist "%LOCALAPPDATA%\OpenAI\Codex\bin\%%i\codex.exe" set "PATH=%LOCALAPPDATA%\OpenAI\Codex\bin\%%i;%PATH%"
start "" "%PY%" -B windows_host.py %*
