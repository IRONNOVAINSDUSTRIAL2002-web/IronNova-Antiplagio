@echo off
setlocal
set PYTHONWARNINGS=ignore::DeprecationWarning
set PY=C:\Users\wilia\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe
"%PY%" "%~dp0server.py"
