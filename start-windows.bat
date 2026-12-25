@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist "paper_review_desk\__main__.py" goto unzip
set "PY="
for %%C in ("py -3" "python" "python3") do call :try %%C
if not defined PY goto missing
%PY% -m paper_review_desk
if errorlevel 1 pause
exit /b

:try
if defined PY exit /b
%~1 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 set "PY=%~1"
exit /b

:unzip
echo 请先把下载的压缩包全部解压，再双击解压后文件夹里的 start-windows.bat。
pause
exit /b 1

:missing
echo 需要 Python 3.10 或更新的版本。
echo 接下来会打开下载页面。安装时请勾选 Add python.exe to PATH，装好后再双击本文件。
pause
start "" https://www.python.org/downloads/
exit /b 1
