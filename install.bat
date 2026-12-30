@echo off
setlocal
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopython
echo 1/3 Preparing the installer
%PY% -m venv .tools || goto nopython
.tools\Scripts\python.exe -m pip install --quiet uv || goto failed
echo 2/3 Setting up Python 3.12
.tools\Scripts\uv.exe venv --quiet --allow-existing --python 3.12 .venv || goto failed
echo 3/3 Downloading the AI libraries, about 300 MB
.tools\Scripts\uv.exe pip install --python .venv\Scripts\python.exe -r requirements.txt || goto failed
echo.
echo Done. Double-click start.bat to open HealthGuard AI.
pause
exit /b 0

:nopython
echo Python 3 is needed first. Get it from https://www.python.org/downloads/
echo Tick "Add python.exe to PATH" while installing, then run this file again.
pause
exit /b 1

:failed
echo.
echo The installation did not finish. Check your internet connection and the message above.
pause
exit /b 1
