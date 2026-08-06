@echo off
setlocal
title Pace of Roll - Production
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -EmailMode send
set "PACE_EXIT=%ERRORLEVEL%"
if not "%PACE_EXIT%"=="0" (
  echo.
  echo Pace of Roll failed. Review the log path printed above.
  pause
  exit /b %PACE_EXIT%
)
echo.
echo Pace of Roll completed and Outlook was asked to send the message.
pause
exit /b 0
