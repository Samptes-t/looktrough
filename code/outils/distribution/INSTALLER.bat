@echo off
chcp 65001 >nul
title Installation de Looktrough
cd /d "%~dp0"

echo.
echo   ==========================================================
echo     INSTALLATION DE LOOKTROUGH
echo   ==========================================================
echo.

if not exist "Looktrough.exe" (
    echo   ERREUR : Looktrough.exe est introuvable.
    echo   Extrayez d'abord tout le contenu du fichier .zip, puis relancez.
    pause
    exit /b 1
)

REM Un dossier en argument remplace la destination (test de l'installation)
set "DEST=%LOCALAPPDATA%\Programs\Looktrough"
set "LT_LIENS="
if not "%~1"=="" (
    set "DEST=%~1\Programme"
    set "LT_LIENS=%~1"
)

if not exist "%DEST%" mkdir "%DEST%"
copy /y "Looktrough.exe" "%DEST%\" >nul
if errorlevel 1 (
    echo   ERREUR : copie impossible. Fermez Looktrough, puis relancez.
    pause
    exit /b 1
)
copy /y "LICENCE.txt" "%DEST%\" >nul
copy /y "LIRE-MOI.txt" "%DEST%\" >nul

set "LT_DEST=%DEST%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d = if ($env:LT_LIENS) { @($env:LT_LIENS) } else { @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) }; $w = New-Object -ComObject WScript.Shell; foreach ($p in $d) { $s = $w.CreateShortcut((Join-Path $p 'Looktrough.lnk')); $s.TargetPath = Join-Path $env:LT_DEST 'Looktrough.exe'; $s.WorkingDirectory = $env:LT_DEST; $s.Description = 'Looktrough'; $s.IconLocation = (Join-Path $env:LT_DEST 'Looktrough.exe') + ',0'; $s.Save() }"
if errorlevel 1 (
    echo   ERREUR : creation des raccourcis impossible.
    pause
    exit /b 1
)

echo   Installation terminee. Double-cliquez sur l'icone Looktrough du Bureau.
echo.
if "%~1"=="" pause
