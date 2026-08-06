@echo off
setlocal
title Complete Roll Pull - Validate Catalog
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_windows.ps1" -ListProducts
set "ROLL_EXIT=%ERRORLEVEL%"
if not "%ROLL_EXIT%"=="0" (
  echo.
  echo Complete Roll Pull validation failed.
  pause
  exit /b %ROLL_EXIT%
)
echo.
echo Complete Roll Pull configuration is valid.
pause
exit /b 0
