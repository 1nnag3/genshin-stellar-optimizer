@echo off
rem Opens the Genshin Planner in your browser. Close this window to stop it.
cd /d "%~dp0"
python -m streamlit run app\Home.py
pause
