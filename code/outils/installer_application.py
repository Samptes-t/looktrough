# -*- coding: utf-8 -*-
"""
installer_application.py — Installe Looktrough en VRAI logiciel (.exe) sur ce PC, plus une
copie d'ESSAI isolee.

    py -3 code/outils/installer_application.py

* %USERPROFILE%\\Looktrough-Application\\Looktrough.exe : le logiciel compile (celui du zip a
  envoyer). Ses donnees sont celles de toujours (%LOCALAPPDATA%\\Looktrough) : il ouvre le vrai
  portefeuille. Raccourci « Looktrough » du Bureau.
* %USERPROFILE%\\Looktrough-ESSAI\\Looktrough.exe + ESSAI.txt : copie d'essai. Le fichier
  ESSAI.txt l'isole (voir chemins.ESSAI) : donnees dans le dossier « Donnees » voisin, autre
  fenetre, autre port. Raccourci « Looktrough ESSAI » du Bureau. Supprimer le dossier
  « Donnees » la remet a zero.

Hors de OneDrive (une base SQLite ouverte y serait synchronisee) et hors d'AppData.
Un exe en cours d'execution ne peut pas etre remplace, mais il peut etre renomme : l'ancien
devient Looktrough.ancien-<date>.exe et le nouveau prend sa place ; les anciens sont effaces
au passage suivant, une fois fermes.

L'exe vient de partage/Looktrough-a-envoyer.zip : relancer ce script apres chaque
compilation (creer_executable.py) pour mettre le logiciel installe a jour.
"""

import glob
import os
import subprocess
import sys
import time
import zipfile

ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(os.path.dirname(ICI))
ZIP = os.path.join(RACINE, "partage", "Looktrough-a-envoyer.zip")
PROFIL = os.environ.get("USERPROFILE") or os.path.expanduser("~")
APPLICATION = os.path.join(PROFIL, "Looktrough-Application")
ESSAI = os.path.join(PROFIL, "Looktrough-ESSAI")

TEXTE_ESSAI = """COPIE D'ESSAI DE LOOKTROUGH

La presence de ce fichier (ESSAI.txt) a cote de Looktrough.exe isole completement cette copie :
- ses donnees sont dans le dossier « Donnees » ci-contre (portefeuille vide au premier lancement) ;
- elle ne voit jamais votre vrai portefeuille et ne se branche pas sur le Looktrough deja ouvert ;
- un bandeau orange « COPIE D'ESSAI » est affiche en haut de la fenetre.

Pour repartir de zero : fermez la copie d'essai et supprimez le dossier « Donnees ».
Ne supprimez pas ce fichier ESSAI.txt : sans lui, ce programme ouvrirait votre vrai portefeuille.
"""

SCRIPT_RACCOURCI = r"""
$ErrorActionPreference = 'Stop'
$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) ($env:LT_NOM + '.lnk')
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$s.TargetPath = $env:LT_CIBLE
$s.Arguments = ''
$s.WorkingDirectory = $env:LT_DOSSIER
$s.IconLocation = $env:LT_CIBLE + ',0'
$s.Description = $env:LT_NOM
$s.Save()
Write-Output ('Raccourci : ' + $lnk)
"""


def poser_exe(octets, dossier):
    os.makedirs(dossier, exist_ok=True)
    for vieux in glob.glob(os.path.join(dossier, "Looktrough.ancien-*.exe")):
        try:
            os.remove(vieux)
        except OSError:
            pass                                   # encore ouvert : efface la prochaine fois
    cible = os.path.join(dossier, "Looktrough.exe")
    if os.path.isfile(cible):
        try:
            os.remove(cible)
        except OSError:                            # en cours d'execution : on le renomme
            os.rename(cible, os.path.join(dossier, "Looktrough.ancien-%s.exe" % time.strftime("%Y%m%d-%H%M%S")))
    with open(cible, "wb") as f:
        f.write(octets)
    return cible


def raccourci(nom, cible):
    env = dict(os.environ, LT_NOM=nom, LT_CIBLE=cible, LT_DOSSIER=os.path.dirname(cible))
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-Command", SCRIPT_RACCOURCI], env=env, capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip())
    return r.returncode


def installer():
    if not os.path.isfile(ZIP):
        print("Zip introuvable : %s (lancez d'abord creer_executable.py)" % ZIP)
        return 1
    with zipfile.ZipFile(ZIP) as z:
        octets = z.read("Looktrough/Looktrough.exe")
    app = poser_exe(octets, APPLICATION)
    essai = poser_exe(octets, ESSAI)
    with open(os.path.join(ESSAI, "ESSAI.txt"), "w", encoding="utf-8") as f:
        f.write(TEXTE_ESSAI)
    print("Installe : %s\nInstalle : %s (copie d'essai isolee)" % (app, essai))
    code = raccourci("Looktrough", app) or raccourci("Looktrough ESSAI", essai)
    return code


if __name__ == "__main__":
    sys.exit(installer())
