@echo off
rem Puts the laptop on the same Wi-Fi as the robot. Change the two lines here AND in firmware\OPALS\OPALS.ino together.
set "WIFI_NAME=YOUR_WIFI_NAME"
set "WIFI_PASS=YOUR_WIFI_PASSWORD"
if "%WIFI_NAME%"=="YOUR_WIFI_NAME" exit /b 0
netsh wlan show interfaces | findstr /r /c:"^ *SSID *: %WIFI_NAME% *$" >nul 2>&1
if not errorlevel 1 goto joined
netsh wlan show profile name="%WIFI_NAME%" >nul 2>&1
if not errorlevel 1 goto connect
set "XML=%TEMP%\opalide_wifi.xml"
> "%XML%" echo ^<?xml version="1.0"?^>
>>"%XML%" echo ^<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1"^>
>>"%XML%" echo ^<name^>%WIFI_NAME%^</name^>^<SSIDConfig^>^<SSID^>^<name^>%WIFI_NAME%^</name^>^</SSID^>^</SSIDConfig^>
>>"%XML%" echo ^<connectionType^>ESS^</connectionType^>^<connectionMode^>auto^</connectionMode^>
>>"%XML%" echo ^<MSM^>^<security^>^<authEncryption^>^<authentication^>WPA2PSK^</authentication^>^<encryption^>AES^</encryption^>^<useOneX^>false^</useOneX^>^</authEncryption^>
>>"%XML%" echo ^<sharedKey^>^<keyType^>passPhrase^</keyType^>^<protected^>false^</protected^>^<keyMaterial^>%WIFI_PASS%^</keyMaterial^>^</sharedKey^>^</security^>^</MSM^>
>>"%XML%" echo ^</WLANProfile^>
netsh wlan add profile filename="%XML%" user=current >nul 2>&1
del "%XML%" >nul 2>&1
:connect
echo Joining Wi-Fi "%WIFI_NAME%" ...
netsh wlan connect name="%WIFI_NAME%" >nul 2>&1
ping -n 9 127.0.0.1 >nul
netsh wlan show interfaces | findstr /r /c:"^ *SSID *: %WIFI_NAME% *$" >nul 2>&1
if not errorlevel 1 goto joined
echo.
echo  !! The laptop could not join Wi-Fi "%WIFI_NAME%". Turn the hotspot on (2.4 GHz) and choose it from the Wi-Fi icon.
echo.
goto end
:joined
echo Wi-Fi: "%WIFI_NAME%"  OK
ping -n 1 -w 3000 8.8.8.8 >nul 2>&1
if errorlevel 1 echo  !! This Wi-Fi seems to have NO internet - the robot cannot talk without it.
:end
exit /b 0
