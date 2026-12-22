# -*- coding: utf-8 -*-
"""
risque.py — Analyse de risque du portefeuille.

Produit quatre blocs :
  - matrices de correlation sur plusieurs periodes
  - indicateurs de risque ligne par ligne (volatilite, beta, Sharpe, VaR...)
  - tableau des pertes maximales (drawdowns) et de leur duree
  - decomposition de la contribution de chaque ligne au risque total

Point important sur la contribution au risque : le poids d'une ligne et sa
part de risque sont deux choses differentes. Une ligne qui pese 10 % mais qui
est tres volatile et correlee au reste peut porter 25 % du risque. C'est ce
que cette decomposition met en evidence.
"""

import datetime

import calculs

PERIODES_CORRELATION = [
    ("1 mois", 21),
    ("3 mois", 63),
    ("1 an", 252),
    ("3 ans", 756),
    ("5 ans", 1260),
]


# ---------------------------------------------------------------------------
# Alignement des series
# ---------------------------------------------------------------------------

def aligner(lignes, nb_jours=None):
    """
    Ramene toutes les lignes sur les memes dates.
    Retourne (dates, {ticker: [prix...]}) restreint aux `nb_jours` derniers.
    """
    valides = [l for l in lignes if len(l.get("serie") or []) > 5]
    if len(valides) == 0:
        return [], {}

    communes = set(valides[0]["dates"])
    for l in valides[1:]:
        communes &= set(l["dates"])
    dates = sorted(communes)
    if nb_jours:
        dates = dates[-(nb_jours + 1):]
    if len(dates) < 5:
        return [], {}

    series = {}
    for l in valides:
        carte = dict(zip(l["dates"], l["serie"]))
        series[l["ticker"]] = [carte[d] for d in dates]
    return dates, series


# ---------------------------------------------------------------------------
# Matrices de correlation
# ---------------------------------------------------------------------------

MIN_CHEVAUCHEMENT = 20   # seances minimales pour qu'une correlation ait un sens


def matrices_correlation(lignes):
    """
    Une matrice par periode, calculee PAIRE PAR PAIRE.

    Pourquoi paire par paire plutot que sur les seances communes a tout le
    portefeuille ? Parce qu'une intersection globale fait payer a toutes les
    paires le defaut d'une seule ligne. Une societe introduite en bourse il y
    a six mois reduirait a six mois l'historique de la correlation entre deux
    lignes cotees depuis dix ans — alors que ces deux-la ont dix ans de
    donnees communes.

    Chaque cellule utilise donc les seances ou LES DEUX lignes concernees ont
    reellement cote. Aucune valeur n'est inventee, aucune journee a rendement
    nul n'est ajoutee : les seances non communes sont simplement omises du
    calcul de cette cellule.

    Quand deux lignes n'ont pas au moins MIN_CHEVAUCHEMENT seances communes
    sur la periode, la cellule vaut None : l'interface l'affiche grisee plutot
    que de montrer un chiffre qui n'aurait pas de sens.
    """
    cartes, ordre = {}, []
    for l in lignes:
        if len(l.get("serie") or []) > 5:
            cartes[l["ticker"]] = dict(zip(l["dates"], l["serie"]))
            ordre.append(l["ticker"])
    if len(ordre) < 1:
        return []

    union = sorted({d for c in cartes.values() for d in c})

    sortie = []
    fin = datetime.date.fromisoformat(union[-1][:10])
    for libelle, jours in PERIODES_CORRELATION:
        # Fenetre CALENDAIRE (252 seances ~ 365 jours) : compter des dates de
        # l'union ne marche pas des qu'une ligne cote le week-end (crypto) —
        # « 1 an » ne couvrait alors que huit mois.
        debut = (fin - datetime.timedelta(days=round(jours * 365 / 252))).isoformat()
        fenetre = [d for d in union if d[:10] >= debut] if union[0][:10] < debut else union
        if len(fenetre) < max(10, jours // 4):
            continue
        ensemble = set(fenetre)

        n = len(ordre)
        matrice = [[None] * n for _ in range(n)]
        chevauchement = [[0] * n for _ in range(n)]

        # Seances reellement cotees par chaque ligne dans la fenetre
        presentes = {t: sorted(ensemble & set(cartes[t])) for t in ordre}

        for i in range(n):
            chevauchement[i][i] = len(presentes[ordre[i]])
            matrice[i][i] = 1.0 if len(presentes[ordre[i]]) >= 2 else None
            for j in range(i + 1, n):
                communes = sorted(set(presentes[ordre[i]]) & set(presentes[ordre[j]]))
                chevauchement[i][j] = chevauchement[j][i] = len(communes)
                if len(communes) < MIN_CHEVAUCHEMENT:
                    continue
                ra = calculs.rendements([cartes[ordre[i]][d] for d in communes])
                rb = calculs.rendements([cartes[ordre[j]][d] for d in communes])
                r = calculs.correlation(ra, rb)
                matrice[i][j] = matrice[j][i] = r

        valeurs = [matrice[i][j] for i in range(n) for j in range(i + 1, n)
                   if matrice[i][j] is not None]
        manquantes = sum(1 for i in range(n) for j in range(i + 1, n)
                         if matrice[i][j] is None)

        sortie.append({
            "periode": libelle,
            "jours": sum(1 for d in fenetre if datetime.date.fromisoformat(d[:10]).weekday() < 5) - 1,
            "debut": fenetre[0],
            "fin": fenetre[-1],
            "tickers": ordre,
            "noms": {l["ticker"]: l["nom"] for l in lignes if l["ticker"] in cartes},
            "matrice": matrice,
            "chevauchement": chevauchement,
            "paires_incalculables": manquantes,
            "seuil_seances": MIN_CHEVAUCHEMENT,
            "correlation_moyenne": calculs.moyenne(valeurs) if valeurs else None,
            "correlation_max": max(valeurs) if valeurs else None,
            "correlation_min": min(valeurs) if valeurs else None,
        })
    return sortie


# ---------------------------------------------------------------------------
# Indicateurs ligne par ligne
# ---------------------------------------------------------------------------

def indicateurs(lignes, serie_portefeuille=None, ticker_reference=None):
    """
    Volatilite, beta, Sharpe, Sortino, VaR, perte maximale pour chaque ligne,
    et pour le portefeuille dans son ensemble.

    Le beta est calcule contre la ligne de reference si elle est fournie,
    sinon contre le portefeuille lui-meme.
    """
    dates, series = aligner(lignes)
    reference = None
    if ticker_reference and ticker_reference in series:
        reference = calculs.rendements(series[ticker_reference])
    elif serie_portefeuille:
        reference = calculs.rendements(serie_portefeuille)

    sortie = []
    for l in lignes:
        prix = l.get("serie") or []
        if len(prix) < 30:
            sortie.append({"ticker": l["ticker"], "nom": l["nom"], "insuffisant": True})
            continue

        rends = calculs.rendements(prix)
        aligne = series.get(l["ticker"])
        rends_alignes = calculs.rendements(aligne) if aligne else rends

        b = None
        if reference and len(rends_alignes) == len(reference):
            b = calculs.beta(rends_alignes, reference)

        sortie.append({
            "ticker": l["ticker"],
            "nom": l["nom"],
            "poids": l.get("poids"),
            "volatilite": calculs.volatilite_annualisee(rends),
            "beta": b,
            "sharpe": calculs.ratio_sharpe(rends),
            "sortino": calculs.ratio_sortino(rends),
            "var_95": calculs.var_historique(rends, 0.95),
            "cvar_95": calculs.cvar_historique(rends, 0.95),
            "perte_max": calculs.drawdown_max(prix),
            "perte_actuelle": calculs.serie_drawdown(prix)[-1] if prix else None,
            "jours_historique": len(prix),
            "insuffisant": False,
        })
    return sortie


SEUIL_RISQUE = 30   # seances minimales pour annualiser une volatilite


def indicateurs_portefeuille(dates, serie, lignes):
    """
    Les memes mesures, mais pour le portefeuille consolide.

    Sur une fenetre courte (un mois, soit une vingtaine de seances), la
    performance et la perte maximale restent parfaitement calculables, alors
    qu'annualiser une volatilite n'aurait aucun sens. On separe donc les deux :
    ce qui est mesurable est affiche, le reste vaut None et l'interface
    l'indique. Renvoyer un bloc vide priverait l'utilisateur d'informations
    justes simplement parce que d'autres ne le sont pas.
    """
    if len(serie) < 3:
        return {"insuffisant": True}

    rends = calculs.rendements(serie)
    dd = calculs.serie_drawdown(serie)
    assez = len(serie) >= SEUIL_RISQUE

    if not assez:
        return {
            "insuffisant": False,
            "risque_fiable": False,
            "seuil_risque": SEUIL_RISQUE,
            "debut": dates[0], "fin": dates[-1], "jours": len(dates),
            "performance_totale": calculs.performance_cumulee(serie),
            "performance_annualisee": None,
            "volatilite": None, "sharpe": None, "sortino": None,
            "var_95": None, "cvar_95": None,
            "perte_max": min(dd) if dd else None,
            "perte_actuelle": dd[-1] if dd else None,
            "meilleur_jour": max(rends) * 100.0 if rends else None,
            "pire_jour": min(rends) * 100.0 if rends else None,
            "jours_positifs": ((sum(1 for r in rends if r > 0) / len(rends) * 100.0)
                               if rends else None),
        }

    return {
        "insuffisant": False,
        "risque_fiable": True,
        "seuil_risque": SEUIL_RISQUE,
        "debut": dates[0],
        "fin": dates[-1],
        "jours": len(dates),
        "performance_totale": calculs.performance_cumulee(serie),
        "performance_annualisee": calculs.performance_annualisee(serie, len(serie)),
        "volatilite": calculs.volatilite_annualisee(rends),
        "sharpe": calculs.ratio_sharpe(rends),
        "sortino": calculs.ratio_sortino(rends),
        "var_95": calculs.var_historique(rends, 0.95),
        "cvar_95": calculs.cvar_historique(rends, 0.95),
        "perte_max": min(dd) if dd else None,
        "perte_actuelle": dd[-1] if dd else None,
        "meilleur_jour": max(rends) * 100.0 if rends else None,
        "pire_jour": min(rends) * 100.0 if rends else None,
        "jours_positifs": (sum(1 for r in rends if r > 0) / len(rends) * 100.0) if rends else None,
    }


# ---------------------------------------------------------------------------
# Pertes maximales
# ---------------------------------------------------------------------------

def tableau_drawdown(lignes, dates_pf=None, serie_pf=None, nb_episodes=5):
    """Perte maximale par ligne + les pires episodes du portefeuille."""
    par_ligne = []
    for l in lignes:
        prix = l.get("serie") or []
        if len(prix) < 30:
            continue
        dd = calculs.serie_drawdown(prix)
        episodes = calculs.episodes_drawdown(l["dates"], prix, nb=1)
        pire = episodes[0] if episodes else None
        par_ligne.append({
            "ticker": l["ticker"],
            "nom": l["nom"],
            "poids": l.get("poids"),
            "perte_max": min(dd),
            "perte_actuelle": dd[-1],
            "date_creux": pire["creux"] if pire else None,
            "jours_baisse": pire["jours_baisse"] if pire else None,
            "jours_recuperation": pire["jours_recuperation"] if pire else None,
            "recupere": pire["recupere"] if pire else None,
        })
    par_ligne.sort(key=lambda x: x["perte_max"])

    episodes_pf = []
    if dates_pf and serie_pf and len(serie_pf) > 30:
        episodes_pf = calculs.episodes_drawdown(dates_pf, serie_pf, nb=nb_episodes)

    return {"par_ligne": par_ligne, "episodes_portefeuille": episodes_pf}


# ---------------------------------------------------------------------------
# Contribution au risque
# ---------------------------------------------------------------------------

def contribution_au_risque(lignes):
    """
    Repartit le risque total du portefeuille entre ses lignes.

    Retourne pour chaque ligne son poids, sa part du risque, et l'ecart
    entre les deux (positif = la ligne consomme plus de risque que sa taille).
    """
    dates, series = aligner(lignes)
    tickers = [t for t in series.keys()]
    if len(tickers) < 1 or len(dates) < 30:
        return {"disponible": False, "lignes": []}

    carte_poids = {l["ticker"]: (l.get("poids") or 0.0) for l in lignes}
    total = sum(carte_poids.get(t, 0.0) for t in tickers) or 1.0
    poids = [carte_poids.get(t, 0.0) / total for t in tickers]

    rends = [calculs.rendements(series[t]) for t in tickers]
    cov = calculs.matrice_covariance(rends)
    vol_pf = calculs.volatilite_portefeuille(poids, cov)
    parts = calculs.contribution_risque(poids, cov)

    noms = {l["ticker"]: l["nom"] for l in lignes}
    vol_individuelles = [calculs.volatilite_annualisee(r) for r in rends]

    # Volatilite qu'aurait le portefeuille sans aucun effet de diversification
    vol_ponderee = sum(p * (v or 0.0) for p, v in zip(poids, vol_individuelles))

    sortie = []
    for i, t in enumerate(tickers):
        sortie.append({
            "ticker": t,
            "nom": noms.get(t, t),
            "poids": poids[i] * 100.0,
            "volatilite": vol_individuelles[i],
            "contribution_marginale": parts[i]["mctr"],
            "contribution_absolue": parts[i]["cctr"],
            "part_du_risque": parts[i]["part"],
            "ecart": (parts[i]["part"] - poids[i] * 100.0)
                     if parts[i]["part"] is not None else None,
        })
    sortie.sort(key=lambda x: -(x["part_du_risque"] or 0))

    return {
        "disponible": True,
        "periode_jours": len(dates) - 1,
        "debut": dates[0],
        "fin": dates[-1],
        "volatilite_portefeuille": vol_pf,
        "volatilite_sans_diversification": vol_ponderee,
        "gain_diversification": (vol_ponderee - vol_pf) if vol_pf else None,
        "lignes": sortie,
    }
