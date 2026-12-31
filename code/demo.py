# -*- coding: utf-8 -*-
"""
demo.py — Edition « Looktrough(1) » : la copie de demonstration.

Meme code, meme interface que Looktrough (chemins.EDITION == "demo") : elle suit
donc chaque mise a jour du logiciel principal sans rien recopier. Seules ses
donnees different : son propre dossier (%LOCALAPPDATA%\\Looktrough(1)), son
port, et un portefeuille FICTIF importe automatiquement au premier lancement
depuis les trois fichiers de donnees/demo (fabriques par outils/generer_demo.py,
aux formats reels Trade Republic et BoursoBank) par l'import normal du logiciel.
Rien n'est importe si la base contient deja des transactions.
"""

import json
import os

import base
import chemins
import import_courtiers

# (debut du nom du fichier, enveloppe par defaut). La crypto du fichier Trade Republic
# va d'elle-meme dans l'enveloppe CRYPTO (regle de l'import Trade Republic).
# Les versements du PEA ne figurent pas dans l'export BoursoBank des operations sur titres :
# ils sont saisis a part (format CSV Looktrough), comme le ferait l'utilisateur.
FICHIERS = (("CTO Trade Republic", "CTO"), ("Crypto Trade Republic", "CTO"), ("PEA BoursoBank", "PEA"),
            ("PEA versements", "PEA"))


def _fichier(prefixe):
    try:
        noms = sorted(n for n in os.listdir(chemins.DOSSIER_DEMO) if n.startswith(prefixe) and n.endswith(".csv"))
    except OSError:
        return None
    return os.path.join(chemins.DOSSIER_DEMO, noms[-1]) if noms else None


def rattachements():
    with open(os.path.join(chemins.DOSSIER_DEMO, "rattachements.json"), encoding="utf-8") as f:
        return json.load(f)["rattachements"]


def preparer(journal=print):
    """Importe le portefeuille fictif si l'edition demo demarre sur une base vide. Rapports, ou None."""
    if chemins.EDITION != "demo":
        return None
    if base.lire("SELECT COUNT(*) AS n FROM transactions")[0]["n"]:
        return None
    choix = rattachements()
    rapports = {}
    journal("Démonstration : import du portefeuille fictif (premier lancement)…")
    for prefixe, compte in FICHIERS:
        chemin = _fichier(prefixe)
        if not chemin:
            journal("  fichier absent : %s" % prefixe)
            continue
        with open(chemin, "rb") as f:
            octets = f.read()
        analyse = import_courtiers.analyser(octets, "auto", compte, rattachements=choix)
        rapports[prefixe] = import_courtiers.valider(analyse, analyse["adaptateur"], os.path.basename(chemin))
        journal("  %s : %s transaction(s) ajoutée(s)" % (prefixe, rapports[prefixe].get("ajoutees")))
    return rapports
