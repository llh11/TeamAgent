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

echo Python not found. Downloading a portable copy into deploy\.pyembed ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; $u=@('https://mirrors.huaweicloud.com/python/3.12.8/python-3.12.8-embed-amd64.zip','https://www.python.org/ftp/python/3.12.8/python-3.12.8-embed-amd64.zip'); foreach($x in $u){ try{ Invoke-WebRequest -UseBasicParsing $x -OutFile py.zip -TimeoutSec 180; if(Test-Path py.zip){break} }catch{ Write-Host ('download failed: '+$x) } }; if(Test-Path py.zip){ Expand-Archive py.zip .pyembed -Force; Remove-Item py.zip }"
if exist ".pyembed\python.exe" set "PY=.pyembed\python.exe"
if defined PY goto run

echo.
echo Could not get Python automatically.
echo Please install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH", then run this file again.
goto end

:run
echo Using: %PY%
%PY% deploy_all.py config.json

:end
echo.
pause
