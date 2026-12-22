# -*- coding: utf-8 -*-
"""
Tableau des lignes (12 mois glissants SEC, controle croise avec Yahoo) et
variations par jour du capital. Donnees fictives.
"""

import unittest

import outils_test as O  # noqa: F401  (chemins de test)

import fondamentaux_lignes as FL
import patrimoine as pa


class TestDouzeMoisGlissants(unittest.TestCase):
    # Exercice civil ; 10-Q en CUMUL depuis le 1er janvier (comme les vrais depots)
    P = {
        ("2024-01-01", "2024-12-31"): 100.0,
        ("2024-01-01", "2024-03-31"): 22.0, ("2024-01-01", "2024-06-30"): 46.0, ("2024-01-01", "2024-09-30"): 72.0,
        ("2025-01-01", "2025-12-31"): 120.0,
        ("2025-01-01", "2025-03-31"): 27.0, ("2025-01-01", "2025-06-30"): 56.0, ("2025-01-01", "2025-09-30"): 87.0,
        ("2026-01-01", "2026-03-31"): 33.0, ("2026-01-01", "2026-06-30"): 68.0, ("2026-01-01", "2026-09-30"): 105.0,
    }

    def test_cumul_de_l_exercice(self):
        v, fin, methode = FL.glissant(self.P)
        self.assertEqual(fin, "2026-09-30")
        self.assertAlmostEqual(v, 120.0 + 105.0 - 87.0)          # 138
        self.assertIn("cumul", methode)

    def test_fin_d_exercice_et_un_an_plus_tot(self):
        self.assertAlmostEqual(FL.glissant(self.P, "2025-12-31")[0], 120.0)
        self.assertEqual(FL._fin_un_an_avant(self.P, "2026-09-30"), "2025-09-30")
        self.assertAlmostEqual(FL.glissant(self.P, "2025-09-30")[0], 100.0 + 87.0 - 72.0)

    def test_morceau_manquant(self):
        P = dict(self.P)
        del P[("2025-01-01", "2025-09-30")]                       # cumul anterieur absent
        self.assertIsNone(FL.glissant(P))

    def test_etiquette_la_plus_recente(self):
        # La premiere etiquette de la chaine s'arrete en 2022 : la seconde doit l'emporter
        def faits(etiquette, fin_annee):
            return {"units": {"USD": [{"start": "%d-01-01" % a, "end": "%d-12-31" % a, "val": 10.0 * a, "filed": "x"}
                                      for a in range(2019, fin_annee + 1)]}}
        f = {"us-gaap": {"RevenueFromContractWithCustomerExcludingAssessedTax": faits("a", 2022),
                         "Revenues": faits("b", 2025)}}
        r = FL.glissants_sec(f, "USD")["chiffre_affaires"]
        self.assertEqual((r["fin"], r["etiquette"]), ("2025-12-31", "Revenues"))
        self.assertAlmostEqual(r["precedent"], 20240.0)


class TestControleCroise(unittest.TestCase):
    def test_concordance_et_ecart(self):
        c = FL.indicateur(46.73, 46.70, "pts", "2026-09-30", "2026-09-30")
        self.assertEqual((c["source"], c["controle"]), ("SEC", "concorde"))
        c = FL.indicateur(58.6, 60.1, "pts", "2026-09-30", "2026-09-30")
        self.assertEqual(c["controle"], "ecart")
        self.assertAlmostEqual(c["valeur"], 58.6)                 # la SEC reste affichee
        c = FL.indicateur(34.0, 35.5, "rel", "2026-09-30", "2026-09-30")
        self.assertEqual(c["controle"], "ecart")                  # 4 % d'ecart relatif

    def test_periodes_et_source_unique(self):
        self.assertEqual(FL.indicateur(10.0, 12.0, "pts", "2026-09-30", "2026-06-30")["controle"], "periodes_differentes")
        c = FL.indicateur(None, 5.8, "pts", None, "2026-06-30")
        self.assertEqual((c["source"], c["controle"], c["valeur"]), ("Yahoo", "source_unique", 5.8))
        self.assertIsNone(FL.indicateur(None, None, "pts")["valeur"])
        self.assertEqual(FL.indicateur(1.0, 1.0, "rel", ns=True)["statut"], "n.s.")

    def test_variations_de_cours(self):
        h = {"dates": ["2025-12-30", "2025-12-31", "2026-10-09", "2026-10-12", "2026-11-06"],
             "prix": [80.0, 100.0, 90.0, 95.0, 110.0]}
        v = FL.variations_cours("X", 99.0, aujourd_hui="2026-11-09", historique=lambda t: h)
        self.assertAlmostEqual(v["variation_30j"], (99.0 / 90.0 - 1) * 100)      # cloture du 09/10
        self.assertAlmostEqual(v["variation_annee"], -1.0)                      # contre le 31/12
        self.assertAlmostEqual(v["ecart_plus_haut_52s"], (99.0 / 110.0 - 1) * 100)


class TestVariationsParJour(unittest.TestCase):
    def test_versements_exclus_et_sommes_justes(self):
        axe = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"]
        # A : 1000 apportes le 1er jour ; +500 verses le 3e jour
        va, fa = [990.0, 1010.0, 1520.0, 1500.0], [1000.0, 1000.0, 1500.0, 1500.0]
        # B : ouvre le 3e jour avec 200
        vb, fb = [None, None, 210.0, 189.0], [0.0, 0.0, 200.0, 200.0]
        total = [990.0, 1010.0, 1730.0, 1689.0]
        apports = [a + b for a, b in zip(fa, fb)]
        V = pa.variations_quotidiennes(axe, total, apports, {"A": va, "B": vb}, {"A": fa, "B": fb})
        A, B, C = V["comptes"]["A"], V["comptes"]["B"], V["capital"]
        self.assertAlmostEqual(A["eur"][0], -10.0)                 # premier jour : soir - apport
        self.assertAlmostEqual(A["pct"][0], -1.0)
        self.assertAlmostEqual(A["eur"][2], 1520.0 - 1010.0 - 500.0)   # le versement ne compte pas
        self.assertAlmostEqual(B["pct"][2], 5.0)                   # 210 pour 200 apportes
        self.assertAlmostEqual(B["pct"][3], -10.0)
        self.assertIsNone(B["pct"][1])
        for k in range(len(axe)):                                  # enveloppes = capital, chaque jour
            self.assertAlmostEqual(C["eur"][k], (A["eur"][k] or 0) + (B["eur"][k] or 0))
        self.assertAlmostEqual(sum(C["eur"]), total[-1] - apports[-1])
        indice = pa.indice_performance(total, apports)
        niveau = 100.0
        for p in C["pct"]:
            niveau *= 1 + p / 100.0
        self.assertAlmostEqual(niveau, indice[-1])                 # les % enchaines redonnent le TWR


if __name__ == "__main__":
    unittest.main()
