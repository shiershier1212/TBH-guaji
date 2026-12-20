@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    python -m venv .venv || goto failed
)
"%PY%" -m pip install -r requirements-build.txt || goto failed
"%PY%" -m unittest -q || goto failed
"%PY%" build_exe.py || goto failed
if /i not "%~1"=="--ci" start "" explorer.exe "%CD%\dist"
exit /b 0

:failed
echo Build failed. Check Python, network access and the errors above.
if /i not "%~1"=="--ci" pause
exit /b 1
