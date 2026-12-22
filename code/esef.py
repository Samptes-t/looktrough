# -*- coding: utf-8 -*-
"""
esef.py — Rapports financiers annuels OFFICIELS des societes cotees europeennes (ESEF).

Depuis 2021, chaque societe cotee sur un marche reglemente de l'UE depose son rapport
annuel au format ESEF (iXBRL, taxonomie IFRS). filings.xbrl.org (XBRL International)
les rassemble et les publie en JSON, gratuitement et sans compte. Les societes y sont
identifiees par leur LEI, que GLEIF (registre officiel, gratuit, sans compte) donne a
partir de l'ISIN.

Chaine : ISIN -> LEI (api.gleif.org) -> depots (filings.xbrl.org/api) -> faits du
rapport (xBRL-JSON). On ne garde que les faits SANS dimension (le chiffre du groupe,
pas d'un segment), sur un exercice d'environ un an.

Role dans le logiciel : source officielle de repli et de CONTROLE pour les etats
financiers venus de Yahoo (entreprises.etats_financiers). Limite connue : l'index de
filings.xbrl.org a quelques mois de retard (au 11/12/2026, LVMH : exercice 2024 le plus
recent) ; le dernier exercice vient donc souvent de Yahoo seul.

Verifie le 11/12/2026 sur LVMH (FR0000121014 -> IOG4E947OATN0KJYSD45) : chiffre
d'affaires 2024 = 84 683 M EUR (Yahoo : 84 682 M) ; marge brute + cout des ventes
= chiffre d'affaires au million pres.

Seul reseau.py touche Internet : ce module passe par lui.
"""

import datetime
import json
import threading
import urllib.parse

import reseau

TTL_LEI = 60 * 60 * 24 * 90          # un LEI ne change pas
TTL_FAITS = 60 * 60 * 24 * 7         # nouveaux depots : quelques fois par an
NB_DEPOTS = 3                        # 3 rapports = jusqu'a 5 exercices (chacun donne N et N-1)
# filings.xbrl.org refuse (403) un User-Agent de navigateur sans navigateur derriere (constate le
# 11/12/2026) et accepte un client qui se nomme : identifiant generique, aucune donnee personnelle.
ENTETES_XBRL = {"User-Agent": "Looktrough/2 (logiciel personnel d'analyse de portefeuille)", "Accept": "application/json"}

# Grandeur Looktrough -> concepts IFRS, par ordre de preference
CONCEPTS = {
    "chiffre_affaires": ("ifrs-full:Revenue", "ifrs-full:RevenueFromContractsWithCustomers"),
    "resultat_brut": ("ifrs-full:GrossProfit",),
    "cout_ventes": ("ifrs-full:CostOfSales",),
    "resultat_operationnel": ("ifrs-full:ProfitLossFromOperatingActivities",),
    "resultat_net": ("ifrs-full:ProfitLossAttributableToOwnersOfParent",),
    "flux_exploitation": ("ifrs-full:CashFlowsFromUsedInOperatingActivities",),
}
_CONCEPT_VERS_CLE = {c: k for k, cs in CONCEPTS.items() for c in cs}
_RANG = {c: i for cs in CONCEPTS.values() for i, c in enumerate(cs)}


def lei_pour_isin(isin):
    """LEI de l'emetteur d'un ISIN (GLEIF), ou None."""
    isin = (isin or "").strip().upper()
    if len(isin) != 12:
        return None
    cle = "esef:lei:%s" % isin
    cache = reseau.lire_cache(cle, TTL_LEI)
    if cache is not None:
        return cache or None
    url = "https://api.gleif.org/api/v1/lei-records?" + urllib.parse.urlencode({"filter[isin]": isin})
    donnees = reseau.telecharger_json(url, entetes={"Accept": "application/vnd.api+json"}, delai=30)
    lei = ((donnees.get("data") or [{}])[0] or {}).get("id") or ""
    reseau.ecrire_cache(cle, lei)
    return lei or None


def _fin_exercice(periode):
    """'2024-01-01T00:00:00/2025-01-01T00:00:00' -> ('2024-12-31', jours) ; None si instant."""
    if "/" not in (periode or ""):
        return None, None
    debut, fin = periode.split("/")
    d = datetime.date.fromisoformat(debut[:10])
    f = datetime.date.fromisoformat(fin[:10])
    if fin[11:19] in ("", "00:00:00"):          # borne de fin exclusive (minuit) : veille
        f = f - datetime.timedelta(days=1)
    return f.isoformat(), (f - d).days + 1


def extraire_faits(rapport):
    """
    Faits annuels du groupe d'un rapport xBRL-JSON :
    {"devise": "EUR", "valeurs": {cle: {fin: valeur}}, "concepts": {cle: concept}}.
    """
    valeurs, rangs, concepts, devises = {}, {}, {}, []
    for fait in (rapport.get("facts") or {}).values():
        dims = fait.get("dimensions") or {}
        concept = dims.get("concept")
        cle = _CONCEPT_VERS_CLE.get(concept)
        if not cle or set(dims) - {"concept", "entity", "period", "unit", "language"}:
            continue                                  # segment, ou autre axe : pas le groupe
        fin, jours = _fin_exercice(dims.get("period"))
        if not fin or not 350 <= jours <= 380:
            continue                                  # semestre, ou exercice de duree inhabituelle
        unite = dims.get("unit") or ""
        if not unite.startswith("iso4217:"):
            continue
        try:
            v = float(fait.get("value"))
        except (TypeError, ValueError):
            continue
        rang = _RANG[concept]
        if rang < rangs.get((cle, fin), 99):
            valeurs.setdefault(cle, {})[fin] = v
            rangs[(cle, fin)] = rang
            concepts[cle] = concept
            devises.append(unite.split(":")[1])
    return {"devise": max(set(devises), key=devises.count) if devises else None,
            "valeurs": valeurs, "concepts": concepts}


def faits_annuels(lei):
    """
    Faits annuels des NB_DEPOTS derniers rapports d'une societe, fusionnes (le rapport
    le plus recent l'emporte pour un meme exercice). None si aucun rapport.
    """
    if not lei:
        return None
    cle = "esef:faits:%s" % lei
    cache = reseau.lire_cache(cle, TTL_FAITS)
    if cache is not None:
        return cache or None
    filtre = json.dumps([{"name": "entity.identifier", "op": "eq", "val": lei}])
    url = "https://filings.xbrl.org/api/filings?" + urllib.parse.urlencode(
        {"filter": filtre, "sort": "-period_end", "page[size]": NB_DEPOTS * 2})
    depots = (reseau.telecharger_json(url, entetes=ENTETES_XBRL, delai=40).get("data") or [])
    vus, retenus = set(), []
    for d in depots:                              # un exercice peut etre depose en plusieurs langues
        a = d.get("attributes") or {}
        if a.get("json_url") and a.get("period_end") not in vus:
            vus.add(a.get("period_end"))
            retenus.append(a)
    retenus = retenus[:NB_DEPOTS]
    sortie = {"lei": lei, "devise": None, "valeurs": {}, "concepts": {}, "rapports": []}
    for a in reversed(retenus):                   # du plus ancien au plus recent : le recent ecrase
        try:
            rapport = reseau.telecharger_json("https://filings.xbrl.org" + a["json_url"], entetes=ENTETES_XBRL, delai=120)
        except reseau.ErreurReseau:
            continue
        f = extraire_faits(rapport)
        for k, serie in f["valeurs"].items():
            sortie["valeurs"].setdefault(k, {}).update(serie)
        sortie["concepts"].update(f["concepts"])
        sortie["devise"] = f["devise"] or sortie["devise"]
        sortie["rapports"].append({"exercice": a.get("period_end"), "pays": a.get("country"),
                                   "publie": (a.get("published") or a.get("date_added") or "")[:10],
                                   "lien": "https://filings.xbrl.org" + (a.get("viewer_url") or "")})
    if not sortie["rapports"]:
        if retenus:
            return None                           # rapports annonces mais illisibles : on reessaiera
        reseau.ecrire_cache(cle, {})
        return None
    reseau.ecrire_cache(cle, sortie)
    return sortie


def faits_pour_isin(isin):
    """Raccourci ISIN -> faits annuels officiels, ou None (jamais d'exception)."""
    try:
        return faits_annuels(lei_pour_isin(isin))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Sans attendre : les rapports pesent ~5 Mo chacun (3 par societe, parfois une
# minute ou plus). L'affichage ne les attend jamais : on lit ce qui est deja en
# cache et, sinon, on lance le telechargement en arriere-plan (une seule fois
# par ISIN) ; le controle apparait a l'ouverture suivante.
# ---------------------------------------------------------------------------

_en_cours = set()
_verrou = threading.Lock()


def faits_si_prets(isin):
    """Faits officiels deja en cache pour cet ISIN, sinon None (et telechargement lance)."""
    isin = (isin or "").strip().upper()
    lei = reseau.lire_cache("esef:lei:%s" % isin, TTL_LEI)
    if lei:
        faits = reseau.lire_cache("esef:faits:%s" % lei, TTL_FAITS)
        if faits is not None:
            return faits or None
    elif lei == "":
        return None                               # ISIN sans LEI connu : rien a chercher
    with _verrou:
        if isin in _en_cours:
            return None
        _en_cours.add(isin)

    def tache():
        try:
            faits_pour_isin(isin)
        finally:
            with _verrou:
                _en_cours.discard(isin)
    threading.Thread(target=tache, name="esef-" + isin, daemon=True).start()
    return None
