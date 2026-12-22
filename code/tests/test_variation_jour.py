# -*- coding: utf-8 -*-
"""
Variation du jour : seule la seance d'aujourd'hui compte. Avant l'ouverture
et le week-end, une place fermee ne bouge pas (le bitcoin, lui, cote en continu).

Valeurs relevees sur de vraies cotations Yahoo le lundi 02/11/2026 vers 9 h (Paris).
"""

import unittest

import outils_test as O

import marche
import patrimoine as pa

LUNDI_9H = 1793606636          # 02/11/2026 08:03 UTC (heure de la cotation BTC-EUR)
SAMEDI_MIDI = 1793448000       # 31/10/2026 ~11:20 UTC
META = (1793390401, -18000)    # vendredi 30/10 15:00 a New York (EST)
MC_PA = (1793378189, 3600)     # vendredi 30/10 17:36 a Paris (CET)


class TestSeanceDuJour(unittest.TestCase):
    def test_lundi_avant_ouverture(self):
        self.assertFalse(marche.seance_du_jour(META[0], maintenant=LUNDI_9H))
        self.assertFalse(marche.seance_du_jour(MC_PA[0], maintenant=LUNDI_9H))
        self.assertTrue(marche.seance_du_jour(LUNDI_9H, maintenant=LUNDI_9H + 60))   # BTC-EUR

    def test_week_end_seul_le_bitcoin(self):
        self.assertFalse(marche.seance_du_jour(META[0], maintenant=SAMEDI_MIDI))
        self.assertTrue(marche.seance_du_jour(SAMEDI_MIDI - 600, maintenant=SAMEDI_MIDI))

    def test_vendredi_soir_a_new_york(self):
        # 22 h a Paris le vendredi = 16 h a New York : toujours la seance du vendredi
        self.assertTrue(marche.seance_du_jour(META[0], maintenant=META[0] + 3600))

    def test_donnee_absente(self):
        self.assertIsNone(marche.seance_du_jour(None))


def _cot(ticker, prix, var_pct, seance):
    return {"ticker": ticker, "nom": ticker, "prix": prix, "devise": "EUR", "place": "Test", "type": "EQUITY",
            "variation_jour_pct": var_pct, "seance_du_jour": seance, "devise_comptes": "EUR",
            "per": None, "bpa": None, "capitalisation": 1e9}


class TestVariationPatrimoine(unittest.TestCase):
    def test_place_fermee_comptee_zero(self):
        O.nouvelle_base()
        cid = pa.compte_par_code("CTO")["id"]
        for t in ("META", "BTC"):
            i = pa.enregistrer_instrument(t, t, devise="EUR", genre="EQUITY")
            pa.ajouter_transaction(cid, i, {"type": "ACHAT", "date": "2026-01-05", "quantite": 1, "prix": 100, "devise": "EUR"})
        T = pa.tableau_de_bord(fx_historique=None, historique=lambda t: {}, infos={
            "cotations": {"META": _cot("META", 95.0, -5.0, False),     # perte d'hier : pas aujourd'hui
                          "BTC": _cot("BTC", 102.0, 2.0, True)},
            "profils": {}, "changes": {}})
        par = {l["ticker"]: l for l in T["lignes"]}
        self.assertEqual(par["META"]["variation_jour_pct"], 0.0)
        self.assertAlmostEqual(par["META"]["variation_jour_eur"], 0.0)
        self.assertEqual(par["META"]["variation_derniere_seance_pct"], -5.0)   # gardee pour l'infobulle
        self.assertAlmostEqual(T["variation_jour"]["euros"], 2.0)              # 102 - 100 : seul le BTC bouge


if __name__ == "__main__":
    unittest.main()
