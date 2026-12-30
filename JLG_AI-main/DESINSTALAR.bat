@echo off
setlocal
cd /d "%~dp0"
echo Esto cierra JLG IA, lo quita del inicio de Windows y borra su acceso del escritorio.
pause
set "JLG_DIR=%CD%"
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object { $_.CommandLine -like '*asistente.pyw*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }; $l=[IO.Path]::Combine([Environment]::GetFolderPath('Desktop'),'JLG IA.lnk'); if (Test-Path $l) { Remove-Item $l }"
call "%~dp0quitar_inicio.bat"
echo.
echo Hecho. Para borrar tambien tus chats, tu clave y el programa, elimina esta carpeta:
echo   %CD%
explorer /select,"%CD%"
pause
