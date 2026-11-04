@echo off
cd /d "%~dp0"
python multi_env_sql_runner.py
if errorlevel 1 pause
