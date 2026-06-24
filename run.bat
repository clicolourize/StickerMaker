@echo off
setlocal enabledelayedexpansion

set "APP_DIR=%~dp0"
set "APP_DIR=%APP_DIR:~0,-1%"
set "VENV_DIR=%APP_DIR%\.venv"
set "REQS=%APP_DIR%\requirements.txt"
:: Detect available Python command (prefer py launcher on Windows, then python)
where py >nul 2>nul && set "PYTHON=py" || set "PYTHON=python"
set "SERVER_PORT=5000"
set "SERVER_PID="
set "SERVER_LOG=%TEMP%\sticker-maker-server.log"
set "PIDFILE=%TEMP%\sticker-maker.pid"

if not "%PORT%"=="" set "SERVER_PORT=%PORT%"
if not "%PYTHON_CMD%"=="" set "PYTHON=%PYTHON_CMD%"

:: ── Help ──
:help
if /I "%1"=="help" goto :show_help
if /I "%1"=="--help" goto :show_help
if /I "%1"=="-h" goto :show_help
if /I "%1"=="/?" goto :show_help

if /I "%1"=="web" goto :run_web
if /I "%1"=="list-fonts" goto :run_list_fonts
if /I "%1"=="fonts" goto :run_list_fonts
if /I "%1"=="cli" goto :run_cli

if "%1"=="" goto :menu

echo  Unknown command: %1
goto :show_help

:show_help
echo.
echo  Sticker Maker -- Convert any image to a WhatsApp sticker (512x512 WebP)
echo.
echo  Usage:
echo    run.bat                    Interactive menu
echo    run.bat web                Start web UI (foreground)
echo    run.bat cli ^<image^> [...]  Convert a single image
echo    run.bat list-fonts         List available fonts
echo    run.bat help               This message
echo.
echo  CLI options:
echo    --text "Hello"    --font "Arial"  --color "#FFD700"
echo    --size 52          --position top
echo    --format webp      --signal-mode   --emoji 😀
echo    --output out.webp
echo.
exit /b 0

:: ── Route commands ──
:run_web
call :setup_venv
"%VENV_PYTHON%" "%APP_DIR%\sticker_maker.py" --port "%SERVER_PORT%"
exit /b %errorlevel%

:run_list_fonts
call :setup_venv
"%VENV_PYTHON%" "%APP_DIR%\sticker_maker.py" --list-fonts
exit /b %errorlevel%

:run_cli
shift
call :setup_venv
"%VENV_PYTHON%" "%APP_DIR%\sticker_maker.py" --cli %*
exit /b %errorlevel%

:: ── Virtual environment ──
:setup_venv

:: On Windows, a healthy venv has Scripts\python.exe.
:: If it's missing (e.g. venv was created on Linux and copied over),
:: blow it away and recreate from scratch.
if exist "%VENV_DIR%\bin\python" (
  if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo  Detected Linux-style venv on Windows, recreating...
    rmdir /s /q "%VENV_DIR%"
  )
)

if not exist "%VENV_DIR%\Scripts\activate.bat" (
  echo  Setting up virtual environment...
  "%PYTHON%" -m venv "%VENV_DIR%"
  if errorlevel 1 (
    echo  Error: Failed to create virtual environment with "%PYTHON%".
    echo  Make sure Python is installed with 'venv' support.
    echo  Try: "%PYTHON%" -m pip install --upgrade virtualenv
    exit /b 1
  )
)

set "VENV_PYTHON=%VENV_DIR%\Scripts\python.exe"
set "VENV_PIP=%VENV_DIR%\Scripts\pip.exe"
if not exist "%VENV_PIP%" set "VENV_PIP=%VENV_DIR%\Scripts\pip"

:: Sanity check: verify python.exe exists and works
if not exist "%VENV_PYTHON%" (
  echo  Error: %VENV_PYTHON% not found after venv creation.
  exit /b 1
)
"%VENV_PYTHON%" --version >nul 2>&1
if errorlevel 1 (
  echo  Error: %VENV_PYTHON% exists but cannot run.
  exit /b 1
)

if exist "%REQS%" (
  "%VENV_PIP%" install --quiet --upgrade pip 2>nul || ver>nul
  "%VENV_PIP%" install --quiet -r "%REQS%" 2>nul || (
    echo  Installing dependencies...
    "%VENV_PIP%" install -r "%REQS%"
  )
)
exit /b 0

:: ── Start server ──
:start_server
call :setup_venv

:: Kill any existing process on our port
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%SERVER_PORT% "') do (
  if not "%%a"=="0" (
    taskkill /F /PID %%a 2>nul
  )
)
>nul 2>nul timeout /t 1

:: Launch server in a new window
echo  Opening server window...
start "Sticker Maker" "%VENV_PYTHON%" "%APP_DIR%\sticker_maker.py" --port "%SERVER_PORT%"
echo.
echo  The server is starting. Watch the new window for the URL.
echo  Once you see "Running on http://127.0.0.1:%SERVER_PORT%", open that in your browser.
echo  Close the Sticker Maker window or use option 5 to stop the server.
echo.

:: ── Stop server ──
:stop_server
:: If no PID tracked, try to find it via netstat
if "%SERVER_PID%"=="" (
  for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%SERVER_PORT% " ^| findstr "LISTENING"') do set "SERVER_PID=%%a"
)
if "%SERVER_PID%"=="" exit /b 0
taskkill /PID "%SERVER_PID%" 2>nul && echo  Server stopped || echo  Server not running
set "SERVER_PID="
exit /b 0

:: ── Open browser ──
:open_browser
start "" "%~1"
exit /b 0

:: ── Get network URL via Python ──
:get_network_url
for /f "delims=" %%a in ('"%VENV_PYTHON%" -c "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('10.255.255.255',1)); print(s.getsockname()[0])" 2^>nul') do set "NET_IP=%%a"
if "%NET_IP%"=="" set "NET_IP=127.0.0.1"
echo http://%NET_IP%:%SERVER_PORT%
exit /b 0

:: ── Menu ──
:menu
call :setup_venv

:menu_loop
echo.
echo  ======== Sticker Maker ========
echo.
set "RUNNING="
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%SERVER_PORT% " ^| findstr "LISTENING"') do set "SERVER_PID=%%a"
if not "%SERVER_PID%"=="" (
  tasklist /FI "PID eq %SERVER_PID%" 2>nul | findstr "!SERVER_PID!" >nul 2>nul
  if !errorlevel! equ 0 set "RUNNING=1"
)
if defined RUNNING (
  echo    Server running on http://127.0.0.1:%SERVER_PORT%
) else (
  echo    Server not running  (start with option 1)
)
echo.
echo   1  Start Web UI
echo   2  Process Image (CLI)
echo   3  Open Web UI in Browser
echo   4  List Available Fonts
echo   5  Exit
echo.
set /p "choice=  Choice [1-5]: "

if "%choice%"=="1" (
  call :start_server
  goto :menu_loop
)
if "%choice%"=="2" (
  call :cli_prompt
  goto :menu_loop
)
if "%choice%"=="3" (
  if "%SERVER_PID%"=="" (
    for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%SERVER_PORT% " ^| findstr "LISTENING"') do set "SERVER_PID=%%a"
  )
  if not "%SERVER_PID%"=="" (
    tasklist /FI "PID eq %SERVER_PID%" 2>nul | findstr "%SERVER_PID%" >nul 2>nul
    if !errorlevel! equ 0 (
      echo  Opening http://127.0.0.1:%SERVER_PORT%...
      call :open_browser "http://127.0.0.1:%SERVER_PORT%"
    ) else (
      echo  Server is not running. Start it first (option 1).
      set "SERVER_PID="
    )
  ) else (
    echo  Server is not running. Start it first (option 1).
  )
  goto :menu_loop
)
if "%choice%"=="4" (
  echo.
  echo  Available Fonts
  echo  ---------------
  "%VENV_PYTHON%" "%APP_DIR%\sticker_maker.py" --list-fonts 2>&1
  echo.
  pause
  goto :menu_loop
)
if "%choice%"=="5" (
  call :stop_server
  echo  Bye!
  exit /b 0
)
echo  Invalid choice
goto :menu_loop

:: ── CLI prompt within menu ──
:cli_prompt
echo.
echo  Process Image
echo  ------------
set /p "img_path=  Image path: "

if not exist "%img_path%" (
  echo  File not found: %img_path%
  pause
  exit /b 0
)

set /p "text_top=  Top caption (optional): "
set /p "text_middle=  Center caption (optional): "
set /p "text_bottom=  Bottom caption (optional): "
set /p "font_name=  Font name (optional): "
set /p "color=  Text colour [default #ffffff]: "
if "%color%"=="" set "color=#ffffff"
set /p "size=  Font size [default 48]: "
if "%size%"=="" set "size=48"

echo  Position: 1) top  2) middle  3) bottom
set /p "pos_choice=  [default bottom]: "
if "%pos_choice%"=="1" (set "pos=top") else if "%pos_choice%"=="2" (set "pos=middle") else (set "pos=bottom")

echo  Format: 1) WebP (WhatsApp)  2) PNG (Telegram/Signal)
set /p "fmt_choice=  [default webp]: "
if "%fmt_choice%"=="2" (set "fmt=png") else (set "fmt=webp")

echo  Signal mode: y) Yes (16px margin, forced outline, PNG)  n) No
set /p "sig_choice=  [default n]: "
set "sig_flag="
set "emoji="
if /I "%sig_choice%"=="y" (
  set "sig_flag=--signal-mode"
  set /p "emoji=  Emoji for Signal sticker: "
)

for %%a in ("%img_path%") do set "outfile=sticker_%%~na.%fmt%"

echo.
echo  Creating sticker...

set "extra="
if not "%text_top%"=="" set "extra=!extra! --text-top \"%text_top%\""
if not "%text_middle%"=="" set "extra=!extra! --text-middle \"%text_middle%\""
if not "%text_bottom%"=="" set "extra=!extra! --text-bottom \"%text_bottom%\""
if not "%font_name%"=="" set "extra=!extra! --font \"%font_name%\""

"%VENV_PYTHON%" "%APP_DIR%\sticker_maker.py" --cli "%img_path%" !extra! --color "%color%" --size "%size%" --position "%pos%" --format "%fmt%" %sig_flag% --emoji "%emoji%" --output "%outfile%" 2>&1
if errorlevel 1 echo  Failed to create sticker

echo.
pause
exit /b 0
