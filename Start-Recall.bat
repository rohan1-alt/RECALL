@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
echo Preparing Recall for Windows...
py -3.12 -m venv .venv
if errorlevel 1 python -m venv .venv
if errorlevel 1 goto failed
:install
if exist ".venv\recall-ready" goto launch
echo Installing local search and OCR packages. Internet is needed for this step.
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo ready > ".venv\recall-ready"
:launch
echo Keep this window open while using Recall. Press Ctrl+C here to stop.
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto failed
exit /b 0
:failed
echo Setup or launch failed. Check the error above. Use 64-bit Python 3.12 with pip and Tk.
pause
exit /b 1
