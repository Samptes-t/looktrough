# -*- coding: utf-8 -*-
"""
fondamentaux_lignes.py — Indicateurs du tableau « Lignes » (Patrimoine).

Pour chaque ligne : croissance, marges, P/E… sur les 12 derniers mois, avec
leur source, leur periode, et un CONTROLE croise quand deux sources existent.

Sources, par ordre de preference
--------------------------------
1. SEC EDGAR (faits XBRL deposes) pour les societes qui y deposent : c'est
   le chiffre officiel. Les 12 mois glissants sont calcules comme le font
   les analystes : dernier exercice + cumul de l'exercice en cours − meme
   cumul un an plus tot. Les 10-Q ne publient les flux de tresorerie qu'en
   CUMUL depuis le debut de l'exercice (constate sur Mastercard le
   09/11/2026 : aucun flux trimestriel au T2 ni au T3) : additionner des
   trimestres serait impossible, la methode par cumuls l'est toujours.
2. Yahoo Finance, series « trailing » (12 mois glissants, avec leur date
   d'arrete) : seule source pour les societes non americaines, controle
   pour les autres.

Le controle
-----------
Quand SEC et Yahoo donnent la meme grandeur sur la MEME date d'arrete, l'ecart
est mesure : au-dela de 1 point (marges, croissance) ou de 3 % (P/E, P/S),
la cellule est signalee et les deux valeurs sont montrees. C'est souvent une
difference de definition (exemple vu sur Mastercard : Yahoo compte les
logiciels capitalises dans les investissements, la SEC ne les range pas sous
la meme etiquette), parfois une erreur d'une source : dans les deux cas, on
le voit au lieu de le subir.

Ce que disent les vrais fichiers (09/11/2026)
---------------------------------------------
* Une etiquette XBRL peut s'arreter : Mastercard publie son chiffre
  d'affaires sous `RevenueFromContract...` jusqu'en 2022, puis sous une autre.
  Pour chaque grandeur, on retient l'etiquette dont la derniere periode est
  la plus RECENTE (pas la premiere de la chaine), sinon on calculerait des
  « 12 mois glissants » de 2022.
* Une marge n'est calculee que si numerateur et chiffre d'affaires sont
  arretes a la meme date ; le FCF que si flux d'exploitation et capex le
  sont (Coinbase : capex arrete en 2023, FCF SEC n.d., Yahoo pris a la place).
* Yahoo : capex negatif (valeur absolue utilisee) ; `revenueGrowth` du
  profil = dernier trimestre sur le meme trimestre un an plus tot.
"""

import datetime
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import entreprises
import marche
import patrimoine
import reseau
import risques_sec

TTL = 60 * 60 * 12
VERSION_CACHE = "v2"   # v2 : CA europeen (OperatingRevenue), 11/12/2026
TOLERANCE_POINTS = 1.0       # marges, croissance : en points de %
TOLERANCE_RELATIVE = 0.03    # P/E, P/S : en relatif

# Grandeurs de flux sur 12 mois glissants : cle -> chaine XBRL (celle des etats financiers)
FLUX_TTM = ("chiffre_affaires", "cout_ventes", "resultat_brut", "resultat_operationnel",
            "resultat_net", "flux_exploitation", "capex", "amortissements", "bpa")

CHAMPS_TRAILING = {
    "chiffre_affaires": "TotalRevenue", "resultat_brut": "GrossProfit",
    "resultat_operationnel": "OperatingIncome", "resultat_net": "NetIncomeCommonStockholders",
    "flux_exploitation": "OperatingCashFlow", "capex": "CapitalExpenditure", "fcf": "FreeCashFlow",
    "bpa": "DilutedEPS", "amortissements": "ReconciledDepreciation",
    "_ca_exploitation": "OperatingRevenue",   # repli : CA des societes europeennes (voir entreprises.CHAMPS_YAHOO)
}

# Libelles des indicateurs (l'interface les reprend tels quels)
INDICATEURS = {
    "croissance_ca_trim": "Croissance du CA, dernier trimestre sur un an",
    "croissance_ca_12m": "Croissance du CA, 12 mois glissants sur un an",
    "marge_brute": "Marge brute, 12 mois glissants",
    "marge_operationnelle": "Marge opérationnelle, 12 mois glissants",
    "marge_nette": "Marge nette, 12 mois glissants",
    "marge_fcf": "Marge de free cash flow, 12 mois glissants",
    "roe": "ROE : résultat net 12 mois / capitaux propres",
    "per": "P/E : cours / BPA dilué des 12 derniers mois",
    "per_prevu": "P/E prévisionnel (consensus Yahoo)",
    "ps": "P/S : capitalisation / CA des 12 derniers mois",
    "dette_nette_ebitda": "Dette nette / EBITDA des 12 derniers mois",
    "ca_12m": "Chiffre d'affaires, 12 mois glissants",
    "resultat_net_12m": "Résultat net, 12 mois glissants",
    "fcf_12m": "Free cash flow, 12 mois glissants",
}


def _jours(a, b):
    return entreprises._jours(a, b)


def _date_fr(iso):
    return "%s/%s/%s" % (iso[8:10], iso[5:7], iso[:4]) if iso else "?"


# ---------------------------------------------------------------------------
# 1. SEC : 12 mois glissants par cumuls
# ---------------------------------------------------------------------------

def durees(faits, taxo, etiquette, unite):
    """{(debut, fin): valeur} de tous les faits de duree d'une etiquette ; a periode egale, le depot le plus recent."""
    fait = (faits.get(taxo) or {}).get(etiquette)
    if not fait or unite not in (fait.get("units") or {}):
        return {}
    garde = {}
    for e in fait["units"][unite]:
        if e.get("start") and e.get("end") and e.get("val") is not None:
            k = (e["start"], e["end"])
            if k not in garde or (e.get("filed") or "") >= garde[k][1]:
                garde[k] = (e["val"], e.get("filed") or "")
    return {k: v[0] for k, v in garde.items()}


def glissant(P, fin=None):
    """
    12 mois glissants arretes a `fin` (par defaut : la periode la plus recente).
    Retourne (valeur, fin, methode) ou None si les morceaux manquent.
      * `fin` est une fin d'exercice : l'exercice lui-meme ;
      * sinon : exercice precedent + cumul de l'exercice en cours jusqu'a `fin`
        − cumul de meme duree un an plus tot.
    """
    if not P:
        return None
    fin = fin or max(f for _d, f in P)
    annuels = sorted((f, d) for (d, f) in P if 330 <= _jours(d, f) <= 400)
    for f, d in annuels:
        if f == fin:
            return P[(d, f)], fin, "exercice clos le %s" % _date_fr(f)
    avant = [(f, d) for f, d in annuels if f < fin]
    if not avant:
        return None
    F, DF = avant[-1]
    cumul = [(d, f) for (d, f) in P if f == fin and abs(_jours(F, d) - 1) <= 5]
    if not cumul:
        return None
    duree = _jours(cumul[0][0], fin)
    anterieur = [(d, f) for (d, f) in P
                 if abs(_jours(DF, d)) <= 5 and abs(_jours(d, f) - duree) <= 10 and f <= F]
    if not anterieur:
        return None
    return (P[(DF, F)] + P[cumul[0]] - P[anterieur[0]], fin,
            "exercice clos le %s + cumul au %s − cumul au %s" % (_date_fr(F), _date_fr(fin), _date_fr(anterieur[0][1])))


def _fin_un_an_avant(P, fin):
    """Fin de periode d'environ un an plus tot (350 a 380 jours), presente dans P."""
    candidates = sorted({f for _d, f in P if 350 <= _jours(f, fin) <= 380}, key=lambda f: abs(_jours(f, fin) - 365))
    return candidates[0] if candidates else None


def glissants_sec(faits, devise):
    """
    Pour chaque grandeur de FLUX_TTM : 12 mois glissants les plus recents et
    ceux d'un an plus tot, avec l'etiquette retenue (la plus recente de la chaine).
    """
    sortie = {}
    for cle in FLUX_TTM:
        unite = devise + "/shares" if cle == "bpa" else devise
        meilleur = None
        for taxo, etiquette in entreprises.CHAINES.get(cle, []):
            P = durees(faits, taxo, etiquette, unite)
            r = glissant(P)
            if r is None:
                continue
            if meilleur is None or r[1] > meilleur["fin"]:
                avant = _fin_un_an_avant(P, r[1])
                r0 = glissant(P, avant) if avant else None
                meilleur = {"valeur": r[0], "fin": r[1], "methode": r[2], "etiquette": etiquette,
                            "precedent": r0[0] if r0 else None}
        if meilleur:
            sortie[cle] = meilleur
    # Stocks : derniere valeur connue (capitaux propres, dette, tresorerie)
    for cle in ("capitaux_propres", "tresorerie", "_dette_lt_totale", "_dette_lt_non_courante",
                "_dette_lt_courante", "_billets", "_court_terme"):
        meilleur = None
        for taxo, etiquette in entreprises.CHAINES.get(cle, []):
            fait = (faits.get(taxo) or {}).get(etiquette)
            for e in ((fait or {}).get("units") or {}).get(devise, []):
                if e.get("start") is None and e.get("end") and e.get("val") is not None:
                    if meilleur is None or e["end"] > meilleur["fin"]:
                        meilleur = {"valeur": e["val"], "fin": e["end"], "etiquette": etiquette}
        if meilleur:
            sortie[cle] = meilleur
    return sortie


# ---------------------------------------------------------------------------
# 2. Yahoo : series « trailing »
# ---------------------------------------------------------------------------

def trailing_yahoo(ticker):
    """{cle: [(date d'arrete, valeur), ...] croissant} des series 12 mois glissants de Yahoo."""
    cle = "yahoo:trailing2:%s" % ticker
    cache = reseau.lire_cache(cle, TTL)
    if cache is not None:
        return {k: [tuple(x) for x in v] for k, v in cache.items()}
    fin = int(time.time())
    url = marche.BASE_SERIES + urllib.parse.quote(ticker) + "?" + urllib.parse.urlencode({
        "symbol": ticker, "type": ",".join("trailing" + c for c in CHAMPS_TRAILING.values()),
        "period1": fin - 3600 * 24 * 365 * 3, "period2": fin})
    donnees = reseau.telecharger_json(url, delai=40)
    inverse = {v: k for k, v in CHAMPS_TRAILING.items()}
    sortie = {}
    for bloc in ((donnees.get("timeseries") or {}).get("result") or []):
        type_ = ((bloc.get("meta") or {}).get("type") or [""])[0]
        champ = type_[len("trailing"):] if type_.startswith("trailing") else None
        if champ not in inverse:
            continue
        points = [(v["asOfDate"], v["reportedValue"]["raw"]) for v in (bloc.get(type_) or [])
                  if v and v.get("asOfDate") and (v.get("reportedValue") or {}).get("raw") is not None]
        if points:
            sortie[inverse[champ]] = sorted(points)
    repli = sortie.pop("_ca_exploitation", None)
    if repli and not sortie.get("chiffre_affaires"):
        sortie["chiffre_affaires"] = repli
    if not sortie:
        # Reponse vide (source muette, jeton refuse) : jamais gardee 12 h ; la derniere connue sinon
        ancien, _quand = reseau.lire_cache_perime(cle)
        if ancien:
            return {k: [tuple(x) for x in v] for k, v in ancien.items()}
        return sortie
    reseau.ecrire_cache(cle, sortie)
    return sortie


def _dernier(serie):
    return serie[-1] if serie else (None, None)


# ---------------------------------------------------------------------------
# 3. Controle croise
# ---------------------------------------------------------------------------

def _pct(a, b):
    return a / b * 100.0 if (a is not None and b) else None


def indicateur(sec, yahoo, unite, fin_sec=None, fin_yahoo=None, methode=None, ns=False):
    """
    Une cellule : valeur affichee (SEC d'abord), source, periode et controle.
    unite : 'pts' (ecart en points) ou 'rel' (ecart relatif).
    """
    if ns:
        return {"valeur": None, "statut": "n.s.", "source": None}
    if sec is None and yahoo is None:
        return {"valeur": None, "statut": None, "source": None}
    cellule = {"valeur": sec if sec is not None else yahoo, "source": "SEC" if sec is not None else "Yahoo",
               "fin": fin_sec if sec is not None else fin_yahoo, "methode": methode if sec is not None else None,
               "sec": sec, "yahoo": yahoo, "fin_sec": fin_sec, "fin_yahoo": fin_yahoo, "controle": None}
    if sec is not None and yahoo is not None:
        meme_periode = fin_sec is None or fin_yahoo is None or abs(_jours(fin_sec, fin_yahoo)) <= 7
        if not meme_periode:
            cellule["controle"] = "periodes_differentes"
        else:
            ecart = (sec - yahoo) if unite == "pts" else ((sec - yahoo) / abs(yahoo) if yahoo else None)
            cellule["ecart"] = ecart
            seuil = TOLERANCE_POINTS if unite == "pts" else TOLERANCE_RELATIVE
            cellule["controle"] = "concorde" if ecart is not None and abs(ecart) <= seuil else "ecart"
    else:
        cellule["controle"] = "source_unique"
    return cellule


# ---------------------------------------------------------------------------
# 4. Fondamentaux d'une societe (mis en cache 12 h ; le cours est ajoute a part)
# ---------------------------------------------------------------------------

def fondamentaux(ticker):
    tf = entreprises.ticker_fondamentaux(ticker)
    cle = "lignes:fondamentaux:%s:%s" % (VERSION_CACHE, tf)
    cache = reseau.lire_cache(cle, TTL)
    if cache is not None:
        return cache
    sortie = {"ticker": ticker, "ticker_fondamentaux": tf, "sec": None, "yahoo": None,
              "trimestres": None, "annuel": None, "devise_comptes": None}
    cik = entreprises._cik(tf)
    if cik:
        try:
            faits = (risques_sec.faits_xbrl(cik) or {}).get("facts") or {}
            etats = entreprises.etats_financiers(ticker)
            devise = etats.get("devise_comptes") if etats.get("disponible") else None
            if devise and etats.get("source", "").startswith("SEC"):
                sortie["sec"] = glissants_sec(faits, devise)
                sortie["devise_comptes"] = devise
                T = etats.get("trimestriel")
                if T:
                    sortie["trimestres"] = {"fins": [p["fin"] for p in T["periodes"]],
                                            "calcules": [p.get("calcule") for p in T["periodes"]],
                                            "ca": T["series"].get("chiffre_affaires")}
        except Exception:
            sortie["sec"] = None
    try:
        sortie["yahoo"] = trailing_yahoo(tf)
    except Exception:
        sortie["yahoo"] = None
    # Bilan Yahoo (dernier publie) : ROE et endettement des societes hors SEC, controle des autres
    try:
        Yb = entreprises.normaliser_yahoo(entreprises._brut_yahoo(tf)) or {}
        bilan = {}
        for nom in ("trimestriel", "annuel"):
            B = Yb.get(nom)
            if not B:
                continue
            for cle in ("capitaux_propres", "dette", "tresorerie"):
                vals = B["series"].get(cle) or []
                for i in range(len(vals) - 1, -1, -1):
                    if vals[i] is not None:
                        if cle not in bilan or B["periodes"][i]["fin"] > bilan[cle]["fin"]:
                            bilan[cle] = {"valeur": vals[i], "fin": B["periodes"][i]["fin"]}
                        break
        sortie["bilan_yahoo"] = bilan
    except Exception:
        sortie["bilan_yahoo"] = {}
    if not sortie["sec"]:
        try:
            etats = entreprises.etats_financiers(ticker)
            if etats.get("disponible"):
                A = etats["annuel"]
                sortie["annuel"] = {"fins": [p["fin"] for p in A["periodes"]], "ca": A["series"].get("chiffre_affaires")}
                sortie["devise_comptes"] = sortie["devise_comptes"] or etats.get("devise_comptes")
        except Exception:
            pass
    try:
        p = marche.profil(tf)
        sortie["profil"] = {"croissance_ca": p.get("croissance_ca"), "per_prevu": p.get("per_prevu")}
    except Exception:
        sortie["profil"] = {}
    reseau.ecrire_cache(cle, sortie)
    return sortie


def _croissance_trimestre(F):
    """Dernier trimestre publie (ou T4 calcule) contre le meme trimestre un an plus tot (SEC)."""
    T = F.get("trimestres")
    if not T or not T["ca"]:
        return None, None
    fins, ca = T["fins"], T["ca"]
    for i in range(len(fins) - 1, -1, -1):
        if ca[i] is None:
            continue
        for j in range(i):
            if 350 <= _jours(fins[j], fins[i]) <= 380 and ca[j]:
                return (ca[i] / ca[j] - 1) * 100.0, fins[i]
        return None, None
    return None, None


def indicateurs(ticker, cotation=None):
    """
    Tous les indicateurs d'une ligne. `cotation` : celle de marche.lot_cotations
    (prix, capitalisation, P/E Yahoo, devise), pour les ratios de valorisation.
    """
    F = fondamentaux(ticker)
    q = cotation or {}
    S, Y = F.get("sec") or {}, F.get("yahoo") or {}
    devise = F.get("devise_comptes")

    def s(cle):
        return (S.get(cle) or {}).get("valeur")

    def fin_s(cle):
        return (S.get(cle) or {}).get("fin")

    def y(cle):
        return _dernier(Y.get(cle))

    out = {}
    # --- Croissance ---------------------------------------------------------
    g_sec, fin_g = _croissance_trimestre(F)
    g_y = (F.get("profil") or {}).get("croissance_ca")
    out["croissance_ca_trim"] = indicateur(g_sec, g_y * 100.0 if isinstance(g_y, (int, float)) else None, "pts",
                                           fin_g, None, "trimestre clos le %s contre le même trimestre un an plus tôt" % _date_fr(fin_g) if fin_g else None)
    ca = S.get("chiffre_affaires") or {}
    g12_sec = _pct(ca["valeur"] - ca["precedent"], ca["precedent"]) if ca.get("precedent") else None
    g12_y, fin_g12_y = None, None
    serie_ca = Y.get("chiffre_affaires") or []
    if len(serie_ca) >= 2:
        d1, v1 = serie_ca[-1]
        anciens = [(d, v) for d, v in serie_ca[:-1] if 350 <= _jours(d, d1) <= 380]
        if anciens and anciens[-1][1]:
            g12_y, fin_g12_y = (v1 / anciens[-1][1] - 1) * 100.0, d1
    methode_g12 = "12 mois au %s contre 12 mois un an plus tôt" % _date_fr(ca.get("fin")) if ca else None
    if g12_sec is None and g12_y is None and F.get("annuel"):
        A = F["annuel"]                                     # repli : dernier exercice publie
        if len(A["ca"]) >= 2 and A["ca"][-1] is not None and A["ca"][-2]:
            out["croissance_ca_12m"] = {"valeur": (A["ca"][-1] / A["ca"][-2] - 1) * 100.0, "source": "Yahoo",
                                        "fin": A["fins"][-1], "controle": "source_unique",
                                        "methode": "exercice clos le %s contre le précédent (pas de 12 mois glissants publiés)" % _date_fr(A["fins"][-1])}
    if "croissance_ca_12m" not in out:
        out["croissance_ca_12m"] = indicateur(g12_sec, g12_y, "pts", ca.get("fin"), fin_g12_y, methode_g12)

    # --- Marges (meme date d'arrete que le CA) -------------------------------
    ca_y_fin, ca_y = y("chiffre_affaires")

    def marge_sec(numerateur):
        n = S.get(numerateur) or {}
        if n.get("valeur") is None or not ca.get("valeur") or n.get("fin") != ca.get("fin"):
            return None
        return n["valeur"] / ca["valeur"] * 100.0

    def marge_y(cle):
        f, v = y(cle)
        return (v / ca_y * 100.0, f) if (v is not None and ca_y and f == ca_y_fin) else (None, None)

    brut_sec = marge_sec("resultat_brut")
    if brut_sec is None and s("cout_ventes") is not None and ca.get("valeur") and fin_s("cout_ventes") == ca.get("fin"):
        brut_sec = (ca["valeur"] - s("cout_ventes")) / ca["valeur"] * 100.0
    methode_m = "12 mois au %s" % _date_fr(ca.get("fin")) if ca.get("fin") else None
    for cle, num in (("marge_brute", "resultat_brut"), ("marge_operationnelle", "resultat_operationnel"),
                     ("marge_nette", "resultat_net")):
        v_sec = brut_sec if cle == "marge_brute" else marge_sec(num)
        v_y, f_y = marge_y(num)
        out[cle] = indicateur(v_sec, v_y, "pts", ca.get("fin") if v_sec is not None else None, f_y, methode_m)

    # FCF = flux d'exploitation − |capex|, les deux a la meme date que le CA
    fcf_sec = None
    if s("flux_exploitation") is not None and s("capex") is not None and \
            fin_s("flux_exploitation") == fin_s("capex") == ca.get("fin"):
        fcf_sec = s("flux_exploitation") - abs(s("capex"))
    f_fcf_y, fcf_y = y("fcf")
    if fcf_y is None:
        (f1, cfo), (f2, cpx) = y("flux_exploitation"), y("capex")
        if cfo is not None and cpx is not None and f1 == f2:
            f_fcf_y, fcf_y = f1, cfo - abs(cpx)
    out["marge_fcf"] = indicateur(_pct(fcf_sec, ca.get("valeur")),
                                  _pct(fcf_y, ca_y) if f_fcf_y == ca_y_fin else None, "pts",
                                  ca.get("fin") if fcf_sec is not None else None, f_fcf_y,
                                  methode_m and methode_m + " ; FCF = flux d'exploitation − investissements corporels")

    # --- Montants (devise des comptes) ---------------------------------------
    rn_y_fin, rn_y = y("resultat_net")
    for cle, v_sec, f_sec, v_y, f_y in (
            ("ca_12m", ca.get("valeur"), ca.get("fin"), ca_y, ca_y_fin),
            ("resultat_net_12m", s("resultat_net"), fin_s("resultat_net"), rn_y, rn_y_fin),
            ("fcf_12m", fcf_sec, ca.get("fin") if fcf_sec is not None else None, fcf_y, f_fcf_y)):
        out[cle] = indicateur(v_sec, v_y, "rel", f_sec, f_y)
        out[cle]["devise"] = devise

    # --- ROE et endettement ---------------------------------------------------
    cp = S.get("capitaux_propres") or {}
    rn = s("resultat_net")
    By = F.get("bilan_yahoo") or {}
    cp_y = (By.get("capitaux_propres") or {}).get("valeur")
    roe_y = _pct(rn_y, cp_y) if (rn_y is not None and (cp_y or 0) > 0) else None
    methode_roe = "résultat net 12 mois / capitaux propres au %s" % _date_fr(cp.get("fin")) if cp else None
    out["roe"] = indicateur(_pct(rn, cp.get("valeur")) if (cp.get("valeur") or 0) > 0 else None, roe_y, "pts",
                            fin_s("resultat_net"), rn_y_fin, methode_roe,
                            ns=(rn is not None and (cp.get("valeur") or 0) < 0) or (rn is None and rn_y is not None and (cp_y or 0) < 0))
    if out["roe"].get("source") == "Yahoo":
        out["roe"]["methode"] = "résultat net 12 mois / capitaux propres au %s" % _date_fr((By.get("capitaux_propres") or {}).get("fin"))
    dette = None
    lt = s("_dette_lt_totale")
    if lt is None and (s("_dette_lt_non_courante") is not None or s("_dette_lt_courante") is not None):
        lt = (s("_dette_lt_non_courante") or 0.0) + (s("_dette_lt_courante") or 0.0)
    if lt is not None or s("_billets") is not None or s("_court_terme") is not None:
        dette = (lt or 0.0) + (s("_billets") or 0.0) + (s("_court_terme") or 0.0)
    ebitda = None
    if s("resultat_operationnel") is not None and s("amortissements") is not None and \
            fin_s("resultat_operationnel") == fin_s("amortissements"):
        ebitda = s("resultat_operationnel") + abs(s("amortissements"))
    dne, ns_dne = None, False
    if dette is not None and s("tresorerie") is not None and ebitda is not None:
        if ebitda > 0:
            dne = (dette - s("tresorerie")) / ebitda
        else:
            ns_dne = True
    dne_y, ns_y = None, False
    (f_ro, ro_y), (f_am, am_y) = y("resultat_operationnel"), y("amortissements")
    d_y, t_y = (By.get("dette") or {}).get("valeur"), (By.get("tresorerie") or {}).get("valeur")
    if ro_y is not None and am_y is not None and f_ro == f_am and d_y is not None and t_y is not None:
        e_y = ro_y + abs(am_y)
        if e_y > 0:
            dne_y = (d_y - t_y) / e_y
        else:
            ns_y = True
    out["dette_nette_ebitda"] = indicateur(dne, dne_y, "rel", fin_s("resultat_operationnel"), f_ro,
                                           "(dette financière − trésorerie au dernier bilan) / (résultat opérationnel + amortissements, 12 mois)",
                                           ns=ns_dne or (dne is None and dne_y is None and ns_y))

    # --- Valorisation (cours du moment) --------------------------------------
    prix, devise_cot = q.get("prix"), q.get("devise")
    taux = 1.0
    if devise and devise_cot and devise != devise_cot:
        taux = (marche.taux_change_detail(devise, devise_cot) or {}).get("taux")
    bpa = S.get("bpa") or {}
    per_sec, ns_per = None, False
    if prix and bpa.get("valeur") is not None and taux:
        if bpa["valeur"] > 0:
            per_sec = prix / (bpa["valeur"] * taux)
        else:
            ns_per = True
    statut_y, per_y = patrimoine.statut_per(q.get("per"), q.get("bpa"))
    if per_sec is None and statut_y == "n.s.":
        ns_per = True
    out["per"] = indicateur(per_sec, per_y, "rel", bpa.get("fin"), None,
                            "cours / BPA dilué 12 mois au %s" % _date_fr(bpa.get("fin")) if bpa else None,
                            ns=ns_per and per_sec is None and per_y is None)
    pp = q.get("per_prevu") or (F.get("profil") or {}).get("per_prevu")
    out["per_prevu"] = indicateur(None, pp if isinstance(pp, (int, float)) and pp > 0 else None, "rel",
                                  ns=isinstance(pp, (int, float)) and pp <= 0)
    cap = q.get("capitalisation")
    ps_sec = cap / (ca["valeur"] * taux) if (cap and ca.get("valeur") and taux) else None
    ps_y = cap / (ca_y * taux) if (cap and ca_y and taux) else None
    out["ps"] = indicateur(ps_sec, ps_y, "rel", ca.get("fin"), ca_y_fin)
    return {"ticker": ticker, "ticker_fondamentaux": F.get("ticker_fondamentaux"),
            "devise_comptes": devise, "sec": bool(S), "indicateurs": out}


# ---------------------------------------------------------------------------
# 5. Variations de cours (30 jours, depuis le 1er janvier, plus haut 52 semaines)
# ---------------------------------------------------------------------------

def variations_cours(ticker, prix, aujourd_hui=None, historique=None):
    """Variations du cours REEL (non ajuste : celui qu'on voit coter) contre le cours du moment."""
    try:
        h = historique(ticker) if historique else marche.historique(ticker, "1y", ajuste=False)
    except Exception:
        return {}
    dates, cours = h.get("dates") or [], h.get("prix") or []
    if not dates or not prix:
        return {}
    jour = aujourd_hui or datetime.date.today().isoformat()
    j30 = (datetime.date.fromisoformat(jour) - datetime.timedelta(days=30)).isoformat()
    debut_annee = jour[:4] + "-01-01"

    def cloture_au(d):
        avant = [c for x, c in zip(dates, cours) if x <= d and c is not None]
        return avant[-1] if avant else None
    sortie = {}
    c30 = cloture_au(j30) if dates[0] <= j30 else None
    sortie["variation_30j"] = (prix / c30 - 1) * 100.0 if c30 else None
    cy = cloture_au((datetime.date.fromisoformat(debut_annee) - datetime.timedelta(days=1)).isoformat()) \
        if dates[0] < debut_annee else None
    sortie["variation_annee"] = (prix / cy - 1) * 100.0 if cy else None
    haut = max([c for c in cours if c is not None] + [prix])
    sortie["ecart_plus_haut_52s"] = (prix / haut - 1) * 100.0 if haut else None
    return sortie


# ---------------------------------------------------------------------------
# 6. Toutes les lignes demandees
# ---------------------------------------------------------------------------

def lignes(tickers, actions):
    """
    `tickers` : toutes les lignes (variations de cours) ; `actions` : celles
    dont on veut les fondamentaux (actions en direct).
    """
    tickers = [t for t in dict.fromkeys(tickers) if t]
    actions = [t for t in dict.fromkeys(actions) if t in tickers]
    cot = marche.lot_cotations(tickers + [entreprises.ticker_fondamentaux(t) for t in actions])

    def un(t):
        q = cot.get(t) or {}
        tf = entreprises.ticker_fondamentaux(t)
        qf = dict(cot.get(tf) or q, prix=q.get("prix"), devise=q.get("devise")) if tf != t else q
        r = {"ticker": t}
        r.update(variations_cours(t, q.get("prix")))
        if t in actions:
            try:
                r.update(indicateurs(t, qf))
            except Exception as exc:          # une societe illisible n'empeche pas les autres
                r["erreur"] = str(exc)
        return r
    with ThreadPoolExecutor(max_workers=4) as pool:
        resultats = list(pool.map(un, tickers))
    return {"lignes": {r["ticker"]: r for r in resultats}, "libelles": INDICATEURS,
            "tolerances": {"points": TOLERANCE_POINTS, "relative": TOLERANCE_RELATIVE},
            "sources": "SEC EDGAR (faits XBRL déposés) pour les sociétés qui y déposent ; Yahoo Finance "
                       "(séries 12 mois glissants) pour les autres et pour le contrôle croisé."}
