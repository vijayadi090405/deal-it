@echo off
setlocal
rem Always launch Deal-It in a persistent command window. This prevents Explorer/Terminal
rem from closing the only window before a startup error can be read.
start "Deal-It - startup console" "%ComSpec%" /k ""%~dp0run-inner.bat""
exit /b 0
