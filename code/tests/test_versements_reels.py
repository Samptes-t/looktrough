# -*- coding: utf-8 -*-
"""
Vue « Valeur et apports » sur les VRAIS versements (18/11/2026) : vendre un titre
pour en acheter un autre avec les especes disponibles n'est pas un apport.
Rendement « comme la banque » (gain / versements). Donnees fictives.
"""

import datetime
import unittest

import outils_test as O

import patrimoine as pa


def j(n):
    return (datetime.date.today() - datetime.timedelta(days=n)).isoformat()


class TestVersementsReels(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()
        self.cto = [c for c in pa.comptes() if c["code"] == "CTO"][0]
        self.a = pa.enregistrer_instrument("AAA.PA", "A", devise="EUR", genre="EQUITY")
        self.b = pa.enregistrer_instrument("BBB.PA", "B", devise="EUR", genre="EQUITY")
        ajout = lambda iid, t: pa.ajouter_transaction(self.cto["id"], iid, dict(t, devise="EUR"), source="test")
        ajout(None, {"date": j(30), "type": "DEPOT", "montant": 300.0})
        ajout(self.a, {"date": j(29), "type": "ACHAT", "quantite": 2, "prix": 100.0})
        ajout(self.a, {"date": j(3), "type": "VENTE", "quantite": 1, "prix": 39.0})          # vend pour 39
        ajout(self.b, {"date": j(3), "type": "ACHAT", "quantite": 1, "prix": 130.0})         # achete avec 100 + 39 dispo

    def historique(self):
        cours = {"AAA.PA": 40.0, "BBB.PA": 130.0}
        return pa.historique_capital(fx_historique=None, historique=lambda t: {
            "dates": [j(n) for n in range(31, -1, -1)], "prix": [cours[t]] * 32, "devise": "EUR"})

    def test_vente_puis_achat_n_est_pas_un_versement(self):
        H = self.historique()
        self.assertTrue(all(abs(v - 300.0) < 1e-9 for v in H["versements"][-5:]))
        # ancienne regle : achats - ventes -> saute de 91 EUR le jour de l'arbitrage
        self.assertAlmostEqual(H["apports"][-1] - H["apports"][-5], 91.0)
        self.assertAlmostEqual(H["especes"][-1], 300 - 200 + 39 - 130)
        # meme gain dans les deux vues (pas d'interets ici)
        self.assertAlmostEqual(H["total"][-1] - H["apports"][-1],
                               H["total"][-1] + H["especes"][-1] - H["versements"][-1])

    def test_rendement_sur_versements(self):
        etat = [e for e in pa.etat_comptes(None) if e["compte"]["code"] == "CTO"][0]
        r = pa.gain_sur_versements(etat, 40.0 + 130.0, set(), None)
        self.assertAlmostEqual(r["especes"], 9.0)
        self.assertAlmostEqual(r["gain"], 170.0 + 9.0 - 300.0)
        self.assertAlmostEqual(r["pct"], (179.0 - 300.0) / 300.0 * 100)

    def test_sans_depot_ancienne_regle(self):
        O.nouvelle_base()
        cto = [c for c in pa.comptes() if c["code"] == "CTO"][0]
        a = pa.enregistrer_instrument("AAA.PA", "A", devise="EUR", genre="EQUITY")
        pa.ajouter_transaction(cto["id"], a, {"date": j(10), "type": "ACHAT", "quantite": 1, "prix": 40.0,
                                              "devise": "EUR"}, source="test")
        H = pa.historique_capital(
            fx_historique=None, historique=lambda t: {"dates": [j(n) for n in range(11, -1, -1)], "prix": [40.0] * 12})
        self.assertEqual(H["versements"], H["apports"])
        self.assertTrue(all(e == 0.0 for e in H["especes"]))
        etat = [e for e in pa.etat_comptes(None) if e["compte"]["code"] == "CTO"][0]
        self.assertIsNone(pa.gain_sur_versements(etat, 40.0, set(), None))


if __name__ == "__main__":
    unittest.main()
