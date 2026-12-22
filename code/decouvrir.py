# -*- coding: utf-8 -*-
"""
decouvrir.py — Page « Discover » : plus fortes hausses et baisses du jour.

Quatre indices : S&P 500, CAC 40, Euro Stoxx 50, Nikkei 225. Pour chacun, les
5 plus fortes hausses et les 5 plus fortes baisses de la seance (variation du
cours depuis la cloture de la veille, en devise de cotation), parmi les membres
de l'indice, et la variation de l'indice lui-meme.

Membres (gratuits, sans compte, garde 7 jours, derniere liste connue si la
source se tait) :
  * S&P 500        : fichier officiel quotidien de l'ETF SPY (SSGA), via composition.py ;
  * CAC 40         : Wikipedia, via composition.py ;
  * Euro Stoxx 50  : Wikipedia, via composition.py ;
  * Nikkei 225     : page officielle des composants (indexes.nikkei.co.jp), codes a
                     4 caracteres -> cotation Yahoo « code.T » (verifie le 11/12/2026 :
                     225 membres, dont des codes alphanumeriques comme 285A).
Cours : Yahoo (lot_cotations, 1 min de cache), les ~800 titres des quatre indices demandes
ENSEMBLE (8 requetes en parallele) : 4 a 6 s auparavant, indice apres indice. Le dernier
classement calcule est garde (DERNIER) : la page l'affiche aussitot, date, puis le remplace. Rien n'est estime : un titre sans
variation lue, ou dont la cotation est un ancien cours (source muette), n'entre pas
dans le classement ; leur nombre est affiche.

Seul reseau.py touche Internet : ce module passe par lui.
"""

import html
import re
import time

import composition
import marche
import reseau

TTL_MEMBRES = 60 * 60 * 24 * 7
FRAICHEUR_COURS = 60
NOMBRE = 5
PARALLELES = 8
CLE_DERNIER = "decouvrir:dernier"

# (identifiant, libelle, cotation Yahoo de l'indice, source des membres)
INDICES = (
    ("SP500", "S&P 500", "^GSPC", "composition"),
    ("CAC40", "CAC 40", "^FCHI", "composition"),
    ("EUROSTOXX50", "Euro Stoxx 50", "^STOXX50E", "composition"),
    ("NIKKEI225", "Nikkei 225", "^N225", "nikkei"),
)
SOURCES = {
    "SP500": "Fichier officiel de composition de l'ETF SPY (State Street)",
    "CAC40": "Wikipedia (composition du CAC 40)",
    "EUROSTOXX50": "Wikipedia (composition de l'Euro Stoxx 50)",
    "NIKKEI225": "Nikkei Inc., liste officielle des 225 composants",
}
URL_NIKKEI = "https://indexes.nikkei.co.jp/en/nkave/index/component?idx=nk225"
ENTETES_NIKKEI = {"User-Agent": "Looktrough/2 (logiciel personnel d'analyse de portefeuille)"}
_LIGNE_NIKKEI = re.compile(r"<tr>\s*<td>([0-9][0-9A-Z]{3})</td>\s*<td>(.*?)</td>", re.S)


def lire_nikkei(page):
    """Page officielle -> [(ticker Yahoo, nom)] (codes a 4 caracteres, place de Tokyo)."""
    vus, sortie = set(), []
    for code, nom in _LIGNE_NIKKEI.findall(page):
        if code not in vus:
            vus.add(code)
            sortie.append((code + ".T", html.unescape(nom).strip()))
    return sortie


def _ticker_yahoo(ticker):
    """Fichier SSGA : BRK.B, BF.B -> BRK-B, BF-B (notation Yahoo des classes d'actions)."""
    return ticker.replace(".", "-") if re.fullmatch(r"[A-Z]+\.[A-Z]", ticker or "") else ticker


def membres(id_indice):
    """[(ticker Yahoo, nom)] des membres de l'indice, avec la date de la liste."""
    cle = "decouvrir:membres:%s" % id_indice
    cache = reseau.lire_cache(cle, TTL_MEMBRES)
    if cache is not None:
        return cache
    try:
        if id_indice == "NIKKEI225":
            liste = lire_nikkei(reseau.telecharger(URL_NIKKEI, entetes=ENTETES_NIKKEI, delai=30))
        else:
            c = composition.composition_indice(id_indice)
            liste = [(_ticker_yahoo(l["ticker"]), l.get("nom") or l["ticker"])
                     for l in (c.get("lignes") or []) if l.get("ticker")]
        if len(liste) < 20:
            raise reseau.ErreurReseau("liste des membres incomplète (%d titres)" % len(liste))
    except Exception as e:
        ancien, quand = reseau.lire_cache_perime(cle)
        if ancien:
            return dict(ancien, perime=True)
        raise reseau.ErreurReseau("Membres de l'indice indisponibles : %s" % e)
    sortie = {"liste": liste, "date": time.strftime("%Y-%m-%d")}
    reseau.ecrire_cache(cle, sortie)
    return sortie


def classement(cotations, nombre=NOMBRE):
    """Hausses et baisses du jour parmi des cotations fraiches (anciens cours ecartes)."""
    valides, ecartes = [], 0
    for q in cotations:
        v = q.get("variation_jour_pct")
        if v is None or q.get("perime") or not q.get("prix"):
            ecartes += 1
            continue
        valides.append(q)
    valides.sort(key=lambda q: q["variation_jour_pct"])
    hausses = [q for q in reversed(valides) if q["variation_jour_pct"] > 0][:nombre]
    baisses = [q for q in valides if q["variation_jour_pct"] < 0][:nombre]
    return {"hausses": hausses, "baisses": baisses, "classes": len(valides), "ecartes": ecartes,
            "en_hausse": sum(1 for q in valides if q["variation_jour_pct"] > 0),
            "en_baisse": sum(1 for q in valides if q["variation_jour_pct"] < 0)}


def _resume(q, nom):
    return {"ticker": q.get("ticker"), "nom": nom or q.get("nom") or q.get("ticker"), "prix": q.get("prix"),
            "devise": q.get("devise"), "variation_pct": q.get("variation_jour_pct"),
            "variation": q.get("variation_jour"), "capitalisation": q.get("capitalisation"),
            "heure_cotation": q.get("heure_cotation")}


def palmares(id_indice, M=None, cot=None):
    """Palmares d'un indice ; `M` (membres) et `cot` (cotations) deja lus par tout(), sinon lus ici."""
    libelle, ticker_indice = {i: (l, t) for i, l, t, _s in INDICES}[id_indice]
    M = M or membres(id_indice)
    noms = dict(M["liste"])
    if cot is None:
        cot = marche.lot_cotations([t for t, _n in M["liste"]] + [ticker_indice], fraicheur=FRAICHEUR_COURS)
    cot = {t: cot[t] for t in list(noms) + [ticker_indice] if t in cot}
    q_indice = cot.pop(ticker_indice, None) or {}
    C = classement([q for t, q in cot.items() if t in noms])
    heures = [q.get("heure_cotation") for q in cot.values() if q.get("heure_cotation")]
    return {
        "id": id_indice, "libelle": libelle,
        "indice": {"ticker": ticker_indice, "niveau": q_indice.get("prix"), "variation_pct": q_indice.get("variation_jour_pct"),
                   "etat_marche": q_indice.get("etat_marche"), "heure_cotation": q_indice.get("heure_cotation")},
        "hausses": [_resume(q, noms.get(q.get("ticker"))) for q in C["hausses"]],
        "baisses": [_resume(q, noms.get(q.get("ticker"))) for q in C["baisses"]],
        "membres": len(M["liste"]), "classes": C["classes"], "non_classes": len(M["liste"]) - C["classes"],
        "en_hausse": C["en_hausse"], "en_baisse": C["en_baisse"],
        "derniere_cotation": max(heures) if heures else None,
        "source_membres": SOURCES[id_indice] + (" (dernière liste connue)" if M.get("perime") else "") +
                          ", liste du " + M.get("date", "?"),
        "source_cours": "Yahoo Finance, cours différés, variation depuis la clôture de la veille",
    }


def tout():
    """Les quatre palmares ; un indice dont les membres sont introuvables n'empeche pas les autres."""
    listes, erreurs = {}, {}
    for id_indice, _l, _t, _s in INDICES:
        try:
            listes[id_indice] = membres(id_indice)
        except Exception as e:
            erreurs[id_indice] = str(e)
    tickers = [t for i, M in listes.items() for t, _n in M["liste"]] + [t for i, _l, t, _s in INDICES if i in listes]
    cot = marche.lot_cotations(tickers, fraicheur=FRAICHEUR_COURS, paralleles=PARALLELES) if tickers else {}
    sortie = []
    for id_indice, libelle, _t, _s in INDICES:
        try:
            if id_indice in erreurs:
                raise RuntimeError(erreurs[id_indice])
            sortie.append(palmares(id_indice, listes[id_indice], cot))
        except Exception as e:
            sortie.append({"id": id_indice, "libelle": libelle, "erreur": str(e)})
    resultat = {"indices": sortie, "calcule_a": time.time()}
    if any(not x.get("erreur") for x in sortie):
        reseau.ecrire_cache(CLE_DERNIER, resultat)
    return resultat


def dernier():
    """Dernier classement calcule (affiche aussitot, date, en attendant le frais), ou None."""
    valeur, _quand = reseau.lire_cache_perime(CLE_DERNIER)
    return dict(valeur, dernier_connu=True) if valeur else None


# ---------------------------------------------------------------------------
# Vos 10 premieres expositions indirectes (transparence du capital)
# ---------------------------------------------------------------------------
NOMBRE_INDIRECTES = 10


_CLASSE_US = re.compile(r"^([A-Z]+)\.([A-Z])$")


def ticker_yahoo(s):
    """Ticker Yahoo d'une ligne de composition : les classes d'actions americaines
    s'ecrivent « BRK.B » dans les fichiers des emetteurs et « BRK-B » chez Yahoo."""
    t = s.get("ticker") or ""
    m = _CLASSE_US.match(t) if s.get("pays") == "Etats-Unis" else None
    return "%s-%s" % m.groups() if m else t


def _ticker_cotable(s):
    """Un ticker de composition n'est cote tel quel chez Yahoo que s'il porte une place
    (« ASML.AS ») ou si c'est une societe americaine (« AAPL ») : les codes locaux des
    fichiers d'emetteurs (« OR » = L'Oreal a Paris) designeraient une autre valeur."""
    t = s.get("ticker") or ""
    return bool(t) and ("." in t or s.get("pays") == "Etats-Unis")


_MOTS_SOCIETE = {"INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "CL", "CLASS", "SA", "SE", "NV", "AG", "PLC", "LTD",
                 "LIMITED", "HOLDING", "HOLDINGS", "GROUP", "THE", "SHS", "ORD", "REG", "ADR", "SPA", "AB", "ASA", "OYJ"}


def cle_societe(nom):
    """Deux premiers mots significatifs du nom : « ALPHABET INC CL C » et « Alphabet Inc. »
    (deux classes d'actions) designent la meme societe."""
    import unicodedata
    t = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode().upper().replace(".", "").replace("'", "")
    mots = [m for m in re.split(r"[^A-Z0-9]+", t) if m and m not in _MOTS_SOCIETE and len(m) > 1]
    return " ".join(mots[:2])


def expositions_indirectes(resultat, cotations=None, nombre=NOMBRE_INDIRECTES):
    """
    Les `nombre` premieres societes detenues SEULEMENT via des fonds (une societe detenue
    aussi en direct est ecartee, l'or et les lignes sans ticker aussi), avec leur poids
    dans le capital, les fonds qui les portent et la variation du jour.

    `resultat` : resultat de /api/transparence (perimetre GLOBAL). Effet en euros :
    montant expose x r / (1 + r), r = variation du jour en devise de cotation (le
    montant expose est valorise aux cours d'aujourd'hui) ; change non compte.
    """
    T = resultat.get("transparence") or {}
    lignes_directes = [l for l in resultat.get("lignes") or []
                       if (l.get("composition") or {}).get("type_source") == "direct"]
    directs = {l["ticker"] for l in lignes_directes}
    societes_directes = {cle_societe(l.get("nom")) for l in lignes_directes} - {""}
    valeur = resultat.get("valeur_perimetre") or resultat.get("valeur_totale")
    # Une societe peut figurer sous plusieurs classes d'actions (GOOGL et GOOG) : regroupees,
    # poids additionnes, cotation de la classe la plus representee.
    societes, ordre = {}, []
    for s in T.get("sous_jacents") or []:
        sources = s.get("sources") or {}
        cle = cle_societe(s.get("nom"))
        if (not s.get("ticker") or s.get("matiere") or any(t in directs for t in sources)
                or cle in societes_directes):
            continue
        cle = cle or s["ticker"]
        if cle in societes:
            g = societes[cle]
            g["poids"] += s["poids"]
            for t, p in sources.items():
                g["sources"][t] = g["sources"].get(t, 0.0) + p
            continue
        societes[cle] = dict(s, sources=dict(sources), ticker=ticker_yahoo(s))
        ordre.append(cle)
    retenues = sorted((societes[c] for c in ordre), key=lambda x: -x["poids"])[:nombre]
    sortie = []
    for s in retenues:
        q = (cotations or {}).get(s["ticker"]) if _ticker_cotable(s) else None
        v = q.get("variation_jour_pct") if q and not q.get("perime") and q.get("prix") else None
        montant = valeur * s["poids"] / 100.0 if valeur else None
        effet = montant * v / (100.0 + v) if (montant is not None and v is not None) else None
        via = sorted((s.get("sources") or {}).items(), key=lambda x: -x[1])
        sortie.append({
            "ticker": s["ticker"], "nom": (q or {}).get("nom") or s.get("nom"),
            "poids": s["poids"], "montant": montant, "via": [{"ticker": t, "poids": p} for t, p in via],
            "variation_pct": v, "prix": (q or {}).get("prix") if v is not None else None,
            "devise": (q or {}).get("devise") or s.get("devise"), "effet": effet,
            "raison": None if v is not None else ("cotation non reconnue avec certitude" if not _ticker_cotable(s)
                                                  else "pas de cours du jour"),
        })
    effets = [x["effet"] for x in sortie if x["effet"] is not None]
    return {"lignes": sortie, "effet_total": sum(effets) if effets else None,
            "poids_total": sum(x["poids"] for x in sortie), "valeur_capital": valeur,
            "calcule_le": resultat.get("calcule_le"), "date_reference": T.get("date_reference")}


def indirectes(resultat):
    """Expositions indirectes avec les cours du jour (meme fraicheur que les palmares)."""
    E = expositions_indirectes(resultat, {}, NOMBRE_INDIRECTES)
    tickers = [x["ticker"] for x in E["lignes"]]
    cot = marche.lot_cotations(tickers, fraicheur=FRAICHEUR_COURS) if tickers else {}
    return dict(expositions_indirectes(resultat, cot, NOMBRE_INDIRECTES), calcule_a=time.time())

