@echo off
rem Start the ASCII eye wallpaper on every Windows login and start it now.
rem Run "install_windows.bat /u" to remove it from autostart.
cd /d "%~dp0"
set "LNK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ASCII Eye Wallpaper.lnk"
if /i "%~1"=="/u" (
    del "%LNK%" 2>nul
    call stop_windows.bat
    echo Removed from autostart.
    goto :eof
)
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); $s.TargetPath='%~dp0run_windows.bat'; $s.WorkingDirectory='%~dp0'; $s.WindowStyle=7; $s.Save()"
echo Added to autostart: %LNK%
call run_windows.bat
