@echo off
rem JLG IA saludara al iniciar sesion en Windows y atendera a "Oye JLG". Para quitarlo: quitar_inicio.bat
cd /d "%~dp0"
call "%~dp0preparar.bat"
if errorlevel 1 (
  pause
  exit /b 1
)
echo Preparando la voz...
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements_asistente.txt
if errorlevel 1 (
  echo No se pudieron instalar las librerias de voz.
  pause
  exit /b 1
)
if exist modelos_voz\vosk-model-small-es-0.42\am\final.mdl goto acceso
echo Descargando el modelo de voz en espanol, unos 39 MB. Puede tardar unos minutos...
if not exist modelos_voz mkdir modelos_voz
curl -fL --retry 3 -o modelos_voz\modelo.zip https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip && tar -xf modelos_voz\modelo.zip -C modelos_voz
if errorlevel 1 (
  echo No se pudo descargar el modelo de voz.
  pause
  exit /b 1
)
del modelos_voz\modelo.zip

:acceso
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
