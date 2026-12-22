# -*- coding: utf-8 -*-
"""
calculs.py — Toutes les mathematiques financieres du logiciel.

Ce module n'utilise QUE la bibliotheque standard de Python (pas de numpy,
pas de pandas). C'est volontaire : le logiciel doit pouvoir tourner chez
n'importe qui sans installation.

Convention utilisee partout :
  - une "serie de prix" est une liste de flottants, du plus ancien au plus recent
  - un "rendement" est un rendement simple : (p1 - p0) / p0
  - JOURS_BOURSE = 252 jours de cotation par an (standard de place)
"""

import math

JOURS_BOURSE = 252


# ---------------------------------------------------------------------------
# Statistiques de base
# ---------------------------------------------------------------------------

def moyenne(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else 0.0


def variance(xs, echantillon=True):
    """Variance. echantillon=True -> division par (n-1), norme statistique."""
    xs = [x for x in xs if x is not None]
    n = len(xs)
    if n < 2:
        return 0.0
    m = moyenne(xs)
    d = n - 1 if echantillon else n
    return sum((x - m) ** 2 for x in xs) / d


def ecart_type(xs, echantillon=True):
    return math.sqrt(variance(xs, echantillon))


def covariance(xs, ys, echantillon=True):
    paires = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    n = len(paires)
    if n < 2:
        return 0.0
    mx = moyenne([p[0] for p in paires])
    my = moyenne([p[1] for p in paires])
    d = n - 1 if echantillon else n
    return sum((x - mx) * (y - my) for x, y in paires) / d


def correlation(xs, ys):
    """Coefficient de correlation de Pearson, entre -1 et +1."""
    sx, sy = ecart_type(xs), ecart_type(ys)
    if sx == 0 or sy == 0:
        return None
    r = covariance(xs, ys) / (sx * sy)
    return max(-1.0, min(1.0, r))


# ---------------------------------------------------------------------------
# Rendements
# ---------------------------------------------------------------------------

def rendements(prix):
    """Transforme une serie de prix en serie de rendements simples."""
    out = []
    for i in range(1, len(prix)):
        p0, p1 = prix[i - 1], prix[i]
        if p0 and p1 and p0 > 0:
            out.append((p1 - p0) / p0)
        else:
            out.append(0.0)
    return out


def performance_cumulee(prix):
    """Performance totale sur toute la serie, en pourcentage."""
    if len(prix) < 2 or not prix[0]:
        return None
    return (prix[-1] / prix[0] - 1.0) * 100.0


def performance_annualisee(prix, nb_jours_bourse):
    """Performance annualisee (CAGR) a partir d'une serie de prix."""
    if len(prix) < 2 or not prix[0] or prix[0] <= 0 or nb_jours_bourse <= 0:
        return None
    annees = nb_jours_bourse / JOURS_BOURSE
    if annees <= 0:
        return None
    ratio = prix[-1] / prix[0]
    if ratio <= 0:
        return None
    try:
        return ((ratio ** (1.0 / annees)) - 1.0) * 100.0
    except (ValueError, OverflowError, ZeroDivisionError):
        return None


def volatilite_annualisee(rends):
    """Ecart-type des rendements journaliers, annualise (x racine de 252)."""
    if len(rends) < 2:
        return None
    return ecart_type(rends) * math.sqrt(JOURS_BOURSE) * 100.0


# ---------------------------------------------------------------------------
# Mesures de risque
# ---------------------------------------------------------------------------

def beta(rends_actif, rends_marche):
    """Sensibilite de l'actif aux mouvements du marche. 1 = bouge comme l'indice."""
    v = variance(rends_marche)
    if v == 0:
        return None
    return covariance(rends_actif, rends_marche) / v


def alpha_annualise(rends_actif, rends_marche, taux_sans_risque=0.02):
    """Alpha de Jensen annualise : sur-performance non expliquee par le beta."""
    b = beta(rends_actif, rends_marche)
    if b is None:
        return None
    rf_j = taux_sans_risque / JOURS_BOURSE
    ra = moyenne(rends_actif)
    rm = moyenne(rends_marche)
    return (ra - rf_j - b * (rm - rf_j)) * JOURS_BOURSE * 100.0


def ratio_sharpe(rends, taux_sans_risque=0.02):
    """Rendement excedentaire par unite de volatilite totale."""
    if len(rends) < 2:
        return None
    s = ecart_type(rends)
    if s == 0:
        return None
    rf_j = taux_sans_risque / JOURS_BOURSE
    return ((moyenne(rends) - rf_j) / s) * math.sqrt(JOURS_BOURSE)


def ratio_sortino(rends, taux_sans_risque=0.02):
    """Comme Sharpe mais ne penalise que la volatilite baissiere."""
    if len(rends) < 2:
        return None
    rf_j = taux_sans_risque / JOURS_BOURSE
    negatifs = [r - rf_j for r in rends if r - rf_j < 0]
    if not negatifs:
        return None
    dd = math.sqrt(sum(x ** 2 for x in negatifs) / len(rends))
    if dd == 0:
        return None
    return ((moyenne(rends) - rf_j) / dd) * math.sqrt(JOURS_BOURSE)


def var_historique(rends, seuil=0.95):
    """VaR historique : perte journaliere depassee seulement (1-seuil) du temps."""
    if len(rends) < 20:
        return None
    tries = sorted(rends)
    idx = int((1.0 - seuil) * len(tries))
    return tries[max(0, min(idx, len(tries) - 1))] * 100.0


def cvar_historique(rends, seuil=0.95):
    """CVaR (expected shortfall) : perte moyenne dans les pires cas."""
    if len(rends) < 20:
        return None
    tries = sorted(rends)
    idx = max(1, int((1.0 - seuil) * len(tries)))
    return moyenne(tries[:idx]) * 100.0


# ---------------------------------------------------------------------------
# Pertes maximales (drawdowns)
# ---------------------------------------------------------------------------

def serie_drawdown(prix):
    """Pour chaque date, l'ecart en % par rapport au plus haut atteint avant."""
    out, sommet = [], None
    for p in prix:
        if p is None or p <= 0:
            out.append(0.0)
            continue
        sommet = p if sommet is None else max(sommet, p)
        out.append((p / sommet - 1.0) * 100.0)
    return out


def drawdown_max(prix):
    dd = serie_drawdown(prix)
    return min(dd) if dd else 0.0


def episodes_drawdown(dates, prix, nb=5, seuil=-3.0):
    """
    Decoupe l'historique en episodes de baisse : depart au sommet,
    creux, puis retour au sommet precedent (ou 'en cours').

    Retourne les `nb` episodes les plus severes.
    """
    if not prix or len(prix) != len(dates):
        return []

    episodes = []
    sommet = prix[0]
    i_sommet = 0
    i_creux = 0
    creux = prix[0]
    en_baisse = False

    for i, p in enumerate(prix):
        if p is None or p <= 0:
            continue
        if p >= sommet:
            # On vient de retrouver le sommet : l'episode se cloture
            if en_baisse:
                episodes.append({
                    "debut": dates[i_sommet],
                    "creux": dates[i_creux],
                    "fin": dates[i],
                    "amplitude": (creux / sommet - 1.0) * 100.0,
                    "jours_baisse": i_creux - i_sommet,
                    "jours_recuperation": i - i_creux,
                    "recupere": True,
                })
                en_baisse = False
            sommet, i_sommet = p, i
            creux, i_creux = p, i
        else:
            if p < creux or not en_baisse:
                if not en_baisse:
                    creux, i_creux = p, i
                elif p < creux:
                    creux, i_creux = p, i
            baisse = (creux / sommet - 1.0) * 100.0
            if baisse <= seuil:
                en_baisse = True

    if en_baisse:
        episodes.append({
            "debut": dates[i_sommet],
            "creux": dates[i_creux],
            "fin": None,
            "amplitude": (creux / sommet - 1.0) * 100.0,
            "jours_baisse": i_creux - i_sommet,
            "jours_recuperation": None,
            "recupere": False,
        })

    episodes.sort(key=lambda e: e["amplitude"])
    return episodes[:nb]


# ---------------------------------------------------------------------------
# Matrices : correlation, covariance, contribution au risque
# ---------------------------------------------------------------------------

def matrice_correlation(series):
    """
    series : liste de listes de rendements, toutes de meme longueur.
    Retourne une matrice n x n (None si non calculable).
    """
    n = len(series)
    m = [[None] * n for _ in range(n)]
    for i in range(n):
        m[i][i] = 1.0
        for j in range(i + 1, n):
            r = correlation(series[i], series[j])
            m[i][j] = m[j][i] = r
    return m


def matrice_covariance(series):
    n = len(series)
    m = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i, n):
            c = covariance(series[i], series[j])
            m[i][j] = m[j][i] = c
    return m


def volatilite_portefeuille(poids, cov):
    """Volatilite annualisee du portefeuille a partir de la matrice de covariance."""
    n = len(poids)
    total = 0.0
    for i in range(n):
        for j in range(n):
            total += poids[i] * poids[j] * cov[i][j]
    if total <= 0:
        return 0.0
    return math.sqrt(total) * math.sqrt(JOURS_BOURSE) * 100.0


def contribution_risque(poids, cov):
    """
    Decompose le risque total du portefeuille ligne par ligne.

    - contribution marginale (MCTR) : de combien augmente le risque total
      si on ajoute un euro sur cette ligne
    - contribution absolue (CCTR)   : poids x MCTR
    - part du risque (%)            : CCTR / risque total

    La somme des parts fait exactement 100 % (propriete d'Euler).
    """
    n = len(poids)
    var_p = 0.0
    for i in range(n):
        for j in range(n):
            var_p += poids[i] * poids[j] * cov[i][j]
    if var_p <= 0:
        return [{"mctr": None, "cctr": None, "part": None} for _ in range(n)]

    vol_p = math.sqrt(var_p)
    annu = math.sqrt(JOURS_BOURSE) * 100.0
    out = []
    for i in range(n):
        cov_ip = sum(poids[j] * cov[i][j] for j in range(n))
        mctr = cov_ip / vol_p
        cctr = poids[i] * mctr
        out.append({
            "mctr": mctr * annu,
            "cctr": cctr * annu,
            "part": (cctr / vol_p) * 100.0,
        })
    return out


def indice_herfindahl(poids_pct):
    """
    Concentration d'un portefeuille (0 a 100).
    100 = tout sur une ligne. Sous 10 = bien diversifie.
    L'"equivalent lignes" indique le nombre de positions equiponderees
    qui donnerait la meme concentration.
    """
    p = [w / 100.0 for w in poids_pct if w]
    if not p:
        return None, None
    h = sum(x ** 2 for x in p)
    equivalent = 1.0 / h if h > 0 else None
    return h * 100.0, equivalent
