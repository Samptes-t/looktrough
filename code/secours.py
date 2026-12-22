# -*- coding: utf-8 -*-
"""
secours.py — Sources INDEPENDANTES de Yahoo, gratuites et sans cle.

  * BCE (Banque centrale europeenne) : taux de change officiels de l'euro, publies chaque
    jour ouvre vers 16 h ; historique des 90 derniers jours ;
  * Kraken (plateforme d'echange) : cours des crypto-actifs en euros et en dollars.

Deux usages :
  1. controler Yahoo a chaque affichage : un taux ou un cours crypto qui s'ecarte trop de
     la source independante est ecarte (voir SEUIL_*), signale et remplace ;
  2. le remplacer quand il ne repond plus.

Les actions et les ETF n'ont pas d'equivalent gratuit sans inscription : voir
controle_cours.py (Alpha Vantage, EODHD, avec la cle de chaque utilisateur).

Verifie le 22/12/2026 : Kraken et Yahoo different en moyenne de 0,05 % (0,47 % au plus) sur
le bitcoin ; BCE et Yahoo de 0,2 % (la BCE fixe son taux a 14 h 15, Yahoo plus tard).
"""

import re
import time
import urllib.parse

import reseau

URL_BCE = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
URL_KRAKEN = "https://api.kraken.com/0/public/Ticker?pair="
URL_KRAKEN_JOURS = "https://api.kraken.com/0/public/OHLC?interval=1440&pair="

SEUIL_CHANGE_PCT = 3.0         # aucune grande devise ne s'ecarte autant du taux officiel en un jour
SEUIL_CRYPTO_PCT = 4.0         # deux plateformes, au meme instant
AGE_MAX_BCE = 6                # jours : week-end prolonge compris
TTL_BCE = 3 * 3600
TTL_KRAKEN = 60
DELAI_ECHEC = 600              # source muette : pas de nouvel essai avant 10 min

ACTIF = True                   # les tests le coupent : aucun acces reseau
_echecs = {}


def _protege(cle, lire):
    """Une source de secours en panne ne doit ni ralentir ni casser l'affichage."""
    if not ACTIF or time.time() - _echecs.get(cle, 0) < DELAI_ECHEC:
        return None
    try:
        return lire()
    except Exception:
        _echecs[cle] = time.time()
        return None


# --- Changes : BCE ----------------------------------------------------------

def lire_bce(xml):
    """{date: {devise: unites de la devise pour 1 euro}}, tel que publie."""
    sortie = {}
    for jour, bloc in re.findall(r"<Cube time=['\"](\d{4}-\d\d-\d\d)['\"]>(.*?)</Cube>\s*(?=<Cube time|</Cube>)", xml, re.S):
        taux = {d: float(t) for d, t in re.findall(r"currency=['\"]([A-Z]{3})['\"] rate=['\"]([\d.]+)['\"]", bloc)}
        if taux:
            sortie[jour] = taux
    return sortie


def changes_bce():
    """Taux des 90 derniers jours (lire_bce), 3 h en cache ; {} si injoignable et jamais lu."""
    connu = reseau.lire_cache("secours:bce", TTL_BCE)
    if connu:
        return connu

    def lire():
        lu = lire_bce(reseau.telecharger(URL_BCE, delai=10, tentatives=1))
        if not lu:
            raise reseau.ErreurReseau("Réponse de la BCE illisible.")
        reseau.ecrire_cache("secours:bce", lu)
        return lu
    return _protege("bce", lire) or (ACTIF and reseau.lire_cache_perime("secours:bce")[0]) or {}


def taux_bce(depuis, vers="EUR", maintenant=None):
    """{"taux": 1 `depuis` en `vers`, "date"} au dernier taux officiel, ou None (devise absente, trop ancien)."""
    if not depuis or not vers or depuis == vers:
        return None
    tous = changes_bce()
    if not tous:
        return None
    jour = max(tous)
    age = (maintenant or time.time()) - time.mktime(time.strptime(jour, "%Y-%m-%d"))
    table = dict(tous[jour], EUR=1.0)
    if age > (AGE_MAX_BCE + 1) * 86400 or not table.get(depuis) or not table.get(vers):
        return None
    return {"taux": table[vers] / table[depuis], "date": jour}


def confronter_change(depuis, vers, taux):
    """
    Taux de Yahoo confronte au taux officiel : (taux a utiliser, date BCE si remplace, ecart %).
    Sans taux de la BCE, celui de Yahoo est rendu tel quel.
    """
    b = taux_bce(depuis, vers)
    if not b:
        return taux, None, None
    if not taux:
        return b["taux"], b["date"], None
    ecart = (taux / b["taux"] - 1.0) * 100.0
    return (b["taux"], b["date"], ecart) if abs(ecart) > SEUIL_CHANGE_PCT else (taux, None, ecart)


# --- Crypto-actifs : Kraken ---------------------------------------------------

def paire_kraken(ticker):
    """BTC-EUR (Yahoo) -> XBTEUR (Kraken) ; None si ce n'est pas une crypto en euros ou en dollars."""
    m = re.fullmatch(r"([A-Z0-9]{2,10})-(EUR|USD)", (ticker or "").upper())
    return {"BTC": "XBT", "DOGE": "XDG"}.get(m.group(1), m.group(1)) + m.group(2) if m else None


def _kraken(url, paire):
    d = reseau.telecharger_json(url + urllib.parse.quote(paire), delai=8, tentatives=1)
    if d.get("error"):
        if "Unknown asset pair" in " ".join(d["error"]):
            return None
        raise reseau.ErreurReseau("Kraken : %s" % "; ".join(d["error"]))
    return next((v for k, v in (d.get("result") or {}).items() if k != "last"), None)


def cours_kraken(ticker, fraicheur=TTL_KRAKEN):
    """Dernier cours echange sur Kraken, ou None (crypto absente, source muette)."""
    paire = paire_kraken(ticker)
    if not paire or not ACTIF:
        return None
    connu = reseau.lire_cache("secours:kraken:" + paire, fraicheur)
    if connu:
        return connu.get("prix")

    def lire():
        r = _kraken(URL_KRAKEN, paire)
        prix = float(r["c"][0]) if r else None
        # Crypto absente de Kraken : retenu aussi, pour ne pas redemander
        reseau.ecrire_cache("secours:kraken:" + paire, {"prix": prix})
        return prix
    return _protege("kraken:" + paire, lire)


def clotures_kraken(ticker, depuis):
    """{date: cloture a minuit UTC, comme Yahoo} des journees finies depuis `depuis` ; {} si crypto absente."""
    paire = paire_kraken(ticker)
    r = _kraken(URL_KRAKEN_JOURS, paire) if paire else None
    aujourd_hui = time.strftime("%Y-%m-%d", time.gmtime())
    jours = {time.strftime("%Y-%m-%d", time.gmtime(b[0])): float(b[4]) for b in r or []}
    return {j: p for j, p in jours.items() if depuis <= j < aujourd_hui}
