@echo off
rem JLG IA saludara al iniciar sesion en Windows y atendera a "Oye JLG". Para quitarlo: quitar_inicio.bat
cd /d "%~dp0"
call "%~dp0preparar.bat"
if errorlevel 1 (
  pause
  exit /b 1
)
call "%~dp0preparar_voz.bat"
if errorlevel 1 (
  pause
  exit /b 1
)

set "JLG_DIR=%~dp0"
set "ACCESO=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\JLG IA.lnk"
rem Una tarea programada arranca al momento; la carpeta de inicio espera a los demas programas
powershell -NoProfile -ExecutionPolicy Bypass -File tarea_inicio.ps1 -Carpeta "%CD%"
if not errorlevel 1 (
  if exist "%ACCESO%" del "%ACCESO%"
  goto listo
)
echo Windows no permitio la tarea; uso la carpeta de inicio, que puede tardar mas.
powershell -NoProfile -Command "$d=$env:JLG_DIR.TrimEnd('\'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut([IO.Path]::Combine([Environment]::GetFolderPath('Startup'),'JLG IA.lnk')); $s.TargetPath=$d+'\.venv\Scripts\pythonw.exe'; $s.Arguments='asistente.pyw'; $s.WorkingDirectory=$d; $s.IconLocation=$d+'\static\icons\favicon.ico'; $s.Description='Asistente JLG IA'; $s.Save()"
if errorlevel 1 (
  echo No se pudo crear el acceso.
  pause
  exit /b 1
)
:listo
echo Listo: JLG IA te saludara al iniciar Windows.
timeout /t 5 >nul
