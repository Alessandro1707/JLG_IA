@echo off
cd /d "%~dp0"
echo Iniciando JLG AI...

call "%~dp0preparar.bat"
if errorlevel 1 (
  pause
  exit /b 1
)

:: Lee NGROK_DOMAIN de api.env (opcional: tu dominio fijo gratis de ngrok)
set "NGROK_DOMAIN="
if exist api.env for /f "usebackq tokens=1,* delims==" %%a in ("api.env") do (
  if /i "%%a"=="NGROK_DOMAIN" set "NGROK_DOMAIN=%%b"
)

:: Servidor Flask (en tu PC se permite abrir aplicaciones). Si el asistente ya lo abrio, se reutiliza
curl -s -f -o nul http://127.0.0.1:5000/login
if errorlevel 1 start "JLG AI - Servidor" cmd /k "set "ENABLE_LOCAL_APPS=1" && .venv\Scripts\python.exe app.py"

echo Esperando a que arranque...
curl -s -f -o nul --retry 40 --retry-delay 1 --retry-connrefused http://127.0.0.1:5000/login
start "" http://localhost:5000

where ngrok >nul 2>&1
if errorlevel 1 (
  echo Listo. JLG AI esta en http://localhost:5000 ^(ngrok no esta instalado: solo en esta PC^)
  goto fin
)
if defined NGROK_DOMAIN (
  start "JLG AI - ngrok" cmd /k "ngrok http --url=%NGROK_DOMAIN% 5000"
  echo Listo. Tu app: https://%NGROK_DOMAIN%
) else (
  start "JLG AI - ngrok" cmd /k "ngrok http 5000"
  echo Listo. Abre http://localhost:5000 o la URL https que muestra ngrok.
)
:fin
timeout /t 8 >nul
