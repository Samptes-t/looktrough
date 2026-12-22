# -*- coding: utf-8 -*-
"""
indices.py — Reconnaissance de l'indice suivi a partir du NOM de l'ETF.

C'est la piece centrale du logiciel.

Probleme resolu
---------------
"iShares S&P 500 PEA SWAP ACC" et "VanEck S&P 500 UCITS ETF Dist" suivent
le MEME indice, donc ont la MEME composition, mais n'ont pas la meme
performance (frais, replication, fiscalite, devise de la part).
Le logiciel doit donc :
  - reconnaitre que les deux pointent vers l'indice "SP500"
  - aller chercher UNE SEULE FOIS la composition de cet indice
  - mais garder la performance propre a chaque ligne

Methode
-------
Un nom d'ETF se lit toujours ainsi :
    <emetteur>  <INDICE SUIVI>  <structure>  <attributs de part>
    Amundi      MSCI World      UCITS ETF    EUR Acc

On enleve donc, dans l'ordre :
  1. l'emetteur (iShares, Amundi, BNP Paribas Easy...)  -> n'importe ou
  2. les mots de structure (UCITS, ETF, Fund, PLC...)   -> n'importe ou
  3. les attributs de part (Acc, Dist, EUR, Swap, PEA)  -> UNIQUEMENT en fin
     de nom, un par un, en s'arretant au premier mot utile. On evite ainsi
     de casser "Small Cap" en supprimant "Cap".

Ce qui reste est confronte au registre `donnees/indices.json` par un systeme
de score : motifs positifs (poids) et motifs d'exclusion (veto).
"""

import json
import os
import re
import unicodedata

import chemins

CHEMIN_REGISTRE = chemins.FICHIER_REGISTRE
CHEMIN_MANUEL = chemins.FICHIER_CORRESPONDANCES

_registre = None


def charger_registre(forcer=False):
    global _registre
    if _registre is None or forcer:
        with open(CHEMIN_REGISTRE, "r", encoding="utf-8") as f:
            _registre = json.load(f)
    return _registre


def correspondances_manuelles():
    """
    Corrections saisies par l'utilisateur : {ticker: id_indice}.
    Elles vivent dans la base (table `correspondances`). Si la base n'est pas
    ouverte (outil lance en ligne de commande, tests), on lit l'ancien
    fichier JSON, qui reste la source de la migration initiale.
    """
    try:
        import base
        return base.correspondances()
    except Exception:
        pass
    try:
        with open(CHEMIN_MANUEL, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def enregistrer_correspondance(ticker, id_indice):
    import base
    return base.enregistrer_correspondance(ticker, id_indice)


# ---------------------------------------------------------------------------
# Normalisation du nom
# ---------------------------------------------------------------------------

def normaliser(nom):
    """Majuscules, sans accents, ponctuation ramenee a des espaces."""
    if not nom:
        return ""
    texte = unicodedata.normalize("NFKD", str(nom))
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    texte = texte.upper()
    texte = texte.replace("&AMP;", "&")
    # On garde & et - qui portent du sens (S&P, EX-US), le reste devient espace
    texte = re.sub(r"[^A-Z0-9&\- ]+", " ", texte)
    texte = re.sub(r"\s+", " ", texte).strip()
    # Variantes du S&P : on les ramene toutes a la forme "S&P 500".
    # "S PLUS P" vient des noms tronques par Yahoo (ex. "Core S Plus P 500").
    texte = re.sub(r"\bS\s*PLUS\s*P\b", "S&P", texte)
    texte = re.sub(r"\bS\s*&\s*P\s*(\d{3,4})\b", r"S&P \1", texte)
    texte = re.sub(r"\bSP\s?(500|400|600)\b", r"S&P \1", texte)
    return texte


# Mots d'attribut de part : supprimes uniquement en FIN de nom
MOTS_PART_FIN = {
    "ACC", "ACCUMULATING", "ACCUMULATION", "DIST", "DISTRIBUTING",
    "DISTRIBUTION", "INC", "CAPITALISANT", "DISTRIBUANT",
    "EUR", "USD", "GBP", "CHF", "JPY", "SEK", "CAD",
    "C", "D", "A", "B", "H", "1C", "1D", "2C", "2D", "3C", "4C", "5C",
    "DR", "SU", "SWAP", "PEA", "HEDGED", "HDG", "COUVERT",
    "SHARES", "SHARE", "CLASS", "PART", "PARTS", "UNHEDGED",
    "PHYSICAL", "PHYSIQUE", "SYNTHETIC", "SYNTHETIQUE", "UNFUNDED",
    "NET", "TR", "GR", "PR", "NR",
}


def _retirer_motifs(texte, motifs):
    for m in motifs:
        texte = re.sub(m, " ", texte)
    return re.sub(r"\s+", " ", texte).strip()


def nettoyer_nom(nom):
    """
    Retire emetteur, structure et attributs de part.
    Retourne (nom_indice_probable, attributs_detectes).
    """
    registre = charger_registre()
    attrs_ref = registre["attributs_enveloppe"]
    texte = normaliser(nom)

    detecte = {
        "replication": None, "distribution": None, "pea": False,
        "couvert": False, "levier": False, "inverse": False,
    }

    # Attributs qu'on veut connaitre AVANT de les effacer
    if re.search(r"\bSWAP\b|SYNTHETI|UNFUNDED|\bSU\b", texte):
        detecte["replication"] = "Synthetique (swap)"
    elif re.search(r"\bPHYSI|\bDR\b", texte):
        detecte["replication"] = "Physique"
    if re.search(r"\bACC\b|ACCUMULA|CAPITALISANT|\b1C\b|\b2C\b", texte):
        detecte["distribution"] = "Capitalisant"
    elif re.search(r"\bDIST\b|DISTRIBU|\b1D\b|\bINC\b", texte):
        detecte["distribution"] = "Distribuant"
    if re.search(r"\bPEA\b", texte):
        detecte["pea"] = True
    if re.search(r"HEDGED|COUVERT|\bHDG\b", texte):
        detecte["couvert"] = True
    if re.search(r"\b[2-5]X\b|LEVERAGE|LEVIER|DAILY ?[2-5]", texte):
        detecte["levier"] = True
    if re.search(r"\bSHORT\b|\bBEAR\b|\bINVERSE\b|\bDAILY ?-1", texte):
        detecte["inverse"] = True

    # 1) emetteurs, 2) mots de structure : partout dans le nom
    texte = _retirer_motifs(texte, attrs_ref["emetteurs"])
    texte = _retirer_motifs(texte, attrs_ref["structure"])

    # 3) attributs de part : uniquement en fin, un par un
    mots = texte.split()
    while mots and mots[-1] in MOTS_PART_FIN:
        mots.pop()
    texte = " ".join(mots)

    return re.sub(r"\s+", " ", texte).strip(), detecte


# ---------------------------------------------------------------------------
# Classe d'actif hors actions
# ---------------------------------------------------------------------------

# Marqueurs indiquant un VEHICULE cote (ETC, ETN, tracker physique) et non
# une societe. Yahoo type ces produits "EQUITY" : sans ce garde-fou,
# "iShares Physical Gold ETC" serait traite comme une action ordinaire.
# Reciproquement, ces marqueurs evitent de classer "Barrick Gold Corp" en
# matieres premieres sur la seule presence du mot "Gold".
MARQUEURS_VEHICULE = (
    r"\bETC\b", r"\bETN\b", r"\bETP\b", r"\bETF\b",
    r"\bPHYSICAL\b", r"\bPHYSIQUE\b", r"\bTRUST\b",
    r"\bUCITS\b", r"\bFUND\b", r"\bSICAV\b", r"\bTRACKER\b",
)


def est_vehicule_cote(nom):
    """Vrai si le nom designe un produit cote (ETC/ETN/tracker) et non une societe."""
    texte = normaliser(nom)
    return any(re.search(m, texte) for m in MARQUEURS_VEHICULE)


# Un fonds « Gold Miners », « Gold Producers », « Oil & Gas Equity »... detient des ACTIONS
# de societes du secteur, pas la matiere premiere : il ne doit pas etre classe comme telle.
MARQUEURS_ACTIONS_DU_SECTEUR = (
    r"MINER", r"MINING", r"\bMINES\b", r"PRODUCER", r"EXPLORER", r"EQUIT", r"COMPANIES",
    r"ROYALT", r"\bSTOCKS?\b", r"\bSECTOR\b", r"INDUSTR",
)


def famille_hors_actions(nom):
    """Detecte obligations / monetaire / matieres premieres / crypto / immobilier."""
    texte = normaliser(nom)
    bloc = charger_registre()["familles_hors_actions"]["motifs"]
    for famille, motifs in bloc.items():
        for m in motifs:
            if re.search(m, texte):
                if famille == "Matières premières" and any(re.search(a, texte) for a in MARQUEURS_ACTIONS_DU_SECTEUR):
                    return None          # actions de mines / producteurs : des actions, pas la matiere
                return famille
    return None


# Exposition DIRECTE a l'once d'or : ETC / ETF adosses a de l'or physique (iShares Physical Gold,
# Xetra-Gold, Amundi Physical Gold...). Pas un panier de matieres premieres, pas un produit a
# levier ou inverse (sa performance n'est pas celle de l'or), pas des actions de mines.
_OR = (r"\bGOLD\b", r"\bOR\b")
_PAS_OR_SEUL = (r"SILVER", r"\bARGENT\b", r"PLATIN", r"PALLAD", r"COMMODIT", r"MATIERES", r"PRECIOUS",
                r"METAUX", r"BASKET", r"PANIER", r"\bSHORT\b", r"\bINVERSE\b", r"\bBEAR\b", r"LEVERAG", r"\bLEVIER\b",
                r"\b[2-9]X\b", r"\bX[2-9]\b", r"-[1-9]X\b", r"DAILY")


def est_or_physique(nom):
    """Vrai si la ligne (deja reconnue « Matieres premieres ») est une exposition directe a l'or."""
    if famille_hors_actions(nom or "") != "Matières premières":
        return False
    texte = _normaliser_or(nom)
    vehicule = est_vehicule_cote(nom or "") or re.search(r"PHYSI|BULLION|XETRA GOLD|\bETC\b|\bETF\b|\bETP\b", texte)
    return bool(vehicule) and any(re.search(m, texte) for m in _OR) and not any(re.search(m, texte) for m in _PAS_OR_SEUL)


def _normaliser_or(nom):
    import unicodedata
    t = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[-_/]", " ", t.upper())


def est_matiere_premiere(genre, nom):
    """
    Vrai si la ligne DETIENT une matiere premiere (ETC sur l'or, l'argent, le petrole...) :
    nom de matiere premiere ET vehicule cote (ETC, ETF, tracker...), sans marqueur d'actions
    du secteur. Barrick Gold (une societe) ou un ETF Gold Miners restent des actions.
    """
    genre = (genre or "").upper()
    if genre not in ("ETF", "MUTUALFUND", "EQUITY"):
        return False
    if famille_hors_actions(nom or "") != "Matières premières":
        return False
    return genre != "EQUITY" or est_vehicule_cote(nom or "")


# ---------------------------------------------------------------------------
# Moteur de reconnaissance
# ---------------------------------------------------------------------------

# Motifs qui distinguent une variante ESG/SRI de son indice parent.
# Ils servent de veto en temps normal, mais sont ignores lors du repli.
FILTRES_ESG = ("ESG", "SRI", "SCREENED", "PARIS", "TRANSITION", "CLIMATE",
               "CLIMAT", "NET ?ZERO", "SOCIALLY", "SUSTAINAB", "LEADERS")


def _est_exclusion_esg(motif):
    return any(mot in motif.upper() for mot in FILTRES_ESG)


def _scorer(registre, nom_propre, ignorer_esg=False):
    """
    Confronte le nom nettoye a tous les indices du registre.

    Retourne une liste de (score, entree_indice, motifs_touches).
    `ignorer_esg=True` desactive les vetos lies aux filtres ESG/SRI :
    c'est le mode de repli, utilise seulement si rien ne correspond.
    """
    resultats = []
    for idx in registre["indices"]:
        veto = False
        for ex in idx.get("exclusions", []):
            if ignorer_esg and _est_exclusion_esg(ex):
                continue
            if re.search(ex, nom_propre):
                veto = True
                break
        if veto:
            continue

        score = 0
        touches = []
        for motif, poids in idx.get("motifs", []):
            if re.search(motif, nom_propre):
                score += poids
                touches.append(motif)
        if score <= 0:
            continue

        # Bonus de specificite : plusieurs motifs touches = rattachement plus sur.
        score += min(len(touches) - 1, 3)

        # Bonus "nom entierement explique" : si, une fois les motifs reconnus
        # retires, il ne reste plus rien du nom, c'est que l'indice couvre tout
        # le libelle (ex. "S&P 500" -> ""). C'est le signal le plus fiable.
        residu = nom_propre
        for m in touches:
            residu = re.sub(m, " ", residu)
        residu = re.sub(r"[^A-Z0-9]+", "", residu)
        if len(residu) <= 2:
            score += 4

        resultats.append((score, idx, touches))
    return resultats



def identifier(nom, ticker=None):
    """
    Identifie l'indice suivi.

    Retourne un dictionnaire :
      indice        : entree du registre, ou None
      score         : score du meilleur candidat
      confiance     : "Certaine" / "Bonne" / "Moyenne" / "Aucune"
      origine       : d'ou vient la reponse (manuelle, nom, hors-actions)
      nom_nettoye   : ce qui a servi a la reconnaissance
      attributs     : swap/acc/pea/couvert/levier detectes
      candidats     : les 3 meilleurs, pour affichage et diagnostic
    """
    registre = charger_registre()
    nom_propre, attributs = nettoyer_nom(nom)

    base = {
        "indice": None, "score": 0, "confiance": "Aucune",
        "origine": "nom", "nom_nettoye": nom_propre,
        "attributs": attributs, "candidats": [],
        "classe": None,
    }

    # 1) Correction manuelle : elle prime toujours
    if ticker:
        forcee = correspondances_manuelles().get(ticker.upper())
        if forcee:
            for idx in registre["indices"]:
                if idx["id"] == forcee:
                    base.update({"indice": idx, "score": 999,
                                 "confiance": "Certaine", "origine": "manuelle"})
                    return base

    # 1 bis) L'utilisateur a saisi l'indice lui-meme (^GSPC, ^FCHI...).
    # Aucune analyse de nom n'est necessaire : le code suffit et ne ment pas.
    direct = indice_par_ticker(ticker)
    if direct:
        base.update({"indice": direct, "score": 999,
                     "confiance": "Certaine", "origine": "ticker-indice"})
        return base

    # 2) Hors actions : pas de transparence possible
    classe = famille_hors_actions(nom)
    if classe:
        base["classe"] = classe
        base["origine"] = "hors-actions"
        return base

    # 3) Score sur le registre
    resultats = _scorer(registre, nom_propre, ignorer_esg=False)

    # 3 bis) Repli sur l'indice parent.
    # Beaucoup d'ETF sont des variantes ESG/SRI d'un grand indice
    # ("MSCI Emerging Markets ESG Transition"). Le registre les ecarte a juste
    # titre du parent, car leur composition differe reellement. Mais si AUCUN
    # indice ne correspond, mieux vaut rattacher au parent en le signalant
    # clairement que de ne rien afficher du tout : ces variantes conservent
    # une repartition sectorielle et geographique proche de leur indice mere.
    approximation = False
    if not resultats:
        resultats = _scorer(registre, nom_propre, ignorer_esg=True)
        approximation = bool(resultats)
    base["approximation"] = approximation

    resultats.sort(key=lambda x: -x[0])
    base["candidats"] = [
        {"id": r[1]["id"], "nom": r[1]["nom"], "score": r[0]} for r in resultats[:3]
    ]

    if not resultats:
        return base

    meilleur_score, meilleur, _ = resultats[0]

    # Indice reconnu avec certitude, mais dont la composition n'est connue
    # que par approximation (champ "approximation" du registre, ex. STOXX 600
    # approche par le MSCI Europe) : on ne doit pas afficher « Certaine ».
    if meilleur.get("approximation"):
        approximation = True
        base["approximation"] = True
    ecart = meilleur_score - (resultats[1][0] if len(resultats) > 1 else 0)

    if approximation:
        confiance = "Approchante"
    elif meilleur_score >= 12 and ecart >= 3:
        confiance = "Certaine"
    elif meilleur_score >= 10:
        confiance = "Bonne"
    elif meilleur_score >= 6:
        confiance = "Moyenne"
    else:
        confiance = "Faible"

    base.update({"indice": meilleur, "score": meilleur_score, "confiance": confiance})
    return base



def indice_par_ticker(ticker):
    """
    Retrouve un indice a partir du code Yahoo qui le designe directement
    (^GSPC, ^FCHI, ^GDAXI...). Sert quand l'utilisateur saisit l'indice
    lui-meme plutot qu'un ETF qui le replique.
    """
    if not ticker:
        return None
    code = ticker.strip().upper()
    for idx in charger_registre()["indices"]:
        for t in idx.get("tickers_indice", []):
            if t.upper() == code:
                return idx
    return None


def indice_par_id(id_indice):
    for idx in charger_registre()["indices"]:
        if idx["id"] == id_indice:
            return idx
    return None


def liste_indices():
    """Pour le menu deroulant de correction manuelle dans l'interface."""
    return [
        {"id": i["id"], "nom": i["nom"], "famille": i["famille"],
         "region": i.get("region"), "composants": i.get("composants")}
        for i in charger_registre()["indices"]
    ]
