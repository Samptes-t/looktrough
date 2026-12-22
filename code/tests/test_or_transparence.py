# -*- coding: utf-8 -*-
"""Or physique dans la transparence : une ligne « OR », jamais confondue avec L'Oreal (ticker OR)."""

import unittest

import outils_test as O  # noqa: F401

import indices
import portefeuille


class TestOrPhysique(unittest.TestCase):

    def test_reconnaissance(self):
        for nom in ("iShares Physical Gold ETC", "Xetra-Gold", "Amundi Physical Gold ETC",
                    "WisdomTree Core Physical Gold", "Amundi Or Physique", "Euro Gold ETC"):
            self.assertTrue(indices.est_or_physique(nom), nom)
        for nom in ("Barrick Gold Corp", "VanEck Gold Miners UCITS ETF", "WisdomTree Gold 2x Daily Leveraged",
                    "WisdomTree Physical Precious Metals", "iShares Physical Silver ETC", "L'Oreal", ""):
            self.assertFalse(indices.est_or_physique(nom), nom)

    def _ligne(self, ticker, nom, est_fonds, classe):
        return {"ticker": ticker, "nom": nom, "est_fonds": est_fonds, "est_action": not est_fonds, "devise": "EUR",
                "profil": {}, "poids": None,
                "reconnaissance": {"id": None, "classe_hors_actions": classe}}

    def test_composition_or(self):
        c = portefeuille._composition_de_ligne(self._ligne("IGLN.L", "iShares Physical Gold ETC", True, "Matières premières"))
        self.assertEqual(c["type_source"], "or")
        self.assertEqual(c["lignes"][0]["nom"], "OR")
        self.assertIsNone(c["lignes"][0]["ticker"])          # pas de logo, pas de cotation
        # Un ETC argent reste hors actions
        c = portefeuille._composition_de_ligne(self._ligne("PHAG.L", "iShares Physical Silver ETC", True, "Matières premières"))
        self.assertEqual(c["type_source"], "hors_actions")

    def test_or_et_loreal_restent_distincts(self):
        etf = self._ligne("CAC.PA", "Amundi CAC 40", True, None)
        etf["composition"] = {"type_source": "ssga", "couverture": 100.0, "secteurs": {},
                              "lignes": [{"ticker": "OR", "nom": "L'OREAL", "poids": 10.0, "devise": "EUR"},
                                         {"ticker": "MC", "nom": "LVMH", "poids": 90.0, "devise": "EUR"}]}
        etc = self._ligne("IGLN.L", "iShares Physical Gold ETC", True, "Matières premières")
        etc["composition"] = portefeuille._composition_de_ligne(etc)
        T = portefeuille.transparence({"lignes": [etf, etc]}, detail_max=0, poids={"CAC.PA": 80.0, "IGLN.L": 20.0})
        par_nom = {s["nom"]: s for s in T["sous_jacents"]}
        self.assertAlmostEqual(par_nom["OR"]["poids"], 20.0)
        self.assertAlmostEqual(par_nom["L'OREAL"]["poids"], 8.0)
        self.assertEqual(par_nom["OR"]["pays"], "Or")
        self.assertAlmostEqual(T["poids_hors_actions"], 0.0)
        self.assertAlmostEqual(T["couverture"], 100.0)
        self.assertAlmostEqual(T["zones"]["Or"], 20.0)


if __name__ == "__main__":
    unittest.main()
