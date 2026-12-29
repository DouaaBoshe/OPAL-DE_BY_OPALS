@echo off
cd /d "%~dp0"
set PY=python
py -3.12 --version >nul 2>&1 && set PY=py -3.12
echo Using: %PY%
%PY% install_voice.py
