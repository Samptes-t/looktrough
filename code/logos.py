# -*- coding: utf-8 -*-
"""
logos.py — Logo d'une societe (ou d'un emetteur d'ETF), pour les listes et les fiches.

Sources, gratuites, sans cle ni compte (verifiees le 11/12/2026) :
  1. Parqet (https://assets.parqet.com/logos/isin/<ISIN> puis /symbol/<TICKER>) : logos
     ACTUELS, carres et faits pour les petites icones (TotalEnergies, Renault, Capgemini
     a jour), tickers au format Yahoo (MC.PA, 7203.T, IWDA.AS) ; crypto par son code (BTC).
  2. Financial Modeling Prep (/image-stock/<TICKER>.png), en dernier recours : couverture
     large mais logos parfois anciens (Total, Renault…) ou mal cadres (Amazon, Visa).
  Crypto-actifs (BTC-EUR…) : CoinGecko SEULEMENT (api/v3/search, symbole exact, plus grande
     capitalisation). Parqet et FMP renvoyaient pour « BTC » le logo d'une SOCIETE au ticker
     BTC, pas celui du bitcoin.
  Banques et courtiers (enveloppes) : icone officielle de leur application sur l'App Store
     (itunes.apple.com/lookup, public, sans cle). Table COURTIERS : chaque identifiant a ete
     verifie (editeur de l'application = l'etablissement) le 11/12/2026.
Un ticker inconnu repond 404 : on n'affiche alors RIEN d'autre que le monogramme
habituel (jamais un logo approchant).

Le navigateur ne contacte jamais ce site : le serveur local telecharge une fois
(via reseau.py), garde l'image 30 jours sur disque (cache/logos), et retient
7 jours qu'un ticker n'a pas de logo.
"""

import os
import re
import time

import chemins
import reseau

URL_PARQET_ISIN = "https://assets.parqet.com/logos/isin/%s?format=png"
URL_PARQET = "https://assets.parqet.com/logos/symbol/%s?format=png"
URL = "https://financialmodelingprep.com/image-stock/%s.png"
URL_COINGECKO = "https://api.coingecko.com/api/v3/search?query=%s"
URL_APPSTORE = "https://itunes.apple.com/lookup?id=%s&country=fr"
SOUS_DOSSIER = "logos3"            # logos3 : cryptos par CoinGecko (logos2 avait un faux BTC)

# Banques et courtiers : cle -> (nom affiche, identifiant App Store, autres noms reconnus).
# Les cles des imports (import_courtiers.ADAPTATEURS) sont reprises telles quelles.
COURTIERS = {
    "trade_republic": ("Trade Republic", 1410703839, ("trade republic", "traderepublic")),
    "boursobank": ("BoursoBank", 425368900, ("boursobank", "boursorama", "bourso")),
    "revolut": ("Revolut", 932493382, ("revolut",)),
    "fortuneo": ("Fortuneo", 385730327, ("fortuneo",)),
    "degiro": ("DEGIRO", 1099174456, ("degiro",)),
    "interactive_brokers": ("Interactive Brokers", 454558592, ("interactive brokers", "ibkr")),
    "saxo": ("Saxo", 1437794926, ("saxo",)),
    "bourse_direct": ("Bourse Direct", 1575219995, ("bourse direct", "boursedirect")),
    "etoro": ("eToro", 674984916, ("etoro",)),
    "scalable": ("Scalable Capital", 1075561513, ("scalable",)),
    "xtb": ("XTB", 949905889, ("xtb",)),
    "binance": ("Binance", 1436799971, ("binance",)),
    "coinbase": ("Coinbase", 886427730, ("coinbase",)),
    "kraken": ("Kraken", 1481947260, ("kraken",)),
    "bitpanda": ("Bitpanda", 1449018960, ("bitpanda",)),
    "credit_agricole": ("Crédit Agricole", 376202925, ("credit agricole", "crédit agricole")),
    "bnp_paribas": ("BNP Paribas", 377884617, ("bnp",)),
    "hello_bank": ("Hello bank!", 649904321, ("hello bank", "hellobank")),
    "societe_generale": ("Société Générale", 376991016, ("societe generale", "société générale", "sg")),
    "lcl": ("LCL", 420923807, ("lcl",)),
    "banque_populaire": ("Banque Populaire", 408871253, ("banque populaire",)),
    "caisse_epargne": ("Caisse d'Épargne", 402753249, ("caisse d'epargne", "caisse d'épargne", "caisse epargne")),
    "banque_postale": ("La Banque Postale", 409362880, ("banque postale",)),
    "credit_mutuel": ("Crédit Mutuel", 1436153712, ("credit mutuel", "crédit mutuel")),
    "cic": ("CIC", 1436157872, ("cic",)),
    "linxea": ("Linxea", 6762137173, ("linxea",)),
    "yomoni": ("Yomoni", 1598600480, ("yomoni",)),
    "ramify": ("Ramify", 6578456194, ("ramify",)),
    "n26": ("N26", 956857223, ("n26",)),
    "monabanq": ("Monabanq", 1438530400, ("monabanq",)),
    "bforbank": ("BforBank", 1607839793, ("bforbank",)),
    "sumeria": ("Sumeria (Lydia)", 575913704, ("sumeria", "lydia")),
    "deblock": ("Deblock", 6479202981, ("deblock",)),
}
ENTETES = {"User-Agent": "Looktrough/2 (logiciel personnel d'analyse de portefeuille)", "Accept": "image/png,image/*"}
TTL_LOGO = 30 * 24 * 3600
TTL_ABSENT = 7 * 24 * 3600
TAILLE_MAX = 300 * 1024
_TICKER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-=^]{0,24}$")
_SIGNATURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF8", b"RIFF")


def dossier():
    d = os.path.join(chemins.DOSSIER_CACHE, SOUS_DOSSIER)
    os.makedirs(d, exist_ok=True)
    return d


def _nom_fichier(ticker):
    return re.sub(r"[^A-Za-z0-9.\-]", "_", ticker.upper())


def cle_courtier(texte):
    """Cle de COURTIERS pour un nom libre (« Trade Republic », « Bourso ») ou une source d'import."""
    t = (texte or "").strip().lower()
    if not t:
        return None
    if t in COURTIERS:
        return t
    for cle, (_, _, noms) in COURTIERS.items():
        if any(re.search(r"(^|[^a-z0-9])" + re.escape(n) + r"($|[^a-z0-9])", t) for n in noms):
            return cle
    return None


def noms_courtiers():
    """Noms proposes a la creation d'une enveloppe : ceux dont l'icone est connue."""
    return sorted((c[0] for c in COURTIERS.values()), key=str.casefold)


def nom_courtier(cle):
    return COURTIERS[cle][0] if cle in COURTIERS else None


def _candidats(ticker, isin=None):
    """
    Adresses a essayer, dans l'ordre : Parqet par ISIN, Parqet par ticker, FMP.
    Crypto : un seul candidat, CoinGecko (resolu par _adresse).
    """
    t = ticker.upper()
    crypto = re.fullmatch(r"([A-Z0-9]+)-(EUR|USD|GBP|CHF|USDT|USDC)", t)
    if crypto:
        return [("coingecko", crypto.group(1))]
    sortie = []
    if isin and re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin.upper()):
        sortie.append(URL_PARQET_ISIN % isin.upper())
    sortie.append(URL_PARQET % t)
    sortie.append(URL % t)
    return sortie


def _adresse(candidat, lire_json):
    """Adresse de l'image ; un candidat (source, code) demande d'abord une recherche JSON."""
    if isinstance(candidat, str):
        return candidat
    source, code = candidat
    if source == "coingecko":
        pieces = [c for c in (lire_json(URL_COINGECKO % code).get("coins") or [])
                  if str(c.get("symbol", "")).upper() == code and c.get("market_cap_rank") and c.get("large")]
        if not pieces:
            return None          # symbole inconnu : jamais un logo approchant
        return min(pieces, key=lambda c: c["market_cap_rank"])["large"]
    if source == "appstore":
        r = (lire_json(URL_APPSTORE % code).get("results") or [{}])[0]
        url = r.get("artworkUrl512") or r.get("artworkUrl100")
        return re.sub(r"/\d+x\d+bb\.(jpg|png)$", "/128x128bb.png", url) if url else None
    return None


def _image_valide(octets):
    return bool(octets) and len(octets) <= TAILLE_MAX and octets.startswith(_SIGNATURES)


def logo(ticker, telecharger=None, isin=None, lire_json=None):
    """Octets PNG/JPEG du logo, ou None (pas de logo connu, ou ticker invalide)."""
    ticker = (ticker or "").strip()
    if not _TICKER.match(ticker) or ticker.startswith("^"):
        return None                                  # indices (^GSPC) : pas de logo
    return _logo_en_cache(_nom_fichier(ticker), _candidats(ticker, isin), telecharger, lire_json)


def logo_courtier(cle, telecharger=None, lire_json=None):
    """Icone de l'application de la banque ou du courtier (cle de COURTIERS), ou None."""
    if cle not in COURTIERS:
        return None
    return _logo_en_cache("courtier_" + cle, [("appstore", COURTIERS[cle][1])], telecharger, lire_json)


def _logo_en_cache(nom, candidats, telecharger=None, lire_json=None):
    telecharger = telecharger or (lambda url: reseau.telecharger(url, entetes=ENTETES, delai=15, tentatives=2, brut=True))
    lire_json = lire_json or (lambda url: reseau.telecharger_json(url, entetes={"User-Agent": ENTETES["User-Agent"]}, delai=15, tentatives=2))
    base = os.path.join(dossier(), nom)
    fichier, absent = base + ".img", base + ".absent"
    maintenant = time.time()
    if os.path.exists(fichier) and maintenant - os.path.getmtime(fichier) < TTL_LOGO:
        with open(fichier, "rb") as f:
            return f.read()
    if os.path.exists(absent) and maintenant - os.path.getmtime(absent) < TTL_ABSENT:
        return None
    echec_reseau = False
    for candidat in candidats:
        try:
            adresse = _adresse(candidat, lire_json)
            if not adresse:
                continue
            octets = telecharger(adresse)
        except reseau.ErreurReseau as e:
            if " 404" not in str(e) and "Not Found" not in str(e):
                echec_reseau = True                 # hors ligne : on ne conclut pas a l'absence
            continue
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            echec_reseau = True                     # reponse de recherche inattendue : on reessaiera
            continue
        if _image_valide(octets):
            with open(fichier, "wb") as f:
                f.write(octets)
            if os.path.exists(absent):
                os.remove(absent)
            return octets
    if os.path.exists(fichier):                     # ancien logo plutot que rien (source muette)
        with open(fichier, "rb") as f:
            return f.read()
    if not echec_reseau:
        open(absent, "wb").close()
    return None


def type_mime(octets):
    if octets.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if octets.startswith(b"GIF8"):
        return "image/gif"
    if octets.startswith(b"RIFF"):
        return "image/webp"
    return "image/png"
