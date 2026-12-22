# -*- coding: utf-8 -*-
"""
Reconciliation du gain : gain = valeur - apports nets
                              = latent + realise + dividendes - frais isoles, au centime.

    python -X utf8 -m unittest discover -s code/tests -v
"""

import unittest

import outils_test as O

import patrimoine as pa


def _cot(ticker, prix):
    return {"ticker": ticker, "nom": ticker, "prix": prix, "devise": "EUR", "place": "Test", "type": "EQUITY",
            "variation_jour_pct": 0.0, "devise_comptes": "EUR", "per": None, "bpa": None, "capitalisation": 1e9}


class TestReconciliationGain(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()
        self.cid = (pa.compte_par_code("CTO") or pa.creer_compte("CTO", "Compte titres", "CTO"))["id"]
        self.a = pa.enregistrer_instrument("AAA", "Societe A", devise="EUR", genre="EQUITY")
        self.b = pa.enregistrer_instrument("BBB", "Societe B", devise="EUR", genre="EQUITY")

    def _tx(self, iid, date, genre, **k):
        t = dict({"date": date, "type": genre, "devise": "EUR"}, **k)
        pa.ajouter_transaction(self.cid, iid, t)

    def _tableau(self, prix_a=120.0):
        return pa.tableau_de_bord(fx_historique=None, historique=lambda t: {},
                                  infos={"cotations": {"AAA": _cot("AAA", prix_a), "BBB": _cot("BBB", 50.0)},
                                         "profils": {}, "changes": {}})

    def test_identite_au_centime(self):
        aid = self.a["id"] if isinstance(self.a, dict) else self.a
        bid = self.b["id"] if isinstance(self.b, dict) else self.b
        self._tx(aid, "2026-01-05", "ACHAT", quantite=2, prix=100.0, frais=1.0)     # cout 201
        self._tx(aid, "2026-03-02", "VENTE", quantite=1, prix=130.0, frais=1.0)     # produit 129 - 100,5 = +28,50
        self._tx(aid, "2026-04-01", "DIVIDENDE", montant=5.0, taxe=1.5)             # 3,50 net
        self._tx(aid, "2026-05-01", "FRAIS", montant=2.0)                           # frais isole
        self._tx(bid, "2026-02-01", "ACHAT", quantite=1, prix=60.0, frais=0.5)      # vendue en entier
        self._tx(bid, "2026-06-01", "VENTE", quantite=1, prix=55.0, frais=0.5)      # 54,5 - 60,5 = -6
        T = self._tableau()
        R = pa.reconciliation_gain(tableau=T)
        e = R["enveloppes"][0]
        # valeur : 1 AAA a 120 ; apports : 201 + 60,5 - 129 - 54,5 - 3,5 + 2 = 76,50
        self.assertAlmostEqual(e["valeur"], 120.0, places=6)
        self.assertAlmostEqual(e["apports_nets"], 76.5, places=6)
        self.assertAlmostEqual(e["gain"], 43.5, places=6)
        self.assertAlmostEqual(e["latent"], 120.0 - 100.5, places=6)
        self.assertAlmostEqual(e["realise"], 28.5 - 6.0, places=6)
        self.assertAlmostEqual(e["dividendes"], 3.5, places=6)
        self.assertAlmostEqual(e["frais_isoles"], 2.0, places=6)
        self.assertTrue(e["conforme"])
        self.assertTrue(R["total"]["conforme"])
        self.assertEqual([s["ticker"] for s in e["soldees"]], ["BBB"])
        # Meme instant de prix que le tableau de bord
        self.assertAlmostEqual(R["valeur_totale_tableau"], T["valeur_totale"], places=9)

    def test_ecart_signale(self):
        aid = self.a["id"] if isinstance(self.a, dict) else self.a
        self._tx(aid, "2026-01-05", "ACHAT", quantite=2, prix=100.0)
        T = self._tableau()
        # Prix de revient inconnu (cas d'une position sans PRU) : l'ecart doit etre signale
        for l in T["lignes"]:
            l["cout_total"] = None
        R = pa.reconciliation_gain(tableau=T)
        e = R["enveloppes"][0]
        self.assertFalse(e["conforme"])
        self.assertIn("Prix de revient inconnu", e["cause"])


class TestIndicePremierJour(unittest.TestCase):
    def test_perte_du_premier_jour_comptee(self):
        # Achat de 200 EUR, valorise 196 le soir : -2 % des le premier jour
        ix = pa.indice_performance([196.0, 196.0], [200.0, 200.0])
        self.assertAlmostEqual(ix[0], 98.0, places=9)


if __name__ == "__main__":
    unittest.main()
