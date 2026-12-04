@echo off
setlocal
python "%~dp0examples\patrick_prompt_compare.py" --output "%~dp0patrick_prompt_results.json"
set "result=%errorlevel%"
pause
exit /b %result%
