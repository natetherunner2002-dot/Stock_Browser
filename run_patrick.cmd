@echo off
setlocal
python "%~dp0examples\patrick_model.py" --model qwen2.5:7b-instruct
set "result=%errorlevel%"
echo.
if not "%result%"=="0" echo Patrick test exited with code %result%.
pause
exit /b %result%
