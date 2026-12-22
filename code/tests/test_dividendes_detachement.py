# -*- coding: utf-8 -*-
"""Dividendes comptes au detachement (jour ou le cours baisse), pas au paiement. Donnees fictives."""

import calendar
import datetime
import unittest

import outils_test as O
import marche
import patrimoine as pa


def ouverture(jour, h="08:00"):
    return calendar.timegm(datetime.datetime.strptime(jour + " " + h, "%Y-%m-%d %H:%M").timetuple())


class Base(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()
        self.auj = datetime.date.fromisoformat(marche.jour_paris())
        self.cto = [c for c in pa.comptes() if c["code"] == "CTO"][0]["id"]
        self.iid = pa.enregistrer_instrument("DIV.PA", "Fictif", devise="EUR", genre="EQUITY")

    def j(self, n):
        return (self.auj - datetime.timedelta(days=n)).isoformat()

    def tx(self, n, genre, **k):
        pa.ajouter_transaction(self.cto, None if genre in ("DEPOT", "RETRAIT") else self.iid,
                               dict({"date": self.j(n), "type": genre, "devise": "EUR"}, **k), source="test")

    def ex(self, n, montant, devise="EUR", h="08:00"):
        return {"date": self.j(n), "instant": ouverture(self.j(n), h), "montant": montant, "devise": devise}

    def etats(self, publies, fx=None, maintenant=None):
        return pa.rattacher_dividendes(pa.etat_comptes(None), lambda t: {"DIV.PA": publies}, fx, maintenant)

    def detaches(self, *a, **k):
        return [d for e in self.etats(*a, **k) for d in e["dividendes_detaches"]]

    def courbe(self, publies, ex_n, avant=100.0, apres=95.0, n=40):
        q = {"dates": [self.j(i) for i in range(n, -1, -1)],
             "prix": [avant if i > ex_n else apres for i in range(n, -1, -1)], "devise": "EUR"}
        return pa.historique_capital(fx_historique=None, historique=lambda t: q, dividendes={"DIV.PA": publies})


class TestRattachement(Base):
    def test_paiement_rattache_net_des_impots(self):
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        self.tx(5, "DIVIDENDE", montant=50.0, taxe=15.0)
        d, = self.detaches([self.ex(20, 5.0)])
        self.assertEqual((d["date"], d["paye_le"], d["brut"], d["montant"]), (self.j(20), self.j(5), 50.0, 35.0))

    def test_montant_incoherent_reste_au_paiement(self):
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        self.tx(5, "DIVIDENDE", montant=500.0)
        self.assertEqual(self.detaches([self.ex(20, 5.0)]), [])          # ni rattache, ni compte deux fois

    def test_achete_le_jour_du_detachement_n_y_a_pas_droit(self):
        self.tx(20, "ACHAT", quantite=10, prix=100.0)
        self.assertEqual(self.detaches([self.ex(20, 5.0)]), [])

    def test_vendu_depuis_reste_a_recevoir(self):
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        self.tx(10, "VENTE", quantite=10, prix=95.0)
        d, = self.detaches([self.ex(20, 5.0)])
        self.assertEqual((d["paye_le"], d["montant"]), (None, 50.0))

    def test_trimestriels_chacun_le_sien(self):
        self.tx(200, "ACHAT", quantite=10, prix=100.0)
        self.tx(150, "DIVIDENDE", montant=10.0)
        self.tx(60, "DIVIDENDE", montant=10.0)
        d = self.detaches([self.ex(170, 1.0), self.ex(80, 1.0)])
        self.assertEqual([(x["date"], x["paye_le"]) for x in d], [(self.j(170), self.j(150)), (self.j(80), self.j(60))])

    def test_jamais_saisi_n_est_plus_attendu(self):
        self.tx(200, "ACHAT", quantite=10, prix=100.0)
        self.assertEqual(self.detaches([self.ex(100, 5.0)]), [])

    def test_pence_et_change(self):
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        fx = lambda d, j: 1.2 if d == "GBP" else None
        self.assertAlmostEqual(self.detaches([self.ex(20, 50.0, "GBp")], fx)[0]["brut"], 6.0)
        self.assertEqual(self.detaches([self.ex(20, 5.0, "USD")], fx), [])   # change inconnu : rien d'invente


class TestJour(Base):
    def _jour(self, publies, cot, maintenant=None):
        e = self.etats(publies, maintenant=maintenant)
        etat = [x for x in e if x["compte"]["id"] == self.cto][0]
        return pa.mouvements_en_vigueur(pa.mouvements_du_jour(etat, {}, marche.jour_paris(maintenant)), cot, maintenant)

    def test_detachement_compense_la_baisse(self):
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        midi = ouverture(self.j(0), "12:00")
        mv = self._jour([self.ex(0, 5.0)], {"seance_du_jour": True}, midi)
        self.assertAlmostEqual(pa.calcul_jour(10, 95.0, 1.0, 100.0, 1.0, mv)["euros"], 0.0)

    def test_rien_avant_l_ouverture_ni_place_fermee(self):
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        self.assertEqual(self._jour([self.ex(0, 5.0)], {"seance_du_jour": True}, ouverture(self.j(0), "06:00")), [])
        self.assertEqual(self._jour([self.ex(0, 5.0)], {"seance_du_jour": False}, ouverture(self.j(0), "12:00")), [])

    def test_rien_le_jour_du_paiement(self):
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        self.tx(0, "DIVIDENDE", montant=50.0)
        midi = ouverture(self.j(0), "12:00")
        self.assertEqual(self._jour([self.ex(15, 5.0)], {"seance_du_jour": True}, midi), [])
        self.assertEqual(self._jour([], {"seance_du_jour": True}, midi)[0]["paye"], -50.0)   # date inconnue : au paiement


class TestCourbes(Base):
    def _verifier(self, H, total_apports):
        self.assertTrue(all(abs(x - 100.0) < 1e-9 for x in H["indice"]), H["indice"])
        self.assertTrue(all(abs(x) < 1e-9 for x in H["variations"]["capital"]["eur"]))
        gains = [v + e + r - a for v, e, r, a in zip(H["total"], H["especes"], H["a_recevoir"], H["versements"])]
        self.assertTrue(all(abs(g) < 1e-9 for g in gains), gains)
        self.assertAlmostEqual(H["apports"][-1], total_apports)

    def test_sans_versements(self):
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        self.tx(5, "DIVIDENDE", montant=50.0)
        self._verifier(self.courbe([self.ex(20, 5.0)], 20), 950.0)

    def test_avec_versements(self):
        self.tx(31, "DEPOT", montant=1000.0)
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        self.tx(5, "DIVIDENDE", montant=50.0)
        H = self.courbe([self.ex(20, 5.0)], 20)
        i = H["dates"].index(self.j(10))
        self.assertEqual((H["a_recevoir"][i], H["a_recevoir"][-1], H["especes"][-1]), (50.0, 0.0, 50.0))
        gains = [v + e + r - a for v, e, r, a in zip(H["total"], H["especes"], H["a_recevoir"], H["versements"]) if v]
        self.assertTrue(all(abs(g) < 1e-9 for g in gains), gains)

    def test_pas_encore_paye(self):
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        H = self.courbe([self.ex(20, 5.0)], 20)
        self._verifier(H, 1000.0)                                    # les apports, eux, ne bougent pas
        self.assertIn("À recevoir", H["note"])

    def test_total_identique_avec_ou_sans_rattachement(self):
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        self.tx(5, "DIVIDENDE", montant=50.0, taxe=10.0)
        a, b = self.courbe([self.ex(20, 5.0)], 20), self.courbe([], 20)
        self.assertAlmostEqual(a["apports"][-1], b["apports"][-1])
        self.assertAlmostEqual(a["total"][-1], b["total"][-1])

    def test_twr_de_l_enveloppe(self):
        self.tx(30, "ACHAT", quantite=10, prix=100.0)
        self.tx(5, "DIVIDENDE", montant=50.0)
        etat = [x for x in self.etats([self.ex(20, 5.0)]) if x["compte"]["id"] == self.cto][0]
        q = {"dates": [self.j(i) for i in range(40, -1, -1)], "prix": [100.0 if i > 20 else 95.0 for i in range(40, -1, -1)],
             "devise": "EUR"}
        P = pa.performance_compte(etat, [{"valeur": 950.0}], None, lambda t: q)
        self.assertAlmostEqual(P["twr"], 0.0)
        self.assertAlmostEqual(P["gain"], 0.0)


class TestLecture(unittest.TestCase):
    def test_reponse_yahoo(self):
        rep = {"chart": {"result": [{"meta": {"currency": "GBp"}, "events": {"dividends": {
            "2": {"amount": 159.5, "date": ouverture("2026-02-19")}, "1": {"amount": 76.7, "date": ouverture("2025-08-07", "07:00")},
            "0": {"amount": 0, "date": 5}, "-1": {"amount": 1.0, "date": -5000}}}}]}}      # avant 1970 : ecarte
        ancien = marche.reseau.telecharger_json
        marche.reseau.telecharger_json = lambda url: rep
        try:
            d = marche.dividendes("TEST-DIV.L")
        finally:
            marche.reseau.telecharger_json = ancien
        self.assertEqual([(x["date"], x["montant"], x["devise"]) for x in d],
                         [("2025-08-07", 76.7, "GBp"), ("2026-02-19", 159.5, "GBp")])

    def test_divisions_completees_sur_dix_ans(self):
        def reponse(url):
            s = {"1": {"date": -86400 * 900, "numerator": 2, "denominator": 1}, "2": {"date": ouverture("2012-08-13"), "numerator": 2,
                 "denominator": 1}} if "range=max" in url else {"3": {"date": ouverture("2025-06-02"), "numerator": 3, "denominator": 1}}
            return {"chart": {"result": [{"events": {"splits": s}}]}}
        ancien = marche.reseau.telecharger_json
        marche.reseau.telecharger_json = reponse
        try:
            d = marche.divisions("TEST-SPLIT")
        finally:
            marche.reseau.telecharger_json = ancien
        self.assertEqual([(x["date"], x["ratio"]) for x in d], [("2012-08-13", 2.0), ("2025-06-02", 3.0)])

    def test_journee_de_paris(self):
        self.assertEqual(pa.bornes_jour_paris("2026-12-22"), ("2026-12-21T23:00Z", "2026-12-22T23:00Z"))
        self.assertEqual(pa.bornes_jour_paris("2026-03-29"), ("2026-03-28T23:00Z", "2026-03-29T22:00Z"))   # heure d'ete


if __name__ == "__main__":
    unittest.main()
