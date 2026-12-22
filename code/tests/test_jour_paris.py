# -*- coding: utf-8 -*-
"""
Variation du jour : de minuit a 23 h 59, heure de Paris, toutes enveloppes (22/12/2026).

Origine : le PC montrait -8 EUR et le telephone +16 EUR au meme instant. Yahoo ne publiait pas
les clotures des 18 et 21/12 de dix ETF ; le repli du Worker prenait alors celle du 17/12.
Donnees synthetiques.
"""

import calendar
import time
import unittest
from unittest import mock

import outils_test as O

import marche
import patrimoine as pa


def T(texte):
    """« aaaa-mm-jj hh:mm » UTC -> epoch."""
    return calendar.timegm(time.strptime(texte, "%Y-%m-%d %H:%M"))


class TestJourneeDeParis(unittest.TestCase):
    def test_minuit_hiver_ete_et_changements_d_heure(self):
        for instant, minuit in (("2026-12-22 20:00", "2026-12-21 23:00"), ("2026-07-10 08:00", "2026-07-09 22:00"),
                                ("2026-12-21 23:30", "2026-12-21 23:00"), ("2026-12-21 22:59", "2026-12-20 23:00"),
                                ("2026-03-29 12:00", "2026-03-28 23:00"),      # passage a l'heure d'ete
                                ("2026-10-25 12:00", "2026-10-24 22:00")):     # retour a l'heure d'hiver
            self.assertEqual(marche.minuit_paris(T(instant)), T(minuit), instant)

    def test_place_fermee_compte_jusqu_a_minuit_puis_plus(self):
        paris, new_york = T("2026-12-22 16:35"), T("2026-12-22 21:00")
        self.assertTrue(marche.seance_du_jour(paris, T("2026-12-22 22:59")))       # 23 h 59 a Paris : compte encore
        self.assertTrue(marche.seance_du_jour(new_york, T("2026-12-22 22:59")))
        self.assertFalse(marche.seance_du_jour(paris, T("2026-12-22 23:00")))      # minuit : nouvelle journee
        # Il n'est que 18 h a New York : la seance est pourtant celle de la veille a Paris
        self.assertFalse(marche.seance_du_jour(new_york, T("2026-12-22 23:00")))

    def test_cours_a_minuit_jamais_posterieur(self):
        minuit = T("2026-12-21 23:00")
        barres = {"barres": [[minuit - 300, 98.0], [minuit, 100.0], [minuit + 300, 105.0], [minuit + 3600, 110.0]]}
        with mock.patch.object(marche, "_barres", lambda *a: barres), \
                mock.patch.object(marche.reseau, "lire_cache", lambda *a: None), \
                mock.patch.object(marche.reseau, "ecrire_cache", lambda *a: None):
            self.assertEqual(marche.cours_a_minuit("BTC-EUR", minuit + 7200), 100.0)


class TestCalculJour(unittest.TestCase):
    def test_cours_et_change(self):
        # 10 titres : 100 -> 102 $, le dollar 0,90 -> 0,91
        j = pa.calcul_jour(10, 102.0, 0.91, 100.0, 0.90)
        self.assertAlmostEqual(j["euros"], 10 * 102 * 0.91 - 10 * 100 * 0.90)
        self.assertAlmostEqual(j["change"], 10 * 100 * 0.01)
        self.assertAlmostEqual(j["base"], 900.0)

    def test_achat_du_jour(self):
        # 10 titres a minuit (100), 5 achetes a 104 + 1 de frais, cours 103
        j = pa.calcul_jour(15, 103.0, 1.0, 100.0, 1.0, [{"dq": 5, "paye": 521.0}])
        self.assertAlmostEqual(j["euros"], 10 * 3 + 5 * (103 - 104) - 1)
        self.assertAlmostEqual(j["base"], 1521.0)

    def test_vente_totale_et_dividende(self):
        j = pa.calcul_jour(0.0, None, 1.0, 100.0, 1.0, [{"dq": -10, "paye": -1050.0}, {"dq": 0, "paye": -7.0}])
        self.assertAlmostEqual(j["euros"], 57.0)
        self.assertAlmostEqual(j["base"], 1000.0)

    def test_premier_achat_aujourd_hui_sans_cours_de_minuit(self):
        self.assertAlmostEqual(pa.calcul_jour(2, 51.0, 1.0, None, None, [{"dq": 2, "paye": 100.0}])["euros"], 2.0)

    def test_donnee_manquante_reste_inconnue(self):
        self.assertIsNone(pa.calcul_jour(2, 51.0, 1.0, None, 1.0))
        self.assertIsNone(pa.calcul_jour(2, 51.0, 1.0, 50.0, 1.0, [{"dq": 1, "paye": None}]))


def _cot(ticker, prix, pct, seance=True, devise="EUR", genre="EQUITY", **plus):
    return dict({"ticker": ticker, "nom": ticker, "prix": prix, "devise": devise, "place": "Test", "type": genre,
                 "variation_jour_pct": pct, "seance_du_jour": seance, "devise_comptes": devise,
                 "per": None, "bpa": None, "capitalisation": 1e9}, **plus)


class TestTableauDuJour(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()
        self.jour = marche.jour_paris()
        self.cto, self.pea = pa.compte_par_code("CTO")["id"], pa.compte_par_code("PEA")["id"]

    def titre(self, t, devise="EUR", genre="EQUITY"):
        return pa.enregistrer_instrument(t, t, devise=devise, genre=genre)

    def tx(self, compte, iid, genre, q, prix, date="2026-01-05", **plus):
        pa.ajouter_transaction(compte, iid, dict({"type": genre, "date": date, "quantite": q, "prix": prix, "devise": "EUR"}, **plus))

    def tableau(self, cotations, changes=None):
        return pa.tableau_de_bord(fx_historique=None, historique=lambda t: {},
                                  infos={"cotations": cotations, "profils": {}, "changes": changes or {}})

    def test_toutes_enveloppes_pea_ferme_compris(self):
        self.tx(self.pea, self.titre("PAR"), "ACHAT", 10, 90)
        self.tx(self.cto, self.titre("USA", "USD"), "ACHAT", 1, 90, devise="USD", taux_change=0.9)
        R = self.tableau({"PAR": _cot("PAR", 98.0, -2.0, etat_marche="POSTPOST"),
                          "USA": _cot("USA", 105.0, 5.0, devise="USD")},
                         {"USD": {"taux": 0.91, "taux_minuit": 0.90}})
        pea = next(e for e in R["enveloppes"] if e["code"] == "PEA")["variation_jour"]["euros"]
        self.assertAlmostEqual(pea, -20.0)
        self.assertAlmostEqual(R["variation_jour"]["euros"], -20.0 + 105 * 0.91 - 100 * 0.90)
        self.assertAlmostEqual(R["variation_jour"]["change"], 1.0)

    def test_place_pas_encore_ouverte_seul_le_change_bouge(self):
        self.tx(self.cto, self.titre("USA", "USD"), "ACHAT", 1, 90, devise="USD", taux_change=0.9)
        R = self.tableau({"USA": _cot("USA", 105.0, 5.0, False, devise="USD")}, {"USD": {"taux": 0.91, "taux_minuit": 0.90}})
        self.assertAlmostEqual(R["variation_jour"]["euros"], 105 * 0.01)

    def test_achat_du_jour_ne_compte_que_depuis_son_prix(self):
        i = self.titre("PAR")
        self.tx(self.pea, i, "ACHAT", 10, 90)
        self.tx(self.pea, i, "ACHAT", 10, 108, date=self.jour, heure="10:00")
        R = self.tableau({"PAR": _cot("PAR", 110.0, 10.0)})
        self.assertAlmostEqual(R["variation_jour"]["euros"], 10 * 10 + 10 * 2)      # et non 200
        self.assertAlmostEqual(R["variation_jour"]["pct"], 120 / (1000 + 1080) * 100)
        self.assertEqual(R["jour"]["mouvements"][0]["dq"], 10)

    def test_titre_entierement_vendu_aujourd_hui(self):
        a, b = self.titre("GARDE"), self.titre("VENDU")
        self.tx(self.pea, a, "ACHAT", 1, 90)
        self.tx(self.pea, b, "ACHAT", 10, 90)
        self.tx(self.pea, b, "VENTE", 10, 104, date=self.jour)
        R = self.tableau({"GARDE": _cot("GARDE", 100.0, 0.0), "VENDU": _cot("VENDU", 105.0, 5.0)})
        self.assertAlmostEqual(R["variation_jour"]["euros"], 40.0)                  # 104 - 100 : pas la suite de la seance
        self.assertAlmostEqual(R["valeur_totale"], 100.0)
        self.assertEqual([v["ticker"] for v in R["jour"]["soldees"]], ["VENDU"])

    def test_division_du_jour_neutre(self):
        i = self.titre("SPLIT")
        self.tx(self.pea, i, "ACHAT", 10, 90)
        self.tx(self.pea, i, "ACHAT", 10, 0, date=self.jour, note=pa.NOTE_DIVISION + " 2 pour 1")
        R = self.tableau({"SPLIT": _cot("SPLIT", 51.0, 2.0)})       # cloture de la veille divisee par la source : 50
        self.assertAlmostEqual(R["variation_jour"]["euros"], 20.0)

    def test_crypto_au_cours_de_minuit(self):
        crypto = pa.compte_par_code("CRYPTO")["id"]
        self.tx(crypto, self.titre("BTC-EUR", genre="CRYPTOCURRENCY"), "ACHAT", 1, 90)
        R = self.tableau({"BTC-EUR": _cot("BTC-EUR", 110.0, 10.0, genre="CRYPTOCURRENCY", prix_minuit=104.0)})
        self.assertAlmostEqual(R["variation_jour"]["euros"], 6.0)
        self.assertAlmostEqual(R["lignes"][0]["variation_jour_pct"], (110 / 104 - 1) * 100)


class TestTrousDeLaSource(unittest.TestCase):
    """Barre quotidienne presente mais cloture nulle (18 et 21/12/2026)."""
    J = [T("2026-12-%s 08:00" % j) for j in ("16", "17", "18", "21", "22")]

    def combler(self, serie, bruts=None, ticker="ETF.PA", veille=(103.0, T("2026-12-22 16:35"))):
        barres = {"barres": [[T("2026-12-18 17:00"), 101.5], [T("2026-12-21 17:00"), 102.9], [T("2026-12-22 17:00"), 104.0]]}
        with mock.patch.object(marche, "_barres", lambda *a: barres), \
                mock.patch.object(marche, "cloture_precedente", lambda t: veille):
            return marche._combler_trous(ticker, self.J, serie, bruts or serie)

    def test_cloture_officielle_puis_dernier_cours(self):
        serie, combles = self.combler([99.0, 100.0, None, None, 104.0])
        self.assertEqual(serie, [99.0, 100.0, 101.5, 103.0, 104.0])
        self.assertEqual(set(combles), {"2026-12-18", "2026-12-21"})
        self.assertIn("officielle", combles["2026-12-21"])

    def test_dividende_entre_les_deux_laisse_le_trou(self):
        serie, combles = self.combler([49.0, 50.0, None, None, 104.0], [98.0, 100.0, None, None, 104.0])
        self.assertEqual((serie[2], serie[3], combles), (None, None, {}))

    def test_facteur_d_ajustement_applique(self):
        serie, _ = self.combler([49.5, 50.0, None, None, 52.0], [99.0, 100.0, None, None, 104.0])
        self.assertAlmostEqual(serie[3], 51.5)

    def test_change_jamais_comble(self):
        self.assertEqual(self.combler([1.0, 1.0, None, None, 1.0], ticker="USDEUR=X")[1], {})


class TestReglesDuTelephone(unittest.TestCase):
    """Le Worker et le telephone ne doivent pas revenir aux regles fausses (verifies en vrai dans le navigateur)."""
    def lire(self, *chemin):
        import os
        with open(os.path.join(O.CODE, "mobile", *chemin), encoding="utf-8") as f:
            return f.read()

    def test_repli_du_worker_sur_une_seule_seance(self):
        w = self.lire("worker.js")
        self.assertNotIn("range=5d&interval=1d", w)
        self.assertIn("m.range === '1d'", w)

    def test_positions_avant_watchlist_et_sans_plafond(self):
        m = self.lire("public", "mobile.js")
        self.assertNotIn(".slice(0, 40)", m)
        self.assertIn("parPaquets(liste, 40)", m)


class TestAliasDollar(unittest.TestCase):
    def test_eur_x_est_usdeur_x(self):
        ancien, ancienne_url = marche.reseau.telecharger_json, marche.reseau.url_yahoo
        marche.reseau.url_yahoo = lambda u, p: u
        marche.reseau.telecharger_json = lambda u: {"quoteResponse": {"result": [
            {"symbol": "EUR=X", "regularMarketPrice": 0.93}, {"symbol": "ALIAS.PA", "regularMarketPrice": 5.0}]}}
        try:
            c = marche.lot_cotations(["USDEUR=X", "ALIAS.PA"], fraicheur=1)
        finally:
            marche.reseau.telecharger_json, marche.reseau.url_yahoo = ancien, ancienne_url
        self.assertEqual(sorted(c), ["ALIAS.PA", "USDEUR=X"])


if __name__ == "__main__":
    unittest.main()
