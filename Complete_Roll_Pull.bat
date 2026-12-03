@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Complete Roll Pull

set "ROLL_ACTION=%~1"
if not defined ROLL_ACTION goto menu
if /I "%ROLL_ACTION%"=="check" goto check
if /I "%ROLL_ACTION%"=="demo" goto demo
if /I "%ROLL_ACTION%"=="test" goto test
if /I "%ROLL_ACTION%"=="report" goto report
if /I "%ROLL_ACTION%"=="positions" goto positions
if /I "%ROLL_ACTION%"=="send" goto send
echo Unknown action: %ROLL_ACTION%
echo Usage: %~nx0 [check^|demo^|test^|report^|send^|positions]
pause
exit /b 2

:menu
cls
echo ============================================================
echo                  COMPLETE ROLL PULL
echo ============================================================
echo.
echo   1  Check configuration only - no Bloomberg or Outlook
echo   2  Demo - synthetic OI, official public pull, Outlook draft
echo   3  Test - live Bloomberg data, Outlook draft, no send
echo   4  Build live report only - no Outlook
echo   5  Production - live report and send through Outlook
echo   6  Fund positions and index rolls - public data only
echo   Q  Exit
echo.
choice /C 123456Q /N /M "Select an option: "
if errorlevel 7 exit /b 0
if errorlevel 6 goto positions
if errorlevel 5 goto send
if errorlevel 4 goto report
if errorlevel 3 goto test
if errorlevel 2 goto demo
if errorlevel 1 goto check
exit /b 2

:check
title Complete Roll Pull - Check Configuration
set "SUCCESS_MESSAGE=Configuration is valid. No Bloomberg request or Outlook message was created."
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -ListProducts
goto finish

:demo
title Complete Roll Pull - Demo Draft
set "SUCCESS_MESSAGE=Demo completed. Synthetic OI and the official public pull were opened in an Outlook draft and were not sent."
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -EmailMode display -Demo -RefreshPublicInDemo
goto finish

:test
title Complete Roll Pull - Live Test Draft
set "SUCCESS_MESSAGE=Live test completed. The Outlook draft was opened and was not sent."
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -EmailMode display
goto finish

:report
title Complete Roll Pull - Build Live Report
set "SUCCESS_MESSAGE=Live report completed. No Outlook message was created."
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -EmailMode none
goto finish

:positions
title Complete Roll Pull - Fund Positioning
set "SUCCESS_MESSAGE=Fund positioning report saved to the HTML path above."
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -Positions
goto finish

:send
title Complete Roll Pull - Production Send
echo.
echo WARNING: This option builds the live report and sends it through Classic Outlook.
set "SEND_CONFIRMATION="
set /P "SEND_CONFIRMATION=Type SEND to continue: "
if /I not "%SEND_CONFIRMATION%"=="SEND" (
  echo Production send cancelled.
  pause
  exit /b 0
)
set "SUCCESS_MESSAGE=Production completed and Outlook was asked to send the message."
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -EmailMode send
goto finish

:finish
set "ROLL_EXIT=%ERRORLEVEL%"
if not "%ROLL_EXIT%"=="0" (
  echo.
  echo Complete Roll Pull failed. Review the log path printed above.
  pause
  exit /b %ROLL_EXIT%
)
echo.
echo %SUCCESS_MESSAGE%
pause
exit /b 0
