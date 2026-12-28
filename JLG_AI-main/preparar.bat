@echo off
rem Crea el entorno .venv e instala lo necesario. Lo usan iniciar.bat y activar_inicio.bat
cd /d "%~dp0"
if exist .venv\Scripts\python.exe goto instalar

set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY python --version >nul 2>&1 && set "PY=python"
if not defined PY (
  echo No encontre Python. Instalalo desde https://www.python.org/downloads/ y vuelve a intentarlo.
  exit /b 1
)
echo Creando entorno virtual...
%PY% -m venv .venv
if errorlevel 1 exit /b 1

:instalar
echo Comprobando dependencias...
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo No se pudieron instalar las dependencias. Revisa tu conexion a internet.
  exit /b 1
)
exit /b 0
