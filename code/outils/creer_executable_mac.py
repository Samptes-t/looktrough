# -*- coding: utf-8 -*-
"""
creer_executable_mac.py — Fabrique la version Mac PROTEGEE (Looktrough.app).

S'execute SUR UN MAC : Nuitka ne sait pas fabriquer une application Mac depuis
Windows. Sans Mac sous la main, c'est le service gratuit « GitHub Actions » qui
le lance sur un Mac de GitHub (.github/workflows/version.yml) : voir LISEZ-MOI-MAC.md.

Comme la version Windows, Nuitka traduit le programme en C puis en code machine :
l'application ne contient pas les sources .py. Resultat :
partage/Looktrough-Mac.zip (Looktrough.app, LICENCE.txt, LIRE-MOI-MAC.txt).

Etapes :
  1. icone .icns dessinee par creer_icone.py (aucun outil externe) ;
  2. compilation Nuitka en paquet d'application Mac (« standalone » : un dossier
     .app, pas un fichier unique, ce que macOS attend) ;
  3. controle : l'application est lancee sans fenetre, sur une base vide, et doit
     repondre a /api/identite et /api/patrimoine ;
  4. zip par `ditto`, l'outil d'Apple, qui garde la signature et les liens.

Sans certificat Apple (99 $/an), l'application n'est signee qu'« ad hoc » :
macOS demande une confirmation a la premiere ouverture (voir LIRE-MOI-MAC.txt).
"""

import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ICI = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(ICI)
RACINE = os.path.dirname(CODE)
SORTIE = os.path.join(RACINE, "partage", "Looktrough-Mac.zip")
sys.path.insert(0, CODE)
from version import VERSION   # noqa: E402
AUTEUR = "Samuel Perrier"


def compiler(atelier):
    sys.path.insert(0, ICI)
    import creer_icone
    icone = creer_icone.creer_icns(os.path.join(atelier, "looktrough.icns"))
    commande = [
        sys.executable, "-m", "nuitka", "--standalone", "--macos-create-app-bundle", "--assume-yes-for-downloads",
        "--macos-app-name=Looktrough", "--macos-app-version=" + VERSION, "--macos-app-icon=" + icone,
        "--include-data-dir=web=web", "--include-data-dir=mobile=mobile",
        "--include-data-files=../donnees/indices.json=donnees/indices.json",
        "--include-data-files=../donnees/pays_societes.json=donnees/pays_societes.json",
        "--noinclude-data-files=web/papers.ico",
        "--python-flag=no_docstrings", "--python-flag=no_asserts",
        "--nofollow-import-to=tkinter,unittest,test,pydoc,idlelib",
        "--output-dir=" + os.path.join(atelier, "build"), "main.py"]
    subprocess.check_call(commande, cwd=CODE)
    paquets = glob.glob(os.path.join(atelier, "build", "*.app"))
    if len(paquets) != 1:
        raise SystemExit("Paquet .app introuvable apres la compilation : %s" % paquets)
    final = os.path.join(atelier, "Looktrough.app")
    shutil.rmtree(final, ignore_errors=True)
    shutil.move(paquets[0], final)
    return final


def executable(app):
    macos = os.path.join(app, "Contents", "MacOS")
    fichiers = [f for f in os.listdir(macos) if os.access(os.path.join(macos, f), os.X_OK)
                and not f.endswith((".so", ".dylib"))]
    if not fichiers:
        raise SystemExit("Aucun executable dans %s" % macos)
    return os.path.join(macos, "main" if "main" in fichiers else fichiers[0])


def controler(app):
    """Lance l'application sans fenetre, sur une base vide, et l'interroge."""
    donnees = tempfile.mkdtemp(prefix="looktrough-essai-")
    env = dict(os.environ, LOOKTROUGH_DOSSIER=donnees)
    port = 8849
    processus = subprocess.Popen([executable(app), "--sans-navigateur", "--port=%d" % port], env=env)
    try:
        base = "http://127.0.0.1:%d" % port
        for _ in range(120):
            try:
                with urllib.request.urlopen(base + "/api/identite", timeout=2) as r:
                    identite = json.load(r)
                break
            except Exception:
                time.sleep(1)
        else:
            raise SystemExit("L'application ne repond pas.")
        assert identite.get("logiciel") == "Looktrough" and identite.get("version") == VERSION, identite
        with urllib.request.urlopen(base + "/api/patrimoine", timeout=60) as r:
            json.load(r)
        with urllib.request.urlopen(base + "/", timeout=10) as r:
            assert b"tableau.js" in r.read()
        # Connexion HTTPS depuis l'application (certificats du Mac) : une cotation
        with urllib.request.urlopen(base + "/api/marches", timeout=60) as r:
            marches = json.load(r)
        cotes = [i for i in marches.get("indices", []) if i.get("prix") is not None]
        print("Controle : identite OK, patrimoine OK, page OK, %d indice(s) cote(s) depuis Internet" % len(cotes))
        if not cotes:
            raise SystemExit("Aucun cours lu depuis Internet : connexion HTTPS a verifier (certificats).")
        requete = urllib.request.Request(base + "/api/quitter", data=b"{}", headers={"Content-Type": "application/json"})
        urllib.request.urlopen(requete, timeout=20).read()
        processus.wait(timeout=30)
    finally:
        if processus.poll() is None:
            processus.kill()
        shutil.rmtree(donnees, ignore_errors=True)


def assembler(app):
    os.makedirs(os.path.dirname(SORTIE), exist_ok=True)
    distribution = os.path.join(ICI, "distribution")
    dossier = tempfile.mkdtemp(prefix="looktrough-mac-")
    cible = os.path.join(dossier, "Looktrough")
    os.makedirs(cible)
    subprocess.check_call(["ditto", app, os.path.join(cible, "Looktrough.app")])
    for nom in ("LICENCE.txt", "LIRE-MOI-MAC.txt"):
        shutil.copy(os.path.join(distribution, nom), cible)
    if os.path.exists(SORTIE):
        os.remove(SORTIE)
    subprocess.check_call(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", cible, SORTIE])
    print("Fabrique : %s (%.1f Mo)" % (SORTIE, os.path.getsize(SORTIE) / 1048576.0))


def controler_mise_a_jour():
    """Rejoue l'echange d'une mise a jour sur ce Mac : le paquet publie remplace une copie installee."""
    os.environ["LOOKTROUGH_DOSSIER"] = tempfile.mkdtemp(prefix="looktrough-maj-donnees-")
    import maj
    dossier = tempfile.mkdtemp(prefix="looktrough-applications-")
    installee = os.path.join(dossier, "Looktrough.app")
    with open(SORTIE, "rb") as f:
        paquet = f.read()
    shutil.copytree(maj.extraire(paquet, installee), installee, symlinks=True)      # l'ancienne version
    nouveau = maj.extraire(paquet, installee)
    maj.essayer(nouveau, VERSION)
    ancien = maj.remplacer(installee, nouveau)
    controler(installee)
    maj.nettoyer(cible=installee)
    assert not os.path.exists(ancien) and os.listdir(dossier) == ["Looktrough.app"], os.listdir(dossier)
    print("Controle : mise a jour OK (essai, echange, redemarrage, menage)")


if __name__ == "__main__":
    if sys.platform != "darwin":
        raise SystemExit("A lancer sur un Mac (ou par GitHub Actions) : voir LISEZ-MOI-MAC.md.")
    atelier = tempfile.mkdtemp(prefix="looktrough-fabrication-")
    app = compiler(atelier)
    controler(app)
    assembler(app)
    controler_mise_a_jour()
