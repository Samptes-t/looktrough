# -*- coding: utf-8 -*-
"""
Releve de compte Revolut (« Account Statement », PDF) et correlation glissante.
Donnees FICTIVES, construites sur le modele d'un vrai releve (11/11/2026).
"""

import math
import unittest

import outils_test as O

import import_courtiers as ic
import patrimoine as pa
from test_revolut import _pdf

ENTETE_TX = [(60, "Date"), (170, "Symbol"), (230, "Type"), (296, "Quantity"), (345, "Price"), (390, "Side"),
             (407, "Value"), (453, "Fees"), (501, "Commission")]


def _tx(y, cellules):
    return [(x if nom != "Commission" else x + 12, y, v) for (x, nom), v in zip(ENTETE_TX, cellules) if v]


PDF = _pdf(
    [(396, 773, "Account Statement"), (60, 760, "Revolut"),
     (60, 540, "USD Portfolio breakdown"),
     (60, 526, "Symbol"), (97, 526, "Company"), (209, 526, "ISIN"), (288, 526, "Quantity"), (347, 526, "Price"),
     (403, 526, "Value"),
     (60, 511, "TST"), (97, 511, "Societe Test"), (209, 511, "US0000000001"), (288, 511, "1.5"), (347, 511, "US$110"),
     (403, 511, "US$165"),
     (60, 497, "Positions Value"),
     (60, 400, "USD Transactions")] +
    [(x, 390, t) for x, t in ENTETE_TX] +
    _tx(375, ["19 Sep 2025 08:19:16 GMT", "", "Cash top-up", "", "", "", "US$500", "US$0", "US$0"]) +
    _tx(360, ["19 Sep 2025 09:00:00 GMT", "TST", "Trade - Market", "2", "US$100", "Buy", "US$201", "US$0", "US$1"]) +
    _tx(345, ["03 Oct 2025 15:00:00 GMT", "VND", "Trade - Limit", "4", "US$50", "Buy", "US$200", "US$0", "US$0"]) +
    _tx(330, ["16 Dec 2025 09:08:22 GMT", "TST", "Dividend", "", "", "", "US$0.19", "US$0", "US$0"]) +
    _tx(315, ["10 Jan 2026 19:27:59 GMT", "TST", "Trade - Market", "0.5", "US$120", "Sell", "US$59", "US$0", "US$1"]) +
    _tx(300, ["12 Feb 2026 10:00:00 GMT", "VND", "Trade - Market", "4", "US$55", "Sell", "US$220", "US$0", "US$0"]) +
    _tx(285, ["26 Dec 2025 12:03:56 GMT", "", "Cash withdrawal", "", "", "", "-US$0.29", "US$0", "US$0"]) +
    _tx(270, ["01 Mar 2026 12:00:00 GMT", "TST", "Stock split", "", "", "", "US$0", "US$0", "US$0"]))


class TestReleveCompteRevolut(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()

    def lire(self):
        return ic.adaptateur_revolut(PDF, {"defaut": "CTO"})

    def test_operations(self):
        lignes = self.lire()
        tx = [l for l in lignes if "_avertissement" not in l and not l.get("_ignoree")]
        self.assertEqual([t["type"] for t in tx],
                         ["DEPOT", "ACHAT", "ACHAT", "DIVIDENDE", "RETRAIT", "VENTE", "VENTE"])   # ordre chronologique
        achat = tx[1]
        self.assertEqual((achat["date"], achat["isin"], achat["devise"], achat["quantite"], achat["prix"], achat["frais"]),
                         ("2025-09-19", "US0000000001", "USD", 2.0, 100.0, 1.0))
        vendu = tx[2]                                     # titre vendu : pas d'ISIN, symbole du courtier
        self.assertEqual((vendu["isin"], vendu["nom"], vendu["code_courtier"]), ("", "VND", "VND"))
        self.assertEqual((tx[3]["montant"], tx[3]["taxe"]), (0.19, 0.0))            # dividende NET
        self.assertEqual(tx[4]["montant"], 0.29)
        ignorees = [l for l in lignes if l.get("_ignoree")]
        self.assertEqual(len(ignorees), 1)                # « Stock split » : jamais devine
        self.assertIn("Stock split", ignorees[0]["_ignoree"])

    def test_controle_des_quantites(self):
        avert = " ".join(l["_avertissement"] for l in self.lire() if "_avertissement" in l)
        self.assertIn("Contrôle réussi", avert)          # 2 - 0,5 = 1,5 = position du releve ; VND soldee

    def test_symbole_prouve_par_le_prix_en_dollars(self):
        hist = {"VND": {"dates": ["2025-10-03", "2026-02-12"], "prix": [50.2, 54.9], "devise": "USD"}}
        a = ic.analyser(PDF, "revolut", "CTO", rattachements={"US0000000001": "NON_COTE"},
                        recherche=lambda q: [], historique=lambda t: hist.get(t) or {})
        vnd = [t for t in a["titres"] if t["cle"] == "NOM:VND"][0]
        self.assertEqual(vnd["proposition"], "VND")       # compare en dollars, sans change
        self.assertTrue(vnd["verifie"])


class TestPrixEnDevise(unittest.TestCase):
    def test_devise_du_prix_paye(self):
        h = {"X": {"dates": ["2026-01-05"], "prix": [100.0], "devise": "USD"},
             "USDEUR=X": {"dates": ["2026-01-05"], "prix": [0.9], "devise": "EUR"}}
        lire = lambda t: h[t]
        self.assertTrue(ic.verifier_prix("X", [("2026-01-05", 101.0, "USD")], lire)[0])
        self.assertTrue(ic.verifier_prix("X", [("2026-01-05", 90.5)], lire)[0])          # euros : converti
        self.assertFalse(ic.verifier_prix("X", [("2026-01-05", 80.0, "USD")], lire)[0])  # 80 $ != 100 $ (> 10 %)


class TestCorrelationGlissante(unittest.TestCase):
    def series(self, n=300, signe=1.0):
        import datetime
        d0 = datetime.date(2025, 1, 1)
        dates = [(d0 + datetime.timedelta(days=i)).isoformat() for i in range(n)]
        a, b, pa_, pb = [], [], 100.0, 100.0
        for i in range(n):
            r = 0.01 * math.sin(i * 1.7)                  # rendements deterministes
            pa_ *= 1 + r
            pb *= 1 + signe * r
            a.append(pa_)
            b.append(pb)
        return {"A": {"dates": dates, "prix": a}, "B": {"dates": dates, "prix": b}}

    def test_parfaite_et_inverse(self):
        h = self.series()
        R = pa.correlation_glissante("A", "B", "3M", "1A", "jour", historique=lambda t: h[t])
        self.assertTrue(R["disponible"])
        self.assertAlmostEqual(R["correlation"][-1], 1.0, places=6)
        h = self.series(signe=-1.0)
        R = pa.correlation_glissante("A", "B", "3M", "1A", "jour", historique=lambda t: h[t])
        self.assertAlmostEqual(R["sur_la_periode"], -1.0, places=6)

    def test_bande_de_fisher_et_minimum(self):
        h = self.series()
        h["B"]["prix"] = [p * (1 + 0.004 * math.cos(i * 2.3)) for i, p in enumerate(h["B"]["prix"])]
        R = pa.correlation_glissante("A", "B", "3M", "1A", "jour", historique=lambda t: h[t])
        r, n = R["correlation"][-1], R["effectifs"][-1]
        self.assertTrue(R["bas"][-1] < r < R["haut"][-1])
        self.assertAlmostEqual(R["bas"][-1], math.tanh(math.atanh(r) - 1.96 / math.sqrt(n - 3)))
        court = {"A": {"dates": h["A"]["dates"][:10], "prix": h["A"]["prix"][:10]},
                 "B": {"dates": h["B"]["dates"][:10], "prix": h["B"]["prix"][:10]}}
        self.assertFalse(pa.correlation_glissante("A", "B", historique=lambda t: court[t])["disponible"])

    def test_dates_communes_seulement(self):
        h = self.series()
        h["B"] = {"dates": h["B"]["dates"][::2], "prix": h["B"]["prix"][::2]}   # B cote un jour sur deux
        rend = pa._rendements_communs(h["A"], h["B"], "jour")
        self.assertEqual(len(rend), len(h["B"]["dates"]) - 1)
        hebdo = pa._rendements_communs(h["A"], h["A"], "semaine")
        self.assertLess(len(hebdo), 50)


if __name__ == "__main__":
    unittest.main()
