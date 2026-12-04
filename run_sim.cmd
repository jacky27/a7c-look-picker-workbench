@echo off
rem Start the alpha7C LOOK Picker host simulator.
rem Keep this window open while using it -- closing it stops the server.
rem ASCII only: this file must survive a CP936 / CP437 console.
setlocal
cd /d "%~dp0"
title a7C LOOK Picker - host simulator

echo ============================================
echo  a7C LOOK Picker - host simulator
echo  Address: http://127.0.0.1:8900
echo.
echo  Keep this window open. Ctrl+C or close it
echo  stops the server.
echo ============================================
echo.

where python >nul 2>&1
if errorlevel 1 (
  echo ERROR: python not found in PATH.
  pause
  exit /b 1
)

python -c "import PIL" >nul 2>&1
if errorlevel 1 (
  echo [deps] Pillow missing, installing ...
  python -m pip install pillow
  if errorlevel 1 (
    echo ERROR: could not install Pillow.
    pause
    exit /b 1
  )
)

if not exist "sim\build\a7c_sim.dll" (
  echo [build] simulator DLL missing, building it first ...
  python sim\build.py
  if not exist "sim\build\a7c_sim.dll" (
    echo.
    echo ERROR: build failed - see the messages above.
    echo        Most likely no C compiler. Try: python -m pip install ziglang
    pause
    exit /b 1
  )
  echo.
)

python sim\server.py 8900 --open
if errorlevel 1 (
  echo.
  echo Server exited with an error - see the messages above.
  pause
)
