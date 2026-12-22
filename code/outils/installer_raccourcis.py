# -*- coding: utf-8 -*-
"""
installer_raccourcis.py — Cree les raccourcis « Looktrough » et « Papers » du Bureau et du menu Demarrer.

Le raccourci lance `pythonw.exe main.py --application` (pas de console ;
voir fenetre.py) avec l'icone code/web/looktrough.ico. Il pointe vers le
dossier ACTUEL du logiciel et vers le Python qui execute ce script : apres
un deplacement du dossier ou un changement de version de Python, il suffit
de relancer INSTALLER_LOOKTROUGH.bat.

Les .lnk sont ecrits par l'objet Windows WScript.Shell, via PowerShell (rien
a installer). Les chemins passent par des variables d'environnement : aucun
probleme d'espaces ni d'apostrophes dans les noms de dossiers.

    python code/outils/installer_raccourcis.py            # creer
    python code/outils/installer_raccourcis.py --retirer  # supprimer
"""

import os
import subprocess
import sys

ICI = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(ICI)
RACINE = os.path.dirname(CODE)
if CODE not in sys.path:
    sys.path.insert(0, CODE)

import chemins  # noqa: E402

SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$dossiers = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
foreach ($d in $dossiers) {
  $lnk = Join-Path $d ($env:LT_NOM + '.lnk')
  if ($env:LT_RETIRER -eq '1') {
    if (Test-Path -LiteralPath $lnk) { Remove-Item -LiteralPath $lnk; Write-Output ('Supprime : ' + $lnk) }
    continue
  }
  $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
  $s.TargetPath = $env:LT_CIBLE
  $s.Arguments = $env:LT_ARGUMENTS
  $s.WorkingDirectory = $env:LT_DOSSIER
  $s.IconLocation = $env:LT_ICONE + ',0'
  $s.Description = $env:LT_NOM
  $s.Save()
  Write-Output ('Cree : ' + $lnk)
}
"""


def pythonw():
    """pythonw.exe a cote du Python courant (pas de console), sinon python.exe."""
    candidat = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return candidat if os.path.isfile(candidat) else sys.executable


# Deux logiciels, un seul code : Looktrough (patrimoine) et Papers (paper trading),
# chacun avec ses donnees (voir chemins.EDITION).
# « Looktrough(1) » : copie de demonstration (meme code, portefeuille fictif, voir demo.py).
LOGICIELS = (("Looktrough", "looktrough.ico", ""),
             ("Papers", "papers.ico", " --edition=papers"),
             ("Looktrough(1)", "looktrough.ico", " --edition=demo"))


def executer(retirer=False, seulement=None):
    for nom, icone, option in LOGICIELS:
        if seulement and nom != seulement:
            continue
        icone = os.path.join(chemins.DOSSIER_WEB, icone)
        if not os.path.isfile(icone):
            import creer_icone
            creer_icone.creer(icone)
        env = dict(os.environ, LT_NOM=nom, LT_RETIRER="1" if retirer else "0", LT_CIBLE=pythonw(),
                   LT_ARGUMENTS='-X utf8 "%s" --application%s' % (os.path.join(CODE, "main.py"), option),
                   LT_DOSSIER=RACINE, LT_ICONE=icone)
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", SCRIPT],
                           env=env, capture_output=True, text=True)
        print(r.stdout.strip())
        if r.returncode:
            print("ERREUR : %s" % r.stderr.strip())
            return 1
    if not retirer:
        print("Double-cliquez sur l'icone Looktrough (ou Papers) du Bureau, ou tapez son nom dans le menu Demarrer.")
        print("Pour l'epingler a la barre des taches : clic droit sur son nom dans le menu Demarrer,")
        print("puis « Epingler a la barre des taches ».")
    return 0


if __name__ == "__main__":
    choisi = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--seulement=")), None)
    sys.exit(executer("--retirer" in sys.argv, choisi))
