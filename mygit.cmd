@echo off
rem mygit launcher - run "python -m mygit" from any directory without installing.
setlocal
set "PYTHONPATH=%~dp0backend;%PYTHONPATH%"
python -m mygit %*
exit /b %ERRORLEVEL%
