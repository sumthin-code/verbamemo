@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem Look for make_clean.py next to this bat, then in the default skill directory.
set "TOOL=%~dp0make_clean.py"
if not exist "%TOOL%" set "TOOL=%USERPROFILE%\.workbuddy\skills\interview-notes\tools\make_clean.py"

if not exist "%TOOL%" (
    echo make_clean.py not found.
    echo Put this bat next to make_clean.py, or install the skill under %%USERPROFILE%%\.workbuddy\skills\interview-notes.
    pause
    exit /b 1
)

python "%TOOL%"
echo.
pause
