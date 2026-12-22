@echo off
chcp 65001 >nul
title Looktrough - preparation du fichier a envoyer
cd /d "%~dp0\..\.."

echo.
echo   ==========================================================
echo     ZIP DES SOURCES (CONTIENT LE CODE : A NE PAS ENVOYER)
echo   ==========================================================
echo.
echo   Ce zip contient tout le code, sans vos donnees. Pour donner le
echo   logiciel sans le code, utilisez Creer_Executable.bat.
echo.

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
echo   ERREUR : Python est introuvable.
pause
exit /b 1

:python_ok
%PYTHON% -X utf8 "code\outils\preparer_partage.py"
echo.
if not errorlevel 1 explorer "partage"
pause
