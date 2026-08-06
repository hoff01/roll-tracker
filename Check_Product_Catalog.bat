@echo off
setlocal
title Pace of Roll - Check Product Catalog
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -ListProducts
set "PACE_EXIT=%ERRORLEVEL%"
if not "%PACE_EXIT%"=="0" (
  echo.
  echo Product catalog check failed. Correct config\products.toml using the error above.
  pause
  exit /b %PACE_EXIT%
)
echo.
echo Product catalog is valid. No Bloomberg request or Outlook message was created.
pause
exit /b 0
