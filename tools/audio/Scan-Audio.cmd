@echo off
rem Scans the game's assets folder for the music format and makes mvp05-audio-scan.zip in Downloads.
rem Double-click it, or run it with the assets folder: Scan-Audio.cmd "C:\path\to\assets"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Scan-Audio.ps1" %*
pause
