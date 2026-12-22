# -*- coding: utf-8 -*-
"""Conversion en euros au change de CHAQUE jour (jamais le change du jour sur tout l'historique)."""

import unittest

import outils_test as O  # noqa: F401

import patrimoine as pa


class TestSerieEnEuros(unittest.TestCase):
    def test_change_de_chaque_jour(self):
        h = {"dates": ["2026-01-05", "2026-01-06", "2026-01-07"], "prix": [100.0, 100.0, 110.0], "devise": "USD"}
        # Change Yahoo date du matin : change_du_soir decale d'une seance (taux du soir)
        fx = {"dates": ["2026-01-05", "2026-01-06", "2026-01-07"], "prix": [0.90, 0.80, 0.85]}
        e = pa.serie_en_euros(h, lambda t: fx if t == "USDEUR=X" else self.fail(t))
        self.assertEqual(e["devise"], "EUR")
        self.assertAlmostEqual(e["prix"][0], 80.0)          # 100 $ x 0,80 (taux du soir du 05/01)
        self.assertAlmostEqual(e["prix"][1], 85.0)          # meme cours en dollars, euro different
        self.assertAlmostEqual(e["prix"][2], 93.5)          # dernier point : son propre taux

    def test_euro_inchange_et_change_manquant(self):
        h = {"dates": ["2026-01-05"], "prix": [10.0], "devise": "EUR"}
        self.assertIs(pa.serie_en_euros(h), h)
        u = {"dates": ["2026-01-05"], "prix": [10.0], "devise": "USD"}
        self.assertEqual(pa.serie_en_euros(u, lambda t: {"dates": [], "prix": []})["change_manquant"], "USD")

    def test_pence(self):
        h = {"dates": ["2026-01-05", "2026-01-06"], "prix": [5000.0, 5000.0], "devise": "GBp"}
        fx = {"dates": ["2026-01-05", "2026-01-06"], "prix": [1.2, 1.2]}
        self.assertAlmostEqual(pa.serie_en_euros(h, lambda t: fx)["prix"][0], 60.0)


if __name__ == "__main__":
    unittest.main()
