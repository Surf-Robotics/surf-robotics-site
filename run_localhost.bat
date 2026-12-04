@echo off
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe -c "import fastapi, uvicorn, a2wsgi, multipart, flask" >nul 2>&1
  if errorlevel 1 (
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    if errorlevel 1 exit /b 1
  )
  .venv\Scripts\python.exe localhost.py
) else (
  python -c "import fastapi, uvicorn, a2wsgi, multipart, flask" >nul 2>&1
  if errorlevel 1 (
    python -m pip install -r requirements.txt
    if errorlevel 1 exit /b 1
  )
  python localhost.py
)
pause
