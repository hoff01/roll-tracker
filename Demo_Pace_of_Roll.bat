@echo off
setlocal
title Pace of Roll - Demo Outlook Draft
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -EmailMode display -Demo
set "PACE_EXIT=%ERRORLEVEL%"
if not "%PACE_EXIT%"=="0" (
  echo.
  echo Pace of Roll demo failed. Review the log path printed above.
  pause
  exit /b %PACE_EXIT%
)
echo.
echo Demo complete. Synthetic charts were opened in Outlook and were NOT sent.
pause
exit /b 0
