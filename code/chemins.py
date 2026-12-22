# -*- coding: utf-8 -*-
"""
chemins.py — Ou se trouvent les fichiers.

Le logiciel peut tourner de deux facons :

  1. Depuis les sources (LANCER_LOOKTROUGH.bat)
     Looktrough/
       code/      <- les .py et l'interface web
       donnees/   <- registre des indices + cache

  2. Depuis l'executable compile par Nuitka (Looktrough.exe)
     Les fichiers de l'interface et le registre sont enfermes DANS
     l'executable et deballes dans un dossier de cache, a cote du module
     compile. Ce dossier est un simple depot de ressources : les donnees
     vont dans LOCAL, comme pour la version en sources.

Ce module distingue donc deux racines :
  - RESSOURCES : lecture seule (interface web, registre d'indices)
  - TRAVAIL    : lecture/ecriture (anciennes corrections manuelles)

et un troisieme emplacement, LOCAL, pour tout ce qui vit pendant que le
logiciel tourne : la base SQLite, ses sauvegardes et le cache.

Pourquoi hors du dossier du projet ? Le projet est dans OneDrive. OneDrive
synchronise les fichiers pendant qu'ils sont ouverts : une base SQLite
ouverte peut y etre corrompue, et un fichier de cache copie par la
synchronisation prend une date de modification neuve (il paraitrait frais
alors qu'il ne l'est pas). LOCAL est donc %LOCALAPPDATA%/Looktrough sous
Windows, ~/Library/Application Support/Looktrough sur Mac, ~/.looktrough ailleurs. La variable d'environnement
LOOKTROUGH_DOSSIER permet de le deplacer (les tests s'en servent pour
travailler dans un dossier jetable).
"""

import os
import sys

# Version compilee par Nuitka (`__compiled__` n'existe que la) : les ressources
# sont deballees a cote de ce module, dans un dossier temporaire du .exe.
EMBARQUE = "__compiled__" in globals()
MAC = sys.platform == "darwin"

if EMBARQUE:
    # Executable : ressources dans le paquet, ecriture a cote du .exe
    RESSOURCES = os.path.dirname(os.path.abspath(__file__))
    TRAVAIL = os.path.dirname(os.path.abspath(sys.argv[0]))
    DOSSIER_WEB = os.path.join(RESSOURCES, "web")
    DOSSIER_DONNEES_LECTURE = os.path.join(RESSOURCES, "donnees")
else:
    # Sources : tout est a sa place dans l'arborescence du projet
    DOSSIER_CODE = os.path.dirname(os.path.abspath(__file__))
    RESSOURCES = os.path.dirname(DOSSIER_CODE)
    TRAVAIL = RESSOURCES
    DOSSIER_WEB = os.path.join(DOSSIER_CODE, "web")
    DOSSIER_DONNEES_LECTURE = os.path.join(RESSOURCES, "donnees")

DOSSIER_DONNEES_ECRITURE = os.path.join(TRAVAIL, "donnees")

# Edition : « looktrough » (patrimoine reel) ou « papers » (compte de paper
# trading). Meme code ; chaque edition a SES donnees, sa fenetre, son icone et
# son port. Choisie par `main.py --edition=papers` (variable LOOKTROUGH_EDITION).
# Edition « demo » : copie EXACTE de Looktrough (meme code, meme interface), avec ses
# propres donnees (portefeuille fictif, donnees/demo) et son port : « Looktrough(1) ».
# Elle suit donc chaque mise a jour du logiciel principal sans rien recopier.
EDITION = os.environ.get("LOOKTROUGH_EDITION", "").lower()
EDITION = EDITION if EDITION in ("papers", "demo") else "looktrough"
NOM_LOGICIEL = {"papers": "Papers", "demo": "Looktrough(1)"}.get(EDITION, "Looktrough")
PORT_PREFERE = {"papers": 8761, "demo": 8791}.get(EDITION, 8731)

# Copie d'ESSAI (executable seulement) : un fichier ESSAI.txt a cote de Looktrough.exe isole
# completement cette copie. Ses donnees vont dans le dossier « Donnees » voisin (base vide au
# depart), elle a son propre nom de fenetre, son port et son instance : elle ne retrouve jamais
# le vrai portefeuille et ne se branche pas sur le Looktrough deja ouvert.
DOSSIER_EXE = os.path.dirname(os.path.abspath(sys.argv[0])) if EMBARQUE else None
ESSAI = bool(DOSSIER_EXE and not MAC and EDITION == "looktrough"
             and os.path.isfile(os.path.join(DOSSIER_EXE, "ESSAI.txt")))
if ESSAI:
    NOM_LOGICIEL = "Looktrough (essai)"
    PORT_PREFERE = 8741


def _dossier_local():
    force = os.environ.get("LOOKTROUGH_DOSSIER")
    if force:
        return os.path.abspath(force)
    if ESSAI:
        return os.path.join(DOSSIER_EXE, "Donnees")
    racine = os.environ.get("LOCALAPPDATA")
    if racine:
        return os.path.join(racine, NOM_LOGICIEL)
    if MAC:
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", NOM_LOGICIEL)
    return os.path.join(os.path.expanduser("~"), "." + NOM_LOGICIEL.lower())


DOSSIER_LOCAL = _dossier_local()
if EMBARQUE and MAC:
    # Application Mac : son paquet (.app) est en lecture seule une fois signe, et
    # macOS peut l'executer depuis une copie temporaire : rien n'est ecrit a cote.
    TRAVAIL = DOSSIER_LOCAL
    DOSSIER_DONNEES_ECRITURE = os.path.join(TRAVAIL, "donnees")
DOSSIER_CACHE = os.path.join(DOSSIER_LOCAL, "cache")
FICHIER_BASE = os.path.join(DOSSIER_LOCAL, "looktrough.db")
DOSSIER_SAUVEGARDES_DEFAUT = os.path.join(DOSSIER_LOCAL, "sauvegardes")

FICHIER_REGISTRE = os.path.join(DOSSIER_DONNEES_LECTURE, "indices.json")
# Pays des societes (SEDOL / ticker -> pays), fabrique par outils/construire_base_pays.py
FICHIER_PAYS_SOCIETES = os.path.join(DOSSIER_DONNEES_LECTURE, "pays_societes.json")
# Ancien emplacement des corrections de rattachement. Elles vivent desormais
# dans la base ; ce fichier n'est plus lu qu'une fois, pour la migration.
FICHIER_CORRESPONDANCES = os.path.join(
    DOSSIER_DONNEES_ECRITURE, "correspondances_manuelles.json")

# Mode « logiciel » (fenetre dediee, sans console) -------------------------
FICHIER_ICONE = os.path.join(DOSSIER_WEB, "papers.ico" if EDITION == "papers" else "looktrough.ico")
FICHIER_INSTANCE = os.path.join(DOSSIER_LOCAL, "instance.json")   # port de l'instance ouverte
FICHIER_JOURNAL = os.path.join(DOSSIER_LOCAL, "journal.txt")      # sorties quand il n'y a pas de console
# Cles d'API personnelles (controle des cours) : hors de la base, donc jamais dans
# une sauvegarde, un export, l'instantane mobile ou un zip partage.
FICHIER_CLES = os.path.join(DOSSIER_LOCAL, "cles_api.json")
# Journal des controles de coherence des donnees de marche (controles.py)
FICHIER_CONTROLES = os.path.join(DOSSIER_LOCAL, "controles_donnees.json")
# Portefeuille fictif de l'edition demo : fichiers de transactions importes au premier lancement
DOSSIER_DEMO = os.path.join(DOSSIER_DONNEES_LECTURE, "demo")
DOSSIER_FENETRE = os.path.join(DOSSIER_LOCAL, "fenetre")          # profil Edge propre a la fenetre


def navigateurs_fenetre():
    """
    Navigateurs capables d'ouvrir une fenetre d'application (--app) : Microsoft
    Edge sous Windows (fourni avec Windows 10 et 11) ; sur Mac, Chrome, Edge,
    Brave ou Chromium s'ils sont installes (Safari ne sait pas le faire : a defaut,
    le navigateur par defaut ouvre un onglet).
    """
    if MAC:
        noms = (("Google Chrome", "Google Chrome"), ("Microsoft Edge", "Microsoft Edge"),
                ("Brave Browser", "Brave Browser"), ("Chromium", "Chromium"))
        dossiers = ("/Applications", os.path.join(os.path.expanduser("~"), "Applications"))
        return [os.path.join(d, a + ".app", "Contents", "MacOS", b) for d in dossiers for a, b in noms]
    candidats = []
    for var in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        racine = os.environ.get(var)
        if racine:
            candidats.append(os.path.join(racine, "Microsoft", "Edge", "Application", "msedge.exe"))
    return candidats


def preparer():
    """Cree les dossiers ecrivables s'ils n'existent pas encore."""
    for dossier in (DOSSIER_LOCAL, DOSSIER_CACHE, DOSSIER_SAUVEGARDES_DEFAUT):
        try:
            os.makedirs(dossier, exist_ok=True)
        except OSError:
            pass


def registre_lisible():
    return os.path.isfile(FICHIER_REGISTRE)
