@echo off
setlocal
python "%~dp0examples\patrick_suite.py" --output "%~dp0patrick_results.json"
set "result=%errorlevel%"
if not "%result%"=="0" echo Patrick suite exited with code %result%.
pause
exit /b %result%
