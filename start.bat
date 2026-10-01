@echo off
title Visual SQL Builder - Launcher
echo ============================================
echo   Visual SQL Builder - Starting everything
echo ============================================
echo.

set "ROOT=%~dp0"
set "VSB_ROOT=%ROOT%"

REM ---------- Backend setup (first run only) ----------
if not exist "%ROOT%backend\.venv\Scripts\python.exe" (
    echo [backend] Creating Python venv...
    python -m venv "%ROOT%backend\.venv"
    echo [backend] Installing dependencies...
    "%ROOT%backend\.venv\Scripts\python.exe" -m pip install -q -r "%ROOT%backend\requirements.txt"
)

REM ---------- Backend .env (first run only) ----------
if not exist "%ROOT%backend\.env" (
    echo [backend] Generating .env with encryption key...
    for /f "delims=" %%K in ('"%ROOT%backend\.venv\Scripts\python.exe" -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"') do set "FKEY=%%K"
    (
        echo ENCRYPTION_KEY=%FKEY%
        echo ALLOWED_ORIGINS=http://localhost:3000
        echo MAX_QUERY_ROWS=1000
        echo MAX_QUERY_RESULT_BYTES=5000000
        echo MAX_QUERY_CELL_BYTES=500000
        echo MAX_QUERY_CELLS=100000
        echo QUERY_TIMEOUT_SECONDS=30
        echo SP_VIEWER_V2=true
        echo TSQL_PARSER_URL=http://127.0.0.1:8010
        echo QUERY_PARSER_TIMEOUT_SECONDS=10
        echo SP_VIEWER_PARSER_TIMEOUT_SECONDS=10
        echo SP_VIEWER_CACHE_TTL_SECONDS=300
        echo SP_VIEWER_CACHE_SIZE=128
        echo SCHEMA_EXPLORER_ENABLED=true
    ) > "%ROOT%backend\.env"
)

REM ---------- Frontend setup (first run only) ----------
if not exist "%ROOT%frontend\node_modules" (
    echo [frontend] Installing npm packages (one time, may take a few minutes^)...
    pushd "%ROOT%frontend"
    call npm install
    popd
)

REM ---------- ScriptDOM parser setup ----------
where dotnet >nul 2>nul
if errorlevel 1 (
    echo [parser] ERROR: .NET 8 SDK/runtime is required for SP Viewer accuracy analysis.
    pause
    exit /b 1
)
if not exist "%ROOT%tsql-parser\obj\project.assets.json" (
    echo [parser] Restoring Microsoft ScriptDOM package...
    pushd "%ROOT%tsql-parser"
    dotnet restore
    popd
)

REM ---------- Clean old Visual SQL Builder server processes ----------
echo.
echo [cleanup] Stopping old Visual SQL Builder server processes...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$root=$env:VSB_ROOT.TrimEnd('\'); Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($root) -and $_.CommandLine -match 'uvicorn main:app|next\\dist\\bin\\next|next\\dist\\server\\lib\\start-server|npm run dev|TsqlParserService|dotnet run.*8010' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
timeout /t 1 /nobreak >nul

REM Next can leave a locked/stale cache after a forced close; rebuild it cleanly.
if exist "%ROOT%frontend\.next" (
    echo [frontend] Clearing stale Next.js cache...
    rmdir /s /q "%ROOT%frontend\.next" 2>nul
)

REM ---------- Start all services in their own windows ----------
echo.
echo [parser]   Starting ScriptDOM service on http://localhost:8010
start "VSB T-SQL Parser - http://localhost:8010" cmd /k "cd /d "%ROOT%tsql-parser" && dotnet run --urls http://127.0.0.1:8010"

echo [backend]  Starting FastAPI on http://localhost:8000 with Schema Explorer and AI Assistant enabled
start "VSB Backend - http://localhost:8000" cmd /k "cd /d "%ROOT%backend" && set "SP_VIEWER_V2=true" && set "SCHEMA_EXPLORER_ENABLED=true" && set "AI_ASSISTANT_ENABLED=true" && .venv\Scripts\python.exe -m uvicorn main:app --port 8000"

echo [frontend] Starting Next.js on http://localhost:3000 with Schema Explorer and AI Assistant enabled
start "VSB Frontend - http://localhost:3000" cmd /k "cd /d "%ROOT%frontend" && set "NEXT_PUBLIC_SCHEMA_EXPLORER_ENABLED=true" && set "NEXT_PUBLIC_AI_ASSISTANT_ENABLED=true" && npm run dev"

REM ---------- Open the browser once frontend is up ----------
echo.
echo Waiting for services to boot...
timeout /t 10 /nobreak >nul
start "" http://localhost:3000

echo.
echo ============================================
echo   Running!
echo   Frontend : http://localhost:3000
echo   Backend  : http://localhost:8000/docs
echo   Parser   : http://localhost:8010/health
echo   Close the three server windows to stop.
echo ============================================
pause
