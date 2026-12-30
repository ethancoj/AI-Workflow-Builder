@echo off
setlocal
cd /d "%~dp0"
set "ROOT=%CD%\..\..\.."
set "PYTHONPATH=%ROOT%\tmp\team-test-libs2"
set "APPOINTMENT_LLM_PORT=18085"
curl.exe -fsS http://127.0.0.1:18090/ >nul 2>nul && goto ready
if exist "..\web\node_modules\.preview-v9\app.js" goto model
pushd "..\web"
"%ROOT%\.tooling\node-v24.22.3-win-x64\node.exe" preview\build.cjs
if errorlevel 1 exit /b 1
popd
:model
curl.exe -fsS http://127.0.0.1:18085/health >nul 2>nul && goto serve
start "Qwen local" /b "%ROOT%\.tooling\llama-b12547-cpu\llama-server.exe" -m "%ROOT%\models\qwen3.5-4b-gguf\Qwen3.5-4B-Q4_K_M.gguf" --host 127.0.0.1 --port 18085 -c 4096 -np 1 --reasoning off --alias local-qwen --no-webui
for /l %%i in (1,1,30) do (
  curl.exe -fsS http://127.0.0.1:18085/health >nul 2>nul && goto serve
  timeout /t 1 /nobreak >nul
)
echo Local AI unavailable. Using rules.
:serve
echo Open http://127.0.0.1:18090/ after startup
"%ROOT%\backend\.venv-fyp2\Scripts\python.exe" preview.py
exit /b
:ready
echo Preview already running at http://127.0.0.1:18090/
