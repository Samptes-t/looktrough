# -*- coding: utf-8 -*-
"""
creer_executable.py — Fabrique la version PROTEGEE, celle qu'on peut envoyer.

Nuitka traduit le programme Python en C puis en code machine : Looktrough.exe
ne contient pas les sources .py. Resultat : partage/Looktrough-a-envoyer.zip
(Looktrough.exe, INSTALLER.bat, LICENCE.txt, LIRE-MOI.txt). Papers n'y figure pas.

Nuitka et son compilateur (ziglang) sont des outils de FABRICATION : ils vont
dans un environnement isole du dossier temporaire et n'entrent pas dans le
logiciel, qui reste sans dependance. Python du PC non modifie.

    python code/outils/creer_executable.py                     # tout
    python code/outils/creer_executable.py --deja-compile=exe  # assemblage seul

Limites : l'interface (HTML, CSS, JavaScript) reste du texte embarque, deballe a
l'execution et lisible par un navigateur. Windows seulement. Sans certificat de
signature, Windows affiche un avertissement au premier lancement.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ICI = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(ICI)
RACINE = os.path.dirname(CODE)
SORTIE = os.path.join(RACINE, "partage", "Looktrough-a-envoyer.zip")
sys.path.insert(0, CODE)
from version import VERSION   # noqa: E402
AUTEUR = "Samuel Perrier"


def compiler():
    atelier = os.path.join(tempfile.gettempdir(), "looktrough-fabrication")
    python = os.path.join(atelier, "venv", "Scripts", "python.exe")
    # Environnement dans le dossier temporaire : Windows peut l'avoir vide en partie
    # (constate le 16/11/2026 : pip casse). On le refait alors de zero.
    # (22/12/2026 : python.exe efface aussi, restes du venv gardes : pip casse de nouveau.)
    if os.path.isdir(os.path.join(atelier, "venv")) and (
            not os.path.isfile(python) or subprocess.call([python, "-m", "pip", "--version"],
                                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) != 0):
        shutil.rmtree(os.path.join(atelier, "venv"), ignore_errors=True)
    if not os.path.isfile(python):
        subprocess.check_call([sys.executable, "-m", "venv", os.path.join(atelier, "venv")])
    subprocess.check_call([python, "-m", "pip", "install", "-q", "nuitka", "ziglang", "ordered-set", "zstandard"])
    subprocess.check_call([
        python, "-m", "nuitka", "--onefile", "--zig", "--assume-yes-for-downloads",
        "--windows-console-mode=disable",
        "--windows-icon-from-ico=web/looktrough.ico",
        "--include-data-dir=web=web", "--include-data-dir=mobile=mobile",
        "--include-data-files=../donnees/indices.json=donnees/indices.json",
        "--include-data-files=../donnees/pays_societes.json=donnees/pays_societes.json",
        "--noinclude-data-files=web/papers.ico",
        "--python-flag=no_docstrings", "--python-flag=no_asserts",
        "--nofollow-import-to=tkinter,unittest,test,pydoc,idlelib",
        # Un dossier par fabrication : une ancienne version n'y laisse jamais ses fichiers
        "--onefile-tempdir-spec={CACHE_DIR}/Looktrough/" + time.strftime("%Y%m%d-%H%M%S"),
        "--output-dir=" + os.path.join(atelier, "build"), "--output-filename=Looktrough.exe",
        "--product-name=Looktrough", "--company-name=" + AUTEUR,
        "--file-version=%s.0" % VERSION, "--product-version=%s.0" % VERSION,
        "--file-description=Looktrough", "--copyright=(c) 2026 %s. Tous droits reserves." % AUTEUR,
        "main.py"], cwd=CODE)
    return os.path.join(atelier, "build", "Looktrough.exe")


def assembler(exe):
    os.makedirs(os.path.dirname(SORTIE), exist_ok=True)
    distribution = os.path.join(ICI, "distribution")
    with zipfile.ZipFile(SORTIE, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(exe, "Looktrough/Looktrough.exe")
        for nom in ("INSTALLER.bat", "LICENCE.txt", "LIRE-MOI.txt"):
            z.write(os.path.join(distribution, nom), "Looktrough/" + nom)
    print("Fabrique : %s (%.1f Mo)" % (SORTIE, os.path.getsize(SORTIE) / 1048576.0))


if __name__ == "__main__":
    deja = [a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--deja-compile=")]
    assembler(deja[0] if deja else compiler())
