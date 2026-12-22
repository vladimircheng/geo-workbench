@echo off
setlocal
set "GEOPY=%LOCALAPPDATA%\CodexGIS\geo-workbench\venv\Scripts\python.exe"
if not exist "%GEOPY%" (
  echo Missing geo-workbench Python runtime at "%GEOPY%" 1>&2
  exit /b 1
)
"%GEOPY%" -E -s -B -X utf8 "%~dp0geo.py" %*
exit /b %errorlevel%
