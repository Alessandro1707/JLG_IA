@echo off
rem Instala el reconocimiento de voz. Lo usan INSTALAR.bat y activar_inicio.bat
cd /d "%~dp0"
echo Preparando la voz...
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements_asistente.txt
if errorlevel 1 (
  echo No se pudieron instalar las librerias de voz.
  exit /b 1
)
if exist modelos_voz\vosk-model-small-es-0.42\am\final.mdl exit /b 0
if not exist modelos_voz mkdir modelos_voz
if exist modelos_voz\modelo.zip goto extraer
echo Descargando el modelo de voz en espanol, unos 39 MB. Puede tardar unos minutos...
rem Con la ruta completa: si hay otro curl o tar en el equipo (Git trae los suyos), no abren el ZIP. Si se corto, continua
"%SystemRoot%\System32\curl.exe" -fL --retry 5 -C - -o modelos_voz\modelo.parte https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip
if errorlevel 1 (
  echo No se pudo descargar el modelo de voz. Revisa tu internet y vuelve a intentarlo: seguira donde se quedo.
  exit /b 1
)
ren modelos_voz\modelo.parte modelo.zip
:extraer
"%SystemRoot%\System32\tar.exe" -xf modelos_voz\modelo.zip -C modelos_voz
if errorlevel 1 (
  del modelos_voz\modelo.zip
  echo El modelo de voz llego danado. Vuelve a intentarlo.
  exit /b 1
)
del modelos_voz\modelo.zip
exit /b 0
