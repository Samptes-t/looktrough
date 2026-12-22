# -*- coding: utf-8 -*-
"""
Divisions d'actions (splits, regroupements) et recalage des cours historiques sur les
prix d'execution. Donnees inventees ; aucune requete reseau.
"""

import math
import unittest

import outils_test as O

import patrimoine as pa

DIVISIONS = {
    "NVX": [{"date": "2024-06-10", "ratio": 10.0, "libelle": "10:1"}],
    "ATX.PA": [{"date": "2025-04-24", "ratio": 0.0001, "libelle": "1:10000"}],
    "ALQ.PA": [{"date": "2024-06-10", "ratio": 1.1, "libelle": "11:10"}],      # attribution gratuite 1 pour 10
}


class Base(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()
        self.ancienne_source = pa.SOURCE_DIVISIONS
        pa.SOURCE_DIVISIONS = lambda t: DIVISIONS.get(t, [])
        pa.oublier_divisions()
        self.cto = pa.compte_par_code("CTO")["id"]

    def tearDown(self):
        pa.SOURCE_DIVISIONS = self.ancienne_source
        pa.oublier_divisions()

    def achat(self, iid, date, q, prix, genre="ACHAT", note=None):
        pa.ajouter_transaction(self.cto, iid, {"type": genre, "date": date, "quantite": q, "prix": prix,
                                               "devise": "EUR", "note": note})


class TestFacteur(unittest.TestCase):
    def test_facteur(self):
        d = DIVISIONS["NVX"] + [{"date": "2025-01-02", "ratio": 2.0, "libelle": "2:1"}]
        self.assertEqual(pa.facteur_division(d, "2024-06-07"), 20.0)
        self.assertEqual(pa.facteur_division(d, "2024-06-10"), 2.0)     # le jour meme : deja divise
        self.assertEqual(pa.facteur_division(d, "2025-01-02"), 1.0)
        self.assertEqual(pa.facteur_division([], "2000-01-01"), 1.0)
        self.assertEqual(pa.facteur_division(None, "2000-01-01"), 1.0)


class TestAjustement(Base):
    def test_split_sans_ligne_courtier(self):
        """Saisie manuelle : 1 titre a 1 000 avant le 10:1 -> 10 titres a 100, cout inchange."""
        a = pa.enregistrer_instrument("NVX", "Societe N", devise="EUR", genre="EQUITY")
        self.achat(a, "2024-06-03", 1, 1000)
        self.achat(a, "2024-07-01", 5, 120)
        t = pa.transactions(self.cto)
        self.assertAlmostEqual(t[0]["quantite"], 10.0)
        self.assertAlmostEqual(t[0]["prix"], 100.0)
        self.assertAlmostEqual(t[0]["quantite"] * t[0]["prix"], 1000.0)   # montant paye inchange
        self.assertIn("10:1", t[0]["division"])
        self.assertNotIn("division", t[1])
        brutes = pa.transactions(self.cto, brutes=True)
        self.assertEqual(brutes[0]["quantite"], 1.0)                      # la base n'est jamais modifiee
        affiche = pa.pour_affichage(pa.transactions(self.cto))
        self.assertEqual((affiche[0]["quantite"], affiche[0]["prix"], affiche[0]["quantite_ajustee"]), (1.0, 1000.0, 10.0))

    def test_ligne_courtier_neutralisee(self):
        """Export de courtier : la ligne « titres recus » ne compte pas deux fois la division."""
        a = pa.enregistrer_instrument("NVX", "Societe N", devise="EUR", genre="EQUITY")
        self.achat(a, "2024-06-03", 1, 1000)
        self.achat(a, "2024-06-11", 9, 0.0, note=pa.NOTE_DIVISION + " (split) : 9 titre(s) reçu(s)")
        lignes = [l for l in pa.etat_comptes(fx_historique=None)[0]["lignes"] if l["instrument"]["ticker"] == "NVX"]
        self.assertAlmostEqual(lignes[0]["quantite"], 10.0)

    def test_attribution_avec_rompus_chiffre_du_courtier(self):
        """15 titres, 1 gratuit pour 10 : le courtier en credite 1 (pas 1,5). Le ratio de Yahoo
        prevoit 16,5 ; le chiffre du courtier (16) prime."""
        a = pa.enregistrer_instrument("ALQ.PA", "Societe L", devise="EUR", genre="EQUITY")
        self.achat(a, "2024-01-15", 15, 160)
        self.achat(a, "2024-06-12", 1, 0.0, note=pa.NOTE_DIVISION + " : 1 titre(s) reçu(s)")
        lignes = [l for l in pa.etat_comptes(fx_historique=None)[0]["lignes"] if l["instrument"]["ticker"] == "ALQ.PA"]
        self.assertAlmostEqual(lignes[0]["quantite"], 16.0)
        t = pa.transactions(self.cto)
        self.assertAlmostEqual(t[1]["quantite"], -0.5)
        self.assertIn("chiffre du courtier", t[1]["division"])

    def test_ligne_courtier_gardee_si_source_ignore_la_division(self):
        """Yahoo ne connait pas la division : ses cours ne sont pas corriges, la ligne du courtier compte."""
        pa.SOURCE_DIVISIONS = lambda t: []
        pa.oublier_divisions()
        a = pa.enregistrer_instrument("NVX", "Societe N", devise="EUR", genre="EQUITY")
        self.achat(a, "2024-06-03", 1, 1000)
        self.achat(a, "2024-06-11", 9, 0.0, note=pa.NOTE_DIVISION + " (split) : 9 titre(s) reçu(s)")
        t = pa.transactions(self.cto)
        self.assertEqual([x["quantite"] for x in t], [1.0, 9.0])

    def test_regroupement(self):
        """Regroupement 1:10000 : 140 titres anciens = 0,014 titre nouveau."""
        a = pa.enregistrer_instrument("ATX.PA", "Societe A", devise="EUR", genre="EQUITY")
        self.achat(a, "2024-06-18", 140, 1.5)
        t = pa.transactions(self.cto)[0]
        self.assertAlmostEqual(t["quantite"], 0.014)
        self.assertAlmostEqual(t["prix"], 15000.0)

    def test_crypto_jamais_ajustee(self):
        DIVISIONS["BTC-EUR"] = [{"date": "2030-01-01", "ratio": 2.0, "libelle": "2:1"}]
        try:
            a = pa.enregistrer_instrument("BTC-EUR", "Bitcoin", devise="EUR", genre="CRYPTOCURRENCY")
            self.achat(a, "2024-01-02", 0.5, 40000)
            self.assertEqual(pa.transactions(self.cto)[0]["quantite"], 0.5)
        finally:
            del DIVISIONS["BTC-EUR"]

    def test_position_initiale(self):
        a = pa.enregistrer_instrument("NVX", "Societe N", devise="EUR", genre="EQUITY")
        pa.definir_position_initiale(self.cto, a, 3, "2024-01-02")
        p = [x for x in pa.positions_initiales(self.cto) if x["ticker"] == "NVX"][0]
        self.assertAlmostEqual(p["quantite"], 30.0)
        self.assertEqual(pa.pour_affichage([p])[0]["quantite"], 3.0)

    def test_historique_continu(self):
        """Courbe : cours corriges par Yahoo x quantites dans la meme unite -> pas de saut le jour du split."""
        a = pa.enregistrer_instrument("NVX", "Societe N", devise="EUR", genre="EQUITY")
        self.achat(a, "2024-06-03", 1, 1000)
        self.achat(a, "2024-06-11", 9, 0.0, note=pa.NOTE_DIVISION + " (split) : 9 titre(s) reçu(s)")
        serie = {"dates": ["2024-06-03", "2024-06-07", "2024-06-10", "2024-06-11", "2024-06-12"],
                 "prix": [100.0, 102.0, 101.0, 103.0, 104.0], "devise": "EUR"}     # deja divises par 10
        h = pa.historique_capital(fx_historique=None, historique=lambda t: serie)
        par_date = dict(zip(h["dates"], h["total"]))
        self.assertAlmostEqual(par_date["2024-06-03"], 1000.0)
        self.assertAlmostEqual(par_date["2024-06-07"], 1020.0)
        self.assertAlmostEqual(par_date["2024-06-11"], 1030.0)
        self.assertAlmostEqual(h["indice"][-1], 104.0)
        self.assertEqual(h["recalages"], [])


class TestMemeTitreDeuxEnveloppes(Base):
    def test_cours_du_jour_dans_chaque_enveloppe(self):
        """Titre detenu dans deux enveloppes : chacune le valorise au cours de CHAQUE jour (l'ancien
        curseur, partage et qui ne faisait qu'avancer, donnait au PEA le dernier cours lu pour le CTO)."""
        pea = pa.compte_par_code("PEA")["id"]
        a = pa.enregistrer_instrument("AAA", "Societe A", devise="EUR", genre="EQUITY")
        self.achat(a, "2026-01-07", 1, 13)                                     # CTO : achat tardif
        pa.ajouter_transaction(pea, a, {"type": "ACHAT", "date": "2026-01-02", "quantite": 1, "prix": 10, "devise": "EUR"})
        serie = {"dates": ["2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07"],
                 "prix": [10.0, 11.0, 12.0, 13.0], "devise": "EUR"}
        h = pa.historique_capital(fx_historique=None, historique=lambda t: serie)
        par_date = dict(zip(h["dates"], h["par_compte"]["PEA"]))
        self.assertAlmostEqual(par_date["2026-01-02"], 10.0)
        self.assertAlmostEqual(par_date["2026-01-05"], 11.0)
        self.assertAlmostEqual(dict(zip(h["dates"], h["total"]))["2026-01-07"], 26.0)


class TestRecalage(unittest.TestCase):
    def serie(self, valeurs):
        dates = ["2024-06-%02d" % j for j in range(3, 3 + len(valeurs))]
        return {"dates": dates, "prix": valeurs}

    def test_coherent_rien_a_faire(self):
        s = self.serie([10.0, 10.5, 11.0, 10.8])
        ops = [{"date": "2024-06-03", "quantite": 5, "prix_eur": 10.1}, {"date": "2024-06-05", "quantite": -5, "prix_eur": 10.9}]
        self.assertEqual(pa.recalages_cours(s, ops, lambda d: 1.0, "2024-06-30"), ([], []))

    def test_periode_close_dans_une_autre_unite(self):
        """Cours Yahoo x75 sur toute la detention (operation non publiee) : recales sur les executions."""
        s = self.serie([75.0, 82.0, 120.0, 90.0])
        ops = [{"date": "2024-06-03", "quantite": 10, "prix_eur": 1.0}, {"date": "2024-06-06", "quantite": -10, "prix_eur": 1.2}]
        segs, avert = pa.recalages_cours(s, ops, lambda d: 1.0, "2024-06-30")
        self.assertEqual(len(segs), 1)
        debut, fin, k = segs[0]
        self.assertEqual((debut, fin), ("2024-06-03", "2024-06-07"))
        self.assertAlmostEqual(k, 1 / 75.0, places=9)             # 75 / 1,0 et 90 / 1,2
        self.assertEqual(avert, [])

    def test_position_detenue_sans_retour_non_recalee(self):
        """Ecart sans changement d'unite visible (prix saisi en GBp au lieu de GBP ?) : signale, pas corrige."""
        s = self.serie([10.0, 10.2, 10.1, 10.3])
        ops = [{"date": "2024-06-03", "quantite": 10, "prix_eur": 1000.0}]
        segs, avert = pa.recalages_cours(s, ops, lambda d: 1.0, "2024-06-30")
        self.assertEqual(segs, [])
        self.assertEqual(len(avert), 1)
        self.assertIn("non recalée", avert[0])

    def test_retour_a_l_unite_reelle(self):
        """Detenue encore : la serie revient a la bonne unite par un saut repere -> recalage jusqu'a ce saut."""
        s = self.serie([50.0, 52.0, 51.0, 0.52, 0.53])
        ops = [{"date": "2024-06-03", "quantite": 10, "prix_eur": 0.5}]
        segs, _ = pa.recalages_cours(s, ops, lambda d: 1.0, "2024-06-30")
        self.assertEqual(len(segs), 1)
        self.assertEqual((segs[0][0], segs[0][1]), ("2024-06-03", "2024-06-06"))
        self.assertAlmostEqual(segs[0][2], 0.01)


if __name__ == "__main__":
    unittest.main()
