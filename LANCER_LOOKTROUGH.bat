@echo off
chcp 65001 >nul
title Looktrough - analyse de portefeuille
cd /d "%~dp0"

echo.
echo   ==========================================================
echo     LOOKTROUGH
echo     Ce que vous detenez vraiment, derriere vos ETF
echo   ==========================================================
echo.
echo   Demarrage en cours, patientez quelques secondes...
echo   Votre navigateur va s'ouvrir automatiquement.
echo.

if not exist "code\main.py" goto :dossier_absent

REM --- Recherche de Python ----------------------------------------------
REM On teste d'abord le lanceur officiel Windows (py), puis python.
REM On utilise "if not errorlevel 1" et NON "%errorlevel%" : dans un bloc
REM entre parentheses, %errorlevel% serait remplace par sa valeur AVANT
REM que la commande testee ne soit executee.

set "PYTHON="

py -3 --version >nul 2>&1
if not errorlevel 1 (
    set "PYTHON=py -3"
    goto :python_trouve
)

python --version >nul 2>&1
if not errorlevel 1 (
    set "PYTHON=python"
    goto :python_trouve
)

goto :python_absent


:python_trouve
%PYTHON% -X utf8 "code\main.py"
if errorlevel 1 goto :erreur_execution
exit /b 0


:python_absent
echo.
echo   -------------------------------------------------------
echo     PYTHON N'EST PAS INSTALLE SUR CET ORDINATEUR
echo   -------------------------------------------------------
echo.
echo   Looktrough a besoin de Python pour fonctionner.
echo   C'est gratuit, officiel, et l'installation prend 2 minutes :
echo.
echo     1. Rendez-vous sur   https://www.python.org/downloads/
echo     2. Cliquez sur le gros bouton jaune "Download Python"
echo     3. Lancez le fichier telecharge
echo     4. IMPORTANT : cochez la case "Add python.exe to PATH"
echo        en bas de la premiere fenetre, avant de cliquer sur Install
echo     5. Une fois termine, relancez ce fichier
echo.
echo   Aucune autre installation n'est necessaire : Looktrough
echo   n'utilise aucune bibliotheque supplementaire.
echo.
pause
exit /b 1


:dossier_absent
echo   ERREUR : le dossier "code" est introuvable.
echo.
echo   Le fichier LANCER_LOOKTROUGH.bat doit rester dans le meme
echo   dossier que "code" et "donnees". Si vous avez copie ce
echo   fichier ailleurs, remettez-le a sa place.
echo.
pause
exit /b 1


:erreur_execution
echo.
echo   Le logiciel s'est arrete avec une erreur.
echo   Notez le message ci-dessus avant de fermer cette fenetre.
echo.
pause
exit /b 1
