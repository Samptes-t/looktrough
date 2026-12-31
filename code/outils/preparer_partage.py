# -*- coding: utf-8 -*-
"""
preparer_partage.py — Fabrique un zip des SOURCES, sans donnees personnelles.

ATTENTION : ce zip contient tout le code. Pour donner le logiciel a quelqu'un sans
lui donner le code, utiliser creer_executable.py (partage/Looktrough-a-envoyer.zip).

On n'envoie jamais le dossier du projet tel quel : il peut contenir des exports
de courtier, des notes de travail (PLAN.md, PROMPT_CLAUDE_CODE.md) et l'historique
git, qui garde tout ce qui y est passe. Le zip est donc construit sur une LISTE
BLANCHE : le lanceur, le mode d'emploi, le code et les donnees de reference.
Tout fichier inattendu (classeur, export, base) arrete la fabrication au lieu
d'etre emballe.

Le patrimoine n'est de toute facon pas dans le dossier du projet mais dans
%LOCALAPPDATA%\\Looktrough : la personne qui recoit le zip demarre avec une
base vide, creee au premier lancement.

    python code/outils/preparer_partage.py
"""

import os
import sys
import zipfile

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SORTIE = os.path.join(RACINE, "partage", "Looktrough-SOURCES-ne-pas-envoyer.zip")

FICHIERS_RACINE = ("INSTALLER_LOOKTROUGH.bat", "LANCER_LOOKTROUGH.bat", "LISEZ-MOI.md", "NOUVEAUTES.md")
DOSSIERS = ("code", "donnees")

# Jamais emballes, ou qu'ils soient
DOSSIERS_IGNORES = {"__pycache__", "node_modules", ".wrangler", "cache", "build", "dist"}
FICHIERS_IGNORES = {".dev.vars"}

# Extensions acceptees dans code/
EXTENSIONS_CODE = {".py", ".js", ".css", ".html", ".md", ".bat", ".svg", ".webmanifest", ".ico", ".txt", ".yml", ".command"}
# Icones PNG de l'application mobile (plein ecran sur le telephone), la seule place ou une image est attendue
PREFIXE_ICONES_MOBILE = "code/mobile/public/icone"
# Dans donnees/ : le registre des indices et les jeux de donnees FICTIFS des tests
DONNEES_AUTORISEES = {"donnees/indices.json", "donnees/pays_societes.json"}
PREFIXE_TESTS = "donnees/tests/"
PREFIXE_DEMO = "donnees/demo/"
EXTENSIONS_TESTS = {".csv", ".json"}

# Ancien fichier de corrections : reprend la forme vide, quoi qu'il y ait chez soi
CONTENU_FORCE = {"donnees/correspondances_manuelles.json": "{}\n"}


class FichierInattendu(Exception):
    pass


def _accepte(relatif):
    """True : a emballer ; False : a ignorer sans bruit ; exception : a examiner."""
    nom = os.path.basename(relatif)
    ext = os.path.splitext(nom)[1].lower()
    if nom in FICHIERS_IGNORES or ext == ".pyc":
        return False
    if relatif in CONTENU_FORCE:
        return False                  # ajoute a part, avec un contenu neutre
    if relatif.startswith("code/"):
        if ext in EXTENSIONS_CODE:
            return True
        if ext == ".png" and relatif.startswith(PREFIXE_ICONES_MOBILE):
            return True
        raise FichierInattendu(relatif)
    if relatif in DONNEES_AUTORISEES:
        return True
    if relatif.startswith(PREFIXE_TESTS) and ext in EXTENSIONS_TESTS:
        return True
    # Portefeuille FICTIF de l'edition demo (outils/generer_demo.py) : aucune donnee personnelle
    if relatif.startswith(PREFIXE_DEMO) and ext in EXTENSIONS_TESTS:
        return True
    raise FichierInattendu(relatif)


def lister():
    fichiers = [f for f in FICHIERS_RACINE if os.path.isfile(os.path.join(RACINE, f))]
    inattendus = []
    for dossier in DOSSIERS:
        for chemin, sous, noms in os.walk(os.path.join(RACINE, dossier)):
            sous[:] = sorted(d for d in sous if d not in DOSSIERS_IGNORES)
            for nom in sorted(noms):
                relatif = os.path.relpath(os.path.join(chemin, nom), RACINE).replace(os.sep, "/")
                try:
                    if _accepte(relatif):
                        fichiers.append(relatif)
                except FichierInattendu:
                    inattendus.append(relatif)
    return fichiers, inattendus


def fabriquer():
    fichiers, inattendus = lister()
    if inattendus:
        print("ARRET : fichiers inattendus dans le programme (donnees personnelles ?) :")
        for f in inattendus:
            print("   - " + f)
        print("Deplacez-les hors des dossiers code/ et donnees/, ou ajoutez leur type a la liste")
        print("blanche de code/outils/preparer_partage.py si ce sont bien des fichiers du programme.")
        return 1
    os.makedirs(os.path.dirname(SORTIE), exist_ok=True)
    with zipfile.ZipFile(SORTIE, "w", zipfile.ZIP_DEFLATED) as z:
        for f in fichiers:
            z.write(os.path.join(RACINE, f), "Looktrough/" + f)
        for f, contenu in CONTENU_FORCE.items():
            z.writestr("Looktrough/" + f, contenu)
    taille = os.path.getsize(SORTIE) / 1024.0
    print("Fabrique : %s (%d fichiers, %.0f Ko)" % (SORTIE, len(fichiers) + len(CONTENU_FORCE), taille))
    print("Ce zip contient le CODE. Pour une version sans le code : Creer_Executable.bat.")
    return 0


if __name__ == "__main__":
    sys.exit(fabriquer())
