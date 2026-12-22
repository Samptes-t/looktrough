@echo off
chcp 65001 >nul
title Looktrough - fabrication de la version protegee
cd /d "%~dp0\..\.."

echo.
echo   ==========================================================
echo     FABRICATION DE LA VERSION PROTEGEE (a envoyer)
echo   ==========================================================
echo.
echo   Compile le logiciel en un fichier Looktrough.exe, sans les sources.
echo   Duree : de 10 a 40 minutes. Internet est necessaire la premiere fois.
echo.
pause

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
echo   ERREUR : Python est necessaire pour fabriquer l'executable.
pause
exit /b 1

:python_ok
%PYTHON% -X utf8 "code\outils\creer_executable.py"
if errorlevel 1 (
    echo.
    echo   ERREUR pendant la fabrication. Lisez les messages ci-dessus.
    pause
    exit /b 1
)
echo.
explorer "partage"
pause
