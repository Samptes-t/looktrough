# -*- coding: utf-8 -*-
"""Volatilite realisee du capital, fenetre glissante (patrimoine.volatilite_glissante)."""

import datetime as dt
import math
import unittest

import outils_test as O  # noqa: F401

import patrimoine as pa


def _jours(n, debut="2026-01-01", pas=1):
    d0 = dt.date.fromisoformat(debut)
    return [(d0 + dt.timedelta(days=i * pas)).isoformat() for i in range(n)]


class TestVolatiliteGlissante(unittest.TestCase):
    def test_alternance_un_pour_cent(self):
        dates = _jours(120)
        indice, v = [], 100.0
        for i in range(120):
            indice.append(v)
            v *= 1.01 if i % 2 == 0 else 0.99
        vol = pa.volatilite_glissante(dates, indice, 30, 15)
        self.assertIsNone(vol[20])                         # fenetre pas encore couverte
        attendu = 1.0 * math.sqrt(365)                     # ~1 % par jour, 365 rendements par an
        self.assertAlmostEqual(vol[-1], attendu, delta=0.6)

    def test_capital_immobile(self):
        dates = _jours(60)
        vol = pa.volatilite_glissante(dates, [100.0] * 60, 30, 15)
        self.assertEqual(vol[-1], 0.0)

    def test_annualisation_au_rythme_observe(self):
        # Une valeur par jour ouvre seulement (5 sur 7) : meme variance par rendement,
        # moins de rendements par an -> volatilite plus faible qu'en 7 j/7
        dates7 = _jours(140)
        ouvres = [d for d in dates7 if dt.date.fromisoformat(d).weekday() < 5]
        def indice(n):
            out, v = [], 100.0
            for i in range(n):
                out.append(v)
                v *= 1.01 if i % 2 == 0 else 0.99
            return out
        v7 = pa.volatilite_glissante(dates7, indice(len(dates7)), 91, 40)[-1]
        v5 = pa.volatilite_glissante(ouvres, indice(len(ouvres)), 91, 40)[-1]
        self.assertAlmostEqual(v5 / v7, math.sqrt(5 / 7.0), delta=0.03)

    def test_debut_de_l_historique(self):
        dates = _jours(40)
        indice = [None] * 10 + [100.0 + i for i in range(30)]   # capital ouvert le 11e jour
        vol = pa.volatilite_glissante(dates, indice, 30, 15)
        self.assertTrue(all(v is None for v in vol[:40]))       # 30 jours de fenetre jamais entierement couverts


def _alternance(n, amplitude=0.01):
    out, v = [], 100.0
    for i in range(n):
        out.append(v)
        v *= 1 + amplitude if i % 2 == 0 else 1 - amplitude
    return out


class TestVolatiliteDansLeTemps(unittest.TestCase):
    def test_ewma_niveau(self):
        dates = _jours(200)
        vol, n_eff = pa.volatilite_ewma(dates, _alternance(200))
        self.assertIsNone(vol[30])                                   # amorce : rien d'affiche
        self.assertAlmostEqual(vol[-1], math.sqrt(1e-4 * 365) * 100, delta=0.2)
        self.assertAlmostEqual(n_eff, 1.94 / 0.06, places=6)         # ~32 rendements

    def test_ewma_reagit_a_un_choc(self):
        dates = _jours(120)
        indice = _alternance(119, 0.002)
        indice.append(indice[-1] * 0.92)                             # -8 % le dernier jour
        vol, _ = pa.volatilite_ewma(dates, indice)
        self.assertGreater(vol[-1], 3 * vol[-2])                     # visible des le jour meme

    def test_mensuelle_avec_intervalle(self):
        dates = _jours(100, debut="2026-01-01")
        M = pa.volatilite_mensuelle(dates, _alternance(100))
        self.assertEqual([m["mois"] for m in M], ["2026-01", "2026-02", "2026-03", "2026-04"])
        jan = M[0]
        self.assertEqual(jan["rendements"], 30)                      # 31 jours, le 1er sans veille
        self.assertAlmostEqual(jan["volatilite"], math.sqrt(1e-4 * 365) * 100, delta=0.5)
        self.assertAlmostEqual(jan["haut"] / jan["volatilite"] - 1, 1.96 / math.sqrt(58), places=6)
        self.assertTrue(M[-1]["en_cours"])
        self.assertFalse(jan["en_cours"])

    def test_mois_trop_court_ignore(self):
        dates = _jours(40, debut="2026-01-25")                       # 6 rendements en janvier
        self.assertNotIn("2026-01", [m["mois"] for m in pa.volatilite_mensuelle(dates, _alternance(40))])


class TestBaisseDepuisSommet(unittest.TestCase):
    def test_pire_baisse_et_retour(self):
        dates = _jours(8)
        indice = [100, 110, 99, 88, 95, 112, 105, None]
        serie, pire = pa.baisses_depuis_sommet(dates, indice)
        self.assertEqual(serie[1], 0.0)
        self.assertAlmostEqual(serie[3], -20.0)                   # 88 / 110
        self.assertAlmostEqual(pire["valeur"], -20.0)
        self.assertEqual((pire["sommet"], pire["creux"], pire["retour"]), (dates[1], dates[3], dates[5]))
        self.assertAlmostEqual(serie[6], (105 / 112.0 - 1) * 100)  # nouvelle baisse, pas encore rattrapee
        self.assertIsNone(serie[7])

    def test_jamais_de_baisse(self):
        serie, pire = pa.baisses_depuis_sommet(_jours(3), [100, 101, 102])
        self.assertEqual(serie, [0.0, 0.0, 0.0])
        self.assertIsNone(pire)

    def test_volatilite_annuelle(self):
        self.assertEqual(pa.FENETRES_VOLATILITE, {"1A": (365, 150)})


class TestReferences(unittest.TestCase):
    def test_liste_fermee(self):
        with self.assertRaises(Exception):
            pa.serie_reference("AAPL")                             # seulement les ETF de reference verifies
        self.assertIn("IWDA.AS", dict(pa.REFERENCES))


if __name__ == "__main__":
    unittest.main()
