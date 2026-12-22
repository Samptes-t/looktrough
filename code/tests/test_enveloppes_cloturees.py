# -*- coding: utf-8 -*-
"""
Enveloppe videe (tout vendu, especes retirees) : detectee, proposee a la cloture,
cloturee sans perdre ses transactions (donc son passe dans la performance),
active de nouveau si elle redetient quelque chose. Donnees fictives, sans reseau.
"""

import unittest

import outils_test as O

import base
import patrimoine as pa


def _cot(t, prix):
    return {"ticker": t, "nom": t, "prix": prix, "devise": "EUR", "place": "Test", "type": "EQUITY",
            "variation_jour_pct": 0.0, "seance_du_jour": True, "per": None, "bpa": None, "capitalisation": 1e9}


class TestEnveloppesCloturees(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()
        self.pea = pa.compte_par_code("PEA")["id"]
        self.a = pa.enregistrer_instrument("AAA", "Societe A", devise="EUR", genre="EQUITY")

    def tx(self, iid, **t):
        pa.ajouter_transaction(self.pea, iid, dict({"devise": "EUR"}, **t))

    def statut(self):
        return [s for s in pa.etat_enveloppes(fx_historique=None) if s["code"] == "PEA"][0]

    def tableau(self):
        return pa.tableau_de_bord(fx_historique=None, historique=lambda t: {}, avec_performance=False, infos={
            "cotations": {"AAA": _cot("AAA", 120.0)}, "profils": {}, "changes": {}})

    def test_enveloppe_jamais_utilisee_n_est_pas_videe(self):
        self.assertFalse(self.statut()["vide"])

    def test_tout_vendu_et_retire(self):
        self.tx(None, type="DEPOT", date="2026-01-02", montant=1000)
        self.tx(self.a, type="ACHAT", date="2026-01-05", quantite=5, prix=100, frais=0)
        self.assertFalse(self.statut()["vide"])                       # titres detenus
        with self.assertRaises(base.ErreurBase):
            pa.cloturer_compte(self.pea)
        self.tx(self.a, type="VENTE", date="2026-03-02", quantite=5, prix=110, frais=0)
        self.assertFalse(self.statut()["vide"])                       # 1 050 EUR d'especes restent
        self.tx(None, type="RETRAIT", date="2026-03-03", montant=1050)
        s = self.statut()
        self.assertTrue(s["vide"])
        self.assertFalse(s["cloturee"])
        env = [e for e in self.tableau()["enveloppes"] if e["code"] == "PEA"][0]
        self.assertTrue(env["vide"])

        nb = len(pa.transactions(self.pea))
        pa.cloturer_compte(self.pea)
        s = self.statut()
        self.assertTrue(s["cloturee"])
        self.assertTrue(s["cloture_le"])
        self.assertEqual(len(pa.transactions(self.pea)), nb)          # passe garde : rien n'est efface

        # Nouvel achat (import) : l'enveloppe redevient active d'elle-meme
        self.tx(None, type="DEPOT", date="2026-04-01", montant=200)
        self.tx(self.a, type="ACHAT", date="2026-04-02", quantite=1, prix=120, frais=0)
        self.assertFalse(self.statut()["cloturee"])
        pa.rouvrir_compte(self.pea)
        self.assertIsNone(self.statut()["cloture_le"])

    def test_reste_d_arrondi_compte_pour_vide(self):
        self.tx(None, type="DEPOT", date="2026-01-02", montant=100)
        self.tx(self.a, type="ACHAT", date="2026-01-05", quantite=1, prix=100, frais=0)
        self.tx(self.a, type="VENTE", date="2026-02-05", quantite=1, prix=100.3, frais=0)
        self.tx(None, type="RETRAIT", date="2026-02-06", montant=100)
        self.assertTrue(self.statut()["vide"])                        # 0,30 EUR < DECOUVERT_MIN


if __name__ == "__main__":
    unittest.main()
