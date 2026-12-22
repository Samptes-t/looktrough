# -*- coding: utf-8 -*-
"""
preparer_mac_sources.py — Dossier d'installation Mac, AVEC le code source.

Pour un Mac sans fabrication possible (la version compilee demande un Mac ou
GitHub Actions) : le programme en Python, plus un installateur a double-cliquer
qui cree une vraie application « Looktrough » dans le dossier Applications.
Python 3.9 ou plus recent doit etre installe sur le Mac (l'installateur le
cherche, et ouvre la page officielle s'il manque).

ATTENTION : ce zip contient le CODE (lisible et modifiable).

Contenu (meme liste blanche que preparer_partage.py, sans tests ni outils) :
    Looktrough-Mac/
        Installer Looktrough.command     (executable : droits Unix poses dans le zip)
        LIRE-MOI.txt, LICENCE.txt
        programme/code/...  programme/donnees/indices.json  programme/looktrough.icns

    python code/outils/preparer_mac_sources.py
"""

import os
import sys
import tempfile
import time
import zipfile

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)
import creer_icone            # noqa: E402
import preparer_partage as P  # noqa: E402

SORTIE = os.path.join(P.RACINE, "partage", "Looktrough-Mac-installation.zip")
MAC = os.path.join(ICI, "distribution", "mac")
EXCLUS = ("code/tests/", "code/outils/", "donnees/tests/")


def _ajouter(z, nom, donnees, executable=False):
    info = zipfile.ZipInfo(nom, date_time=time.localtime()[:6])
    info.create_system = 3                                  # Unix : l'Utilitaire d'archive lit les droits
    info.external_attr = (0o100755 if executable else 0o100644) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    z.writestr(info, donnees)


def fabriquer():
    fichiers, inattendus = P.lister()
    if inattendus:
        print("ARRET : fichiers inattendus : " + ", ".join(inattendus))
        return 1
    fichiers = [f for f in fichiers if f.startswith(("code/", "donnees/")) and not f.startswith(EXCLUS)]
    icone = creer_icone.creer_icns(os.path.join(tempfile.gettempdir(), "looktrough.icns"))
    os.makedirs(os.path.dirname(SORTIE), exist_ok=True)
    with zipfile.ZipFile(SORTIE, "w") as z:
        with open(os.path.join(MAC, "Installer Looktrough.command"), "rb") as f:
            script = f.read().replace(b"\r\n", b"\n")      # bash refuse les fins de ligne Windows
        _ajouter(z, "Looktrough-Mac/Installer Looktrough.command", script, executable=True)
        with open(os.path.join(MAC, "LIRE-MOI.txt"), "rb") as f:
            _ajouter(z, "Looktrough-Mac/LIRE-MOI.txt", f.read())
        with open(os.path.join(ICI, "distribution", "LICENCE.txt"), "rb") as f:
            _ajouter(z, "Looktrough-Mac/LICENCE.txt", f.read())
        with open(icone, "rb") as f:
            _ajouter(z, "Looktrough-Mac/programme/looktrough.icns", f.read())
        for chemin in fichiers:
            with open(os.path.join(P.RACINE, chemin), "rb") as f:
                _ajouter(z, "Looktrough-Mac/programme/" + chemin, f.read())
        for chemin, contenu in P.CONTENU_FORCE.items():
            _ajouter(z, "Looktrough-Mac/programme/" + chemin, contenu.encode("utf-8"))
    os.remove(icone)
    print("Fabrique : %s (%d fichiers, %.0f Ko)" % (SORTIE, len(fichiers) + 5, os.path.getsize(SORTIE) / 1024.0))
    print("Ce zip contient le CODE source.")
    return 0


if __name__ == "__main__":
    sys.exit(fabriquer())
