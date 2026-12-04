@echo off
setlocal
python "%~dp0examples\patrick_historical.py" --output "%~dp0patrick_historical_results.json" %*
set "result=%errorlevel%"
pause
exit /b %result%
