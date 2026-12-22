@echo off
chcp 65001 >nul
title Looktrough - installation des raccourcis
cd /d "%~dp0"

echo.
echo   ==========================================================
echo     LOOKTROUGH : ICONE SUR LE BUREAU ET DANS LE MENU DEMARRER
echo   ==========================================================
echo.
echo   Cree un raccourci "Looktrough" qui ouvre le logiciel dans sa
echo   propre fenetre, sans fenetre noire. Rien n'est installe ailleurs :
echo   relancez ce fichier si vous deplacez le dossier Looktrough.
echo.

if not exist "code\main.py" (
    echo   ERREUR : ce fichier doit rester a cote du dossier "code".
    pause
    exit /b 1
)

set "PYTHON="
py -3 --version >nul 2>&1
if not errorlevel 1 (
    set "PYTHON=py -3"
    goto :python_ok
)
python --version >nul 2>&1
if not errorlevel 1 (
    set "PYTHON=python"
    goto :python_ok
)
echo   Python n'est pas installe : voir LISEZ-MOI.md, section 2.
pause
exit /b 1

:python_ok
%PYTHON% -X utf8 "code\outils\installer_raccourcis.py"
echo.
pause
