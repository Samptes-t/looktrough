# -*- coding: utf-8 -*-
"""Tresorerie et gain reel par enveloppe (patrimoine.tresorerie_enveloppes). Donnees fictives."""

import unittest

import outils_test as O

import patrimoine as pa


def _cot(t, prix):
    return {"ticker": t, "nom": t, "prix": prix, "devise": "EUR", "place": "Test", "type": "EQUITY",
            "variation_jour_pct": 0.0, "seance_du_jour": True, "per": None, "bpa": None, "capitalisation": 1e9}


class TestTresorerie(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()
        self.cto = pa.compte_par_code("CTO")["id"]
        self.pea = pa.compte_par_code("PEA")["id"]
        self.a = pa.enregistrer_instrument("AAA", "Societe A", devise="EUR", genre="EQUITY")
        self.b = pa.enregistrer_instrument("BBB", "Societe B", devise="EUR", genre="EQUITY")
        self.pe = pa.enregistrer_instrument("PE1", "Fonds prive", devise="EUR", genre="NON_COTE")   # exclu d'office

    def tx(self, compte, iid, **t):
        pa.ajouter_transaction(compte, iid, dict({"devise": "EUR"}, **t))

    def tableau(self):
        return pa.tableau_de_bord(fx_historique=None, historique=lambda t: {}, avec_performance=False, infos={
            "cotations": {"AAA": _cot("AAA", 120.0), "BBB": _cot("BBB", 55.0)}, "profils": {}, "changes": {}})

    def test_vente_reinvestie_n_est_pas_un_apport(self):
        self.tx(self.cto, None, type="DEPOT", date="2026-01-02", montant=1000)
        self.tx(self.cto, self.a, type="ACHAT", date="2026-01-05", quantite=2, prix=100, frais=1)     # -201
        self.tx(self.cto, self.a, type="VENTE", date="2026-02-02", quantite=1, prix=130, frais=1)     # +129
        self.tx(self.cto, self.b, type="ACHAT", date="2026-02-03", quantite=2, prix=60, frais=0)      # -120, paye par la vente
        self.tx(self.cto, None, type="INTERETS", date="2026-03-01", montant=2)                       # +2
        self.tx(self.cto, self.pe, type="ACHAT", date="2026-03-02", quantite=1, prix=60, frais=0)     # -60, ligne exclue
        R = pa.tresorerie_enveloppes(tableau=self.tableau(), fx_historique=None)
        e = [x for x in R["enveloppes"] if x["code"] == "CTO"][0]
        self.assertAlmostEqual(e["versements_nets"], 1000.0)          # l'achat de BBB n'ajoute rien
        self.assertAlmostEqual(e["cout_exclus"], 60.0)
        self.assertAlmostEqual(e["capital_engage"], 940.0)
        self.assertAlmostEqual(e["especes"], 1000 - 201 + 129 - 120 + 2 - 60)   # 750
        self.assertAlmostEqual(e["valeur_titres"], 120.0 + 110.0)                # 1 AAA + 2 BBB
        self.assertAlmostEqual(e["gain"], 750 + 230 - 940)                       # 40
        self.assertAlmostEqual(e["gain_hors_interets"], 38.0)
        self.assertAlmostEqual(e["rendement"], 40 / 940.0 * 100)
        self.assertEqual(e["alertes"], [])

    def test_versement_manquant_signale(self):
        self.tx(self.pea, self.a, type="ACHAT", date="2026-01-05", quantite=1, prix=100, frais=0)
        R = pa.tresorerie_enveloppes(tableau=self.tableau(), fx_historique=None)
        e = [x for x in R["enveloppes"] if x["code"] == "PEA"][0]
        self.assertAlmostEqual(e["especes"], -100.0)
        self.assertTrue(any("versement manque" in a for a in e["alertes"]))
        self.assertAlmostEqual(e["gain"], 20.0)                                  # 120 - 100 : le gain reste juste
        self.assertIsNone(e["rendement"])                                        # pas de capital engage connu

    def test_transfert_interne_neutre_au_total(self):
        self.tx(self.cto, None, type="DEPOT", date="2026-01-02", montant=100)
        self.tx(self.cto, None, type="RETRAIT", date="2026-01-03", montant=40, note="Transfert interne : achat de crypto")
        crypto = pa.compte_par_code("CRYPTO")["id"]
        self.tx(crypto, None, type="DEPOT", date="2026-01-03", montant=40, note="Transfert interne : achat de crypto")
        R = pa.tresorerie_enveloppes(tableau=self.tableau(), fx_historique=None)
        self.assertAlmostEqual(R["total"]["transferts_internes"], 0.0)
        self.assertAlmostEqual(R["total"]["versements_nets"], 100.0)


if __name__ == "__main__":
    unittest.main()
