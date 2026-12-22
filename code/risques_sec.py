# -*- coding: utf-8 -*-
"""
risques_sec.py — Facteurs de risque réels, tirés des rapports annuels.

Le problème
-----------
Les risques qualitatifs générés par des règles internes (« replication
synthétique », « frais élevés ») décrivent l'emballage du produit, pas
l'entreprise. Ils ne disent rien de ce qui peut réellement faire chuter
une société : dépendance à un fournisseur, litige, concentration client,
obsolescence technologique.

La solution
-----------
Ces risques existent déjà, écrits par les entreprises elles-mêmes. Toute
société cotée aux États-Unis doit publier chaque année, dans la section
**Item 1A « Risk Factors »** de son rapport annuel (formulaire 10-K), la
liste des risques qu'elle juge significatifs. Les sociétés étrangères
cotées aux États-Unis font de même dans leur formulaire 20-F.

Ces documents sont publics, gratuits, et accessibles par l'API d'EDGAR,
le registre de la SEC. On y va donc les chercher directement.

Méthode d'extraction
--------------------
1. `ticker → CIK` via le fichier officiel des sociétés déclarantes.
2. `CIK → dernier 10-K (ou 20-F)` via l'API des dépôts.
3. Dans le document, on repère les **passages en gras** : dans un 10-K, les
   intitulés de risque sont systématiquement mis en gras, le corps du texte
   ne l'est pas. On ne garde que ceux situés entre le titre « Item 1A » et
   le titre « Item 1B », eux-mêmes en gras — ce qui délimite la section
   sans avoir à interpréter la mise en page.

Limites assumées
----------------
- **Sociétés américaines uniquement** (plus les étrangères cotées aux
  États-Unis via un 20-F). LVMH ou TotalEnergies déposent auprès de l'AMF,
  qui n'offre pas d'équivalent gratuit et structuré.
- Le texte est **en anglais**, reproduit tel quel. Le traduire
  automatiquement reviendrait à réécrire un document officiel : on préfère
  citer la source exacte, avec le lien vers le document.
- Un rapport annuel a jusqu'à douze mois d'ancienneté. La date de dépôt
  est toujours affichée.
"""

import re
import threading
import time

import reseau

# La SEC demande que les programmes s'identifient dans l'en-tête User-Agent.
ENTETES_SEC = {
    "User-Agent": "Looktrough/1.1 (logiciel personnel d analyse de portefeuille)",
    "Accept-Encoding": "gzip, deflate",
    "Host": "www.sec.gov",
}

URL_SOCIETES = "https://www.sec.gov/files/company_tickers.json"
URL_DEPOTS = "https://data.sec.gov/submissions/CIK%010d.json"
URL_DOCUMENT = "https://www.sec.gov/Archives/edgar/data/%d/%s/%s"

TTL_SOCIETES = 60 * 60 * 24 * 7    # la liste des sociétés bouge peu
TTL_RISQUES = 60 * 60 * 24 * 30    # un rapport annuel ne change pas

FORMULAIRES = ("10-K", "20-F")

_derniere_requete = [0.0]
_ECART_MINIMAL = 0.12   # la SEC tolère 10 requêtes/seconde ; on reste loin dessous


def _attendre():
    ecart = time.time() - _derniere_requete[0]
    if ecart < _ECART_MINIMAL:
        time.sleep(_ECART_MINIMAL - ecart)
    _derniere_requete[0] = time.time()


def _entetes(hote="www.sec.gov"):
    e = dict(ENTETES_SEC)
    e["Host"] = hote
    return e


# ---------------------------------------------------------------------------
# Nettoyage HTML
# ---------------------------------------------------------------------------

ENTITES = {
    "&#8217;": "'", "&#8216;": "'", "&#8220;": '"', "&#8221;": '"',
    "&#8211;": "-", "&#8212;": "—", "&#160;": " ", "&nbsp;": " ",
    "&amp;": "&", "&#39;": "'", "&quot;": '"', "&lt;": "<", "&gt;": ">",
    "&#8226;": "•", "&rsquo;": "'", "&ldquo;": '"', "&rdquo;": '"',
}


def _texte(fragment):
    t = re.sub(r"(?s)<[^>]+>", " ", fragment or "")
    for a, b in ENTITES.items():
        t = t.replace(a, b)
    t = re.sub(r"&#\d+;", " ", t)
    return re.sub(r"\s+", " ", t).strip()


# Passages en gras : balises <b>/<strong>, ou styles font-weight bold/600/700.
MOTIF_GRAS = re.compile(
    r'(?is)<(?:b|strong)\b[^>]*>(.*?)</(?:b|strong)>'
    r'|<span[^>]*style="[^"]*font-weight\s*:\s*(?:bold|600|700|800)[^"]*"[^>]*>(.*?)</span>'
)


# ---------------------------------------------------------------------------
# Correspondance ticker -> CIK
# ---------------------------------------------------------------------------

_verrou_table = threading.Lock()


def _table_societes():
    """
    Liste officielle ticker -> CIK. Verrouillee : plusieurs fils la
    demandent en meme temps au debut d'une analyse, et chacun la
    telechargeait (4 x 4 Mo mesures, ~18 s perdues).
    """
    table = reseau.lire_cache("sec:societes", TTL_SOCIETES)
    if table is not None:
        return table
    with _verrou_table:
        table = reseau.lire_cache("sec:societes", TTL_SOCIETES)
        if table is not None:
            return table
        return _telecharger_table()


def _telecharger_table():
    _attendre()
    brut = reseau.telecharger_json(URL_SOCIETES, entetes=_entetes(), delai=45)
    table = {}
    for entree in brut.values():
        code = str(entree.get("ticker") or "").upper()
        if code:
            table[code] = {"cik": int(entree["cik_str"]), "nom": entree.get("title")}
    reseau.ecrire_cache("sec:societes", table)
    return table


def cik_pour_ticker(ticker):
    """
    Retrouve le numéro CIK d'une société.

    Les tickers européens (`MC.PA`, `TTE.PA`) n'existent pas chez la SEC :
    on ne tente donc rien pour eux. En revanche `ASML` ou `TSM`, cotés aux
    États-Unis, y figurent bien et déposent un 20-F.
    """
    if not ticker:
        return None
    code = ticker.strip().upper()
    if "." in code or code.startswith("^"):
        return None      # ticker non américain, ou indice
    try:
        return (_table_societes().get(code) or {}).get("cik")
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Dernier rapport annuel
# ---------------------------------------------------------------------------

def _dernier_rapport(cik):
    _attendre()
    donnees = reseau.telecharger_json(URL_DEPOTS % cik,
                                      entetes=_entetes("data.sec.gov"), delai=45)
    recents = (donnees.get("filings") or {}).get("recent") or {}
    formes = recents.get("form") or []
    for i, forme in enumerate(formes):
        if forme in FORMULAIRES:
            return {
                "forme": forme,
                "date": recents["filingDate"][i],
                "accession": recents["accessionNumber"][i].replace("-", ""),
                "document": recents["primaryDocument"][i],
                "societe": donnees.get("name"),
            }
    return None


# ---------------------------------------------------------------------------
# Extraction des facteurs de risque
# ---------------------------------------------------------------------------

def _extraire(html):
    """Retourne (categories, risques) à partir du HTML du rapport annuel."""
    gras = []
    for m in MOTIF_GRAS.finditer(html):
        t = _texte(m.group(1) or m.group(2) or "")
        if t:
            gras.append((m.start(), t))
    if not gras:
        return [], []

    # Bornes de la section : les titres « Item 1A » et « Item 1B » sont
    # eux-mêmes en gras. Pour un 20-F, la section équivalente est « Item 3.D ».
    def _debut(t):
        b = t.lower()
        return (re.match(r"item\s*1a\b", b) or b.startswith("risk factors")
                or re.match(r"item\s*3\.?\s*d\b", b))

    def _fin(t):
        b = t.lower()
        return (re.match(r"item\s*1b\b", b) or "unresolved staff" in b
                or re.match(r"item\s*2\b", b) or re.match(r"item\s*4\b", b))

    debuts = [p for p, t in gras if _debut(t)]
    if not debuts:
        return [], []

    # Le titre « Risk Factors » apparait aussi dans le sommaire et dans les
    # renvois internes. Plutot que de parier sur une occurrence, on essaie
    # chaque candidat en partant de la fin et on garde le premier qui donne
    # une section exploitable. Cela absorbe les mises en page inhabituelles,
    # notamment celles des formulaires 20-F.
    meilleur = ([], [])
    for depart in reversed(debuts):
        fins = [p for p, t in gras if _fin(t) and p > depart]
        arrivee = fins[0] if fins else len(html)
        dedans = [t for p, t in gras if depart < p < arrivee]
        resultat = _trier_intitules(dedans)
        if len(resultat[1]) > len(meilleur[1]):
            meilleur = resultat
        if len(resultat[1]) >= 5:
            break
    return meilleur


def _trier_intitules(dedans):
    """Separe les titres de categorie des intitules de risque proprement dits."""
    categories, risques, vus = [], [], set()
    for t in dedans:
        if t in vus:
            continue
        vus.add(t)
        n = len(t)
        if n < 12 or n > 400:
            continue
        if re.match(r"(?i)^(item|part|table of contents|page)\b", t):
            continue
        # Un intitulé de risque est une phrase ; une catégorie est un titre court.
        if n <= 60 and not t.endswith("."):
            categories.append(t)
        elif n > 40:
            risques.append(t)
    return categories, risques


def facteurs_risque(ticker):
    """
    Facteurs de risque publiés par la société dans son dernier rapport annuel.

    Retourne toujours un dictionnaire, même en cas d'échec : le champ
    `disponible` dit si l'information a pu être obtenue, et `motif`
    explique pourquoi quand ce n'est pas le cas.
    """
    cle = "sec:risques:%s" % (ticker or "").upper()
    cache = reseau.lire_cache(cle, TTL_RISQUES)
    if cache is not None:
        return cache

    vide = {"disponible": False, "ticker": ticker, "risques": [],
            "categories": [], "motif": None}

    cik = cik_pour_ticker(ticker)
    if not cik:
        vide["motif"] = (
            "Société non déclarante auprès de la SEC. Les facteurs de risque "
            "officiels ne sont disponibles que pour les sociétés cotées aux "
            "États-Unis, qui publient une section « Risk Factors » dans leur "
            "rapport annuel. Les sociétés européennes déposent auprès de "
            "leur régulateur national, sans équivalent gratuit et structuré.")
        return vide

    try:
        rapport = _dernier_rapport(cik)
        if not rapport:
            vide["motif"] = "Aucun rapport annuel (10-K ou 20-F) trouvé pour cette société."
            return vide

        url = URL_DOCUMENT % (cik, rapport["accession"], rapport["document"])
        _attendre()
        html = reseau.telecharger(url, entetes=_entetes(), delai=90)
        categories, risques = _extraire(html)

        if not risques:
            vide["motif"] = ("Section « Risk Factors » introuvable dans le %s "
                             "du %s (mise en page inhabituelle)."
                             % (rapport["forme"], rapport["date"]))
            vide["lien"] = url
            # Resultat stable pour ce rapport : on le memorise comme un succes,
            # sinon le document (plusieurs Mo) serait retelecharge a chaque analyse.
            reseau.ecrire_cache(cle, vide)
            return vide

        resultat = {
            "disponible": True,
            "ticker": ticker,
            "societe": rapport.get("societe"),
            "formulaire": rapport["forme"],
            "date": rapport["date"],
            "lien": url,
            "categories": categories[:12],
            "risques": risques[:30],
            "nombre": len(risques),
            "motif": None,
        }
        reseau.ecrire_cache(cle, resultat)
        return resultat

    except Exception as e:
        vide["motif"] = "Accès à EDGAR impossible (%s)." % type(e).__name__
        return vide


# ---------------------------------------------------------------------------
# Historique long de resultats (donnees XBRL deposees a la SEC)
# ---------------------------------------------------------------------------

URL_CONCEPT = ("https://data.sec.gov/api/xbrl/companyconcept/"
               "CIK%010d/us-gaap/NetIncomeLoss.json")


URL_FAITS = "https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json"


def faits_xbrl(cik):
    """
    Tous les faits XBRL deposes par une societe (« companyfacts »), bruts.
    Plusieurs Mo : le module appelant met en cache le resultat normalise,
    pas ce fichier.
    """
    _attendre()
    return reseau.telecharger_json(URL_FAITS % cik, entetes=_entetes("data.sec.gov"), delai=90)


def benefices_annuels_sec(ticker):
    """
    Resultat net par exercice, tel que depose a la SEC.

    Les donnees XBRL remontent souvent sept a dix exercices, la ou Yahoo
    s'arrete a quatre. C'est ce qui permet de calculer une croissance
    annualisee sur cinq ans plutot que sur trois.

    Retourne [(annee, resultat), ...] trie, ou [] si indisponible.
    """
    cik = cik_pour_ticker(ticker)
    if not cik:
        return []

    cle = "sec:benefices:%s" % ticker.upper()
    cache = reseau.lire_cache(cle, TTL_RISQUES)
    if cache is not None:
        return cache

    try:
        _attendre()
        donnees = reseau.telecharger_json(URL_CONCEPT % cik,
                                          entetes=_entetes("data.sec.gov"), delai=45)
    except Exception:
        return []

    points = {}
    for u in (donnees.get("units") or {}).get("USD") or []:
        if u.get("form") not in ("10-K", "10-K/A"):
            continue
        debut, fin = u.get("start"), u.get("end")
        if not debut or not fin:
            continue
        # On ne garde que les exercices complets (environ douze mois)
        mois = ((int(fin[:4]) * 12 + int(fin[5:7]))
                - (int(debut[:4]) * 12 + int(debut[5:7])))
        if mois < 11 or mois > 13:
            continue
        points[fin[:4]] = u["val"]

    sortie = sorted(points.items())
    if sortie:
        reseau.ecrire_cache(cle, sortie)
    return sortie
