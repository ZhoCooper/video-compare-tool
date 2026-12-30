@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=<local-tool-path>"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0video_compare_tool.py"
if errorlevel 1 pause
