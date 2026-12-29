@echo off
cd /d "%~dp0"
if exist connect_wifi.bat call connect_wifi.bat
set PY=python
py -3.12 --version >nul 2>&1 && set PY=py -3.12
echo Using: %PY%
%PY% --version
echo Installing requirements (first time only)...
%PY% -m pip install -r requirements.txt
if not exist "models\whisper-base\model.bin" echo.
if not exist "models\whisper-base\model.bin" echo  NOTE: Arabic/English voice not installed yet - double-click install_voice.bat
if not exist "models\piper" echo  NOTE: robot voice not installed yet - double-click install_voice.bat
echo.
%PY% server.py
pause
