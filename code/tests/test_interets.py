# -*- coding: utf-8 -*-
"""
Les interets du compte especes (Trade Republic) ne sont jamais de la
performance : sans suivi des especes ils sont ignores, avec suivi ils
comptent comme un apport (courbe du capital, TWR et XIRR).

    python -X utf8 -m unittest discover -s code/tests -v
"""

import unittest

import outils_test as O

import patrimoine as pa


class TestInterets(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()
        c = pa.creer_compte("TR", "Trade Republic", "CTO")
        self.cid = c["id"]

    def _ajouter(self, date, genre, montant):
        pa.ajouter_transaction(self.cid, None, {"date": date, "type": genre, "montant": montant, "devise": "EUR"})

    def test_especes_toujours_a_part(self):
        # L'ancien reglage « compter les especes » n'a plus d'effet : les especes
        # (interets compris) sont dans la tresorerie, jamais dans l'enveloppe.
        pa.modifier_compte(self.cid, suivre_especes=True)
        self._ajouter("2026-01-05", "DEPOT", 1000.0)
        self._ajouter("2026-02-01", "INTERETS", 10.0)
        self._ajouter("2026-03-01", "INTERETS", 5.0)
        etat = [e for e in pa.etat_comptes(None) if e["compte"]["id"] == self.cid][0]
        self.assertFalse(etat["especes_suivies"])
        self.assertEqual(pa.flux_externes(etat), [])
        T = pa.tresorerie_rapide(None)
        tr = [e for e in T["par_enveloppe"] if e["code"] == "TR"][0]
        self.assertAlmostEqual(tr["especes"], 1015.0)           # l'argent est bien la, a part
        self.assertAlmostEqual(T["total"], 1015.0)

    def test_sans_suivi_des_especes_les_interets_sont_ignores(self):
        self._ajouter("2026-01-05", "DEPOT", 1000.0)
        self._ajouter("2026-02-01", "INTERETS", 10.0)
        etat = [e for e in pa.etat_comptes(None) if e["compte"]["id"] == self.cid][0]
        self.assertFalse(etat["especes_suivies"])
        self.assertEqual(pa.flux_externes(etat), [])
        self.assertFalse(any(t["type"] == "INTERETS" for t in etat["transactions"]))


if __name__ == "__main__":
    unittest.main()
