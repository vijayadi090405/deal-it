@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Deal-It - Shopping Assistant
cls
echo.
echo  ======================================================
echo                 Deal-It - local shopping AI
echo              Shopping search and price comparison
echo  ======================================================
echo.
echo Project folder: %CD%
echo Startup diagnostics will be saved to dealit-startup.log
echo.
set "PYTHON_CMD="
where py >nul 2>nul
if not errorlevel 1 set "PYTHON_CMD=py -3"
if not defined PYTHON_CMD (
  where python >nul 2>nul
  if not errorlevel 1 set "PYTHON_CMD=python"
)
if not defined PYTHON_CMD (
  echo ERROR: Python was not found on PATH.
  echo Install Python 3.10 or newer from https://www.python.org/downloads/
  echo During setup, select "Add python.exe to PATH".
  echo.
  echo After installing Python, close this window and double-click run.bat again.
  goto :finish
)
%PYTHON_CMD% --version
if errorlevel 1 (
  echo ERROR: The Python launcher was found but could not run Python.
  goto :finish
)
%PYTHON_CMD% "%~dp0bootstrap.py"
set "DEALIT_EXIT=%ERRORLEVEL%"
if not "%DEALIT_EXIT%"=="0" (
  echo.
  echo Deal-It stopped with exit code %DEALIT_EXIT%.
)
echo.
echo If Deal-It did not open, the diagnostic log is:
echo "%~dp0dealit-startup.log"
echo.
echo You can copy the last lines of that file to support.
:finish
echo.
echo This window will stay open so the error cannot disappear.
pause
exit /b
