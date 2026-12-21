@echo off
rem Екі нұсқа: dist\Lamo (жеңіл) + dist\LamoPro (толық), әрқайсысына орнатқыш және zip.
rem Тек біреуін: build.cmd lamo  немесе  build.cmd pro
cd /d "%~dp0"
if not defined PY set PY=python
if /i not "%1"=="pro" call :one Lamo || exit /b 1
if /i not "%1"=="lamo" call :one LamoPro || exit /b 1
exit /b 0
:one
"%PY%" -m PyInstaller --noconfirm --clean %1.spec || exit /b 1
copy /y installer\* dist\%1\ >nul
powershell -NoProfile -Command "Compress-Archive -Path dist\%1\* -DestinationPath dist\%1-portable.zip -Force"
set LAMO_SETUP_NAME=%1
"%PY%" -m PyInstaller --noconfirm Setup.spec || exit /b 1
exit /b 0
