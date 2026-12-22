# -*- coding: utf-8 -*-
"""
Courbe du capital a plusieurs points par jour (periode « 1 mois ») et change
quotidien recale sur le soir. Donnees fictives.
"""

import datetime
import unittest
from unittest import mock

import outils_test as O

import marche
import patrimoine as pa


class TestChangeDuSoir(unittest.TestCase):
    def test_decalage_d_un_jour(self):
        h = {"dates": ["2026-11-05", "2026-11-06", "2026-11-09"], "prix": [0.86, 0.87, 0.88], "devise": "EUR"}
        s = pa.change_du_soir(h)
        self.assertEqual(s["dates"], h["dates"])
        self.assertEqual(s["prix"], [0.87, 0.88, 0.88])     # J prend le cours date de J+1 (minuit), le dernier garde le sien
        self.assertEqual(pa.change_du_soir({"dates": ["2026-11-05"], "prix": [0.9]})["prix"], [0.9])


class TestFusionIntrajour(unittest.TestCase):
    JOUR = {"dates": ["2026-10-01", "2026-10-20", "2026-10-21"], "prix": [10.0, 11.0, 12.0], "devise": "EUR"}

    def test_quotidien_avant_instants_apres(self):
        intra = lambda t: {"dates": ["2026-10-20T10:30Z", "2026-10-20T21:45Z"], "prix": [11.5, 11.8], "devise": "EUR"}
        s = pa._fusion_intrajour(self.JOUR, "X", "2026-10-15", intra)
        self.assertEqual(s["dates"], ["2026-10-01", "2026-10-20T10:30Z", "2026-10-20T21:45Z"])
        self.assertEqual(s["prix"], [10.0, 11.5, 11.8])

    def test_sans_cours_horaires_la_cloture_au_soir(self):
        s = pa._fusion_intrajour(self.JOUR, "X", "2026-10-15", lambda t: {"dates": [], "prix": []})
        self.assertEqual(s["dates"][1:], ["2026-10-20T%sZ" % marche.INSTANTS_INTRAJOUR[-1],
                                          "2026-10-21T%sZ" % marche.INSTANTS_INTRAJOUR[-1]])


class TestHistoriqueIntrajour(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()

    def test_valeur_aux_instants_et_apports(self):
        cto = [c for c in pa.comptes() if c["code"] == "CTO"][0]
        iid = pa.enregistrer_instrument("TST.PA", "Test", devise="EUR", genre="EQUITY")
        aujourd_hui = datetime.date.today()
        j = lambda n: (aujourd_hui - datetime.timedelta(days=n)).isoformat()
        pa.ajouter_transaction(cto["id"], iid, {"date": j(40), "type": "ACHAT", "quantite": 10, "prix": 100.0,
                                                 "devise": "EUR"}, source="test")
        pa.ajouter_transaction(cto["id"], iid, {"date": j(5), "type": "ACHAT", "quantite": 5, "prix": 120.0,
                                                 "devise": "EUR"}, source="test")
        quotidien = {"dates": [j(n) for n in range(45, 0, -1)], "prix": [100.0 + (45 - n) for n in range(45, 0, -1)],
                     "devise": "EUR"}
        instants = {"dates": [j(n) + "T" + i + "Z" for n in range(20, 0, -1) for i in marche.INSTANTS_INTRAJOUR],
                    "prix": [200.0 + k for k in range(60)], "devise": "EUR"}
        H = pa.historique_capital(fx_historique=None, historique=lambda t: quotidien, intrajour=True,
                                  historique_intrajour=lambda t: instants)
        self.assertTrue(H["intrajour"])
        self.assertLess(H["dates"][0], H["debut_fenetre"])             # le point de reference precede la fenetre
        dans = [(d, v, a) for d, v, a in zip(H["dates"], H["total"], H["apports"]) if "T" in d]
        self.assertEqual(len(dans), 60)
        d, v, a = dans[0]
        self.assertAlmostEqual(v, 10 * 200.0)                            # quantite du moment x cours de l'instant
        apres = [x for x in dans if x[0] >= j(5)]
        self.assertAlmostEqual(apres[0][1], 15 * instants["prix"][instants["dates"].index(apres[0][0])])
        self.assertAlmostEqual(apres[0][2] - dans[0][2], 5 * 120.0)      # l'achat du jour compte au premier instant

    def test_heure_d_execution_place_l_achat_a_son_instant(self):
        cto = [c for c in pa.comptes() if c["code"] == "CTO"][0]
        iid = pa.enregistrer_instrument("TST.PA", "Test", devise="EUR", genre="EQUITY")
        aujourd_hui = datetime.date.today()
        j = lambda n: (aujourd_hui - datetime.timedelta(days=n)).isoformat()
        pa.ajouter_transaction(cto["id"], iid, {"date": j(40), "type": "ACHAT", "quantite": 10, "prix": 100.0,
                                                 "devise": "EUR"}, source="test")
        # Achat a 17 h, heure de Paris : apres les instants de 10 h 30 et 15 h 45 UTC (hiver), avant 21 h 45
        pa.ajouter_transaction(cto["id"], iid, {"date": j(5), "type": "ACHAT", "quantite": 5, "prix": 120.0,
                                                 "devise": "EUR", "heure": "17:00"}, source="test")
        quotidien = {"dates": [j(n) for n in range(45, 0, -1)], "prix": [100.0] * 45, "devise": "EUR"}
        instants = {"dates": [j(n) + "T" + i + "Z" for n in range(20, 0, -1) for i in marche.INSTANTS_INTRAJOUR],
                    "prix": [200.0] * 60, "devise": "EUR"}
        H = pa.historique_capital(fx_historique=None, historique=lambda t: quotidien, intrajour=True,
                                  historique_intrajour=lambda t: instants)
        jour = {d[11:16]: v for d, v in zip(H["dates"], H["total"]) if d.startswith(j(5) + "T")}
        decalage = pa._decalage_paris(j(5))
        for instant, v in jour.items():
            avant = "%02d:00" % (17 - decalage) > instant
            self.assertAlmostEqual(v, (10 if avant else 15) * 200.0, msg=instant)


class TestFinesses(unittest.TestCase):
    """Courbes « 1J » (toutes les 10 min, derniere seance) et « 1S » (toutes les 2 h, 7 jours)."""

    def setUp(self):
        O.nouvelle_base()

    def test_derniere_seance(self):
        import calendar
        t = lambda s: calendar.timegm(datetime.datetime.strptime(s, "%Y-%m-%d %H:%M").timetuple())
        self.assertEqual(pa.debut_derniere_seance(t("2026-12-14 09:00")), "2026-12-14")    # lundi, seance ouverte
        self.assertEqual(pa.debut_derniere_seance(t("2026-12-14 05:00")), "2026-12-11")    # lundi avant 7 h UTC
        self.assertEqual(pa.debut_derniere_seance(t("2026-12-13 15:00")), "2026-12-11")    # dimanche
        self.assertEqual(pa.debut_derniere_seance(t("2026-12-16 23:00")), "2026-12-16")

    def test_instants(self):
        self.assertEqual(len(marche.instants_tous_les(10)), 144)
        self.assertEqual(marche.instants_tous_les(120)[:3], ("00:00", "02:00", "04:00"))

    def _base(self, n_jours=45):
        cto = [c for c in pa.comptes() if c["code"] == "CTO"][0]
        iid = pa.enregistrer_instrument("TST.PA", "Test", devise="EUR", genre="EQUITY")
        aujourd_hui = datetime.date.today()
        j = lambda n: (aujourd_hui - datetime.timedelta(days=n)).isoformat()
        pa.ajouter_transaction(cto["id"], iid, {"date": j(40), "type": "ACHAT", "quantite": 10, "prix": 100.0,
                                                 "devise": "EUR"}, source="test")
        quotidien = {"dates": [j(n) for n in range(n_jours, 0, -1)], "prix": [100.0] * n_jours, "devise": "EUR"}
        return j, quotidien

    def test_semaine_toutes_les_2h(self):
        j, quotidien = self._base()
        pas = marche.instants_tous_les(120)
        instants = {"dates": [j(n) + "T" + i + "Z" for n in range(10, 0, -1) for i in pas],
                    "prix": [150.0] * 120, "devise": "EUR"}
        H = pa.historique_capital(fx_historique=None, historique=lambda t: quotidien, intrajour="1S",
                                  historique_intrajour=lambda t: instants)
        self.assertEqual(H["finesse"], "1S")
        self.assertEqual(H["debut_fenetre"], j(7))
        dans = [d for d in H["dates"] if "T" in d]
        self.assertTrue(dans and all(d >= j(7) for d in dans))
        self.assertEqual(len([d for d in dans if d.startswith(j(3))]), 12)            # 12 points par jour

    def test_jour_limite_a_la_seance(self):
        j, quotidien = self._base()
        pas = marche.instants_tous_les(10)
        instants = {"dates": [j(n) + "T" + i + "Z" for n in range(6, -1, -1) for i in pas],
                    "prix": [150.0] * (7 * 144), "devise": "EUR"}
        H = pa.historique_capital(fx_historique=None, historique=lambda t: quotidien, intrajour="1J",
                                  historique_intrajour=lambda t: instants)
        self.assertEqual(H["finesse"], "1J")
        dans = [d for d in H["dates"] if "T" in d]
        self.assertTrue(dans)
        self.assertEqual(H["dates"][0], H["debut_fenetre"])                          # valeur a minuit, a Paris
        self.assertTrue(all(H["debut_fenetre"] <= d < H["fin_fenetre"] for d in dans))  # une seule journee


if __name__ == "__main__":
    unittest.main()
