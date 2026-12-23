@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=python"
if exist "%LOCALAPPDATA%\Programs\Python\Python313-VSCode\python.exe" set "PYTHON=%LOCALAPPDATA%\Programs\Python\Python313-VSCode\python.exe"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
if /i "%~1"=="test" (
    "%PYTHON%" -X utf8 -m unittest discover -s tests -v
) else (
    if /i not "%~2"=="--summary" (
        ollama list
        if errorlevel 1 goto failed
    )
    if /i "%~1"=="eval" (
        "%PYTHON%" -X utf8 evaluate.py %2 %3 %4 %5 %6 %7 %8 %9
    ) else (
        "%PYTHON%" -X utf8 server.py --open
    )
)
if not errorlevel 1 exit /b 0
:failed
pause
exit /b 1
