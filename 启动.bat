@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Python 走 PATH；本机解释器不在 PATH 时，手动把下面的启动命令改成自己的 python.exe 绝对路径
where python >nul 2>nul
if %errorlevel%==0 (
  python "%~dp0video_compare_tool.py"
) else (
  py -3.12 "%~dp0video_compare_tool.py"
)
if errorlevel 1 pause
