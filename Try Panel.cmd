@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONPATH="
set "PYTHONHOME="
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -B -m bench.desktop %*
) else if defined VIRTUAL_ENV (
  "%VIRTUAL_ENV%\Scripts\python.exe" -B -m bench.desktop %*
) else (
  where.exe py.exe >nul 2>nul
  if errorlevel 1 (
    python.exe -B -m bench.desktop %*
  ) else (
    py.exe -3 -B -m bench.desktop %*
  )
)
if errorlevel 1 (
  echo The offline demo needs Python 3 with Tk and Pillow.
  if "%~1"=="" pause
  exit /b 1
)
exit /b 0
