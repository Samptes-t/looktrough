# -*- coding: utf-8 -*-
"""
generer_demo.py — Fabrique le portefeuille FICTIF de l'edition demo, « Looktrough(1) ».

Trois fichiers de transactions, aux formats reels des courtiers (les memes que
ceux que lit l'import), dans donnees/demo :

  * CTO Trade Republic (export CSV) depuis mars 2022 : 6 actions et 3 ETF
    larges (plans d'investissement mensuels), environ 20 000 EUR aujourd'hui ;
  * PEA BoursoBank (export CSV des operations) depuis fevrier 2022 : 4 actions
    francaises et 4 ETF larges eligibles au PEA, environ 45 000 EUR ;
  * crypto Trade Republic : bitcoin, ether et solana, environ 4 000 EUR.

Les OPERATIONS sont inventees (dates, montants) ; les PRIX ne le sont pas :
chaque achat ou vente est passe au cours de cloture REEL du jour (Yahoo,
non ajuste), converti en euros au change reel du jour pour les titres en
dollars (Trade Republic execute en euros). Les montants sont ensuite mis a
l'echelle pour atteindre la valeur cible aux cours d'aujourd'hui.

Usage : python -X utf8 code/outils/generer_demo.py   (reseau necessaire)
rattachements.json (ISIN -> ticker) est ecrit a cote : l'edition demo importe
les fichiers sans rien demander.
"""

import csv
import datetime
import hashlib
import io
import json
import math
import os
import sys

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(ICI))

import chemins  # noqa: E402
import marche  # noqa: E402

AUJOURDHUI = datetime.date.today()

# --- Titres ---------------------------------------------------------------
# (ticker de valorisation, ISIN, nom affiche par le courtier, classe Trade Republic)
TITRES = {
    "EUNL.DE": ("IE00B4L5Y983", "Core MSCI World USD (Acc)", "FUND"),
    "SXR8.DE": ("IE00B5BMR087", "Core S&P 500 USD (Acc)", "FUND"),
    "IS3N.DE": ("IE00BKM4GZ66", "Core MSCI EM IMI USD (Acc)", "FUND"),
    "AAPL": ("US0378331005", "Apple", "STOCK"),
    "MSFT": ("US5949181045", "Microsoft", "STOCK"),
    "NVDA": ("US67066G1040", "NVIDIA", "STOCK"),
    "AMZN": ("US0231351067", "Amazon.com", "STOCK"),
    "ASML.AS": ("NL0010273215", "ASML Holding", "STOCK"),
    "V": ("US92826C8394", "Visa (A)", "STOCK"),
    "BTC-EUR": ("BTC", "Bitcoin", "CRYPTO"),
    "ETH-EUR": ("ETH", "Ethereum", "CRYPTO"),
    "SOL-EUR": ("SOL", "Solana", "CRYPTO"),
    "MC.PA": ("FR0000121014", "LVMH MOET HENNESSY VUITTON", None),
    "TTE.PA": ("FR0000120271", "TOTALENERGIES SE", None),
    "AI.PA": ("FR0000120073", "AIR LIQUIDE", None),
    "SU.PA": ("FR0000121972", "SCHNEIDER ELECTRIC SE", None),
    "CW8.PA": ("LU1681043599", "AMUNDI MSCI WORLD UCITS ETF EUR (C)", None),
    "PSP5.PA": ("FR0011871128", "AMUNDI PEA S&P 500 UCITS ETF", None),
    "PUST.PA": ("FR0011871110", "AMUNDI PEA NASDAQ-100 UCITS ETF", None),
    "PAEEM.PA": ("FR0013412020", "AMUNDI PEA MSCI EMERGING MARKETS ESG", None),
}

# --- Plans (montants en euros avant mise a l'echelle) -----------------------
CTO_PLAN_MENSUEL = (("2022-03-02", "2026-11-02"), {"EUNL.DE": 150, "SXR8.DE": 100, "IS3N.DE": 50})
CTO_ORDRES = [
    ("2022-03-15", "ACHAT", {"AAPL": 800, "MSFT": 800, "ASML.AS": 600}),
    ("2022-06-20", "ACHAT", {"NVDA": 500, "AMZN": 600}),
    ("2022-10-12", "ACHAT", {"V": 700}),
    ("2023-03-10", "ACHAT", {"MSFT": 400, "NVDA": 300}),
    ("2023-10-26", "ACHAT", {"AMZN": 400, "ASML.AS": 400}),
    ("2024-06-18", "VENTE", {"NVDA": 0.40}),               # part de la position vendue
    ("2024-08-06", "ACHAT", {"AAPL": 500, "V": 300}),
    ("2025-04-08", "ACHAT", {"NVDA": 400, "AMZN": 300, "MSFT": 300}),
    ("2026-03-10", "ACHAT", {"ASML.AS": 300}),
]
CRYPTO_ORDRES = [
    ("2022-11-21", "ACHAT", {"BTC-EUR": 500}),
    ("2023-01-10", "ACHAT", {"ETH-EUR": 300}),
    ("2023-06-15", "ACHAT", {"BTC-EUR": 300}),
    ("2023-10-02", "ACHAT", {"SOL-EUR": 150}),
    ("2024-03-12", "ACHAT", {"ETH-EUR": 300}),
    ("2024-08-05", "ACHAT", {"BTC-EUR": 300, "SOL-EUR": 150}),
    ("2025-04-07", "ACHAT", {"BTC-EUR": 250, "ETH-EUR": 200}),
]
PEA_PLAN_TRIMESTRIEL = (("2022-02-15", "2026-11-16"), {"CW8.PA": 900, "PSP5.PA": 600, "PUST.PA": 300, "PAEEM.PA": 200})
PEA_ORDRES = [
    ("2022-02-10", "ACHAT", {"MC.PA": 3500, "AI.PA": 2500}),
    ("2022-07-05", "ACHAT", {"TTE.PA": 2500, "SU.PA": 2500}),
    ("2023-05-15", "ACHAT", {"MC.PA": 2000}),
    ("2024-01-15", "ACHAT", {"AI.PA": 1500}),
    ("2024-09-10", "ACHAT", {"SU.PA": 1500}),
    ("2025-06-12", "ACHAT", {"TTE.PA": 1200}),
    ("2026-05-12", "ACHAT", {"MC.PA": 1800}),
]
CIBLES = {"CTO": 20000.0, "CRYPTO": 4000.0, "PEA": 45000.0}

_series = {}


def serie(ticker):
    if ticker not in _series:
        _series[ticker] = marche.historique(ticker, "5y", ajuste=False)
    return _series[ticker]


def seance(ticker, jour):
    """(date de la premiere seance >= jour, cloture reelle en EUR)."""
    h = serie(ticker)
    usd = h.get("devise") == "USD"
    for d, p in zip(h["dates"], h["prix"]):
        if d >= jour:
            if usd:
                fx = serie("USDEUR=X")
                taux = next(t for dd, t in zip(fx["dates"], fx["prix"]) if dd >= d)
                p = p * taux
            return d, p
    raise ValueError("pas de seance pour %s apres %s" % (ticker, jour))


def cours_du_jour(ticker):
    h = serie(ticker)
    p = h["prix"][-1]
    if h.get("devise") == "USD":
        p *= serie("USDEUR=X")["prix"][-1]
    return p


def mois(debut, fin, pas):
    a, m = int(debut[:4]), int(debut[5:7])
    jour = debut[8:]
    while "%04d-%02d-%s" % (a, m, jour) <= fin:
        yield "%04d-%02d-%s" % (a, m, jour)
        m += pas
        while m > 12:
            a, m = a + 1, m - 12


def ordres(plan, ponctuels, pas):
    (debut, fin), montants = plan if plan else ((None, None), {})
    liste = [(d, "ACHAT", dict(montants)) for d in mois(debut, fin, pas)] if plan else []
    return sorted(liste + list(ponctuels), key=lambda x: x[0])


def construire(liste, echelle, entier, frais_ordre, plan_gratuit=False, plan_jours=()):
    """Operations (date, type, ticker, quantite, prix EUR, frais) et positions finales."""
    operations, positions = [], {}
    for jour, genre, details in liste:
        for ticker, montant in details.items():
            d, prix = seance(ticker, jour)
            if genre == "VENTE":
                q = positions.get(ticker, 0.0) * montant
                q = math.floor(q) if entier else round(q, 6)
            else:
                q = montant * echelle / prix
                q = max(1, round(q)) if entier else round(q, 6)
            if q <= 0:
                continue
            frais = 0.0 if (plan_gratuit and jour in plan_jours) else frais_ordre(q * prix)
            positions[ticker] = positions.get(ticker, 0.0) + (q if genre == "ACHAT" else -q)
            operations.append((d, genre, ticker, q, round(prix, 4 if prix < 10 else 2), frais))
    return operations, positions


def valeur(positions):
    return sum(q * cours_du_jour(t) for t, q in positions.items())


def mettre_a_l_echelle(liste, cible, entier, frais_ordre, plan_gratuit=False, plan_jours=()):
    echelle = 1.0
    for _ in range(6):
        ops, pos = construire(liste, echelle, entier, frais_ordre, plan_gratuit, plan_jours)
        v = valeur(pos)
        if abs(v / cible - 1) < 0.01:
            break
        echelle *= cible / v
    return ops, pos, v


def _id(*champs):
    return hashlib.sha1("|".join(str(c) for c in champs).encode()).hexdigest()[:8] + "-demo"


COLONNES_TR = ["datetime", "date", "account_type", "category", "type", "asset_class", "name", "symbol", "shares",
               "price", "amount", "fee", "tax", "currency", "original_amount", "original_currency", "fx_rate",
               "description", "transaction_id", "counterparty_name", "counterparty_iban", "payment_reference",
               "mcc_code"]


def csv_trade_republic(operations, depot_arrondi=50.0):
    """Export Trade Republic : un virement entrant avant chaque achat que les especes ne couvrent pas."""
    lignes, especes, n = [], 0.0, 0
    besoin = {}          # argent a trouver chaque jour : un seul virement couvre les ordres du jour
    for d, genre, ticker, q, prix, frais in operations:
        if genre == "ACHAT":
            besoin[d] = besoin.get(d, 0.0) + round(q * prix, 2) + frais
    for d, genre, ticker, q, prix, frais in operations:
        isin, nom, classe = TITRES[ticker]
        brut = round(q * prix, 2)
        cout = brut + frais
        n += 1
        heure = "%02d:%02d:%02d.%03dZ" % (8 + n % 8, (7 * n) % 60, (13 * n) % 60, (37 * n) % 1000)
        if genre == "ACHAT" and especes < cout:
            depot = math.ceil((max(besoin.get(d, cout), cout) - especes) / depot_arrondi) * depot_arrondi
            especes += depot
            lignes.append({"datetime": "%sT07:%02d:00.000Z" % (d, n % 60), "date": d, "account_type": "DEFAULT",
                           "category": "CASH", "type": "CUSTOMER_INBOUND", "name": "TITULAIRE DEMO",
                           "amount": "%.6f" % depot, "currency": "EUR", "description": "Virement entrant",
                           "transaction_id": _id("dep", d, n), "counterparty_name": "TITULAIRE DEMO"})
        especes += -cout if genre == "ACHAT" else brut - frais
        sens = "Buy" if genre == "ACHAT" else "Sell"
        lignes.append({"datetime": "%sT%s" % (d, heure), "date": d, "account_type": "DEFAULT", "category": "TRADING",
                       "type": "BUY" if genre == "ACHAT" else "SELL", "asset_class": classe, "name": nom,
                       "symbol": isin, "shares": "%.10f" % (q if genre == "ACHAT" else -q), "price": "%.6f" % prix,
                       "amount": "%.2f" % (-brut if genre == "ACHAT" else brut),
                       "fee": "%.2f" % -frais if frais else "", "currency": "EUR",
                       "description": "%s trade %s %s, quantity: %g" % (sens, isin, nom, q),
                       "transaction_id": _id("tr", d, ticker, n)})
    sortie = io.StringIO()
    w = csv.DictWriter(sortie, COLONNES_TR, quoting=csv.QUOTE_ALL, lineterminator="\n")
    w.writeheader()
    for l in lignes:
        w.writerow({c: l.get(c, "") for c in COLONNES_TR})
    return sortie.getvalue(), especes


def _ouvre(d, n):
    j = datetime.date.fromisoformat(d)
    while n:
        j += datetime.timedelta(days=1)
        if j.weekday() < 5:
            n -= 1
    return j


def csv_bourso(operations):
    """Export BoursoBank : ;, dates JJ/MM/AAAA, montant debite frais compris, plus recent en premier."""
    lignes = ['"Date opération";"Date valeur";Opération;Valeur;"Code ISIN";Montant;Quantité;Cours']
    for d, genre, ticker, q, prix, frais in sorted(operations, key=lambda o: o[0], reverse=True):
        isin, nom, _ = TITRES[ticker]
        montant = -(q * prix + frais) if genre == "ACHAT" else q * prix - frais
        jour = datetime.date.fromisoformat(d)
        lignes.append('%s;%s;"%s";"%s";%s;%.2f;%d;"%s €"' % (
            jour.strftime("%d/%m/%Y"), _ouvre(d, 2).strftime("%d/%m/%Y"),
            "ACHAT COMPTANT" if genre == "ACHAT" else "VENTE COMPTANT", nom, isin, montant, q,
            ("%.4f" % prix).replace(".", ",")))
    return "﻿" + "\n".join(lignes) + "\n"


def csv_versements_pea(operations, arrondi=100.0):
    """
    Versements sur le PEA (virements depuis le compte courant), au format CSV Looktrough :
    l'export BoursoBank des operations sur titres ne les contient pas, on les saisit
    a la main. Un versement, arrondi a la centaine, chaque jour d'achat que les especes
    du PEA ne couvrent pas.
    """
    besoin = {}
    for d, genre, ticker, q, prix, frais in operations:
        if genre == "ACHAT":
            besoin[d] = besoin.get(d, 0.0) + q * prix + frais
    lignes, especes = ["date;compte;type;montant;devise;id"], 0.0
    for d in sorted(besoin):
        if especes < besoin[d]:
            depot = math.ceil((besoin[d] - especes) / arrondi) * arrondi
            especes += depot
            lignes.append("%s;PEA;DEPOT;%.2f;EUR;demo-pea-%s" % (d, depot, d))
        especes -= besoin[d]
    return "\n".join(lignes) + "\n"


def frais_tr(montant):
    return 1.0


def frais_bourso(montant):
    return round(max(1.99, montant * 0.005), 2)


def main():
    dossier = chemins.DOSSIER_DEMO
    os.makedirs(dossier, exist_ok=True)
    jours_plan = set(mois(*CTO_PLAN_MENSUEL[0], 1))

    cto, pos_cto, v_cto = mettre_a_l_echelle(ordres(CTO_PLAN_MENSUEL, CTO_ORDRES, 1), CIBLES["CTO"], False,
                                             frais_tr, plan_gratuit=True, plan_jours=jours_plan)
    crypto, pos_cr, v_cr = mettre_a_l_echelle(ordres(None, CRYPTO_ORDRES, 1), CIBLES["CRYPTO"], False, frais_tr)
    pea, pos_pea, v_pea = mettre_a_l_echelle(ordres(PEA_PLAN_TRIMESTRIEL, PEA_ORDRES, 3), CIBLES["PEA"], True,
                                             frais_bourso)

    texte, reste = csv_trade_republic(cto)
    with open(os.path.join(dossier, "CTO Trade Republic - transactions_2022-03-01_%s.csv" % AUJOURDHUI), "w",
              encoding="utf-8", newline="") as f:
        f.write(texte)
    texte_c, reste_c = csv_trade_republic(crypto)
    with open(os.path.join(dossier, "Crypto Trade Republic - transactions_2022-11-01_%s.csv" % AUJOURDHUI), "w",
              encoding="utf-8", newline="") as f:
        f.write(texte_c)
    with open(os.path.join(dossier, "PEA BoursoBank - export-operations-%s.csv" % AUJOURDHUI.strftime("%d-%m-%Y")),
              "w", encoding="utf-8", newline="") as f:
        f.write(csv_bourso(pea))
    with open(os.path.join(dossier, "PEA versements - saisie manuelle.csv"), "w", encoding="utf-8", newline="") as f:
        f.write(csv_versements_pea(pea))
    rattachements = {TITRES[t][0]: t for t in TITRES if TITRES[t][2] != "CRYPTO"}
    with open(os.path.join(dossier, "rattachements.json"), "w", encoding="utf-8") as f:
        json.dump({"note": "ISIN -> ticker de valorisation (Yahoo) du portefeuille fictif de démonstration",
                   "rattachements": rattachements}, f, ensure_ascii=False, indent=1)

    for nom, ops, pos, v, cible in (("CTO", cto, pos_cto, v_cto, CIBLES["CTO"]),
                                    ("CRYPTO", crypto, pos_cr, v_cr, CIBLES["CRYPTO"]),
                                    ("PEA", pea, pos_pea, v_pea, CIBLES["PEA"])):
        print("%-6s %3d opérations, valeur aujourd'hui %9.2f EUR (cible %.0f)" % (nom, len(ops), v, cible))
        for t, q in sorted(pos.items()):
            print("        %-9s %12.6f  %9.2f EUR" % (t, q, q * cours_du_jour(t)))
    print("Espèces restantes : CTO %.2f EUR, crypto %.2f EUR" % (reste, reste_c))


if __name__ == "__main__":
    main()
