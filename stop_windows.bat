@echo off
rem Stop the ASCII eye wallpaper and restore the normal one
cd /d "%~dp0"
pythonw eye_windows.py --stop
