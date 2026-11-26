@echo off
rem Opens the Genshin Planner in your browser. Close this window to stop it.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m streamlit run app\Home.py
) else (
    python -m streamlit run app\Home.py
)
pause
