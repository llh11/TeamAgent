@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PY="
python --version >nul 2>nul && set "PY=python"
if defined PY goto run
py -3 --version >nul 2>nul && set "PY=py -3"
if defined PY goto run
if exist ".pyembed\python.exe" set "PY=.pyembed\python.exe"
if defined PY goto run
echo Python not found. Run the deploy bat once first.
goto end
:run
echo Updating hub only (keeps members, tasks, repo, budget data) ...
%PY% update_hub.py hub
:end
echo.
pause
