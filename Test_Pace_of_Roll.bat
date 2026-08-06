@echo off
setlocal
title Pace of Roll - Outlook Draft Test
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -EmailMode display
set "PACE_EXIT=%ERRORLEVEL%"
if not "%PACE_EXIT%"=="0" (
  echo.
  echo Pace of Roll test failed. Review the log path printed above.
  pause
  exit /b %PACE_EXIT%
)
echo.
echo Test complete. The Outlook message was opened and was NOT sent.
pause
exit /b 0
