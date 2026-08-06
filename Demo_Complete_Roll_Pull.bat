@echo off
setlocal
title Complete Roll Pull - Demo Outlook Draft
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -EmailMode display -Demo -RefreshPublicInDemo
set "ROLL_EXIT=%ERRORLEVEL%"
if not "%ROLL_EXIT%"=="0" (
  echo.
  echo Complete Roll Pull demo failed. Review the log path printed above.
  pause
  exit /b %ROLL_EXIT%
)
echo.
echo Complete Roll Pull demo completed and a synthetic Outlook draft was opened.
pause
exit /b 0
