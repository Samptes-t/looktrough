# -*- coding: utf-8 -*-
"""
Details optionnels d'un titre : pays rattache (prioritaire sur le siege), objectifs de cours
avec signal « ! », conviction, date de revue. Donnees inventees.
"""

import unittest
from unittest import mock

import outils_test as O

import base
import patrimoine as pa
import pays


class TestDetails(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()

    def test_enregistrer_modifier_effacer(self):
        d = pa.enregistrer_details("air.pa", {"pays": "fr", "objectif_haut": "200,5", "objectif_bas": "120",
                                              "conviction": "4", "date_revue": "2027-03-01"})
        self.assertEqual((d["ticker"], d["pays"], d["objectif_haut"], d["objectif_bas"], d["conviction"]),
                         ("AIR.PA", "FR", 200.5, 120.0, 4))
        d = pa.enregistrer_details("AIR.PA", {"pays": "FR", "objectif_haut": "", "conviction": "5"})
        self.assertIsNone(d["objectif_haut"])                       # modification : champ vide = retire
        self.assertEqual(d["conviction"], 5)
        self.assertIsNone(pa.enregistrer_details("AIR.PA", {}))     # tout vide : rien n'est garde
        self.assertIsNone(pa.details_titre("AIR.PA"))
        pa.enregistrer_details("AIR.PA", {"pays": "FR"})
        pa.supprimer_details("AIR.PA")
        self.assertEqual(pa.details_titres(), {})

    def test_refus(self):
        for champs in ({"pays": "France"}, {"objectif_haut": "-3"}, {"objectif_haut": "100", "objectif_bas": "150"},
                       {"conviction": "7"}, {"date_revue": "31/12/2027"}):
            with self.assertRaises(base.ErreurBase, msg=str(champs)):
                pa.enregistrer_details("AIR.PA", champs)

    def test_alertes(self):
        d = {"objectif_haut": 200.0, "objectif_bas": 100.0, "date_revue": "2027-01-01"}
        self.assertEqual(pa.alertes_details(d, 150.0, "2026-12-13"), [])
        self.assertEqual([a["niveau"] for a in pa.alertes_details(d, 192.0, "2026-12-13")], ["proche"])   # a 4,2 %
        self.assertEqual([a["niveau"] for a in pa.alertes_details(d, 205.0, "2026-12-13")], ["atteint"])
        self.assertEqual([a["niveau"] for a in pa.alertes_details(d, 104.0, "2026-12-13")], ["proche"])   # a 3,8 %
        self.assertEqual([a["niveau"] for a in pa.alertes_details(d, 99.0, "2026-12-13")], ["atteint"])
        self.assertEqual([a["niveau"] for a in pa.alertes_details(d, 150.0, "2027-01-01")], ["revue"])
        self.assertEqual(pa.alertes_details(d, None, "2026-12-13"), [])       # sans cours : rien d'invente
        self.assertEqual(pa.alertes_details(None, 150.0), [])

    def test_pays_choisi_en_direct_et_dans_les_fonds(self):
        """Airbus rattache a la France : en direct ET dans la composition d'un fonds (meme societe)."""
        pa.enregistrer_instrument("AIR.PA", "Airbus SE", devise="EUR", genre="EQUITY")
        pa.enregistrer_details("AIR.PA", {"pays": "FR"})
        tableau = {"lignes": [
            {"ticker": "AIR.PA", "compte": "CTO", "valeur": 100.0, "quantite": 1, "type": "EQUITY"},
            {"ticker": "ETF.PA", "compte": "PEA", "valeur": 100.0, "quantite": 1, "type": "ETF"}]}
        compos = {
            "AIR.PA": {"type": "EQUITY", "composition": {"type_source": "direct", "lignes": []}},
            "ETF.PA": {"type": "ETF", "composition": {"type_source": "ishares", "origine": "test", "lignes": [
                {"poids": 50.0, "nom": "AIRBUS", "ticker": "AIR", "type_source": "ishares"},
                {"poids": 50.0, "nom": "ASML HOLDING NV", "ticker": "ASML", "type_source": "ishares"}]}}}
        sieges = {"AIR.PA": "NL", "AIR": "NL", "ASML": "NL"}
        with mock.patch("pays.pays_profil", side_effect=lambda t, n=None, reseau_autorise=True: sieges.get(t)):
            r = pays.repartition("GLOBAL", tableau=tableau, preparer=lambda t, v: compos[t])
        poids = {p["iso"]: round(p["poids"], 6) for p in r["pays"]}
        self.assertEqual(poids, {"FR": 75.0, "NL": 25.0})
        detail = {l["ticker"]: l["traitement"] for l in r["detail"]} if "detail" in r else {}
        if detail:
            self.assertIn("votre choix", detail["AIR.PA"])
            self.assertIn("Pays-Bas", detail["AIR.PA"])


if __name__ == "__main__":
    unittest.main()
