@echo off
setlocal
title Instalar JLG IA
cd /d "%~dp0"
echo.
echo   JLG IA - Asistente de voz para Windows
echo   ======================================
echo.
if not exist "%~dp0app.py" (
  echo Primero extrae el ZIP: clic derecho sobre el archivo, "Extraer todo", y abre INSTALAR desde la carpeta nueva.
  pause
  exit /b 1
)
echo Se instalara solo para tu usuario, sin permisos de administrador.
echo Ocupara unos 450 MB y puede tardar entre 5 y 15 minutos.
echo.
if not defined JLG_SIN_PAUSA pause

if not defined JLG_DESTINO set "JLG_DESTINO=%USERPROFILE%\JLG IA"
if /i "%~dp0"=="%JLG_DESTINO%\" goto python
echo [1/4] Copiando archivos a "%JLG_DESTINO%"...
rem Si ya estaba instalado se actualiza: tu clave, tus chats y tus contactos no se tocan
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object { $_.ExecutablePath -like ($env:JLG_DESTINO + '\*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>&1
robocopy "%~dp0." "%JLG_DESTINO%" /E /XD .venv modelos_voz /XF api.env .env asistente.db >nul
if errorlevel 8 (
  echo No se pudieron copiar los archivos.
  pause
  exit /b 1
)
cd /d "%JLG_DESTINO%"

:python
echo [2/4] Preparando Python...
py -3 --version >nul 2>&1 && goto dependencias
python --version >nul 2>&1 && goto dependencias
where winget >nul 2>&1
if errorlevel 1 goto sinpython
echo Tu PC no tiene Python, que es gratuito y necesario. Se instalara desde su fuente oficial.
if not defined JLG_SIN_PAUSA pause
winget install --id Python.Python.3.13 -e --source winget --scope user --accept-package-agreements --accept-source-agreements
set "PATH=%LOCALAPPDATA%\Programs\Python\Launcher;%LOCALAPPDATA%\Programs\Python\Python313;%PATH%"
python --version >nul 2>&1 && goto dependencias
:sinpython
echo.
echo No pude instalar Python. Descargalo de https://www.python.org/downloads/ , instalalo y abre INSTALAR otra vez.
start "" https://www.python.org/downloads/
pause
exit /b 1

:dependencias
call "%CD%\preparar.bat"
if errorlevel 1 (
  pause
  exit /b 1
)
echo [3/4] Preparando el reconocimiento de voz...
call "%CD%\preparar_voz.bat"
if errorlevel 1 (
  pause
  exit /b 1
)

echo [4/4] Ultimos datos, en la ventana que se abre...
if defined JLG_SOLO_ARCHIVOS exit /b 0
.venv\Scripts\python.exe configurar.py
set "RES=%errorlevel%"
if "%RES%"=="1" (
  echo Configuracion cancelada. Abre INSTALAR otra vez cuando quieras terminarla.
  pause
  exit /b 1
)
if "%RES%"=="10" powershell -NoProfile -ExecutionPolicy Bypass -File tarea_inicio.ps1 -Carpeta "%CD%"
if "%RES%"=="0" powershell -NoProfile -ExecutionPolicy Bypass -File tarea_inicio.ps1 -Quitar
powershell -NoProfile -Command "$d=(Get-Location).Path; $s=(New-Object -ComObject WScript.Shell).CreateShortcut([IO.Path]::Combine([Environment]::GetFolderPath('Desktop'),'JLG IA.lnk')); $s.TargetPath=$d+'\.venv\Scripts\pythonw.exe'; $s.Arguments='asistente.pyw'; $s.WorkingDirectory=$d; $s.IconLocation=$d+'\static\icons\favicon.ico'; $s.Save()"
start "" ".venv\Scripts\pythonw.exe" asistente.pyw
echo.
echo   Listo. Veras una esfera en la esquina de la pantalla y JLG te saludara.
echo   Prueba a decir: "Oye JLG, sube el volumen".
echo   Para quitarlo: abre DESINSTALAR en "%CD%".
echo.
pause
