@echo off
REM ===========================================================================
REM  start.bat  -  One-click launcher for Autonerve AI Operating System
REM  - Creates / activates a Python virtual environment
REM  - Installs core dependencies (API + LLM + HITL) on any Python 3.10+
REM  - Installs browser automation (browser-use) only on Python 3.11+
REM  - Installs the Next.js UI dependencies (npm) on first run
REM  - Ensures a .env exists
REM  - Launches the FastAPI backend  (http://localhost:8000)
REM  - Launches the Next.js dashboard (http://localhost:3000) and opens it
REM ===========================================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"
set "ROOT=%CD%"

echo.
echo ==========================================================
echo   Autonerve AI Operating System
echo   AI Chief of Staff — one place to think, plan,
echo   remember, research, communicate, and execute
echo.
echo   AI Chat  : http://localhost:3000
echo   API      : http://localhost:8000/docs
echo ==========================================================
echo.

REM ---- 1. Locate Python -----------------------------------------------------
where python >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Python was not found on your PATH. Install Python 3.11+ first:
  echo         https://www.python.org/downloads/
  echo         ^(Python 3.10 runs the dashboard but NOT the browser automation.^)
  goto :fail
)

REM ---- 2. Create the virtual environment ------------------------------------
if not exist ".venv\Scripts\python.exe" (
  echo [setup] Creating virtual environment in .venv ...
  python -m venv .venv
  if errorlevel 1 (
    echo [ERROR] Failed to create the virtual environment.
    goto :fail
  )
)

set "VPY=%ROOT%\.venv\Scripts\python.exe"
call ".venv\Scripts\activate.bat"

REM ---- 3. Detect the virtual environment's Python version -------------------
"%VPY%" -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)"
if errorlevel 1 (
  set "HAS_311=0"
) else (
  set "HAS_311=1"
)

for /f "usebackq tokens=*" %%v in (`"%VPY%" -c "import sys;print(sys.version.split()[0])"`) do set "PYVER=%%v"
echo [info] Virtual environment Python: !PYVER!
if "!HAS_311!"=="0" (
  echo [warn] Python 3.11+ is required for the autonomous browser automation
  echo [warn] ^(job applier + LinkedIn publisher^). The dashboard, the AI,
  echo [warn] the Proactive Engine and HITL all still work on this version.
)
echo.

REM ---- 4. Install Python dependencies (first run, tracked by a marker) ------
if not exist ".venv\.setup_done" (
  echo [setup] Upgrading pip ...
  "%VPY%" -m pip install --upgrade pip
  echo [setup] Installing core dependencies ^(this may take a few minutes^) ...
  "%VPY%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [ERROR] Core dependency installation failed. See the output above.
    goto :fail
  )

  if "!HAS_311!"=="1" (
    echo [setup] Installing browser automation ^(browser-use^) ...
    "%VPY%" -m pip install -r requirements-agent.txt
    if errorlevel 1 (
      echo [warn] browser-use install failed. The dashboard will still run,
      echo [warn] but the job applier / publisher will be disabled.
    ) else (
      echo [setup] Installing the Chromium browser ...
      "%VPY%" -m playwright install chromium
    )
  ) else (
    echo [setup] Skipping browser-use ^(needs Python 3.11+^).
  )

  echo done> ".venv\.setup_done"
) else (
  echo [setup] Python dependencies already installed. Delete .venv\.setup_done to reinstall.
)
echo.

REM ---- 5. Verify the v2 core foundation (offline self-tests) ----------------
echo [check] Running offline self-tests for the core, Brain and Proactive engine ...
"%VPY%" -m core.selftest 2>nul | findstr /C:"RESULT"
"%VPY%" -m core.selftest_brain 2>nul | findstr /C:"RESULT"
"%VPY%" -m core.selftest_proactive 2>nul | findstr /C:"RESULT"
echo.

REM ---- 6. Ensure a .env exists ----------------------------------------------
if not exist ".env" (
  if exist ".env.example" (
    echo [setup] No .env found. Copying .env.example to .env ...
    copy /y ".env.example" ".env" >nul
    echo [setup] Edit .env to add your API keys before running real tasks.
    echo.
  )
)

REM ---- 7. Locate Node / npm + install the UI dependencies -------------------
where npm >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Node.js / npm was not found on your PATH.
  echo         The AI dashboard ^(autonerve-ui^) needs Node 18+:
  echo         https://nodejs.org/en/download
  goto :fail
)

if not exist "autonerve-ui\node_modules" (
  echo [setup] Installing the Next.js AI dashboard dependencies ^(first run, a few minutes^) ...
  pushd "autonerve-ui"
  call npm install
  if errorlevel 1 (
    echo [ERROR] npm install failed in autonerve-ui. See the output above.
    popd
    goto :fail
  )
  popd
) else (
  echo [setup] Dashboard dependencies already installed.
)
echo.

REM ---- 8. Launch both servers ----------------------------------------------
echo [run] Cleaning up any orphaned processes on ports 8000 and 3000 ...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8000 ^| findstr LISTENING') do taskkill /F /PID %%a >nul 2>&1
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :3000 ^| findstr LISTENING') do taskkill /F /PID %%a >nul 2>&1
echo.

echo [run] Starting the FastAPI backend ^(port 8000^) ...
start "Autonerve API (port 8000)" /D "%ROOT%" cmd /k ""%VPY%" -m uvicorn main:app --host 0.0.0.0 --port 8000"

echo [run] Waiting for the AI engine to load into memory ^(this takes a few seconds^) ...
powershell -NoProfile -Command "$api='http://localhost:8000/health'; for($i=0;$i -lt 60;$i++){ try{ Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 $api | Out-Null; break } catch { Start-Sleep -Seconds 1 } }"

echo [run] Starting the Next.js AI Dashboard ^(port 3000^) ...
start "Autonerve UI (port 3000)" /D "%ROOT%\autonerve-ui" cmd /k "npm run dev"

echo [run] Opening the AI Chat at http://localhost:3000 ...
start "" powershell -NoProfile -WindowStyle Hidden -Command "$ui='http://localhost:3000'; for($i=0;$i -lt 40;$i++){ try{ Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 $ui | Out-Null; break } catch { Start-Sleep -Seconds 1 } }; Start-Process $ui"

echo.
echo ==========================================================
echo   Autonerve AI Operating System is starting.
echo.
echo   - Open http://localhost:3000 for the AI Chat interface
echo     Your AI Chief of Staff is the default view.
echo     Use the sidebar to access Dashboard, Plan, Tasks,
echo     Memory, Inbox, and other tools.
echo.
echo   - Backend API : http://localhost:8000
echo     Interactive docs at http://localhost:8000/docs
echo.
echo   Close the two server windows ^(or press Ctrl+C^) to stop.
echo ==========================================================
echo.
goto :end

:fail
echo.
echo Launch aborted. Fix the error above and run start.bat again.
:end
echo.
pause
endlocal
