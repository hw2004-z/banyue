@echo off
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
echo Starting BoardYue UI...
echo Keep this window open. Press Ctrl+C to stop.
echo.
python -m banyue.cli ui %*
echo.
echo UI stopped. Press any key to close.
pause >nul
