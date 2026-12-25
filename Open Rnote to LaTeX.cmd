@echo off
setlocal
cd /d "%~dp0"
python -c "import tkinter, PIL" 2>nul
if errorlevel 1 (
    echo Rnote to LaTeX needs Python with Tkinter and Pillow.
    echo If Python is installed, run: python -m pip install Pillow
    pause
    exit /b 1
)
if "%~1"=="" (
    start "" pythonw.exe -B "%~dp0rnote_to_latex.py" --choose
) else (
    start "" pythonw.exe -B "%~dp0rnote_to_latex.py" "%~1"
)
