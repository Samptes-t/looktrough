# -*- coding: utf-8 -*-
"""Mouvement moyen des titres : moyenne ponderee des variations en valeur absolue."""

import os
import unittest

import outils_test  # noqa: F401  (chemins de test, aucun reseau)
import patrimoine as pa


def ligne(ticker, gain, base, compte="CTO"):
    return {"ticker": ticker, "compte": compte, "valeur": base + gain, "variation_jour_eur": gain, "base_jour": base}


class TestDuJour(unittest.TestCase):
    def test_capital_immobile_titres_agites(self):
        v = pa._variation([ligne("A", 50.0, 1000.0), ligne("B", -48.0, 1000.0)])       # +5 % et -4,8 %
        self.assertAlmostEqual(v["pct"], 0.1)
        self.assertAlmostEqual(v["mouvement_pct"], 4.9)
        self.assertEqual((v["hausses"], v["baisses"]), (50.0, 48.0))

    def test_c_est_la_moyenne_ponderee_des_valeurs_absolues(self):
        titres = [(3000.0, 0.7), (500.0, -4.0), (1500.0, 1.2)]                          # valeur la veille, %
        v = pa._variation([ligne(str(i), b * p / 100, b) for i, (b, p) in enumerate(titres)])
        self.assertAlmostEqual(v["mouvement_pct"], sum(b * abs(p) for b, p in titres) / 5000.0)
        self.assertGreaterEqual(v["mouvement_pct"], abs(v["pct"]))
        self.assertAlmostEqual(v["hausses"] - v["baisses"], v["euros"])

    def test_tout_dans_le_meme_sens(self):
        v = pa._variation([ligne("A", -10.0, 1000.0), ligne("B", -30.0, 1000.0)])
        self.assertAlmostEqual(v["mouvement_pct"], -v["pct"])

    def test_un_titre_dans_deux_enveloppes_compte_une_fois(self):
        v = pa._variation([ligne("A", 10.0, 1000.0), ligne("A", -4.0, 1000.0, "PEA")])  # achat du jour dans le PEA
        self.assertAlmostEqual(v["mouvement_pct"], 0.3)

    def test_inconnu_reste_inconnu(self):
        v = pa._variation([{"ticker": "A", "valeur": 5.0, "variation_jour_eur": None}])
        self.assertIsNone(v.get("mouvement_pct"))
        self.assertIsNone(pa.mouvement_moyen([1.0], 0.0)["mouvement_pct"])


class TestHistorique(unittest.TestCase):
    def test_jour_par_jour(self):
        axe = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"]
        a, b = [100.0, 110.0, 110.0, 165.0], [100.0, 91.0, None, 95.0]
        total = [200.0, 201.0, None, 260.0]
        # Le 08/01 : 50 EUR ajoutes sur A ; le 07/01, cours de B inconnu
        titres = {"CTO": ({1: a, 2: [x or 0.0 for x in b]}, {1: [100.0, 100.0, 100.0, 150.0], 2: [100.0] * 4})}
        V = pa.variations_quotidiennes(axe, total, [200.0, 200.0, 200.0, 250.0], {"CTO": total}, {"CTO": [200.0, 200.0, 200.0, 250.0]})
        V = pa.mouvements_quotidiens(V, [0, 1, 3], titres)
        for S in (V["capital"], V["comptes"]["CTO"]):
            self.assertAlmostEqual(S["pct"][1], 0.5)
            self.assertAlmostEqual(S["mouvement"][1], 9.5)                  # +10 % et -9 %
            self.assertEqual((S["hausses"][1], S["baisses"][1]), (10.0, 9.0))
            self.assertIsNone(S["mouvement"][2])                            # veille inconnue : rien d'invente
            self.assertNotIn("base", S)

    def test_deux_enveloppes_qui_se_compensent(self):
        axe = ["2026-01-05", "2026-01-06"]
        titres = {"CTO": ({1: [100.0, 105.0]}, {1: [100.0, 100.0]}), "PEA": ({2: [100.0, 95.0]}, {2: [100.0, 100.0]})}
        V = pa.variations_quotidiennes(axe, [200.0, 200.0], [200.0, 200.0], {"CTO": [100.0, 105.0], "PEA": [100.0, 95.0]},
                                       {"CTO": [100.0, 100.0], "PEA": [100.0, 100.0]})
        V = pa.mouvements_quotidiens(V, [0, 1], titres)
        self.assertAlmostEqual(V["capital"]["pct"][1], 0.0)
        self.assertAlmostEqual(V["capital"]["mouvement"][1], 5.0)


class TestTelephone(unittest.TestCase):
    """Memes regles dans mobile.js, et le choix d'enveloppe sur l'accueil."""

    def test_accueil_et_enveloppe(self):
        with open(os.path.join(os.path.dirname(pa.__file__), "mobile", "public", "mobile.js"), encoding="utf-8") as f:
            js = f.read()
        accueil = js.split("function ecranAccueil()")[1].split("\nfunction ")[0]
        self.assertIn("choixEnveloppe(S)", accueil)
        self.assertIn("blocLignes(S.lignes", accueil)
        self.assertIn("ligneMouvement(T.jour)", accueil)
        self.assertIn('role="tab"', js.split("function ecranEnveloppe()")[1].split("\nfunction ")[0])


if __name__ == "__main__":
    unittest.main()
