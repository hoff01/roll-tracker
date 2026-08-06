@echo off
setlocal
title Complete Roll Pull - Outlook Draft Test
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -EmailMode display
set "ROLL_EXIT=%ERRORLEVEL%"
if not "%ROLL_EXIT%"=="0" (
  echo.
  echo Complete Roll Pull test failed. Review the log path printed above.
  pause
  exit /b %ROLL_EXIT%
)
echo.
echo Complete Roll Pull test completed and an Outlook draft was opened.
pause
exit /b 0
