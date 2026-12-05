@echo off
rem Double-click me to install (or update) Jarvis.
title Jarvis setup
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
echo.
pause
