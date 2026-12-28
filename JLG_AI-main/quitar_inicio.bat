@echo off
rem Quita JLG IA del inicio de Windows (no borra nada mas)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File tarea_inicio.ps1 -Quitar
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\JLG IA.lnk" 2>nul
echo JLG IA ya no se abrira al iniciar Windows.
timeout /t 5 >nul
