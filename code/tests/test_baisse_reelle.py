# -*- coding: utf-8 -*-
"""Baisse reelle depuis le plus haut (drawdown) : % sur l'indice TWR, euros exacts. Donnees fictives."""

import unittest

import outils_test as O  # noqa: F401

import patrimoine as pa


class TestBaisseReelle(unittest.TestCase):
    DATES = ["2026-01-0%d" % i for i in range(1, 8)]

    def test_actuelle_pire_et_euros(self):
        # 100 -> 110 (sommet) -> 99 -> 88 (creux, -20 %) -> 110 (retour) -> 104,5
        pct = [None, 10.0, -10.0, -100.0 / 9, 25.0, -5.0, None]
        eur = [None, 10.0, -11.0, -11.0, 22.0, -5.5, None]
        b = pa.baisse_reelle(self.DATES, pct, eur)
        self.assertEqual(b["sommet"], "2026-01-05")
        self.assertAlmostEqual(b["actuelle_pct"], -5.0)
        self.assertAlmostEqual(b["actuelle_eur"], -5.5)
        self.assertEqual(b["au"], "2026-01-06")
        p = b["pire"]
        self.assertAlmostEqual(p["pct"], -20.0)
        self.assertAlmostEqual(p["perte_eur"], -22.0)
        self.assertEqual((p["sommet"], p["creux"], p["retour"]), ("2026-01-02", "2026-01-04", "2026-01-05"))

    def test_versement_n_est_pas_une_baisse(self):
        # Un retrait fait baisser la valeur, pas la variation du jour (versements exclus en amont)
        b = pa.baisse_reelle(self.DATES[:3], [1.0, 2.0, 0.0], [1.0, 2.0, 0.0])
        self.assertAlmostEqual(b["actuelle_pct"], 0.0)
        self.assertIsNone(b["pire"])

    def test_sans_donnees(self):
        self.assertIsNone(pa.baisse_reelle(self.DATES[:2], [None, None], [None, None]))


if __name__ == "__main__":
    unittest.main()


class TestStressReel(unittest.TestCase):
    def test_titres_detenus_et_achats_pendant_la_baisse(self):
        dates = ["2026-01-0%d" % i for i in range(1, 7)]
        # capital : +10 % puis -20 % (creux le 4) puis retour au plus haut le 6
        variations = {"dates": dates,
                      "capital": {"pct": [None, 10.0, -10.0, -100.0 / 9, 20.0, 5.0], "eur": [None, 10, -11, -11, 18, 6]},
                      "comptes": {"CTO": {"pct": [None, 10.0, -10.0, -100.0 / 9, 20.0, 5.0], "eur": [None, 10, -11, -11, 18, 6]}}}
        titres = {1: {"ticker": "AAA", "nom": "A"}, 2: {"ticker": "BBB", "nom": "B"}, 3: {"ticker": "ZZZ", "nom": "jamais detenu"}}
        valeurs = {1: [100, 110, 99, 80, 95, 100], 2: [0, 0, 0, 50, 55, 56], 3: [0] * 6}
        investi = {1: [100] * 6, 2: [0, 0, 0, 60, 60, 60], 3: [0] * 6}          # B achete 60 pendant la baisse
        S = pa.periodes_stress_reelles(variations, list(range(6)), valeurs, investi, titres)
        self.assertEqual(len(S), 1)
        s = S[0]
        self.assertEqual((s["sommet"], s["creux"], s["retour"]), ("2026-01-02", "2026-01-04", "2026-01-06"))
        self.assertAlmostEqual(s["pct"], -20.0)
        self.assertAlmostEqual(s["eur"], -22.0)
        pertes = {p["ticker"]: p for p in s["principales_pertes"]}
        self.assertAlmostEqual(pertes["AAA"]["eur"], -30.0)                    # 80 - 110, rien ajoute
        self.assertAlmostEqual(pertes["BBB"]["eur"], -10.0)                    # 50 - 0 - 60 achetes
        self.assertTrue(pertes["BBB"]["achete_pendant"])
        self.assertAlmostEqual(pertes["BBB"]["pct"], -10.0 / 60 * 100)
        self.assertNotIn("ZZZ", pertes)                                        # jamais detenu : absent
