# -*- coding: utf-8 -*-
"""
entreprises.py — Analyse d'une societe (phase 3).

Sources, par ordre de preference :
  1. SEC EDGAR, faits XBRL (« companyfacts ») : societes americaines et
     declarants 20-F/40-F. Gratuit, sans cle, une dizaine d'exercices.
  2. Yahoo Finance (series fondamentales) pour tout le reste : environ
     quatre exercices, et des trimestres incomplets.
Chaque serie porte sa source, la devise de reporting et la date de la
derniere donnee. Fiscal.ai n'est pas utilise (offre gratuite limitee a 100
societes).

Ce que disent les vrais fichiers (inspectes le 18/10/2026)
-----------------------------------------------------------
* Dans un fait XBRL, `fy` et `fp` decrivent le DEPOT, pas la periode : un
  10-Q de 2026 contient les comparatifs de 2025. Les periodes sont donc
  reconnues a leurs dates : ~1 an (330-400 jours) = exercice, ~1 trimestre
  (80-100 jours) = trimestre ; a periode egale, le depot le plus recent
  l'emporte (il integre les retraitements).
* Le 4e trimestre fiscal n'est dans aucun 10-Q : il est CALCULE (exercice
  moins les trois trimestres) et signale. Le BPA et le nombre d'actions ne
  s'additionnent pas : pour eux, pas de T4 calcule.
* Les etiquettes changent avec le temps (Apple : `SalesRevenueNet` jusqu'en
  2018, puis `RevenueFromContractWithCustomerExcludingAssessedTax`) :
  chaque metrique a une chaine de repli, et tout changement d'etiquette
  d'une periode a l'autre est signale comme rupture potentielle.
* ASML depose en US-GAAP (pas en IFRS) ; SAP et TSMC deposent en IFRS
  (`ifrs-full`), sans trimestres.
* Yahoo : capex et dividendes verses sont negatifs. Les valeurs absolues
  sont utilisees, et le FCF est TOUJOURS recalcule ici :
  FCF = flux de tresorerie d'exploitation - |investissements corporels|.
"""

import datetime
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import base
import calculs
import controles
import esef
import marche
import patrimoine
import reseau
import risques_sec

TTL_ETATS = 60 * 60 * 12

# ---------------------------------------------------------------------------
# Metriques
# ---------------------------------------------------------------------------

# cle -> (libelle, nature, type de periode). nature : montant / par_action /
# actions / pct. type : flux (sur une periode) ou stock (a une date).
METRIQUES = {
    "chiffre_affaires": ("Chiffre d'affaires", "montant", "flux"),
    "cout_ventes": ("Coût des ventes", "montant", "flux"),
    "resultat_brut": ("Résultat brut", "montant", "flux"),
    "resultat_operationnel": ("Résultat opérationnel", "montant", "flux"),
    "resultat_net": ("Résultat net (part du groupe)", "montant", "flux"),
    "bpa": ("BPA dilué", "par_action", "flux"),
    "actions": ("Actions diluées (moyenne)", "actions", "flux"),
    "flux_exploitation": ("Flux de trésorerie d'exploitation", "montant", "flux"),
    "capex": ("Investissements corporels (capex)", "montant", "flux"),
    "fcf": ("Free cash flow", "montant", "flux"),
    "dividendes_verses": ("Dividendes versés", "montant", "flux"),
    "dpa": ("Dividende par action", "par_action", "flux"),
    "tresorerie": ("Trésorerie", "montant", "stock"),
    "dette": ("Dette financière", "montant", "stock"),
    "dette_nette": ("Dette nette", "montant", "stock"),
    "capitaux_propres": ("Capitaux propres", "montant", "stock"),
    "actif_total": ("Total de l'actif", "montant", "stock"),
    "passif_total": ("Total du passif", "montant", "stock"),
    "marge_brute": ("Marge brute", "pct", "calcul"),
    "marge_operationnelle": ("Marge opérationnelle", "pct", "calcul"),
    "marge_nette": ("Marge nette", "pct", "calcul"),
    "marge_fcf": ("Marge de FCF", "pct", "calcul"),
    "croissance_ca": ("Croissance du CA (sur un an)", "pct", "calcul"),
    "roe": ("Rentabilité des capitaux propres (ROE)", "pct", "calcul"),
    "amortissements": ("Dotations aux amortissements", "montant", "flux"),
    "ebitda": ("EBITDA", "montant", "calcul"),
    "dette_nette_ebitda": ("Dette nette / EBITDA", "multiple", "calcul"),
    "dette_fcf": ("Dette / FCF", "multiple", "calcul"),
}

DEFINITIONS = {
    "fcf": "Free cash flow = flux de trésorerie d'exploitation − investissements corporels (capex).",
    "dette": "Dette financière = emprunts à long terme (y compris part à moins d'un an) + billets de "
             "trésorerie + emprunts à court terme, selon ce que la société déclare.",
    "dette_nette": "Dette nette = dette financière − trésorerie.",
    "roe": "ROE = résultat net / capitaux propres de fin de période.",
    "croissance_ca": "Variation du chiffre d'affaires par rapport à la même période un an plus tôt.",
    "ebitda": "EBITDA = résultat opérationnel + dotations aux amortissements (tableau des flux). Agrégat non "
              "normalisé : chaque société a le sien ; celui-ci est recalculé de la même façon pour toutes.",
    "dette_nette_ebitda": "Dette nette / EBITDA, sur le même exercice. n.s. si l'EBITDA est négatif ou nul.",
    "dette_fcf": "Dette financière / free cash flow, sur le même exercice : années de FCF pour rembourser la "
                 "dette. n.s. si le FCF est négatif ou nul.",
}

# Chaines de repli XBRL : premiere etiquette disponible pour la periode.
CHAINES = {
    "chiffre_affaires": [
        ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"), ("us-gaap", "Revenues"),
        ("us-gaap", "SalesRevenueNet"), ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"),
        ("us-gaap", "SalesRevenueGoodsNet"), ("ifrs-full", "Revenue"),
        ("ifrs-full", "RevenueFromContractsWithCustomers")],
    "cout_ventes": [
        ("us-gaap", "CostOfGoodsAndServicesSold"), ("us-gaap", "CostOfRevenue"),
        ("us-gaap", "CostOfGoodsSold"), ("ifrs-full", "CostOfSales")],
    "resultat_brut": [("us-gaap", "GrossProfit"), ("ifrs-full", "GrossProfit")],
    "resultat_operationnel": [("us-gaap", "OperatingIncomeLoss"),
                              ("ifrs-full", "ProfitLossFromOperatingActivities")],
    "resultat_net": [
        ("us-gaap", "NetIncomeLoss"), ("us-gaap", "NetIncomeLossAvailableToCommonStockholdersBasic"),
        ("us-gaap", "ProfitLoss"), ("ifrs-full", "ProfitLossAttributableToOwnersOfParent"),
        ("ifrs-full", "ProfitLoss")],
    "bpa": [("us-gaap", "EarningsPerShareDiluted"), ("us-gaap", "EarningsPerShareBasicAndDiluted"),
            ("ifrs-full", "DilutedEarningsLossPerShare")],
    "actions": [("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding"),
                ("ifrs-full", "AdjustedWeightedAverageShares")],
    "flux_exploitation": [
        ("us-gaap", "NetCashProvidedByUsedInOperatingActivities"),
        ("us-gaap", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
        ("ifrs-full", "CashFlowsFromUsedInOperatingActivities")],
    "capex": [
        ("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"),
        ("us-gaap", "PaymentsToAcquireProductiveAssets"),
        ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
        ("ifrs-full", "PurchaseOfPropertyPlantAndEquipment"),
        ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwillInvestmentPropertyAndOtherNoncurrentAssets")],
    "dividendes_verses": [
        ("us-gaap", "PaymentsOfDividends"), ("us-gaap", "PaymentsOfDividendsCommonStock"),
        ("ifrs-full", "DividendsPaidToEquityHoldersOfParentClassifiedAsFinancingActivities"),
        ("ifrs-full", "DividendsPaidClassifiedAsFinancingActivities"), ("ifrs-full", "DividendsPaid")],
    "dpa": [("us-gaap", "CommonStockDividendsPerShareDeclared"),
            ("us-gaap", "CommonStockDividendsPerShareCashPaid"),
            ("ifrs-full", "DividendsRecognisedAsDistributionsToOwnersPerShare")],
    "tresorerie": [("us-gaap", "CashAndCashEquivalentsAtCarryingValue"), ("ifrs-full", "CashAndCashEquivalents")],
    "capitaux_propres": [
        ("us-gaap", "StockholdersEquity"),
        ("us-gaap", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
        ("ifrs-full", "EquityAttributableToOwnersOfParent"), ("ifrs-full", "Equity")],
    "actif_total": [("us-gaap", "Assets"), ("ifrs-full", "Assets")],
    "passif_total": [("us-gaap", "Liabilities"), ("ifrs-full", "Liabilities")],
    "amortissements": [
        ("us-gaap", "DepreciationDepletionAndAmortization"), ("us-gaap", "DepreciationAndAmortization"),
        ("us-gaap", "DepreciationAmortizationAndAccretionNet"),
        ("ifrs-full", "AdjustmentsForDepreciationAndAmortisationExpense"),
        ("ifrs-full", "DepreciationAndAmortisationExpense")],
    # TSMC publie amortissements corporels et incorporels separement : additionnes
    "_amort_corporels": [("ifrs-full", "DepreciationExpense")],
    "_amort_incorporels": [("ifrs-full", "AmortisationExpense")],
    # Composantes de la dette (additionnees, voir DEFINITIONS)
    "_dette_lt_totale": [("us-gaap", "LongTermDebt"), ("us-gaap", "LongTermDebtAndCapitalLeaseObligations"),
                         ("ifrs-full", "Borrowings")],
    "_dette_lt_non_courante": [("us-gaap", "LongTermDebtNoncurrent"),
                               ("ifrs-full", "NoncurrentPortionOfNoncurrentBorrowings")],
    "_dette_lt_courante": [("us-gaap", "LongTermDebtCurrent"),
                           ("us-gaap", "LongTermDebtAndCapitalLeaseObligationsCurrent"),
                           ("ifrs-full", "CurrentPortionOfNoncurrentBorrowings")],
    "_billets": [("us-gaap", "CommercialPaper")],
    "_court_terme": [("us-gaap", "ShortTermBorrowings"), ("ifrs-full", "ShortTermBorrowings")],
}
# Composantes internes qui sont des flux (les autres, dette, sont des stocks)
COMPOSANTES_FLUX = {"_amort_corporels", "_amort_incorporels"}
# Metriques qui ne s'additionnent pas : pas de 4e trimestre calcule
NON_ADDITIVES = {"bpa", "actions", "dpa"}


def _jours(debut, fin):
    return (datetime.date.fromisoformat(fin) - datetime.date.fromisoformat(debut)).days


# ---------------------------------------------------------------------------
# 1. Normalisation des faits XBRL
# ---------------------------------------------------------------------------

def _unite(cle, unites):
    nature = METRIQUES.get(cle, ("", "montant", ""))[1]
    noms = list(unites)
    if nature == "par_action":
        noms = [u for u in noms if u.endswith("/shares")]
    elif nature == "actions":
        noms = [u for u in noms if u == "shares"]
    else:
        noms = [u for u in noms if len(u) == 3 and u.isalpha() and u.isupper()]
    if not noms:
        return None
    return max(noms, key=lambda u: len(unites[u]))   # la plus fournie


def _periodes_d_une_etiquette(cle, entrees):
    """
    Range les faits d'une etiquette par periode :
      flux  -> {"annuel": {fin: (debut, valeur, depot)}, "trimestriel": {...}}
      stock -> {"instant": {fin: (None, valeur, depot)}}
    A periode egale, le depot le plus recent l'emporte.
    """
    sortie = {"annuel": {}, "trimestriel": {}, "instant": {}}

    def garder(classe, fin, debut, valeur, depot):
        ancien = sortie[classe].get(fin)
        if ancien is None or depot >= ancien[2]:
            sortie[classe][fin] = (debut, valeur, depot)

    for e in entrees:
        fin, valeur, depot = e.get("end"), e.get("val"), e.get("filed") or ""
        if fin is None or valeur is None:
            continue
        debut = e.get("start")
        if debut is None:
            garder("instant", fin, None, valeur, depot)
            continue
        duree = _jours(debut, fin)
        if 330 <= duree <= 400:
            garder("annuel", fin, debut, valeur, depot)
        elif 80 <= duree <= 100:
            garder("trimestriel", fin, debut, valeur, depot)
    return sortie


def _collecter(faits, cle, devise_imposee=None):
    """
    Pour une metrique : {classe: {fin: (debut, valeur, etiquette)}} en suivant
    la chaine de repli, periode par periode. Retourne aussi l'unite retenue.
    """
    resultat = {"annuel": {}, "trimestriel": {}, "instant": {}}
    unite_retenue = None
    for taxo, etiquette in CHAINES[cle]:
        fait = (faits.get(taxo) or {}).get(etiquette)
        if not fait:
            continue
        unites = fait.get("units") or {}
        if devise_imposee and METRIQUES.get(cle, ("", "montant"))[1] == "montant":
            unite = devise_imposee if devise_imposee in unites else None
        elif devise_imposee and METRIQUES.get(cle, ("", ""))[1] == "par_action":
            unite = devise_imposee + "/shares" if devise_imposee + "/shares" in unites else None
        else:
            unite = _unite(cle, unites)
        if not unite:
            continue
        unite_retenue = unite_retenue or unite
        rangees = _periodes_d_une_etiquette(cle, unites[unite])
        for classe, periodes in rangees.items():
            for fin, (debut, valeur, _depot) in periodes.items():
                if fin not in resultat[classe]:
                    resultat[classe][fin] = (debut, valeur, etiquette)
    return resultat, unite_retenue


def _valeur_stock(rangees, fin):
    """Valeur d'un stock a la date `fin` (a 7 jours pres : dates de cloture decalees)."""
    if fin in rangees["instant"]:
        return rangees["instant"][fin][1], rangees["instant"][fin][2]
    for f, (_d, v, e) in rangees["instant"].items():
        if abs(_jours(f, fin)) <= 7:
            return v, e
    return None, None


def normaliser_sec(donnees, nb_annees=12, nb_trimestres=12):
    """Faits XBRL bruts -> etats financiers normalises (voir en-tete du module)."""
    faits = donnees.get("facts") or {}
    taxonomie = "us-gaap" if len(faits.get("us-gaap") or {}) >= len(faits.get("ifrs-full") or {}) else "ifrs-full"

    # La devise de reporting est celle du chiffre d'affaires (ou du resultat net)
    rangees_ca, unite_ca = _collecter(faits, "chiffre_affaires")
    if not unite_ca:
        rangees_ca, unite_ca = _collecter(faits, "resultat_net")
    devise = unite_ca
    if not devise:
        return None

    collecte = {}
    for cle in CHAINES:
        collecte[cle], _ = _collecter(faits, cle, devise_imposee=devise)
    if not collecte["chiffre_affaires"]["annuel"]:
        collecte["chiffre_affaires"] = rangees_ca

    # Axe annuel : exercices du chiffre d'affaires, a defaut du resultat net
    reference = collecte["chiffre_affaires"]["annuel"] or collecte["resultat_net"]["annuel"]
    fins_annuelles = sorted(reference)[-nb_annees:]
    annuel = {"periodes": [{"fin": f, "debut": reference[f][0], "libelle": "Ex. " + f[:4] + " (" + f[5:7] + "/" + f[:4] + ")"}
                           for f in fins_annuelles]}

    # Axe trimestriel : trimestres publies + 4e trimestre calcule
    ref_t = dict(collecte["chiffre_affaires"]["trimestriel"] or collecte["resultat_net"]["trimestriel"])
    calcules = set()
    for fin_a in sorted(reference):
        debut_a = reference[fin_a][0]
        dedans = [f for f, (d, _v, _e) in ref_t.items()
                  if d and _jours(debut_a, d) >= -5 and _jours(f, fin_a) >= 20]
        if len(dedans) == 3 and fin_a not in ref_t:
            ref_t[fin_a] = (max(dedans), None, None)   # debut = fin du 3e trimestre
            calcules.add(fin_a)
    fins_t = sorted(ref_t)[-nb_trimestres:]
    trimestriel = {"periodes": [{"fin": f, "debut": ref_t[f][0], "libelle": _libelle_trimestre(f),
                                 "calcule": f in calcules} for f in fins_t]}

    def serie(cle, classe, fins):
        valeurs, etiquettes, derives = [], [], []
        nature = METRIQUES[cle][2] if cle in METRIQUES else ("flux" if cle in COMPOSANTES_FLUX else "stock")
        for f in fins:
            if nature == "stock":
                v, e = _valeur_stock(collecte[cle], f)
                valeurs.append(v); etiquettes.append(e); derives.append(False)
                continue
            source = collecte[cle][classe]
            if f in source:
                valeurs.append(source[f][1]); etiquettes.append(source[f][2]); derives.append(False)
            elif classe == "trimestriel" and f in calcules and cle not in NON_ADDITIVES:
                v = _quatrieme_trimestre(collecte[cle], reference_annuelle=reference, fin=f)
                valeurs.append(v); etiquettes.append(None); derives.append(v is not None)
            else:
                valeurs.append(None); etiquettes.append(None); derives.append(False)
        return valeurs, etiquettes, derives

    ruptures = []
    for bloc, classe in ((annuel, "annuel"), (trimestriel, "trimestriel")):
        fins = [p["fin"] for p in bloc["periodes"]]
        bloc["series"], bloc["etiquettes"], bloc["derives"] = {}, {}, {}
        for cle in CHAINES:
            v, e, d = serie(cle, classe, fins)
            bloc["series"][cle], bloc["etiquettes"][cle], bloc["derives"][cle] = v, e, d
            if not cle.startswith("_"):
                ruptures += _ruptures(cle, classe, bloc["periodes"], e)
        _calculer_derivees(bloc)
        for cle in [c for c in bloc["series"] if c.startswith("_")]:
            for dico in (bloc["series"], bloc["etiquettes"], bloc["derives"]):
                dico.pop(cle, None)

    return {
        "source": "SEC EDGAR (XBRL, %s)" % taxonomie,
        "taxonomie": taxonomie,
        "devise_comptes": devise,
        "societe": donnees.get("entityName"),
        "annuel": annuel,
        "trimestriel": trimestriel if trimestriel["periodes"] else None,
        "ruptures": ruptures,
    }


def _libelle_trimestre(fin):
    return "T%d %s" % ((int(fin[5:7]) - 1) // 3 + 1, fin[:4])


def _quatrieme_trimestre(rangees, reference_annuelle, fin):
    """T4 = exercice - (T1 + T2 + T3), pour une grandeur additive."""
    annuel = rangees["annuel"].get(fin)
    if not annuel:
        return None
    debut_a = reference_annuelle[fin][0]
    trimestres = [v for f, (d, v, _e) in rangees["trimestriel"].items()
                  if d and _jours(debut_a, d) >= -5 and _jours(f, fin) >= 20]
    if len(trimestres) != 3:
        return None
    return annuel[1] - sum(trimestres)


def _ruptures(cle, classe, periodes, etiquettes):
    """Changement d'etiquette XBRL d'une periode a la suivante : a verifier."""
    sortie, precedente = [], None
    for p, e in zip(periodes, etiquettes):
        if e and precedente and e != precedente:
            sortie.append({"metrique": cle, "libelle": METRIQUES[cle][0], "frequence": classe,
                           "periode": p["libelle"], "de": precedente, "vers": e})
        if e:
            precedente = e
    return sortie


def _ratio(a, b, facteur=100.0):
    if a is None or b in (None, 0):
        return None
    return a / b * facteur


def _calculer_derivees(bloc):
    """Grandeurs calculees, avec des definitions affichees (DEFINITIONS)."""
    s = bloc["series"]
    n = len(bloc["periodes"])

    def get(c, i):
        v = s.get(c)
        return v[i] if v else None

    for c in ("resultat_brut", "fcf", "dette", "dette_nette", "marge_brute", "marge_operationnelle",
              "marge_nette", "marge_fcf", "croissance_ca", "roe", "amortissements", "ebitda",
              "dette_nette_ebitda", "dette_fcf"):
        s.setdefault(c, [None] * n)
        bloc["derives"].setdefault(c, [True] * n)
        bloc["etiquettes"].setdefault(c, [None] * n)
    for i in range(n):
        ca = get("chiffre_affaires", i)
        if s["resultat_brut"][i] is None and ca is not None and get("cout_ventes", i) is not None:
            s["resultat_brut"][i] = ca - get("cout_ventes", i)
        cfo, capex = get("flux_exploitation", i), get("capex", i)
        s["fcf"][i] = cfo - abs(capex) if (cfo is not None and capex is not None) else None
        if capex is not None:
            s["capex"][i] = abs(capex)
        if get("dividendes_verses", i) is not None:
            s["dividendes_verses"][i] = abs(get("dividendes_verses", i))
        # Dette financiere
        lt = get("_dette_lt_totale", i)
        if lt is None and (get("_dette_lt_non_courante", i) is not None or get("_dette_lt_courante", i) is not None):
            lt = (get("_dette_lt_non_courante", i) or 0.0) + (get("_dette_lt_courante", i) or 0.0)
        ct = [x for x in (get("_billets", i), get("_court_terme", i)) if x is not None]
        if s.get("dette") is not None and s["dette"][i] is not None:
            pass   # dette fournie directement (Yahoo)
        elif lt is not None or ct:
            s["dette"][i] = (lt or 0.0) + sum(ct)
        tre = get("tresorerie", i)
        s["dette_nette"][i] = s["dette"][i] - tre if (s["dette"][i] is not None and tre is not None) else None
        s["marge_brute"][i] = _ratio(s["resultat_brut"][i], ca)
        s["marge_operationnelle"][i] = _ratio(get("resultat_operationnel", i), ca)
        s["marge_nette"][i] = _ratio(get("resultat_net", i), ca)
        s["marge_fcf"][i] = _ratio(s["fcf"][i], ca)
        s["roe"][i] = _ratio(get("resultat_net", i), get("capitaux_propres", i))
        # Amortissements : ligne unique, ou somme corporels + incorporels (IFRS)
        if s["amortissements"][i] is None and get("_amort_corporels", i) is not None \
                and get("_amort_incorporels", i) is not None:
            s["amortissements"][i] = get("_amort_corporels", i) + get("_amort_incorporels", i)
            bloc["derives"]["amortissements"][i] = True
        if s["amortissements"][i] is not None:
            s["amortissements"][i] = abs(s["amortissements"][i])
        ro = get("resultat_operationnel", i)
        s["ebitda"][i] = ro + s["amortissements"][i] if (ro is not None and s["amortissements"][i] is not None) else None
        e = s["ebitda"][i]
        s["dette_nette_ebitda"][i] = s["dette_nette"][i] / e if (s["dette_nette"][i] is not None and e and e > 0) else None
        f = s["fcf"][i]
        s["dette_fcf"][i] = s["dette"][i] / f if (s["dette"][i] is not None and f and f > 0) else None
    # Croissance sur un an : periode equivalente un an plus tot
    fins = [p["fin"] for p in bloc["periodes"]]
    for i, f in enumerate(fins):
        for j in range(i):
            if 350 <= _jours(fins[j], f) <= 380:
                s["croissance_ca"][i] = _ratio((get("chiffre_affaires", i) or 0) - (get("chiffre_affaires", j) or 0),
                                               get("chiffre_affaires", j)) \
                    if get("chiffre_affaires", i) is not None and get("chiffre_affaires", j) else None


# ---------------------------------------------------------------------------
# 2. Yahoo (societes non declarantes a la SEC)
# ---------------------------------------------------------------------------

CHAMPS_YAHOO = {
    "chiffre_affaires": "TotalRevenue", "cout_ventes": "CostOfRevenue", "resultat_brut": "GrossProfit",
    "resultat_operationnel": "OperatingIncome", "resultat_net": "NetIncomeCommonStockholders",
    "bpa": "DilutedEPS", "actions": "DilutedAverageShares", "flux_exploitation": "OperatingCashFlow",
    "capex": "CapitalExpenditure", "dividendes_verses": "CashDividendsPaid",
    "tresorerie": "CashAndCashEquivalents", "dette": "TotalDebt", "capitaux_propres": "StockholdersEquity",
    "actif_total": "TotalAssets", "passif_total": "TotalLiabilitiesNetMinorityInterest",
    "amortissements": "ReconciledDepreciation",
    # Depuis fin 2026, Yahoo ne publie plus TotalRevenue pour les societes europeennes : le
    # chiffre d'affaires y figure sous OperatingRevenue (verifie le 11/12/2026 : LVMH, ENGIE, E.ON,
    # BNP ; pour LVMH, OperatingRevenue = GrossProfit + CostOfRevenue au million pres). Repli seulement.
    "_ca_exploitation": "OperatingRevenue",
}


def _brut_yahoo(ticker):
    cle = "yahoo:etats3:%s" % ticker
    cache = reseau.lire_cache(cle, TTL_ETATS)
    if cache is not None:
        return cache
    types = ",".join(p + c for p in ("annual", "quarterly") for c in CHAMPS_YAHOO.values())
    fin = int(time.time())
    url = marche.BASE_SERIES + urllib.parse.quote(ticker) + "?" + urllib.parse.urlencode({
        "symbol": ticker, "type": types, "period1": fin - 3600 * 24 * 365 * 12, "period2": fin})
    try:
        donnees = reseau.telecharger_json(url, delai=40)
    except reseau.ErreurReseau as e:
        donnees, echec = None, str(e)
    else:
        blocs = (donnees.get("timeseries") or {}).get("result") or []
        echec = None if any(len(b) > 2 for b in blocs) else "réponse sans aucune série"
    if echec:
        # Coupure ou refus passager : la derniere reponse connue, jamais une reponse vide
        # gardee 12 h (les etats et les comparaisons disparaissaient jusqu'au lendemain).
        ancien, quand = reseau.lire_cache_perime(cle)
        if ancien:
            controles.signaler("source", ticker, "États financiers Yahoo injoignables (%s) : dernière réponse connue utilisée" % echec,
                               age_heures=round((time.time() - (quand or 0)) / 3600.0, 1))
            return ancien
        raise reseau.ErreurReseau(echec)
    reseau.ecrire_cache(cle, donnees)
    return donnees


def normaliser_yahoo(donnees):
    """Series fondamentales Yahoo -> meme structure que normaliser_sec()."""
    brut = {"annual": {}, "quarterly": {}}
    devises = []
    for bloc in ((donnees.get("timeseries") or {}).get("result") or []):
        type_ = ((bloc.get("meta") or {}).get("type") or [""])[0]
        for prefixe in brut:
            if type_.startswith(prefixe):
                champ = type_[len(prefixe):]
                for v in bloc.get(type_) or []:
                    if v and v.get("asOfDate") and (v.get("reportedValue") or {}).get("raw") is not None:
                        brut[prefixe].setdefault(champ, {})[v["asOfDate"]] = v["reportedValue"]["raw"]
                        if v.get("currencyCode"):
                            devises.append(v["currencyCode"])
    for prefixe in brut:
        repli = brut[prefixe].pop("OperatingRevenue", {})
        ca = brut[prefixe].setdefault("TotalRevenue", {})
        for date, v in repli.items():
            if date not in ca:
                ca[date] = v
                brut[prefixe].setdefault("_etiquette_ca", {})[date] = "OperatingRevenue"
    if not any(v for k, v in brut["annual"].items() if not k.startswith("_")):
        return None
    sortie = {"source": "Yahoo Finance (séries fondamentales)", "taxonomie": None,
              "devise_comptes": max(set(devises), key=devises.count) if devises else None,
              "societe": None, "ruptures": []}
    for prefixe, nom in (("annual", "annuel"), ("quarterly", "trimestriel")):
        # Axe : periodes du compte de resultat ; a defaut, du bilan
        fins = set(brut[prefixe].get("TotalRevenue", {})) or set(brut[prefixe].get("NetIncomeCommonStockholders", {}))
        if not fins:
            fins = set(brut[prefixe].get("TotalAssets", {}))
        fins = sorted(fins)
        if not fins:
            sortie[nom] = None
            continue
        bloc = {"periodes": [{"fin": f, "debut": None,
                              "libelle": ("Ex. " + f[:4] + " (" + f[5:7] + "/" + f[:4] + ")") if nom == "annuel"
                              else _libelle_trimestre(f), "calcule": False} for f in fins],
                "series": {}, "etiquettes": {}, "derives": {}}
        etiq_ca = brut[prefixe].get("_etiquette_ca", {})
        for cle, champ in CHAMPS_YAHOO.items():
            if cle.startswith("_"):
                continue
            valeurs = [brut[prefixe].get(champ, {}).get(f) for f in fins]
            bloc["series"][cle] = valeurs
            bloc["etiquettes"][cle] = [(etiq_ca.get(f, champ) if cle == "chiffre_affaires" else champ)
                                       if v is not None else None for v, f in zip(valeurs, fins)]
            bloc["derives"][cle] = [False] * len(fins)
        _calculer_derivees(bloc)
        sortie[nom] = bloc
    return sortie


# ---------------------------------------------------------------------------
# 3. Etats financiers d'une societe
# ---------------------------------------------------------------------------

def _completer_esef(resultat, ticker):
    """
    Societe europeenne hors SEC : le rapport annuel OFFICIEL (ESEF, voir esef.py) comble les
    chiffres annuels que Yahoo ne donne pas, et CONTROLE ceux qu'il donne (meme exercice, ecart
    au-dela de 1 % signale). Sans ISIN connu (titre non detenu), rien n'est fait.
    """
    instr = patrimoine.instrument_par_ticker(ticker) if base._fichier else None
    isin = (instr or {}).get("isin")
    A = resultat.get("annuel")
    if not isin or not A or not A.get("periodes"):
        return
    E = esef.faits_si_prets(isin)                  # jamais d'attente : telechargement en arriere-plan
    if not E or not E.get("valeurs"):
        resultat["controle_esef"] = {"en_attente": True}
        return
    if E.get("devise") and resultat.get("devise_comptes") and E["devise"] != resultat["devise_comptes"]:
        return                                    # comptes publies dans une autre devise : pas comparable
    fins = [p["fin"] for p in A["periodes"]]
    ecarts, combles = [], []
    for cle, serie in E["valeurs"].items():
        if cle not in A["series"]:
            continue
        for fin_e, v_e in serie.items():
            proches = [i for i, f in enumerate(fins) if abs(_jours(f, fin_e)) <= 7]
            if not proches:
                continue
            i = proches[0]
            v_y = A["series"][cle][i]
            if v_y is None:
                A["series"][cle][i] = v_e
                A["etiquettes"][cle][i] = "ESEF " + E["concepts"].get(cle, "")
                A["derives"][cle][i] = False
                combles.append({"cle": cle, "fin": fins[i]})
            elif cle == "chiffre_affaires" and v_e:
                ecarts.append({"fin": fins[i], "yahoo": v_y, "esef": v_e, "ecart_pct": (v_y / v_e - 1) * 100.0})
    if combles:
        _calculer_derivees(A)
    resultat["controle_esef"] = {
        "rapports": E.get("rapports"), "combles": combles, "ecarts": ecarts,
        "concorde": all(abs(e["ecart_pct"]) <= 1.0 for e in ecarts) if ecarts else None,
        "source": "Rapports annuels officiels ESEF (filings.xbrl.org), LEI %s" % E.get("lei"),
    }
    if combles:
        resultat["source"] = resultat["source"] + " + rapports officiels ESEF"


def ticker_fondamentaux(ticker):
    """Cotation a utiliser pour les fondamentaux (GDR, ADR, autre place : voir instruments)."""
    instr = patrimoine.instrument_par_ticker(ticker) if base._fichier else None
    return (instr or {}).get("ticker_fondamentaux") or ticker


def etats_financiers(ticker, forcer=False):
    """
    Etats financiers normalises : SEC si la societe y depose, sinon Yahoo.
    Le resultat normalise (quelques dizaines de Ko) est mis en cache 12 h.
    """
    tf = ticker_fondamentaux(ticker)
    cle = "entreprise:etats3:%s" % tf
    if not forcer:
        cache = reseau.lire_cache(cle, TTL_ETATS)
        if cache is not None:
            return cache
    resultat = None
    cik = None
    try:
        cik = risques_sec.cik_pour_ticker(tf)
    except Exception:
        cik = None
    if cik:
        try:
            resultat = normaliser_sec(risques_sec.faits_xbrl(cik))
        except Exception:
            resultat = None
    if not resultat or not resultat["annuel"]["periodes"]:
        try:
            resultat = normaliser_yahoo(_brut_yahoo(tf))
        except Exception:
            resultat = None
        if resultat:
            try:
                _completer_esef(resultat, ticker)
            except Exception:
                pass                                  # source de controle : jamais bloquante
    if not resultat:
        # Sources muettes : le dernier resultat connu (signale) plutot que rien.
        ancien, quand = reseau.lire_cache_perime(cle)
        if ancien and ancien.get("disponible"):
            return dict(ancien, perime=True, horodatage_cache=quand)
        return {"disponible": False, "ticker": ticker, "ticker_fondamentaux": tf,
                "raison": "Aucun état financier trouvé (ni à la SEC, ni chez Yahoo) ; "
                          "si la connexion vient de revenir, réessayez dans quelques minutes."}
    resultat.update({
        "disponible": True, "ticker": ticker, "ticker_fondamentaux": tf if tf != ticker else None,
        "definitions": DEFINITIONS,
        "metriques": {c: {"libelle": l, "nature": n} for c, (l, n, _t) in METRIQUES.items()},
        "profondeur": {"annuel": len((resultat.get("annuel") or {}).get("periodes") or []),
                       "trimestriel": len((resultat.get("trimestriel") or {}).get("periodes") or [])},
        "derniere_periode": ((resultat.get("annuel") or {}).get("periodes") or [{}])[-1].get("fin"),
        "calcule_le": base._maintenant() if base._fichier else None,
    })
    if not (resultat.get("controle_esef") or {}).get("en_attente"):
        reseau.ecrire_cache(cle, resultat)       # rapports officiels en cours : on recalculera
    return resultat


# ---------------------------------------------------------------------------
# 4. Fiche : en-tete et chiffres cles
# ---------------------------------------------------------------------------

def fiche(ticker):
    """En-tete (cotation) et chiffres cles (Yahoo, 12 mois glissants + etats)."""
    ticker = (ticker or "").strip().upper()
    tf = ticker_fondamentaux(ticker)
    tickers = [ticker] + ([tf] if tf != ticker else [])
    cot = marche.lot_cotations(tickers, fraicheur=60)
    q = cot.get(ticker)
    if not q:
        raise base.ErreurBase("%s est introuvable chez Yahoo Finance." % ticker)
    qf = cot.get(tf) or q
    try:
        p = marche.profil(tf)
    except Exception:
        p = {}
    statut, per = patrimoine.statut_per(qf.get("per"), qf.get("bpa"))
    ca, fcf = p.get("chiffre_affaires"), p.get("flux_tresorerie_libre")
    dette_nette = (p["dette_totale"] - p["tresorerie"]) if (p.get("dette_totale") is not None
                                                           and p.get("tresorerie") is not None) else None
    pct = lambda v: v * 100.0 if isinstance(v, (int, float)) and v != 0 else None
    cles = {
        "per": {"valeur": per, "statut": statut, "source": "Yahoo, 12 mois glissants"},
        "per_prevu": {"valeur": qf.get("per_prevu") if (qf.get("per_prevu") or 0) > 0 else None,
                      "statut": "n.s." if (qf.get("per_prevu") or 1) <= 0 else None, "source": "Yahoo, consensus"},
        "marge_brute": {"valeur": pct(p.get("marge_brute")), "source": "Yahoo, 12 mois glissants"},
        "marge_operationnelle": {"valeur": pct(p.get("marge_exploitation")), "source": "Yahoo, 12 mois glissants"},
        "marge_nette": {"valeur": pct(p.get("marge_nette")), "source": "Yahoo, 12 mois glissants"},
        "fcf": {"valeur": fcf, "devise": qf.get("devise_comptes") or qf.get("devise"), "source": "Yahoo, 12 mois glissants"},
        "marge_fcf": {"valeur": fcf / ca * 100.0 if (fcf is not None and ca) else None, "source": "Yahoo, 12 mois glissants"},
        "croissance_ca": {"valeur": pct(p.get("croissance_ca")), "source": "Yahoo, dernier trimestre sur un an"},
        "croissance_benefices": {"valeur": pct(p.get("croissance_benefices")), "source": "Yahoo, dernier trimestre sur un an"},
        "roe": {"valeur": pct(p.get("roe")), "source": "Yahoo, 12 mois glissants"},
        "dette_nette_fcf": {"valeur": dette_nette / fcf if (dette_nette is not None and fcf and fcf > 0) else None,
                            "tresorerie_nette": dette_nette is not None and dette_nette < 0,
                            "source": "Yahoo : (dette totale - trésorerie) / FCF"},
        "rendement": {"valeur": (qf.get("rendement_dividende") or 0) * 100.0 if qf.get("rendement_dividende") is not None else None,
                      "source": "Yahoo"},
        "taux_distribution": {"valeur": pct(p.get("taux_distribution")), "source": "Yahoo"},
        "beta": {"valeur": p.get("beta_yahoo") or None, "source": "Yahoo"},
        "plus_haut_52s": {"valeur": q.get("plus_haut_52s"), "source": "Yahoo"},
        "plus_bas_52s": {"valeur": q.get("plus_bas_52s"), "source": "Yahoo"},
    }
    cap = qf.get("capitalisation")
    return {
        "ticker": ticker, "ticker_fondamentaux": tf if tf != ticker else None,
        "nom": q.get("nom") or p.get("nom") or ticker, "place": q.get("place"), "devise": q.get("devise"),
        "devise_comptes": qf.get("devise_comptes"), "type": q.get("type"),
        "prix": q.get("prix"), "variation": q.get("variation_jour"), "variation_pct": q.get("variation_jour_pct"),
        "capitalisation": cap, "devise_capitalisation": qf.get("devise"),
        "secteur": p.get("secteur"), "industrie": p.get("industrie"), "pays": p.get("pays"),
        "resume": p.get("resume"), "heure_cotation": q.get("heure_cotation"),
        "differe_minutes": q.get("differe_minutes"), "perime": q.get("perime"),
        "chiffres_cles": cles, "sec": bool(_cik(tf)),
        # Fiche Yahoo lue dans le cache (source muette) ou absente pour le moment : dit a l'ecran.
        "profil_perime": p.get("horodatage_cache") if p.get("perime") else None,
        "profil_indisponible": p.get("indisponible"),
    }


def _cik(ticker):
    try:
        return risques_sec.cik_pour_ticker(ticker)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 5. Cours pour le graphique
# ---------------------------------------------------------------------------

PERIODES_COURS = {
    "1J": ("1d", "5m"), "5J": ("5d", "15m"), "1M": ("1mo", "1d"), "6M": ("6mo", "1d"),
    "YTD": ("ytd", "1d"), "1A": ("1y", "1d"), "5A": ("5y", "1wk"), "MAX": ("max", "1mo"),
}


def cours(ticker, periode="1A"):
    """
    Cours de cloture REELS (non ajustes, comme sur tout graphique de cours)
    sur la periode, avec l'intervalle adapte. Les intraday sont gardes 5 min.
    """
    periode = periode if periode in PERIODES_COURS else "1A"
    plage, intervalle = PERIODES_COURS[periode]
    cle = "cours2:%s:%s" % (ticker, periode)
    ttl = 300 if intervalle.endswith("m") else reseau.TTL_COURT
    cache = reseau.lire_cache(cle, ttl)
    if cache is not None:
        return cache
    url = marche.BASE_CHART + urllib.parse.quote(ticker) + "?" + urllib.parse.urlencode(
        {"range": plage, "interval": intervalle, "includePrePost": "false"})
    try:
        donnees = reseau.telecharger_json(url)
        bloc = ((donnees.get("chart") or {}).get("result") or [None])[0]
    except reseau.ErreurReseau:
        bloc = None
    if not bloc:
        ancien, quand = reseau.lire_cache_perime(cle)
        if ancien and ancien.get("prix"):
            return dict(ancien, perime=True, horodatage_cache=quand)
        raise base.ErreurBase("Aucun cours pour %s (source injoignable pour le moment)." % ticker)
    temps = bloc.get("timestamp") or []
    fermetures = (((bloc.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
    points = [(t, p) for t, p in zip(temps, fermetures) if p is not None]
    meta = bloc.get("meta") or {}
    sortie = {
        "ticker": ticker, "periode": periode, "devise": meta.get("currency"),
        "intraday": intervalle.endswith("m"),
        "temps": [t for t, _ in points], "prix": [p for _, p in points],
        # `chartPreviousClose` = cloture qui precede la FENETRE demandee : la
        # veille seulement sur range=1d (verifie le 19/10/2026 sur AAPL et
        # MC.PA). Sur une periode longue ce serait une cloture ancienne.
        "cloture_veille": meta.get("chartPreviousClose") if plage == "1d" else None,
    }
    reseau.ecrire_cache(cle, sortie)
    return sortie


# ---------------------------------------------------------------------------
# 6. Series comparees (constructeur de graphiques)
# ---------------------------------------------------------------------------

def series(tickers, metriques, frequence="annuel"):
    """
    Series pour le constructeur de graphiques, une par (societe, metrique).

    Les montants de societes publiant dans des devises differentes ne sont
    jamais additionnes ni compares tels quels : ils sont convertis en EUR au
    cours de cloture de chaque fin de periode, et la conversion est signalee.
    """
    tickers = [t.strip().upper() for t in tickers if t and t.strip()][:6]
    metriques = [m for m in metriques if m in METRIQUES][:6]
    with ThreadPoolExecutor(max_workers=4) as pool:
        etats = dict(zip(tickers, pool.map(lambda t: etats_financiers(t), tickers)))
    devises = {e.get("devise_comptes") for e in etats.values() if e.get("disponible")}
    convertir = len(devises) > 1 and any(METRIQUES[m][1] in ("montant", "par_action") for m in metriques)
    sortie = []
    for t in tickers:
        e = etats[t]
        bloc = e.get(frequence) if e.get("disponible") else None
        if not bloc:
            sortie.append({"ticker": t, "disponible": False,
                           "raison": e.get("raison") or "Pas de données %s." % frequence})
            continue
        for m in metriques:
            valeurs = list(bloc["series"].get(m) or [None] * len(bloc["periodes"]))
            unite = e["devise_comptes"]
            if convertir and METRIQUES[m][1] in ("montant", "par_action") and e["devise_comptes"] != "EUR":
                valeurs = _convertir(valeurs, [p["fin"] for p in bloc["periodes"]], e["devise_comptes"])
                unite = "EUR (converti)"
            sortie.append({
                "ticker": t, "metrique": m, "libelle": METRIQUES[m][0], "nature": METRIQUES[m][1],
                "unite": unite if METRIQUES[m][1] in ("montant", "par_action") else
                         {"pct": "%", "multiple": "x (multiple)"}.get(METRIQUES[m][1], "actions"),
                "periodes": bloc["periodes"], "valeurs": valeurs,
                "derives": bloc["derives"].get(m), "source": e["source"], "disponible": True,
            })
    return {"series": sortie, "conversion": "Montants convertis en EUR au cours de clôture de chaque fin "
                                            "de période (Yahoo)" if convertir else None}


def _convertir(valeurs, fins, devise):
    try:
        h = marche.historique("%sEUR=X" % devise, "max", ajuste=False)
    except Exception:
        return [None] * len(valeurs)
    sortie = []
    for v, f in zip(valeurs, fins):
        taux = patrimoine._valeur_a_date(h, f)
        sortie.append(v * taux if (v is not None and taux) else None)
    return sortie


# ---------------------------------------------------------------------------
# 7. Graphiques epingles
# ---------------------------------------------------------------------------

def graphiques(ticker):
    import json
    lignes = base.lire("SELECT * FROM graphiques_epingles WHERE ticker = ? ORDER BY ordre, id",
                       ((ticker or "").upper(),))
    for l in lignes:
        l["config"] = json.loads(l["config"])
    return lignes


def epingler(ticker, titre, config):
    import json
    config = {"metriques": [m for m in config.get("metriques") or [] if m in METRIQUES][:6],
              "frequence": "trimestriel" if config.get("frequence") == "trimestriel" else "annuel",
              "type": "lignes" if config.get("type") == "lignes" else "barres",
              "societes": [t.strip().upper() for t in config.get("societes") or [] if t.strip()][:6]}
    if not config["metriques"]:
        raise base.ErreurBase("Choisissez au moins une métrique.")
    ordre = base.lire_un("SELECT COALESCE(MAX(ordre), -1) + 1 AS o FROM graphiques_epingles WHERE ticker = ?",
                         ((ticker or "").upper(),))["o"]
    with base.ecriture() as c:
        c.execute("INSERT INTO graphiques_epingles (ticker, titre, config, ordre, cree_le) VALUES (?,?,?,?,?)",
                  ((ticker or "").upper(), (titre or "Graphique").strip()[:80], json.dumps(config), ordre,
                   base._maintenant()))
    return graphiques(ticker)


def desepingler(graphique_id):
    with base.ecriture() as c:
        c.execute("DELETE FROM graphiques_epingles WHERE id = ?", (graphique_id,))


# ---------------------------------------------------------------------------
# 8. Ratios
# ---------------------------------------------------------------------------

def ratios(ticker):
    """
    Ratios de valorisation et d'endettement, chacun avec sa formule, sa
    periode et ses sources. Rien n'est estime : une composante absente donne
    n.d., un denominateur negatif ou nul donne n.s.

    * P/E (12 mois glissants) : Yahoo.
    * P/E du dernier exercice : capitalisation du jour / resultat net publie.
    * Dette nette / EBITDA et Dette / FCF : etats publies, meme exercice.
    * CA / capitalisation : CA du dernier exercice / capitalisation du jour.
    Quand le CA est publie dans une autre devise que la capitalisation, il est
    converti au cours du jour, et c'est dit.
    """
    f = fiche(ticker)
    e = etats_financiers(ticker)
    sortie = {"ticker": ticker, "ratios": [], "devise_capitalisation": f.get("devise_capitalisation")}
    per = f["chiffres_cles"]["per"]
    sortie["ratios"].append({"cle": "per", "libelle": "P/E (12 mois glissants)", "valeur": per["valeur"],
                             "statut": per.get("statut"), "formule": "Cours / bénéfice par action des 12 derniers mois",
                             "source": "Yahoo Finance", "periode": "12 derniers mois"})
    if not e.get("disponible"):
        sortie["raison"] = e.get("raison")
        return sortie
    A = e["annuel"]
    i = len(A["periodes"]) - 1
    periode = A["periodes"][i]["libelle"] if i >= 0 else None
    s = A["series"]

    def dernier(cle):
        return s.get(cle)[i] if (i >= 0 and s.get(cle)) else None

    cap = f.get("capitalisation")
    devise_cap, devise_comptes = f.get("devise_capitalisation"), e.get("devise_comptes")
    taux, note_change = 1.0, None
    if devise_cap and devise_comptes and devise_cap != devise_comptes:
        t = marche.taux_change_detail(devise_comptes, devise_cap)
        taux = t.get("taux")
        note_change = ("Montants publiés en %s convertis en %s au cours du jour (%s)"
                       % (devise_comptes, devise_cap, "%.4f" % taux if taux else "indisponible"))

    def rapport_cap(numerateur, statut_negatif):
        if cap is None or numerateur is None or taux is None:
            return None, None
        if numerateur <= 0:
            return None, statut_negatif
        return cap / (numerateur * taux), None

    v, st = rapport_cap(dernier("resultat_net"), "n.s.")
    sortie["ratios"].append({"cle": "per_exercice", "libelle": "P/E sur le dernier exercice", "valeur": v, "statut": st,
                             "formule": "Capitalisation du jour / résultat net (part du groupe) du dernier exercice",
                             "source": "Yahoo (capitalisation) ; %s (résultat net)" % e["source"],
                             "periode": periode, "change": note_change})
    for cle, libelle in (("dette_nette_ebitda", "Dette nette / EBITDA"), ("dette_fcf", "Dette / FCF")):
        valeur = dernier(cle)
        statut = None
        if valeur is None:
            denom = dernier("ebitda" if cle == "dette_nette_ebitda" else "fcf")
            numer = dernier("dette_nette" if cle == "dette_nette_ebitda" else "dette")
            if denom is not None and denom <= 0 and numer is not None:
                statut = "n.s."
        sortie["ratios"].append({"cle": cle, "libelle": libelle, "valeur": valeur, "statut": statut,
                                 "formule": DEFINITIONS[cle], "source": e["source"], "periode": periode,
                                 "historique": [{"periode": p["libelle"], "valeur": s[cle][k]}
                                                for k, p in enumerate(A["periodes"])]})
    ca = dernier("chiffre_affaires")
    v = (ca * taux / cap) if (ca is not None and cap and taux) else None
    sortie["ratios"].append({"cle": "ca_capitalisation", "libelle": "CA / capitalisation", "valeur": v, "statut": None,
                             "formule": "Chiffre d'affaires du dernier exercice / capitalisation du jour (inverse du P/S)",
                             "source": "%s (CA) ; Yahoo (capitalisation)" % e["source"], "periode": periode,
                             "change": note_change})
    sortie["definition_ebitda"] = DEFINITIONS["ebitda"]
    return sortie



# ---------------------------------------------------------------------------
# 9. Segments (chiffre d'affaires ventile, depots SEC officiels)
# ---------------------------------------------------------------------------
#
# L'API « companyfacts » ne contient pas les ventilations : ce sont des faits
# DIMENSIONNES, presents seulement dans l'instance XBRL de chaque rapport
# annuel (fichier « ..._htm.xml » du depot). On lit les trois derniers
# rapports annuels (trois exercices chacun, donc jusqu'a cinq ans).
#
# Piege constate sur Apple (10-K 2025) : les membres d'un meme axe se
# chevauchent (« Product » = iPhone + Mac + iPad + Wearables ; « Service »
# figure deux fois). Une ventilation n'est presentee comme une partition que
# si, une fois retires les postes qui sont la somme d'autres postes, elle
# retombe sur le chiffre d'affaires total publie (a 0,5 % pres). Sinon les
# postes sont montres tels quels, avec la mention qu'ils ne s'additionnent pas.

import itertools
import re
import xml.etree.ElementTree as ET

AXES_SEGMENTS = {
    "produits": ("Par produit ou service", ("srt:ProductOrServiceAxis", "ifrs-full:ProductsAndServicesAxis")),
    "segments": ("Par segment opérationnel", ("us-gaap:StatementBusinessSegmentsAxis", "ifrs-full:SegmentsAxis")),
    "zones": ("Par zone géographique", ("srt:StatementGeographicalAxis", "ifrs-full:GeographicalAreasAxis")),
}
# Dimension complementaire toleree : celle qui dit « segments operationnels »
DIMENSIONS_NEUTRES = {("srt:ConsolidationItemsAxis", "us-gaap:OperatingSegmentsMember"),
                      ("ifrs-full:SegmentConsolidationItemsAxis", "ifrs-full:OperatingSegmentsMember")}
TOLERANCE_PARTITION = 0.005
TTL_SEGMENTS = 60 * 60 * 24 * 3
_XBRLI = "{http://www.xbrl.org/2003/instance}"
_XBRLDI = "{http://xbrl.org/2006/xbrldi}"
_LINK = "{http://www.xbrl.org/2003/linkbase}"
_XLINK = "{http://www.w3.org/1999/xlink}"


def _rapports_annuels(cik, nombre=3):
    risques_sec._attendre()
    depots = reseau.telecharger_json(risques_sec.URL_DEPOTS % cik, entetes=risques_sec._entetes("data.sec.gov"),
                                     delai=45)
    recents = (depots.get("filings") or {}).get("recent") or {}
    sortie = []
    for i, forme in enumerate(recents.get("form") or []):
        if forme in ("10-K", "20-F", "40-F"):
            sortie.append({"forme": forme, "date": recents["filingDate"][i],
                           "accession": recents["accessionNumber"][i].replace("-", "")})
            if len(sortie) >= nombre:
                break
    return sortie


def _fichiers_xbrl(cik, accession):
    """Instance XBRL et fichier de libelles d'un depot (lus dans son index)."""
    risques_sec._attendre()
    index = reseau.telecharger_json("https://www.sec.gov/Archives/edgar/data/%d/%s/index.json" % (cik, accession),
                                    entetes=risques_sec._entetes(), delai=45)
    noms = [i["name"] for i in (index.get("directory") or {}).get("item") or []]
    instance = next((n for n in noms if n.endswith("_htm.xml")), None)
    if not instance:
        candidats = [n for n in noms if n.endswith(".xml")
                     and not n.endswith(("_cal.xml", "_def.xml", "_lab.xml", "_pre.xml"))
                     and n != "FilingSummary.xml"]
        instance = candidats[0] if candidats else None
    libelles = next((n for n in noms if n.endswith("_lab.xml")), None)
    return instance, libelles


def _telecharger_depot(cik, accession, nom):
    risques_sec._attendre()
    return reseau.telecharger("https://www.sec.gov/Archives/edgar/data/%d/%s/%s" % (cik, accession, nom),
                              entetes=risques_sec._entetes(), brut=True, delai=90)


def lire_libelles(octets):
    """{"aapl:IPhoneMember": "iPhone"} : libelle court si publie, sinon libelle standard."""
    racine = ET.fromstring(octets)
    locs, arcs, textes = {}, {}, {}
    for lien in racine.iter(_LINK + "labelLink"):
        for el in lien:
            if el.tag == _LINK + "loc":
                ancre = (el.get(_XLINK + "href") or "").split("#")[-1]
                locs[el.get(_XLINK + "label")] = ancre.replace("_", ":", 1)
            elif el.tag == _LINK + "labelArc":
                arcs.setdefault(el.get(_XLINK + "from"), []).append(el.get(_XLINK + "to"))
            elif el.tag == _LINK + "label":
                role = (el.get(_XLINK + "role") or "").rsplit("/", 1)[-1]
                textes.setdefault(el.get(_XLINK + "label"), {})[role] = (el.text or "").strip()
    sortie = {}
    for cle_loc, element in locs.items():
        for cible in arcs.get(cle_loc, []):
            roles = textes.get(cible, {})
            libelle = roles.get("terseLabel") or roles.get("label")
            if libelle:
                sortie[element] = libelle.replace(" [Member]", "").strip()
    return sortie


def lire_instance(octets, etiquettes_ca):
    """
    Faits de chiffre d'affaires d'une instance XBRL, annuels :
    [(etiquette, dimensions (tuple trie), debut, fin, valeur)].
    """
    racine = ET.fromstring(octets)
    contextes = {}
    for c in racine.iter(_XBRLI + "context"):
        p = c.find(_XBRLI + "period")
        d, f = p.find(_XBRLI + "startDate"), p.find(_XBRLI + "endDate")
        if d is None or f is None:
            continue
        if c.find(".//" + _XBRLDI + "typedMember") is not None:
            continue   # dimensions « typees » : hors du perimetre traite
        dims = tuple(sorted((m.get("dimension"), (m.text or "").strip()) for m in c.iter(_XBRLDI + "explicitMember")))
        contextes[c.get("id")] = (d.text, f.text, dims)
    faits = []
    for el in racine:
        nom = el.tag.split("}")[-1]
        if nom not in etiquettes_ca or el.get("contextRef") not in contextes or el.text is None:
            continue
        d, f, dims = contextes[el.get("contextRef")]
        if not 330 <= _jours(d, f) <= 400:
            continue
        try:
            faits.append((nom, dims, d, f, float(el.text)))
        except ValueError:
            continue
    return faits


def _libelle_membre(membre, libelles):
    if membre in libelles:
        return libelles[membre]
    nom = membre.split(":")[-1]
    if nom.endswith("Member"):
        nom = nom[:-6]
    return " ".join(re.findall(r"[A-Z]+(?![a-z])|[A-Z][a-z]*|\d+", nom)) or nom


def _agreges(valeurs):
    """Membres dont la valeur est la somme d'au moins deux autres membres (sous-totaux)."""
    cles = [k for k, v in valeurs.items() if v]
    sortie = set()
    if len(cles) > 16:
        return sortie
    for m in cles:
        autres = [k for k in cles if k != m and k not in sortie]
        trouve = False
        for taille in range(2, len(autres) + 1):
            for combo in itertools.combinations(autres, taille):
                if abs(sum(valeurs[k] for k in combo) - valeurs[m]) <= abs(valeurs[m]) * 0.0005:
                    trouve = True
                    break
            if trouve:
                break
        if trouve:
            sortie.add(m)
    return sortie


def _normaliser_libelle(texte):
    return re.sub(r"[^a-z0-9]", "", texte.lower().replace("&", "and"))


def _fusionner_renommes(membres, libelles):
    """
    Une societe peut renommer un membre d'un rapport a l'autre (Nvidia :
    « Compute And Networking » puis « Compute & Networking »). Deux membres de
    meme libelle normalise sont la meme activite : leurs series sont reunies.
    En cas de periode commune, la valeur du membre le plus recent l'emporte.
    """
    groupes = {}
    for m, valeurs in membres.items():
        cle = _normaliser_libelle(_libelle_membre(m, libelles))
        groupes.setdefault(cle, []).append((m, valeurs))
    sortie = {}
    for liste in groupes.values():
        liste.sort(key=lambda x: max(x[1]), reverse=True)   # le plus recent d'abord
        principal, valeurs = liste[0][0], dict(liste[0][1])
        for _m, autres in liste[1:]:
            for f, v in autres.items():
                valeurs.setdefault(f, v)
        sortie[principal] = valeurs
    return sortie


def construire_segments(faits_par_depot, libelles):
    """
    faits_par_depot : [(date du depot, faits de lire_instance)], du plus recent au plus ancien.
    Retourne {cle_axe: {...}} pour chaque axe disponible.
    """
    # Etiquette du CA retenue : la premiere de la chaine qui a un total non dimensionne
    etiquette = None
    for _t, e in CHAINES["chiffre_affaires"]:
        if any(n == e and not dims for _d, faits in faits_par_depot for n, dims, _a, _b, _v in faits):
            etiquette = e
            break
    if not etiquette:
        return {}
    totaux, par_axe = {}, {}
    for _depot, faits in faits_par_depot:   # du plus recent au plus ancien : le premier vu l'emporte
        for nom, dims, _debut, fin, valeur in faits:
            if nom != etiquette:
                continue
            if not dims:
                totaux.setdefault(fin, valeur)
                continue
            utiles = [d for d in dims if d not in DIMENSIONS_NEUTRES]
            if len(utiles) != 1:
                continue
            axe, membre = utiles[0]
            for cle_axe, (_l, noms) in AXES_SEGMENTS.items():
                if axe in noms:
                    par_axe.setdefault(cle_axe, {}).setdefault(membre, {}).setdefault(fin, valeur)
    sortie = {}
    fins = sorted(totaux)[-5:]
    for cle_axe in list(par_axe):
        par_axe[cle_axe] = _fusionner_renommes(par_axe[cle_axe], libelles)
    for cle_axe, membres in par_axe.items():
        if len(membres) < 2:
            continue
        derniere = max(f for m in membres.values() for f in m)
        agreges = _agreges({m: v.get(derniere) for m, v in membres.items()})
        retenus = [m for m in membres if m not in agreges]
        partition = []
        for f in fins:
            total = totaux.get(f)
            valeurs = [membres[m].get(f) for m in retenus]
            if total and all(v is not None for v in valeurs):
                partition.append(abs(sum(valeurs) - total) <= abs(total) * TOLERANCE_PARTITION)
            else:
                partition.append(False)
        retenus.sort(key=lambda m: -(membres[m].get(derniere) or 0))
        sortie[cle_axe] = {
            "libelle": AXES_SEGMENTS[cle_axe][0],
            "periodes": [{"fin": f, "libelle": "Ex. " + f[:4] + " (" + f[5:7] + "/" + f[:4] + ")"} for f in fins],
            "membres": [{"cle": m, "libelle": _libelle_membre(m, libelles),
                         "valeurs": [membres[m].get(f) for f in fins]} for m in retenus],
            "sous_totaux_retires": [_libelle_membre(m, libelles) for m in agreges],
            "total": [totaux.get(f) for f in fins],
            "partition": partition,
            "etiquette": etiquette,
        }
    return sortie


def segments(ticker):
    """Chiffre d'affaires par segment, produit et zone : depots SEC uniquement."""
    tf = ticker_fondamentaux(ticker)
    cle = "entreprise:segments:%s" % tf
    cache = reseau.lire_cache(cle, TTL_SEGMENTS)
    if cache is not None:
        return cache
    cik = _cik(tf)
    if not cik:
        return {"disponible": False, "ticker": ticker,
                "raison": "Ventilation du chiffre d'affaires disponible seulement pour les sociétés qui déposent "
                          "leurs comptes à la SEC (format XBRL). Pour les autres, il n'existe pas de source gratuite, "
                          "structurée et vérifiable : rien n'est affiché plutôt qu'un chiffre incertain."}
    faits_par_depot, libelles, depots = [], {}, []
    for rapport in _rapports_annuels(cik):
        try:
            instance, fichier_libelles = _fichiers_xbrl(cik, rapport["accession"])
            if not instance:
                continue
            faits_par_depot.append((rapport["date"], lire_instance(
                _telecharger_depot(cik, rapport["accession"], instance),
                {e for _t, e in CHAINES["chiffre_affaires"]})))
            depots.append(rapport)
            if fichier_libelles:
                # Libelles de CHAQUE rapport : un membre renomme garde son libelle d'epoque
                for k, v in lire_libelles(_telecharger_depot(cik, rapport["accession"], fichier_libelles)).items():
                    libelles.setdefault(k, v)
        except Exception:
            continue
    axes = construire_segments(faits_par_depot, libelles)
    if not axes:
        resultat = {"disponible": False, "ticker": ticker,
                    "raison": "Aucune ventilation du chiffre d'affaires dans les derniers rapports annuels déposés."}
    else:
        try:
            devise = etats_financiers(ticker).get("devise_comptes")
        except Exception:
            devise = None
        resultat = {"disponible": True, "ticker": ticker, "axes": axes, "devise": devise,
                    "source": "SEC EDGAR, instances XBRL des rapports annuels (%s)" % ", ".join(
                        "%s du %s" % (d["forme"], d["date"]) for d in depots)}
    reseau.ecrire_cache(cle, resultat)
    return resultat
