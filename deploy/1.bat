@echo off
chcp 65001 >nul
cd /d "%~dp0"
python deploy_all.py config.json
echo.
pause
