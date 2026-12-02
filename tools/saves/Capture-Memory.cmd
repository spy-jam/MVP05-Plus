@echo off
rem Box score research: a copy of the running game's memory and the newest save, as a zip in "memory dumps"
rem beside MVP05.exe (memdump05.py). Run it while the game is open: Capture-Memory.cmd before (or boxscore, after, simday).
cd /d "%~dp0"
where py >nul 2>nul && (py -3 memdump05.py %*) || (python memdump05.py %*)
echo.
pause
