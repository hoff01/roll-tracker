@echo off
setlocal
title Complete Roll Pull - Production
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -EmailMode send
set "ROLL_EXIT=%ERRORLEVEL%"
if not "%ROLL_EXIT%"=="0" (
  echo.
  echo Complete Roll Pull failed. Review the log path printed above.
  pause
  exit /b %ROLL_EXIT%
)
echo.
echo Complete Roll Pull completed and Outlook was asked to send the message.
pause
exit /b 0
