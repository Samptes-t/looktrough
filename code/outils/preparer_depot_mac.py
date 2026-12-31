# -*- coding: utf-8 -*-
"""
preparer_depot_mac.py — Prepare le depot GitHub PUBLIC du projet (et la fabrication Mac).

Depuis le 22/12/2026 le depot est public (consultation, recruteurs). Il sert aussi a compiler
la version Mac : une application Mac ne se compile que sur un Mac, GitHub en prete
gratuitement (« GitHub Actions »), qui lance les tests et compile Looktrough.app.

Ce script construit partage/depot-github/ avec la MEME liste blanche que le zip
des sources (preparer_partage.py) : jamais l'historique git du projet (qui garde
des montants), ni les notes de travail, ni aucune donnee personnelle. Il y ajoute
la presentation (partage/github-presentation : README, architecture, captures de
l'edition demo), la licence et le scenario de fabrication (.github/workflows/version.yml).
Chaque lancement ajoute UN commit : le depot est l'historique public du code.
DOCUMENTATION_CODE.md n'y va pas : ce journal cite des montants reels.

    python code/outils/preparer_depot_mac.py "Ce qui a change"
    puis : voir LISEZ-MOI-MAC.md (envoi sur GitHub, telechargement du resultat).
"""

import os
import shutil
import stat
import subprocess
import sys

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)
import preparer_partage as P   # noqa: E402

DEPOT = os.path.join(P.RACINE, "partage", "depot-github")
PRESENTATION = os.path.join(P.RACINE, "partage", "github-presentation")
JAMAIS_PUBLIES = {"code/DOCUMENTATION_CODE.md"}
# Adresse « noreply » du compte GitHub : relie les commits au profil sans montrer d'adresse e-mail
AUTEUR_GIT = ("Samptes-t", "316179347+Samptes-t@users.noreply.github.com")
IGNORER = "__pycache__/\n*.pyc\npartage/\ncache/\n*.db\n*.db-*\n"


def _effacer(dossier):
    def forcer(fonction, chemin, _info):
        os.chmod(chemin, stat.S_IWRITE)
        fonction(chemin)
    if os.path.isdir(dossier):
        shutil.rmtree(dossier, onerror=forcer)


def preparer(message):
    fichiers, inattendus = P.lister()
    fichiers = [f for f in fichiers if f not in JAMAIS_PUBLIES]
    if inattendus:
        print("ARRET : fichiers inattendus (donnees personnelles ?) : " + ", ".join(inattendus))
        return 1
    # On garde le .git deja relie a GitHub s'il existe : seul le contenu est remplace
    git_existant = os.path.isdir(os.path.join(DEPOT, ".git"))
    if os.path.isdir(DEPOT):
        for nom in os.listdir(DEPOT):
            if nom != ".git":
                chemin = os.path.join(DEPOT, nom)
                _effacer(chemin) if os.path.isdir(chemin) else os.remove(chemin)
    os.makedirs(DEPOT, exist_ok=True)
    for f in fichiers:
        cible = os.path.join(DEPOT, f)
        os.makedirs(os.path.dirname(cible), exist_ok=True)
        shutil.copy2(os.path.join(P.RACINE, f), cible)
    for f, contenu in P.CONTENU_FORCE.items():
        cible = os.path.join(DEPOT, f)
        os.makedirs(os.path.dirname(cible), exist_ok=True)
        with open(cible, "w", encoding="utf-8") as sortie:
            sortie.write(contenu)
    flux = os.path.join(DEPOT, ".github", "workflows")
    os.makedirs(flux, exist_ok=True)
    shutil.copy2(os.path.join(ICI, "distribution", "github-version.yml"), os.path.join(flux, "version.yml"))
    shutil.copytree(PRESENTATION, DEPOT, dirs_exist_ok=True)
    shutil.copy2(os.path.join(ICI, "distribution", "LICENCE.txt"), os.path.join(DEPOT, "LICENCE.txt"))
    with open(os.path.join(DEPOT, ".gitignore"), "w", encoding="utf-8") as f:
        f.write(IGNORER)

    # Dernier controle : aucune quantite reelle (liste locale, jamais publiee) dans ce qui part
    liste = os.path.join(P.RACINE, "partage", "marqueurs-prives.txt")
    marqueurs = open(liste, encoding="utf-8").read().split() if os.path.isfile(liste) else []
    for dossier, sous, noms in os.walk(DEPOT):
        sous[:] = [d for d in sous if d != ".git"]
        for nom in noms:
            with open(os.path.join(dossier, nom), encoding="utf-8", errors="ignore") as h:
                texte = h.read()
            if any(m in texte for m in marqueurs):
                print("ARRET : quantite reelle trouvee dans " + os.path.join(dossier, nom))
                return 1

    def git(*args):
        subprocess.check_call(["git"] + list(args), cwd=DEPOT)
    if not git_existant:
        git("init", "-q", "-b", "main")
    git("config", "user.name", AUTEUR_GIT[0])
    git("config", "user.email", AUTEUR_GIT[1])
    git("add", "-A")
    etat = subprocess.run(["git", "status", "--porcelain"], cwd=DEPOT, capture_output=True, text=True).stdout
    if etat.strip():
        git("commit", "-q", "-m", message)
    print("Pret : %s (%d fichiers)" % (DEPOT, len(fichiers) + len(P.CONTENU_FORCE) + 2))
    return 0


if __name__ == "__main__":
    sys.exit(preparer(sys.argv[1] if len(sys.argv) > 1 else "Mise à jour de Looktrough"))
