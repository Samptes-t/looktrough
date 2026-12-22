# -*- coding: utf-8 -*-
"""
marche.py — Donnees de marche (Yahoo Finance).

Fournit au reste du logiciel :
  - historique()      : series de prix ajustes (dividendes/splits inclus)
  - profil()          : nature de l'actif, nom, devise, secteur, pays,
                        et pour un ETF : top 10 et repartition sectorielle
  - lot_cotations()   : cotations + fondamentaux pour plusieurs titres d'un coup
  - taux_change()     : conversion de devises

Les prix sont *ajustes* : les dividendes reinvestis sont pris en compte,
sinon les ETF distribuants paraitraient moins performants qu'ils ne sont.
"""

import calendar
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import controles
import reseau
import secours

BASE_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/"
BASE_QUOTE = "https://query1.finance.yahoo.com/v7/finance/quote"
BASE_RESUME = "https://query2.finance.yahoo.com/v10/finance/quoteSummary/"
BASE_RECHERCHE = "https://query2.finance.yahoo.com/v1/finance/search"

# Correspondance devise -> zone geographique, utilisee comme approximation
# de pays quand la source de composition ne donne pas le pays (cas frequent
# pour les titres non americains dans les fichiers SSGA).
DEVISE_VERS_PAYS = {
    "USD": "Etats-Unis", "EUR": "Zone euro", "GBP": "Royaume-Uni",
    "GBp": "Royaume-Uni", "CHF": "Suisse", "JPY": "Japon",
    "CAD": "Canada", "AUD": "Australie", "HKD": "Hong Kong",
    "KRW": "Coree du Sud", "TWD": "Taiwan", "SEK": "Suede",
    "DKK": "Danemark", "NOK": "Norvege", "SGD": "Singapour",
    "INR": "Inde", "BRL": "Bresil", "CNY": "Chine", "ILS": "Israel",
    "NZD": "Nouvelle-Zelande", "MXN": "Mexique", "ZAR": "Afrique du Sud",
    "PLN": "Pologne", "THB": "Thailande", "IDR": "Indonesie",
}

SECTEURS_FR = {
    "technology": "Technologie",
    "financial_services": "Finance", "financial services": "Finance",
    "healthcare": "Sante",
    "consumer_cyclical": "Consommation cyclique", "consumer cyclical": "Consommation cyclique",
    "consumer_defensive": "Consommation de base", "consumer defensive": "Consommation de base",
    "communication_services": "Communication", "communication services": "Communication",
    "industrials": "Industrie",
    "energy": "Energie",
    "utilities": "Services aux collectivites",
    "realestate": "Immobilier", "real_estate": "Immobilier", "real estate": "Immobilier",
    "basic_materials": "Materiaux", "basic materials": "Materiaux",
}


def _valeur(bloc, *chemin):
    """Extrait une valeur imbriquee Yahoo, en gerant le format {raw, fmt}."""
    cour = bloc
    for cle in chemin:
        if not isinstance(cour, dict):
            return None
        cour = cour.get(cle)
    if isinstance(cour, dict):
        return cour.get("raw")
    return cour


# Traduction du "quoteType" Yahoo en classe d'actif lisible.
# Yahoo type les indices "INDEX", ce qui permet de reconnaitre une saisie
# comme ^GSPC ou ^FCHI sans avoir a analyser son nom.
CLASSES_ACTIF = {
    "EQUITY": "Action",
    "ETF": "ETF",
    "MUTUALFUND": "Fonds",
    "INDEX": "Indice",
    "CURRENCY": "Devise",
    "CRYPTOCURRENCY": "Cryptoactif",
    "FUTURE": "Contrat a terme",
    "OPTION": "Option",
}


def classe_actif(genre):
    return CLASSES_ACTIF.get((genre or "").upper(), "Autre")


def secteur_francais(code):
    if not code:
        return None
    return SECTEURS_FR.get(str(code).strip().lower().replace(" ", "_"),
                           str(code).strip().title())


# ---------------------------------------------------------------------------
# Historiques de prix
# ---------------------------------------------------------------------------

def historique(ticker, periode="5y", ajuste=True):
    """
    Retourne {"dates": [...aaaa-mm-jj...], "prix": [...], "devise": "EUR"}.
    Les prix sont ajustes des dividendes et des divisions d'actions.

    `ajuste=False` renvoie les cours de cloture reellement cotes. C'est ce
    qu'il faut pour valoriser une position a une date passee (performance
    d'un portefeuille reel) : le cours ajuste, lui, est corrige apres coup
    des dividendes verses depuis et ne correspond a aucun prix paye.
    """
    cle = "hist:%s:%s" % (ticker, periode) + ("" if ajuste else ":brut")
    cache = reseau.lire_cache(cle, reseau.TTL_COURT)
    if cache is not None:
        return cache

    # Mise a jour incrementale : les clotures passees ne changent pas, seuls les
    # derniers jours manquent. On ne telecharge que 5 jours et on les raccorde a
    # la serie connue, a condition que les seances communes soient identiques
    # (voir _raccorder) ; sinon (dividende, division, cache trop ancien) : tout.
    ancien, quand = reseau.lire_cache_perime(cle)
    if ancien and quand and time.time() - quand < AGE_MAX_RACCORD and periode != "5d":
        try:
            recent = _telecharger_historique(ticker, "5d", ajuste)
        except reseau.ErreurReseau:
            recent = None
        serie = _raccorder(ancien, recent) if recent else None
        if serie:
            reseau.ecrire_cache(cle, serie)
            _archiver(ticker, ajuste, serie)
            return serie

    try:
        sortie = _telecharger_historique(ticker, periode, ajuste)
    except reseau.ErreurReseau as e:
        # Source muette ou limitee un moment (Yahoo repond 429 quand on l'interroge
        # beaucoup) : la derniere serie connue, signalee perimee, plutot qu'un trou.
        # Sans cela un indice de comparaison ou un titre disparaissait jusqu'au
        # prochain essai reussi (constate en decembre 2026).
        if ancien and ancien.get("dates"):
            controles.signaler("source", ticker, "Historique injoignable (%s) : dernière série connue utilisée" % e,
                               age_heures=round((time.time() - (quand or 0)) / 3600.0, 1))
            return dict(ancien, perime=True, horodatage_cache=quand)
        # Titre retire de la cote (Yahoo efface alors tout son historique : 404) : les cours
        # archives au fil des telechargements precedents, dates jusqu'a leur dernier jour.
        archive = archive_cours(ticker, ajuste) if periode != "max" else None
        if archive:
            controles.signaler("source", ticker, "Plus d'historique chez Yahoo (%s) : cours archivés jusqu'au %s utilisés"
                               % (e, archive["dates"][-1]))
            return dict(archive, perime=True, archive=True)
        controles.signaler("source", ticker, "Historique injoignable, aucune série connue : %s" % e)
        raise
    reseau.ecrire_cache(cle, sortie)
    if periode != "max":
        _archiver(ticker, ajuste, sortie)
    return sortie


# ---------------------------------------------------------------------------
# Archive durable des cours (titres retires de la cote)
# ---------------------------------------------------------------------------
# Yahoo efface l'historique d'un titre radie (Twitter, Activision, SVB, Credit Suisse,
# Lagardere : 404). Chaque serie quotidienne telechargee est donc fusionnee dans une archive
# par titre, durable (« Vider le cache » ne l'efface pas) : un titre detenu pendant qu'il
# etait cote garde ses cours. Si Yahoo reajuste ensuite ses cours (division, dividende),
# les points plus anciens que la nouvelle serie sont remis a la meme echelle (rapport median
# sur les seances communes).

def _cle_archive(ticker, ajuste):
    return "archive:%s:%s" % (ticker, "ajuste" if ajuste else "brut")


def archive_cours(ticker, ajuste=False):
    """Serie archivee {dates, prix, devise, source} ou None."""
    v, _ = reseau.lire_cache_perime(_cle_archive(ticker, ajuste))
    return v if v and v.get("dates") else None


def fusionner_archive(ancienne, nouvelle):
    """Fusion pure de deux series quotidiennes : la nouvelle prime ; les points anciens hors
    de sa plage sont remis a son echelle si les seances communes montrent un rapport constant."""
    if not ancienne or not ancienne.get("dates"):
        return {"dates": list(nouvelle["dates"]), "prix": list(nouvelle["prix"]), "devise": nouvelle.get("devise")}
    if (ancienne.get("devise") or nouvelle.get("devise")) != (nouvelle.get("devise") or ancienne.get("devise")):
        return {"dates": list(nouvelle["dates"]), "prix": list(nouvelle["prix"]), "devise": nouvelle.get("devise")}
    neuf = {d: p for d, p in zip(nouvelle["dates"], nouvelle["prix"]) if p is not None}
    vieux = {d: p for d, p in zip(ancienne["dates"], ancienne["prix"]) if p is not None}
    rapports = sorted(neuf[d] / vieux[d] for d in neuf if d in vieux and vieux[d])
    echelle = rapports[len(rapports) // 2] if rapports else 1.0
    if abs(echelle - 1.0) < 0.002:
        echelle = 1.0
    fusion = {d: p * echelle for d, p in vieux.items() if d not in neuf}
    fusion.update(neuf)
    dates = sorted(fusion)
    return {"dates": dates, "prix": [fusion[d] for d in dates], "devise": nouvelle.get("devise") or ancienne.get("devise")}


def _archiver(ticker, ajuste, serie):
    if not serie or len(serie.get("dates") or []) < 2 or "T" in (serie["dates"][-1] or ""):
        return
    try:
        reseau.ecrire_cache(_cle_archive(ticker, ajuste),
                            dict(fusionner_archive(archive_cours(ticker, ajuste), serie), source="Yahoo Finance (archivé)"))
    except Exception:
        pass       # une archive qui echoue ne doit jamais casser la lecture des cours


# ---------------------------------------------------------------------------
# Divisions d'actions (splits) et regroupements (reverse splits)
# ---------------------------------------------------------------------------

TTL_DIVISIONS = 24 * 3600


def _evenements(ticker, plage, intervalle, genre):
    """(evenements « splits » ou « dividends » du graphique Yahoo, devise). Ceux d'avant 1970 sont
    ecartes : Windows ne sait pas ecrire leur date (Coca-Cola : dividendes depuis 1962, dont
    l'echec privait aussi le titre de ses divisions recentes)."""
    url = BASE_CHART + urllib.parse.quote(ticker) + "?" + urllib.parse.urlencode(
        {"range": plage, "interval": intervalle, "events": "div" if genre == "dividends" else "split"})
    resultat = (reseau.telecharger_json(url).get("chart") or {}).get("result")
    if not resultat:
        raise reseau.ErreurReseau("Aucune donnée pour %s" % ticker)
    lus = ((resultat[0].get("events") or {}).get(genre) or {}).values()
    return [e for e in lus if (e.get("date") or 0) > 0], (resultat[0].get("meta") or {}).get("currency")


def divisions(ticker):
    """
    Divisions et regroupements d'actions publies par Yahoo, du plus ancien au plus recent :
    [{"date": "AAAA-MM-JJ", "ratio": nouvelles actions pour une ancienne, "libelle": "10:1"}].
    Ce sont EXACTEMENT ceux dont Yahoo corrige ses cours de cloture passes (le « close » de
    l'historique est ajuste des splits) : appliquer les memes ratios aux quantites detenues
    avant ces dates rend quantites et cours coherents. NVDA 10:1 le 10/06/2024 -> 10 ;
    ATO.PA 1:10000 le 24/04/2025 -> 0,0001. La date est le premier jour de cotation apres
    l'operation. None si la source est injoignable et qu'aucune liste n'est connue.
    """
    cle = "divisions:%s" % ticker
    cache = reseau.lire_cache(cle, TTL_DIVISIONS)
    if cache is not None:
        return cache
    try:
        evenements = {e.get("date"): e for e in _evenements(ticker, "max", "3mo", "splits")[0]}
        try:
            # Les listes « max » de Yahoo ont parfois un trou de deux ans (voir dividendes) :
            # completees par celles de dix ans, aux memes dates.
            evenements.update({e.get("date"): e for e in _evenements(ticker, "10y", "1wk", "splits")[0]})
        except reseau.ErreurReseau:
            pass
        sortie = []
        for e in sorted(evenements.values(), key=lambda e: e.get("date") or 0):
            num, den = e.get("numerator"), e.get("denominator")
            if not num or not den or num <= 0 or den <= 0 or abs(num / den - 1) < 1e-12:
                continue
            sortie.append({"date": time.strftime("%Y-%m-%d", time.gmtime(e["date"])), "ratio": num / den,
                           "libelle": e.get("splitRatio") or "%g:%g" % (num, den)})
    except reseau.ErreurReseau as e:
        ancien, _ = reseau.lire_cache_perime(cle)
        if ancien is not None:
            return ancien
        if "404" in str(e):
            # Titre inconnu de Yahoo (radie) : ses cours ne sont plus corriges non plus
            reseau.ecrire_cache(cle, [])
            return []
        controles.signaler("source", ticker, "Divisions d'actions injoignables (%s) : quantités non ajustées" % e)
        return None
    reseau.ecrire_cache(cle, sortie)
    return sortie


# Dividendes : date de detachement (« ex-date ») et montant brut par titre. Relus apres chaque
# ouverture (Europe 9 h, New York 15 h 30, heure de Paris) : le detachement du jour doit etre
# connu le jour meme, le reste de la liste ne bouge pas.
RELECTURES_DIVIDENDES = ("00:00", "09:15", "10:30", "15:45", "17:00", "22:30")


def dividendes(ticker):
    """
    Dividendes detaches, publies par Yahoo, du plus ancien au plus recent :
    [{"date": "AAAA-MM-JJ", "instant": ouverture de la seance de detachement (epoch),
      "montant": brut par titre, "devise"}].
    Le cours baisse du dividende A CETTE DATE ; l'argent n'arrive que des jours ou des semaines
    plus tard. Montants exprimes, comme les cours de cloture, dans l'unite d'apres les divisions.
    None si la source est injoignable et qu'aucune liste n'est connue.
    """
    maintenant = time.time()
    minuit = minuit_paris(maintenant)
    seuil = max(minuit + int(h[:2]) * 3600 + int(h[3:]) * 60 for h in RELECTURES_DIVIDENDES
                if minuit + int(h[:2]) * 3600 + int(h[3:]) * 60 <= maintenant)
    cle = "dividendes:%s" % ticker
    connu, quand = reseau.lire_cache_perime(cle)
    if connu is not None and quand and quand >= seuil:
        return connu
    try:
        # Dix ans par semaine, et non « max » : verifie le 22/12/2026 sur 14 titres, la liste « max »
        # de McDonald's perdait ses dividendes de juin 2024 a septembre 2026.
        evenements, devise = _evenements(ticker, "10y", "1wk", "dividends")
    except reseau.ErreurReseau as e:
        if connu is not None:
            return connu
        if "404" in str(e):
            reseau.ecrire_cache(cle, [])
            return []
        controles.signaler("source", ticker, "Dates de détachement injoignables (%s) : dividendes comptés à leur paiement" % e)
        return None
    sortie = [{"date": time.strftime("%Y-%m-%d", time.gmtime(e["date"])), "instant": int(e["date"]),
               "montant": float(e["amount"]), "devise": e.get("currency") or devise}
              for e in sorted(evenements, key=lambda e: e.get("date") or 0) if (e.get("amount") or 0) > 0]
    sortie = _dividendes_plausibles(ticker, sortie)
    reseau.ecrire_cache(cle, sortie)
    return sortie


PART_MAX_DIVIDENDE = 0.30      # du cours : au-dela, montant a la mauvaise echelle (x 100) presque a coup sur


def _dividendes_plausibles(ticker, liste):
    """
    Deux defauts connus de Yahoo : le meme dividende publie deux fois a quelques jours d'ecart, et
    un montant cent fois trop grand (pence pour des livres). Le doublon est retire ; un montant
    demesure n'est pas compte et il est signale : le paiement recu, lui, le sera a sa saisie.
    """
    sortie = []
    for d in liste:
        if sortie and abs(sortie[-1]["montant"] - d["montant"]) < 1e-9 and d["instant"] - sortie[-1]["instant"] <= 7 * 86400:
            controles.signaler("dividende", ticker, "Dividende publié deux fois par Yahoo (%s et %s) : compté une fois"
                               % (sortie[-1]["date"], d["date"]), montant=d["montant"])
            continue
        sortie.append(d)
    montants = sorted(d["montant"] for d in sortie)
    mediane = montants[len(montants) // 2] if montants else 0
    douteux = [d for d in sortie if len(sortie) < 4 or d["montant"] > 8 * mediane]
    if not douteux:
        return sortie
    try:
        h = historique(ticker, PROFONDEUR_QUOTIDIENNE, ajuste=False)
    except Exception:
        return sortie
    cours = dict(zip(h.get("dates") or [], h.get("prix") or []))
    for d in douteux:
        veille = max((j for j in cours if j < d["date"]), default=None)
        if veille and d["montant"] > PART_MAX_DIVIDENDE * cours[veille]:
            controles.signaler("dividende", ticker, "Dividende invraisemblable non compté : %s le %s, pour un cours de %s la veille"
                               % (controles._n(d["montant"]), d["date"], controles._n(cours[veille])))
            sortie.remove(d)
    return sortie


# Instants (UTC) de la courbe intra-journaliere du capital, sur le dernier mois :
# Europe en seance, Europe en fin de seance et New York ouvert, cloture americaine.
# 21 h 45 et non 21 h 15 : la derniere barre americaine commence a 20 h 30 UTC en
# hiver ; sa fin supposee (debut + 1 h) tombe a 21 h 30 alors que la seance ferme
# a 21 h. A 21 h 15 elle etait ecartee et le cours retenu datait de 30 min avant la
# cloture (ecarts jusqu'a 0,9 % constates le 12/11/2026 sur META).
INSTANTS_INTRAJOUR = ("10:30", "15:45", "21:45")
TTL_INTRAJOUR = 10 * 60


DUREES_BARRES = {"5m": 300, "15m": 900, "30m": 1800, "60m": 3600}


def _barres(ticker, plage, intervalle):
    """Barres intra-journalieres de Yahoo [(fin de barre UTC, cours)] et devise ; cache 10 min,
    partage par toutes les courbes qui lisent la meme plage."""
    cle = "barres:%s:%s:%s" % (ticker, plage, intervalle)
    cache = reseau.lire_cache(cle, TTL_INTRAJOUR)
    if cache is not None:
        return cache
    url = BASE_CHART + urllib.parse.quote(ticker) + "?" + urllib.parse.urlencode(
        {"range": plage, "interval": intervalle, "includePrePost": "false"})
    donnees = reseau.telecharger_json(url)
    bloc = ((donnees.get("chart") or {}).get("result") or [None])[0] or {}
    temps = bloc.get("timestamp") or []
    fermetures = (((bloc.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
    duree = DUREES_BARRES.get(intervalle, 3600)
    sortie = {"barres": sorted([t + duree, p] for t, p in zip(temps, fermetures) if p is not None),
              "devise": (bloc.get("meta") or {}).get("currency")}
    reseau.ecrire_cache(cle, sortie)
    return sortie


def barres_du_jour(ticker, plage="1d"):
    """{"t": [debuts de barre], "p": [cours], "duree": 900} : barres de 15 minutes de la derniere
    seance (« 2d » pour ce qui cote la nuit), meme contenu que /api/jour du Worker."""
    lu = _barres(ticker, plage, "15m")
    return {"t": [int(f - 900) for f, _p in lu["barres"]], "p": [p for _f, p in lu["barres"]], "duree": 900}


def historique_intrajour(ticker, instants=INSTANTS_INTRAJOUR, plage="1mo", intervalle="60m"):
    """
    Cours REELS (non ajustes), echantillonnes a des instants fixes de chaque jour :
    {"dates": ["aaaa-mm-jjTHH:MMZ", ...], "prix": [...], "devise"}.

    Par defaut (courbe « 1 mois ») : barres d'une heure de Yahoo (range=1mo, interval=60m),
    trois instants par jour. Verifie le 12/11/2026 sur MA, ENGI.PA, IWDA.L, EURUSD=X, BTC-EUR :
    `timestamp` = OUVERTURE de la barre (UTC), `close` = dernier cours de la barre ; la
    derniere barre est celle en cours (son cours est le cours du moment). Courbe « 1 jour » :
    barres de 5 minutes (range=5d), un instant toutes les 10 minutes ; « 1 semaine » : barres
    d'une heure, un instant toutes les 2 heures.
    Prix retenu a un instant : cloture de la derniere barre TERMINEE a cet instant
    (debut + duree <= instant) : jamais un cours posterieur. Un instant sans barre
    terminee depuis l'instant precedent (place fermee, week-end) n'a pas de point : la
    valorisation garde le dernier cours connu.
    """
    cle = "intrajour:%s:%s:%s:%s" % (ticker, plage, intervalle, ",".join(instants))
    cache = reseau.lire_cache(cle, TTL_INTRAJOUR)
    if cache is not None:
        return cache
    lu = _barres(ticker, plage, intervalle)
    barres = lu["barres"]
    duree = DUREES_BARRES.get(intervalle, 3600)
    maintenant = time.time()
    jours = sorted({time.strftime("%Y-%m-%d", time.gmtime(f - duree)) for f, _p in barres})
    dates, prix, k, dernier = [], [], 0, None
    for jour in jours:
        for instant in instants:
            t = calendar.timegm(time.strptime(jour + " " + instant, "%Y-%m-%d %H:%M"))
            if t > maintenant:
                break
            avant = k
            while k < len(barres) and barres[k][0] <= t:
                dernier = barres[k][1]
                k += 1
            if k > avant and dernier is not None:        # une barre s'est terminee depuis l'instant precedent
                dates.append(jour + "T" + instant + "Z")
                prix.append(dernier)
    sortie = {"dates": dates, "prix": prix, "devise": lu.get("devise")}
    # Une barre isolee aberrante (aller-retour en un point) ne fait pas bouger le capital
    sortie = controles.retirer_pics(sortie, ticker, "cours intra-journaliers")
    reseau.ecrire_cache(cle, sortie)
    return sortie


def instants_tous_les(minutes):
    """("00:00", "00:10", ...) : un instant toutes les `minutes` sur 24 h (UTC)."""
    return tuple("%02d:%02d" % divmod(m, 60) for m in range(0, 24 * 60, minutes))


# Profondeur maximale en cours QUOTIDIENS. Attention : `range=max` avec
# `interval=1d` renvoie en fait des clotures MENSUELLES (verifie le 02/11/2026 :
# 353 points pour AMZN depuis 1997, un par mois), alors que `10y` reste
# quotidien (2 514 points). Toute valorisation a une date precise doit
# utiliser celle-ci.
PROFONDEUR_QUOTIDIENNE = "10y"

AGE_MAX_RACCORD = 4 * 86400     # au-dela, 5 jours de cotation ne recouvrent plus la serie connue
SEANCES_COMMUNES_MIN = 2


def _raccorder(ancien, recent):
    """
    Serie connue + 5 derniers jours, ou None si le raccord n'est pas prouve exact.

    Exact parce que verifie : sur les seances presentes des deux cotes (hors la
    derniere seance connue, qui pouvait etre en cours lors de sa lecture), les
    clotures doivent etre identiques. Un dividende ou une division survenus
    depuis reecrivent ces clotures (cours ajustes, cours divises) : le raccord
    est alors refuse et toute la serie est retelechargee.
    """
    a_dates, a_prix = ancien.get("dates") or [], ancien.get("prix") or []
    r_dates, r_prix = recent.get("dates") or [], recent.get("prix") or []
    if not a_dates or not r_dates or (ancien.get("devise") or "") != (recent.get("devise") or ""):
        return None
    connus = dict(zip(a_dates[:-1], a_prix[:-1]))
    communs = [(connus[d], p) for d, p in zip(r_dates, r_prix) if d in connus]
    if len(communs) < SEANCES_COMMUNES_MIN:
        return None
    if any(abs(a - r) > 1e-6 * max(abs(a), abs(r), 1e-9) for a, r in communs):
        return None
    debut = r_dates[0]
    garde = [i for i, d in enumerate(a_dates) if d < debut]
    return {"dates": [a_dates[i] for i in garde] + list(r_dates),
            "prix": [a_prix[i] for i in garde] + list(r_prix),
            "devise": recent.get("devise")}


def cloture_precedente(ticker):
    """(cloture officielle de la seance precedente, instant de la derniere cotation) :
    `previousClose` du graphique d'UNE journee. Sur une seule seance, c'est bien la veille
    (sur 5 jours, `chartPreviousClose` serait la cloture d'il y a cinq seances)."""
    url = BASE_CHART + urllib.parse.quote(ticker) + "?" + urllib.parse.urlencode({"range": "1d", "interval": "15m"})
    donnees = reseau.telecharger_json(url)
    meta = (((donnees.get("chart") or {}).get("result") or [{}])[0] or {}).get("meta") or {}
    return _nombre(meta.get("previousClose")) or _nombre(meta.get("chartPreviousClose")), meta.get("regularMarketTime")


def _combler_trous(ticker, temps, serie, bruts):
    """
    Seances RECENTES dont Yahoo ne publie pas la cloture (barre presente, valeur nulle).

    Constate le 22/12/2026 : les clotures des 18 et 21/12 manquaient pour dix ETF europeens.
    Sauter ces jours donne une variation de trois seances en une. On complete par des cours
    reels : la cloture officielle de la veille si c'est la seance precedente
    (cloture_precedente), sinon le dernier cours de la seance (barres d'une heure). Une
    seance sans l'un ni l'autre reste absente. Change : exclu (sa « cloture » est le cours
    du debut du jour, voir change_du_soir). Cours ajustes : seulement si le facteur
    d'ajustement est le meme avant et apres le trou (aucun dividende entre les deux).
    Des que Yahoo publie la vraie cloture, le raccord est refuse et la serie rechargee.
    Retourne (serie, {date: source}).
    """
    n = len(serie)
    trous = [i for i in range(max(1, n - 8), n - 1) if serie[i] is None]
    if not trous or ticker.upper().endswith("=X"):
        return serie, {}
    serie, combles = list(serie), {}

    def facteur(i):
        if i < len(bruts) and serie[i] and bruts[i]:
            return serie[i] / bruts[i]
        return None
    connus = [(i, facteur(i)) for i in range(n) if facteur(i)]
    try:
        barres = _barres(ticker, "1mo", "60m")["barres"]
    except Exception:
        barres = []
    for i in trous:
        avant = next((f for j, f in reversed(connus) if j < i), None)
        apres = next((f for j, f in connus if j > i), None)
        if avant is None or apres is None or abs(avant / apres - 1.0) > 1e-6:
            continue
        fin = min(temps[i + 1], temps[i] + 86400)
        seance = [p for f, p in barres if temps[i] <= f - DUREES_BARRES["60m"] < fin]
        prix, source = (seance[-1], "dernier cours de la séance (barre d'une heure)") if seance else (None, None)
        if i == n - 2:
            try:
                veille, quand = cloture_precedente(ticker)
                if veille and quand and temps[i + 1] <= quand + 60:
                    prix, source = veille, "clôture officielle de la veille"
            except Exception:
                pass
        if prix:
            serie[i] = prix * apres
            combles[time.strftime("%Y-%m-%d", time.gmtime(temps[i]))] = source
    return serie, combles


def _telecharger_historique(ticker, periode, ajuste):
    url = BASE_CHART + urllib.parse.quote(ticker) + "?" + urllib.parse.urlencode({
        "range": periode, "interval": "1d", "events": "div,split",
        "includeAdjustedClose": "true",
    })
    donnees = reseau.telecharger_json(url)
    resultat = (donnees.get("chart") or {}).get("result")
    if not resultat:
        raise reseau.ErreurReseau("Aucun historique pour %s" % ticker)

    bloc = resultat[0]
    horodatages = bloc.get("timestamp") or []
    indicateurs = bloc.get("indicators") or {}

    serie = None
    if ajuste and indicateurs.get("adjclose"):
        serie = indicateurs["adjclose"][0].get("adjclose")
    if not serie and indicateurs.get("quote"):
        serie = indicateurs["quote"][0].get("close")
    if not serie:
        raise reseau.ErreurReseau("Historique vide pour %s" % ticker)

    serie, combles = _combler_trous(ticker, horodatages, serie,
                                    ((indicateurs.get("quote") or [{}])[0]).get("close") or [])
    dates, prix = [], []
    for t, p in zip(horodatages, serie):
        if p is None or p <= 0:
            continue
        dates.append(time.strftime("%Y-%m-%d", time.gmtime(t)))
        prix.append(float(p))

    sortie = {
        "dates": dates,
        "prix": prix,
        "devise": (bloc.get("meta") or {}).get("currency"),
    }
    if combles:
        sortie["combles"] = combles
    return _nettoyer(ticker, sortie)


def _nettoyer(ticker, serie):
    """
    Defauts connus des series de Yahoo, corriges ou signales avant tout calcul :
      * meme date deux fois (la barre du jour est parfois repetee) : la derniere est gardee ;
      * unite qui change en cours de serie (pence et livres, facteur 100) : controles.unifier_unite ;
      * seance isolee aberrante : ecartee pour un change ; pour un titre ou une crypto, seulement
        si les barres horaires de ce jour-la la dementent (un vrai mouvement est garde).
    """
    if len(set(serie["dates"])) != len(serie["dates"]):
        par_date = dict(zip(serie["dates"], serie["prix"]))
        serie = dict(serie, dates=sorted(par_date), prix=[par_date[d] for d in sorted(par_date)])
    serie = controles.unifier_unite(serie, ticker)
    if ticker.upper().endswith("=X"):
        return controles.retirer_pics(serie, ticker, "clôtures quotidiennes")
    return controles.retirer_pics(serie, ticker, "clôtures quotidiennes", dementi=lambda jour, prix: _dementi(ticker, jour, prix))


def _dementi(ticker, jour, prix):
    """True si les barres horaires de `jour` contredisent cette cloture ; None si on ne peut pas savoir."""
    if jour < time.strftime("%Y-%m-%d", time.gmtime(time.time() - 700 * 86400)):
        return None                          # Yahoo ne garde les barres horaires que deux ans
    cle = "dementi:%s:%s:%.6g" % (ticker, jour, prix)
    connu = reseau.lire_cache(cle, 30 * 86400)
    if connu is not None:
        return connu.get("dementi")
    try:
        barres = _barres(ticker, "2y", "60m")["barres"]
    except Exception:
        return None
    du_jour = [p for fin, p in barres if time.strftime("%Y-%m-%d", time.gmtime(fin - 1800)) == jour]
    verdict = not (min(du_jour) * 0.97 <= prix <= max(du_jour) * 1.03) if du_jour else None
    reseau.ecrire_cache(cle, {"dementi": verdict})
    return verdict


# ---------------------------------------------------------------------------
# Profil d'un actif
# ---------------------------------------------------------------------------

DELAI_ECHEC_PROFIL = 10 * 60
MODULES_PROFIL = ("price,quoteType,summaryProfile,fundProfile,topHoldings,"
                  "defaultKeyStatistics,financialData,summaryDetail")


def profil(ticker):
    """
    Fiche d'identite complete d'un actif.
    Pour un ETF, inclut le top 10 des lignes et la repartition sectorielle
    quand Yahoo les publie (c'est le cas d'iShares/Vanguard, pas d'Amundi/BNP).
    """
    cle = "profil:%s" % ticker
    cache = reseau.lire_cache(cle, reseau.TTL_LONG)
    if cache is not None:
        return cache

    # Un echec recent n'est pas retente a chaque affichage (10 min) ; il n'est
    # surtout plus mis en cache 3 jours comme une fiche vide : c'etait la cause
    # des chiffres cles (marges, ROE, FCF...) disparus de la page Entreprises
    # pendant des jours apres une coupure reseau ou un jeton Yahoo perime.
    echec = None
    if reseau.lire_cache("profil-echec:%s" % ticker, DELAI_ECHEC_PROFIL) is None:
        for essai in range(2):
            url = reseau.url_yahoo(BASE_RESUME + urllib.parse.quote(ticker), {"modules": MODULES_PROFIL})
            try:
                donnees = reseau.telecharger_json(url)
                resume = donnees.get("quoteSummary") or {}
                bloc = (resume.get("result") or [None])[0]
                echec = None if bloc else ("réponse vide de Yahoo (%s)" % ((resume.get("error") or {}).get("description") or "aucun résultat"))
            except reseau.ErreurReseau as e:
                bloc, echec = None, str(e)
            if bloc or not reseau.refus_crumb(echec) or essai:
                break
            reseau.oublier_crumb()   # jeton refuse : on en negocie un neuf et on reessaie une fois
    else:
        bloc, echec = None, "échec récent, nouvel essai dans quelques minutes"
    if not bloc:
        ancien, quand = reseau.lire_cache_perime(cle)
        if ancien:
            controles.signaler("source", ticker, "Profil Yahoo injoignable (%s) : dernière fiche connue utilisée" % echec,
                               age_heures=round((time.time() - (quand or 0)) / 3600.0, 1))
            return dict(ancien, perime=True, horodatage_cache=quand)
        if "échec récent" not in echec:
            reseau.ecrire_cache("profil-echec:%s" % ticker, echec)
            controles.signaler("source", ticker, "Profil Yahoo injoignable, aucune fiche connue : %s" % echec)
        bloc = {}

    prix_b = bloc.get("price") or {}
    type_b = bloc.get("quoteType") or {}
    societe = bloc.get("summaryProfile") or {}
    fonds = bloc.get("fundProfile") or {}
    top = bloc.get("topHoldings") or {}
    stats = bloc.get("defaultKeyStatistics") or {}
    finance = bloc.get("financialData") or {}
    detail = bloc.get("summaryDetail") or {}

    lignes = []
    for h in (top.get("holdings") or []):
        pct = _valeur(h, "holdingPercent")
        if pct:
            lignes.append({
                "ticker": h.get("symbol"),
                "nom": h.get("holdingName"),
                "poids": pct * 100.0,
            })

    secteurs = {}
    for entree in (top.get("sectorWeightings") or []):
        for code, val in entree.items():
            v = val.get("raw") if isinstance(val, dict) else val
            if v:
                secteurs[secteur_francais(code)] = v * 100.0

    genre = (type_b.get("quoteType") or prix_b.get("quoteType") or "").upper()

    fiche = {
        "ticker": ticker,
        "nom": (prix_b.get("longName") or prix_b.get("shortName")
                or type_b.get("longName") or ticker),
        "type": genre,
        "est_fonds": genre in ("ETF", "MUTUALFUND"),
        "est_indice": genre == "INDEX",
        "est_action": genre == "EQUITY",
        "classe_actif": classe_actif(genre),
        "devise": prix_b.get("currency"),
        "place": prix_b.get("exchangeName") or type_b.get("exchange"),
        "prix": _valeur(prix_b, "regularMarketPrice"),
        "secteur": secteur_francais(societe.get("sector")),
        "industrie": societe.get("industry"),
        "pays": societe.get("country"),
        "salaries": societe.get("fullTimeEmployees"),
        "resume": societe.get("longBusinessSummary"),
        "categorie_fonds": fonds.get("categoryName"),
        "famille_fonds": fonds.get("family"),
        "frais": _valeur(fonds, "feesExpensesInvestment", "annualReportExpenseRatio"),
        "top10": lignes,
        "secteurs": secteurs,
        "capitalisation": _valeur(prix_b, "marketCap") or _valeur(stats, "enterpriseValue"),
        "per": _valeur(detail, "trailingPE") or _valeur(stats, "trailingPE"),
        "per_prevu": _valeur(stats, "forwardPE") or _valeur(detail, "forwardPE"),
        "prix_sur_actif": _valeur(stats, "priceToBook"),
        "prix_sur_ventes": _valeur(stats, "priceToSalesTrailing12Months")
                           or _valeur(detail, "priceToSalesTrailing12Months"),
        "rendement_dividende": (_valeur(detail, "dividendYield")
                                or _valeur(detail, "yield")),
        "beta_yahoo": _valeur(stats, "beta") or _valeur(stats, "beta3Year"),
        "roe": _valeur(finance, "returnOnEquity"),
        "taux_distribution": _valeur(detail, "payoutRatio"),
        "croissance_benefices": _valeur(finance, "earningsGrowth"),
        "marge_nette": _valeur(finance, "profitMargins"),
        "marge_exploitation": _valeur(finance, "operatingMargins"),
        "croissance_ca": _valeur(finance, "revenueGrowth"),
        "marge_brute": _valeur(finance, "grossMargins"),
        "marge_ebitda": _valeur(finance, "ebitdaMargins"),
        "chiffre_affaires": _valeur(finance, "totalRevenue"),
        "flux_tresorerie_libre": _valeur(finance, "freeCashflow"),
        "flux_exploitation": _valeur(finance, "operatingCashflow"),
        "ebitda": _valeur(finance, "ebitda"),
        "dette_totale": _valeur(finance, "totalDebt"),
        "dette_sur_fonds_propres": _valeur(finance, "debtToEquity"),
        "tresorerie": _valeur(finance, "totalCash"),
        "actif_total": _valeur(detail, "totalAssets"),
    }
    if echec:
        fiche["indisponible"] = echec   # fiche vide, non mise en cache : retentee plus tard
        return fiche
    reseau.ecrire_cache(cle, fiche)
    return fiche


def profils_en_lot(tickers, parallelisme=6):
    """Recupere plusieurs profils en parallele (Yahoo tolere ~6 requetes simultanees)."""
    sortie = {}
    if not tickers:
        return sortie

    def _un(t):
        try:
            return t, profil(t)
        except Exception:
            return t, None

    with ThreadPoolExecutor(max_workers=parallelisme) as pool:
        for t, p in pool.map(_un, list(dict.fromkeys(tickers))):
            if p:
                sortie[t] = p
    return sortie


# ---------------------------------------------------------------------------
# Cotations groupees (rapide, jusqu'a ~50 titres par appel)
# ---------------------------------------------------------------------------

def _nombre(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


def variation_depuis_veille(prix, veille):
    """
    (variation, variation %) par rapport a la CLOTURE DE LA VEILLE
    (`regularMarketPreviousClose`), jamais par rapport a l'ouverture ni a
    `chartPreviousClose` : ce dernier est la cloture qui precede la FENETRE
    du graphique demande (sur range=5d, c'est la cloture d'il y a cinq
    seances — verifie le 19/10/2026 : 336,64 au lieu de 342,00 pour AAPL).
    """
    prix, veille = _nombre(prix), _nombre(veille)
    if prix is None or not veille:
        return None, None
    return prix - veille, (prix / veille - 1.0) * 100.0


def decalage_paris(instant):
    """Secondes d'avance de Paris sur UTC a cet instant (epoch) : heure d'ete du dernier dimanche
    de mars 1 h UTC au dernier dimanche d'octobre 1 h UTC. Sans base de fuseaux (absente de Windows)."""
    annee = time.gmtime(instant).tm_year

    def bascule(mois):
        fin = calendar.timegm((annee, mois, 31, 1, 0, 0))
        return fin - ((time.gmtime(fin).tm_wday + 1) % 7) * 86400
    return 7200 if bascule(3) <= instant < bascule(10) else 3600


def jour_paris(instant=None):
    """« aaaa-mm-jj » : date a Paris de cet instant (maintenant par defaut)."""
    instant = time.time() if instant is None else instant
    return time.strftime("%Y-%m-%d", time.gmtime(instant + decalage_paris(instant)))


def minuit_paris(maintenant=None):
    """Instant (epoch) de minuit, ce matin, a Paris : debut de la « variation du jour »."""
    maintenant = time.time() if maintenant is None else maintenant
    minuit_utc = calendar.timegm(time.strptime(jour_paris(maintenant), "%Y-%m-%d"))
    # Le decalage est celui de minuit meme : le jour du changement d'heure, il differe de l'apres-midi
    return minuit_utc - decalage_paris(minuit_utc - 3600)


def seance_du_jour(heure, maintenant=None):
    """
    La derniere cotation reguliere (`regularMarketTime`) date-t-elle
    d'AUJOURD'HUI, a l'heure de PARIS (la journee affichee va de minuit a 23 h 59) ?
    Non tant que la place n'a pas ouvert : Yahoo garde alors la variation de
    la seance precedente (verifie le 02/11/2026 a 9 h : META et MC.PA
    montraient encore celle du vendredi). Apres la cloture, oui jusqu'a minuit : une
    place fermee garde sa variation du jour. Le bitcoin cote en continu : oui.
    None si la donnee manque.
    """
    if not isinstance(heure, (int, float)):
        return None
    return jour_paris(heure) == jour_paris(maintenant)


def cours_a_minuit(ticker, maintenant=None):
    """
    Dernier cours connu a minuit (Paris) d'un actif qui cote la NUIT (crypto, change) :
    cloture de la derniere barre de 5 minutes terminee a minuit. Leur « cloture de la
    veille » chez Yahoo est le cours de 0 h UTC, soit 1 h (ou 2 h l'ete) a Paris.
    Les titres de bourse n'en ont pas besoin : a minuit leur place est fermee, c'est
    leur cloture officielle de la veille. None si inconnu (jamais un cours posterieur).
    """
    maintenant = time.time() if maintenant is None else maintenant
    minuit = minuit_paris(maintenant)
    cle = "minuit:%s:%d" % (ticker, minuit)
    connu = reseau.lire_cache(cle, 2 * 86400)
    if connu:
        return connu
    try:
        barres = _barres(ticker, "5d", "5m")["barres"]
    except Exception:
        return None
    avant = [p for fin, p in barres if fin <= minuit]
    if not avant:
        return None
    if maintenant > minuit + 1800:       # la barre de minuit est definitive
        reseau.ecrire_cache(cle, avant[-1])
    return avant[-1]


def _hors_seance(q, prefixe, reference):
    """
    Cours pre-marche (`preMarket*`) ou apres-marche (`postMarket*`). Yahoo ne
    les publie que pour certaines places (Etats-Unis : `hasPrePostMarketData`) ;
    ailleurs les champs sont absents ou nuls et l'on renvoie None (« n.d. »).
    La variation est rapportee au dernier cours de la seance reguliere.
    """
    prix = _nombre(q.get(prefixe + "Price"))
    if prix is None:
        return None
    ref = _nombre(reference)
    return {"prix": prix, "heure": q.get(prefixe + "Time"),
            "variation": prix - ref if ref else None,
            "variation_pct": (prix / ref - 1.0) * 100.0 if ref else None}


def convertir_cotation(q):
    """Une reponse Yahoo v7/quote -> le dictionnaire utilise partout dans le logiciel."""
    # Unites verifiees sur une vraie reponse (18/10/2026) :
    # `dividendYield` est en POURCENT (5.76 pour Engie), alors que
    # `trailingAnnualDividendYield` est une fraction. Le premier est
    # retenu, ramene en fraction comme le reste du logiciel.
    rdt = q.get("dividendYield")
    prix, veille = q.get("regularMarketPrice"), q.get("regularMarketPreviousClose")
    variation, variation_pct = variation_depuis_veille(prix, veille)
    decalage = q.get("gmtOffSetMilliseconds")
    decalage = decalage / 1000.0 if isinstance(decalage, (int, float)) else None
    return {
        "ticker": q.get("symbol"),
        "nom": q.get("longName") or q.get("shortName") or q.get("symbol"),
        "prix": prix,
        "devise": q.get("currency"),
        "place": q.get("fullExchangeName"),
        "capitalisation": q.get("marketCap"),
        "per": q.get("trailingPE"),
        "per_prevu": q.get("forwardPE"),
        "prix_sur_actif": q.get("priceToBook"),
        "rendement_dividende": (rdt / 100.0) if isinstance(rdt, (int, float)) else None,
        "dividende_par_action": q.get("dividendRate") or q.get("trailingAnnualDividendRate"),
        "variation_an": q.get("fiftyTwoWeekChangePercent"),
        "type": (q.get("quoteType") or "").upper(),
        "bpa": q.get("epsTrailingTwelveMonths"),
        "variation_jour": variation,
        "variation_jour_pct": variation_pct,
        "cloture_veille": veille,
        "heure_cotation": q.get("regularMarketTime"),
        "decalage_place": decalage,            # secondes, heure de la place - UTC
        "seance_du_jour": seance_du_jour(q.get("regularMarketTime")),
        "etat_marche": q.get("marketState"),
        "pre_marche": _hors_seance(q, "preMarket", prix),
        "apres_marche": _hors_seance(q, "postMarket", prix),
        "volume": q.get("regularMarketVolume"),
        "plus_haut_52s": q.get("fiftyTwoWeekHigh"),
        "plus_bas_52s": q.get("fiftyTwoWeekLow"),
        "devise_comptes": q.get("financialCurrency"),
        "code_place": q.get("exchange"),
        "differe_minutes": q.get("exchangeDataDelayedBy"),
        "perime": bool(q.get("_perime")),
        "horodatage_cache": q.get("_horodatage_cache"),
    }


def lot_cotations(tickers, taille_lot=40, fraicheur=None, paralleles=4):
    """
    Cotations + quelques fondamentaux pour une liste de titres.
    Bien plus rapide que profil() quand on a des centaines de lignes
    a documenter (cas du look-through).

    `fraicheur` : age maximal accepte pour une cotation en cache, en
    secondes (30 min par defaut ; la watchlist demande moins d'une minute).
    """
    sortie = {}
    tickers = [t for t in dict.fromkeys(tickers) if t]
    if not tickers:
        return sortie

    lots = [tickers[i:i + taille_lot] for i in range(0, len(tickers), taille_lot)]

    def _un_lot(lot):
        cle = "cotations:" + ",".join(sorted(lot))
        cache = reseau.lire_cache(cle, fraicheur or reseau.TTL_COURT)
        if cache is not None:
            return cache
        try:
            url = reseau.url_yahoo(BASE_QUOTE, {"symbols": ",".join(lot)})
            donnees = reseau.telecharger_json(url)
        except reseau.ErreurReseau:
            # Hors ligne : derniere cotation connue de CHAQUE titre (le lot
            # demande aujourd'hui n'est pas forcement celui d'hier), signalee
            # comme perimee avec son heure.
            anciens = []
            for t in lot:
                ancien, quand = reseau.lire_cache_perime("cotation:" + t)
                if ancien:
                    anciens.append(dict(ancien, _perime=True, _horodatage_cache=quand))
            return anciens
        bloc = donnees.get("quoteResponse") or donnees.get("quoteResult") or {}
        res = bloc.get("result") or []
        # Yahoo repond parfois « EUR=X » a qui demande « USDEUR=X » (une fois sur quatre environ,
        # constate le 22/12/2026) : le cours du dollar disparaissait alors de la variation du jour.
        for q in res:
            if q.get("symbol") not in lot and "USD%s" % q.get("symbol") in lot:
                q["symbol"] = "USD%s" % q["symbol"]
        reseau.ecrire_cache(cle, res)
        for q in res:
            if q.get("symbol"):
                reseau.ecrire_cache("cotation:" + q["symbol"], q)
        return res

    with ThreadPoolExecutor(max_workers=paralleles) as pool:
        for res in pool.map(_un_lot, lots):
            for q in res or []:
                s = q.get("symbol")
                if not s:
                    continue
                sortie[s] = convertir_cotation(q)
    return sortie


# ---------------------------------------------------------------------------
# Changes
# ---------------------------------------------------------------------------

def taux_change(depuis, vers):
    """Taux de conversion 1 unite de `depuis` -> `vers`. Gere les pence (GBp)."""
    if not depuis or not vers:
        return 1.0

    facteur = 1.0
    if depuis == "GBp":
        depuis, facteur = "GBP", 0.01
    if vers == "GBp":
        vers, facteur = "GBP", facteur * 100.0
    if depuis == vers:
        return facteur

    cle = "change:%s%s" % (depuis, vers)
    cache = reseau.lire_cache(cle, reseau.TTL_COURT)
    if cache is not None:
        return cache * facteur

    try:
        h = historique("%s%s=X" % (depuis, vers), periode="5d")
        taux = controles.dernier_taux_plausible("%s%s=X" % (depuis, vers), h["prix"])[0]
    except Exception:
        taux = None

    if not taux:  # on tente le sens inverse
        try:
            h = historique("%s%s=X" % (vers, depuis), periode="5d")
            inverse = controles.dernier_taux_plausible("%s%s=X" % (vers, depuis), h["prix"])[0]
            taux = 1.0 / inverse if inverse else None
        except Exception:
            taux = None

    taux = _change_verifie(depuis, vers, taux)[0]
    if not taux:
        # Repli historique de ce module : 1,0. On ne le met PAS en cache,
        # sinon taux_change_detail() le prendrait pour un vrai taux.
        return 1.0 * facteur
    reseau.ecrire_cache(cle, taux)
    return taux * facteur


def _change_verifie(depuis, vers, taux):
    """Taux de Yahoo confronte au taux officiel de la BCE : (taux, date BCE si remplace)."""
    retenu, date_bce, ecart = secours.confronter_change(depuis, vers, taux)
    if date_bce:
        controles.signaler("change", "%s%s" % (depuis, vers),
                           "Taux Yahoo absent : taux officiel de la BCE utilisé" if not taux else
                           "Taux Yahoo écarté (trop loin du taux officiel de la BCE, utilisé à sa place)",
                           yahoo=taux, bce=retenu, date=date_bce, ecart_pct=ecart)
    return retenu, date_bce


def taux_change_detail(depuis, vers):
    """
    Comme taux_change(), mais sans jamais inventer un taux de 1.

    taux_change() retombe sur 1,0 quand tout echoue : acceptable pour un
    calcul de poids approximatif, faux pour une valorisation (un dollar n'est
    pas un euro). Ici on renvoie {"taux": None} plutot qu'une valeur fausse,
    et on signale un taux tire d'un cache perime.
    """
    if not depuis or not vers:
        return {"taux": None, "perime": False, "horodatage": None}
    facteur = 1.0
    if depuis == "GBp":
        depuis, facteur = "GBP", 0.01
    if vers == "GBp":
        vers, facteur = "GBP", facteur * 100.0
    if depuis == vers:
        return {"taux": facteur, "perime": False, "horodatage": None}

    cle = "change:%s%s" % (depuis, vers)
    frais = reseau.lire_cache(cle, reseau.TTL_COURT)
    if frais:
        return {"taux": frais * facteur, "perime": False, "horodatage": None}

    for paire, inverse in (("%s%s=X" % (depuis, vers), False),
                           ("%s%s=X" % (vers, depuis), True)):
        try:
            h = historique(paire, periode="5d")
            # Dernier taux confronte aux seances precedentes : un taux aberrant
            # (inverse, mauvaise echelle) gonflerait toutes les lignes en devise.
            lu, ecarte = controles.dernier_taux_plausible(paire, h["prix"])
            if lu:
                taux = 1.0 / lu if inverse else lu
                officiel, date_bce = _change_verifie(depuis, vers, taux)
                if date_bce:
                    return {"taux": officiel * facteur, "perime": False, "horodatage": None,
                            "source": "BCE", "date_bce": date_bce, "ecarte_bce": True}
                if not ecarte and not h.get("perime"):
                    reseau.ecrire_cache(cle, taux)
                return {"taux": taux * facteur, "perime": bool(ecarte or h.get("perime")),
                        "horodatage": h.get("horodatage_cache"), "ecarte": ecarte}
        except Exception:
            continue

    officiel, date_bce = _change_verifie(depuis, vers, None)      # Yahoo muet
    if officiel:
        return {"taux": officiel * facteur, "perime": False, "horodatage": None, "source": "BCE", "date_bce": date_bce}
    ancien, quand = reseau.lire_cache_perime(cle)
    if ancien:
        return {"taux": ancien * facteur, "perime": True, "horodatage": quand}
    return {"taux": None, "perime": False, "horodatage": None}


def rechercher(texte, limite=12):
    """
    Recherche de ticker par nom (aide a la saisie) ou par ISIN (imports).
    Mise en cache 3 jours : un ISIN ne change pas de cotation d'un jour a
    l'autre, et un import en declenche une vingtaine.
    """
    cle = "recherche:%s:%d" % (texte.strip().upper(), limite)
    cache = reseau.lire_cache(cle, reseau.TTL_LONG)
    if cache is not None:
        return cache
    url = BASE_RECHERCHE + "?" + urllib.parse.urlencode({
        "q": texte, "quotesCount": limite, "newsCount": 0,
        "listsCount": 0, "enableFuzzyQuery": "false",
    })
    try:
        donnees = reseau.telecharger_json(url)
    except reseau.ErreurReseau:
        return []
    sortie = []
    for q in (donnees.get("quotes") or []):
        if not q.get("symbol"):
            continue
        sortie.append({
            "ticker": q.get("symbol"),
            "nom": q.get("longname") or q.get("shortname") or "",
            "type": (q.get("quoteType") or "").upper(),
            "classe": classe_actif(q.get("quoteType")),
            "place": q.get("exchDisp"),
        })
    reseau.ecrire_cache(cle, sortie[:limite])
    return sortie[:limite]


# ---------------------------------------------------------------------------
# Historique de resultats (pour la croissance annualisee des benefices)
# ---------------------------------------------------------------------------

BASE_SERIES = ("https://query2.finance.yahoo.com/ws/fundamentals-timeseries/"
               "v1/finance/timeseries/")


def benefices_annuels(ticker):
    """
    Resultat net par exercice, le plus loin possible dans le passe.

    Yahoo n'expose gratuitement que quatre exercices, ce qui permet une
    croissance annualisee sur trois ans. Pour les societes americaines,
    `risques_sec.benefices_annuels_sec()` remonte bien plus loin : c'est
    elle qu'on privilegie quand elle repond.

    Retourne [(annee, resultat), ...] trie par annee croissante.
    """
    cle = "benefices:%s" % ticker
    cache = reseau.lire_cache(cle, reseau.TTL_LONG)
    if cache is not None:
        return cache

    fin = int(time.time())
    debut = fin - 3600 * 24 * 365 * 9
    url = (BASE_SERIES + urllib.parse.quote(ticker) + "?" + urllib.parse.urlencode({
        "symbol": ticker, "type": "annualNetIncome,annualDilutedEPS",
        "period1": debut, "period2": fin,
    }))
    try:
        donnees = reseau.telecharger_json(url, delai=40)
    except reseau.ErreurReseau:
        return []

    points = {}
    for bloc in ((donnees.get("timeseries") or {}).get("result") or []):
        if "annualNetIncome" not in bloc:
            continue
        for entree in bloc["annualNetIncome"]:
            if not entree:
                continue
            date = entree.get("asOfDate")
            valeur = (entree.get("reportedValue") or {}).get("raw")
            if date and valeur is not None:
                points[date[:4]] = valeur

    sortie = sorted(points.items())
    reseau.ecrire_cache(cle, sortie)
    return sortie


def croissance_annualisee(points, annees_voulues=5):
    """
    Taux de croissance annuel moyen d'une serie (annee, valeur).

    Retourne (taux en %, nombre d'annees couvertes) ou (None, 0).

    Une croissance annualisee n'a pas de sens si le point de depart est
    negatif ou nul : on avance alors jusqu'au premier exercice positif.
    """
    if not points or len(points) < 2:
        return None, 0

    utiles = points[-(annees_voulues + 1):]
    while len(utiles) >= 2 and utiles[0][1] <= 0:
        utiles = utiles[1:]
    if len(utiles) < 2:
        return None, 0

    debut, fin = utiles[0][1], utiles[-1][1]
    duree = int(utiles[-1][0]) - int(utiles[0][0])
    if duree <= 0 or debut <= 0:
        return None, 0
    if fin <= 0:
        return -100.0, duree      # le resultat est devenu negatif

    try:
        return (((fin / debut) ** (1.0 / duree)) - 1.0) * 100.0, duree
    except (ValueError, OverflowError, ZeroDivisionError):
        return None, 0
