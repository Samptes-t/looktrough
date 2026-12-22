# -*- coding: utf-8 -*-
"""
controle_cours.py — Seconde source de cours : EODHD (eodhd.com), pour verifier Yahoo.

Chaque utilisateur cree SA cle gratuite (inscription par e-mail, 1 minute) et la
colle dans Patrimoine → Contrôles et sauvegardes → Données et sauvegardes. Elle est gardee dans
chemins.FICHIER_CLES, hors de la base : jamais dans une sauvegarde, un export,
l'instantane mobile ni un zip partage. Quand le logiciel est donne a quelqu'un,
il cree sa propre cle : rien a configurer d'autre.

Offre gratuite d'EODHD : 20 appels par jour, cours de cloture de l'annee ecoulee.
Un appel = un titre. Le controle porte donc sur les plus grosses lignes d'abord
(PLAFOND_APPELS par jour), et chaque resultat est garde 20 h.

Comparaison : la derniere cloture commune aux deux sources (meme date), en
devise de cotation. Ecart > SEUIL_ECART_PCT : signale. Un rapport proche de 100
(pence contre livres) est reconnu et corrige, et dit.
"""

import datetime
import json
import os
import re
import urllib.parse

import chemins
import marche
import reseau

URL = "https://eodhd.com/api/eod/%s?%s"
PLAFOND_APPELS = 20
SEUIL_ECART_PCT = 0.3
TTL_RESULTAT = 20 * 3600

# Suffixe Yahoo -> code de place EODHD
PLACES = {"PA": "PA", "AS": "AS", "BR": "BR", "LS": "LS", "MI": "MI", "MC": "MC", "DE": "XETRA",
          "F": "F", "L": "LSE", "IL": "IL", "SW": "SW", "VI": "VI", "ST": "ST", "CO": "CO",
          "HE": "HE", "OL": "OL", "TO": "TO", "IR": "IR"}


# --- Cle -------------------------------------------------------------------

def lire_cle():
    try:
        with open(chemins.FICHIER_CLES, encoding="utf-8") as f:
            return (json.load(f) or {}).get("eodhd") or None
    except (OSError, ValueError):
        return None


def enregistrer_cle(cle):
    cle = (cle or "").strip()
    if cle and not re.fullmatch(r"[A-Za-z0-9.]{6,80}", cle):
        raise ValueError("Clé EODHD invalide : lettres, chiffres et points seulement.")
    try:
        with open(chemins.FICHIER_CLES, encoding="utf-8") as f:
            cles = json.load(f) or {}
    except (OSError, ValueError):
        cles = {}
    if cle:
        cles["eodhd"] = cle
    else:
        cles.pop("eodhd", None)
    os.makedirs(os.path.dirname(chemins.FICHIER_CLES), exist_ok=True)
    with open(chemins.FICHIER_CLES, "w", encoding="utf-8") as f:
        json.dump(cles, f)
    return bool(cle)


def etat():
    cle = lire_cle()
    return {"cle_enregistree": bool(cle), "cle_masquee": (cle[:3] + "…" + cle[-2:]) if cle and len(cle) > 6 else None,
            "appels_aujourdhui": _appels_du_jour(), "plafond": PLAFOND_APPELS,
            "dernier": reseau.lire_cache("controle:dernier", 7 * 86400)}


# --- Symboles --------------------------------------------------------------

def symbole_eodhd(ticker, genre=None):
    """Ticker Yahoo -> symbole EODHD ; None si la place n'est pas connue."""
    t = (ticker or "").strip().upper()
    if not t:
        return None
    if (genre or "").upper() == "CRYPTOCURRENCY" or re.fullmatch(r"[A-Z0-9]+-(EUR|USD)", t):
        return t + ".CC"
    if "." in t:
        racine, place = t.rsplit(".", 1)
        return racine + "." + PLACES[place] if place in PLACES else None
    if re.fullmatch(r"[A-Z][A-Z0-9-]{0,9}", t):
        return t.replace("-", ".") + ".US"     # BRK-B (Yahoo) -> BRK.B.US
    return None


# --- Appels ----------------------------------------------------------------

def _aujourdhui():
    return datetime.date.today().isoformat()


def _appels_du_jour():
    return reseau.lire_cache("controle:appels:" + _aujourdhui(), 86400) or 0


def _compter_appel():
    reseau.ecrire_cache("controle:appels:" + _aujourdhui(), _appels_du_jour() + 1)


def clotures_eodhd(symbole, cle, depuis):
    """{date: cloture} ; leve reseau.ErreurReseau (le message ne contient jamais la cle)."""
    url = URL % (urllib.parse.quote(symbole), urllib.parse.urlencode({"api_token": cle, "fmt": "json", "from": depuis}))
    donnees = reseau.telecharger_json(url, tentatives=1)
    if not isinstance(donnees, list):
        raise reseau.ErreurReseau("Réponse inattendue d'EODHD pour %s" % symbole)
    return {r["date"]: r["close"] for r in donnees if r.get("date") and r.get("close") is not None}


def _clotures_yahoo(ticker):
    h = marche.historique(ticker, "1y", ajuste=False)
    return dict(zip(h.get("dates") or [], h.get("prix") or []))


def comparer(yahoo, eodhd):
    """Derniere date commune : (date, cours Yahoo, cours EODHD corrige, ecart %, note)."""
    communes = sorted(set(yahoo) & set(eodhd))
    if not communes:
        return None
    d = communes[-1]
    y, e = yahoo[d], eodhd[d]
    if not y or not e:
        return None
    note, rapport = None, y / e
    if 80 < rapport < 125:                  # Yahoo en pence, EODHD en livres
        e, note = e * 100.0, "EODHD en livres, ramené en pence"
    elif 0.008 < rapport < 0.0125:          # Yahoo en livres, EODHD en pence
        e, note = e / 100.0, "EODHD en pence, ramené en livres"
    return d, y, e, (y - e) / e * 100.0, note


def controler(lignes, cle=None, plafond=None, lire_eodhd=None, lire_yahoo=None):
    """
    Controle les lignes detenues (tableau de bord), les plus grosses d'abord.
    Retourne {"lignes": [...], "appels": n, "date": ...}. Statuts : ok, ecart,
    inconnu (titre absent d'EODHD ou place non couverte), quota, erreur.
    """
    cle = cle or lire_cle()
    if not cle:
        raise ValueError("Aucune clé EODHD enregistrée.")
    lire_eodhd = lire_eodhd or (lambda s, depuis: clotures_eodhd(s, cle, depuis))
    lire_yahoo = lire_yahoo or _clotures_yahoo
    plafond = PLAFOND_APPELS if plafond is None else plafond
    depuis = (datetime.date.today() - datetime.timedelta(days=12)).isoformat()
    vues, sortie, appels, quota = set(), [], 0, False
    for l in sorted((l for l in lignes if not l.get("est_especes") and l.get("ticker")),
                    key=lambda l: -(l.get("valeur") or 0.0)):
        if l["ticker"] in vues:
            continue
        vues.add(l["ticker"])
        r = {"ticker": l["ticker"], "nom": l.get("nom"), "symbole": symbole_eodhd(l["ticker"], l.get("type")),
             "valeur": l.get("valeur")}
        sortie.append(r)
        if not r["symbole"]:
            r.update(statut="inconnu", message="Place de cotation non reconnue pour EODHD.")
            continue
        cache = reseau.lire_cache("controle:eodhd:" + r["symbole"], TTL_RESULTAT)
        if cache is None:
            if quota or _appels_du_jour() >= plafond:
                r.update(statut="quota", message="Quota du jour atteint : contrôlé demain.")
                continue
            try:
                appels += 1
                _compter_appel()
                cache = lire_eodhd(r["symbole"], depuis)
                reseau.ecrire_cache("controle:eodhd:" + r["symbole"], cache)
            except reseau.ErreurReseau as e:
                texte = str(e)
                if "402" in texte or "429" in texte:
                    quota = True
                    r.update(statut="quota", message="Quota EODHD atteint (offre gratuite : 20 appels par jour).")
                elif "404" in texte:
                    r.update(statut="inconnu", message="EODHD ne connaît pas %s." % r["symbole"])
                elif "401" in texte or "403" in texte:
                    r.update(statut="erreur", message="Clé refusée par EODHD (ou titre hors de l'offre gratuite).")
                else:
                    r.update(statut="erreur", message=texte)
                continue
        if not cache:
            r.update(statut="inconnu", message="Aucun cours EODHD sur les 12 derniers jours.")
            continue
        try:
            c = comparer(lire_yahoo(l["ticker"]), cache)
        except Exception as e:
            r.update(statut="erreur", message="Yahoo : %s" % e)
            continue
        if not c:
            r.update(statut="inconnu", message="Aucune séance commune aux deux sources.")
            continue
        d, y, e, ecart, note = c
        r.update(date=d, yahoo=y, eodhd=e, ecart_pct=ecart, note=note,
                 statut="ok" if abs(ecart) <= SEUIL_ECART_PCT else "ecart")
    resultat = {"lignes": sortie, "appels": appels, "date": datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
                "seuil_pct": SEUIL_ECART_PCT, "appels_aujourdhui": _appels_du_jour(), "plafond": plafond}
    reseau.ecrire_cache("controle:dernier", resultat)
    return resultat
