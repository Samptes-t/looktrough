# -*- coding: utf-8 -*-
"""
Fiabilite des donnees de marche (controles.py) : pics isoles, change aberrant,
cotation invraisemblable confirmee ou ecartee, enveloppe hors normes, journal,
source muette (derniere serie connue), trou dans la courbe du capital.
Donnees fictives, sans reseau.
"""

import time
import unittest
from unittest import mock

import outils_test as O  # noqa: F401

import controles
import marche
import patrimoine as pa
import reseau


class Base(unittest.TestCase):
    def setUp(self):
        controles.vider()


class TestPics(Base):
    def test_point_isole_retire_et_consigne(self):
        s = {"dates": ["j1", "j2", "j3", "j4"], "prix": [100.0, 100.5, 160.0, 101.0], "devise": "USD"}
        s = dict(s, dates=s["dates"] + ["j5"], prix=s["prix"] + [101.5])
        r = controles.retirer_pics(s, "AAA", "cours horaires")
        self.assertEqual(r["prix"], [100.0, 100.5, 101.0, 101.5])
        self.assertEqual(r["dates"], ["j1", "j2", "j4", "j5"])
        j = controles.journal()
        self.assertEqual(j[0]["genre"], "pic")
        self.assertEqual(j[0]["sujet"], "AAA")

    def test_vrai_mouvement_garde(self):
        # Hausse de 35 % confirmee par le point suivant (cas reel NVDA, 23/11/2026) : rien n'est retire
        s = {"dates": ["a", "b", "c", "d"], "prix": [125.8, 170.0, 165.2, 152.5]}
        self.assertEqual(controles.retirer_pics(s, "NVDA", "x")["prix"], s["prix"])
        # Aller-retour reel de 7 % puis 10 % (UEC, 25/11/2026) : sous le seuil, garde
        s = {"dates": ["a", "b", "c"], "prix": [5.58, 5.18, 5.69]}
        self.assertEqual(controles.retirer_pics(s, "UEC", "x")["prix"], s["prix"])
        self.assertEqual(controles.journal(), [])

    def test_seuils_par_nature(self):
        s = {"dates": ["a", "b", "c"], "prix": [0.86, 0.90, 0.861]}       # +4,6 % sur un change : pic
        self.assertEqual(controles.retirer_pics(s, "USDEUR=X", "x")["prix"], [0.86, 0.861])
        s = {"dates": ["a", "b", "c"], "prix": [100.0, 120.0, 101.0]}     # +20 % en crypto : sous 25 %
        self.assertEqual(len(controles.retirer_pics(s, "BTC-EUR", "x")["prix"]), 3)


class TestChange(Base):
    def test_taux_plausible_garde(self):
        self.assertEqual(controles.dernier_taux_plausible("USDEUR=X", [0.85, 0.86, 0.855, 0.858, 0.857]),
                         (0.857, False))

    def test_taux_inverse_ecarte(self):
        # EURUSD lu a la place d'USDEUR : toutes les lignes en dollars gonfleraient de 37 %
        taux, ecarte = controles.dernier_taux_plausible("USDEUR=X", [0.85, 0.86, 0.855, 0.858, 1.17])
        self.assertTrue(ecarte)
        self.assertAlmostEqual(taux, 0.858)
        self.assertEqual(controles.journal()[0]["genre"], "change")

    def test_taux_change_detail_n_utilise_pas_un_taux_aberrant(self):
        h = {"dates": ["1", "2", "3", "4", "5"], "prix": [0.85, 0.86, 0.855, 0.858, 1.17], "devise": "EUR"}
        with mock.patch.object(reseau, "lire_cache", return_value=None), \
                mock.patch.object(marche, "historique", return_value=h):
            r = marche.taux_change_detail("USD", "EUR")
        self.assertAlmostEqual(r["taux"], 0.858)
        self.assertTrue(r["perime"])
        self.assertTrue(r["ecarte"])


class TestCotation(Base):
    Q = {"prix": 125.0, "cloture_veille": 100.0, "variation_jour": 25.0, "variation_jour_pct": 25.0,
         "plus_haut_52s": 130.0, "plus_bas_52s": 60.0}

    def test_cotation_normale_inchangee(self):
        q = dict(self.Q, prix=101.0, variation_jour_pct=1.0)
        self.assertEqual(controles.controler_cotation("AAA", q), (q, None))

    def test_mouvement_reel_confirme(self):
        intra = lambda t: {"prix": [110.0, 124.6]}
        quot = lambda t: {"prix": [99.0, 100.0, 125.0]}
        q, alerte = controles.controler_cotation("AAA", dict(self.Q), None, intra, quot)
        self.assertIsNone(alerte)
        self.assertEqual(q["cours_controle"], "confirmé")
        self.assertAlmostEqual(q["variation_jour_pct"], 25.0)

    def test_cotation_aberrante_ecartee(self):
        # La cotation annonce +25 %, les barres horaires et les clotures disent 100,5
        intra = lambda t: {"prix": [100.2, 100.5]}
        quot = lambda t: {"prix": [99.0, 100.0, 100.5]}
        q, alerte = controles.controler_cotation("AAA", dict(self.Q), None, intra, quot)
        self.assertAlmostEqual(q["prix"], 100.5)
        self.assertIsNone(q["variation_jour_pct"])
        self.assertEqual(q["prix_ecarte"], 125.0)
        self.assertIn("écartée", alerte)
        self.assertEqual(controles.journal()[0]["genre"], "cotation")

    def test_sans_seconde_lecture_variation_nd(self):
        def panne(t):
            raise reseau.ErreurReseau("muet")
        q, alerte = controles.controler_cotation("AAA", dict(self.Q), None, panne, panne)
        self.assertEqual(q["prix"], 125.0)
        self.assertIsNone(q["variation_jour_pct"])
        self.assertEqual(q["cours_controle"], "à vérifier")
        self.assertIn("non confirmé", alerte)

    def test_echelle_fausse_detectee_par_52_semaines(self):
        q = dict(self.Q, prix=12500.0, cloture_veille=12400.0, variation_jour_pct=0.8)
        self.assertIn("plus haut", controles.motif_suspect("AAA", q))

    def test_crypto_seuil_plus_large(self):
        q = dict(self.Q, variation_jour_pct=30.0, plus_haut_52s=None, plus_bas_52s=None)
        self.assertIsNone(controles.motif_suspect("BTC-EUR", q))
        self.assertIsNotNone(controles.motif_suspect("AAA", q))


class TestEnveloppe(Base):
    def test_variation_hors_normes_expliquee(self):
        lignes = [{"ticker": "AAA", "variation_jour_pct": 80.0, "variation_jour_eur": 400.0},
                  {"ticker": "BBB", "variation_jour_pct": 1.0, "variation_jour_eur": 10.0}]
        a = controles.expliquer_enveloppe("CTO", {"pct": 25.0}, lignes)
        self.assertIn("AAA +80,0".replace(",", "."), a)
        self.assertIsNone(controles.expliquer_enveloppe("CTO", {"pct": 3.0}, lignes))
        self.assertIsNone(controles.expliquer_enveloppe("CRYPTO", {"pct": 25.0}, lignes, crypto=True))


class TestJournal(Base):
    def test_meme_anomalie_regroupee(self):
        for _ in range(3):
            controles.signaler("source", "AAA", "muet")
        j = controles.journal()
        self.assertEqual(len(j), 1)
        self.assertEqual(j[0]["fois"], 3)


class TestSourceMuette(Base):
    def test_derniere_serie_connue_signalee_perimee(self):
        ancien = {"dates": ["2026-12-01", "2026-12-02"], "prix": [10.0, 11.0], "devise": "EUR"}

        def panne(*a, **k):
            raise reseau.ErreurReseau("HTTP 429")
        with mock.patch.object(reseau, "lire_cache", return_value=None), \
                mock.patch.object(reseau, "lire_cache_perime", return_value=(ancien, time.time() - 7200)), \
                mock.patch.object(marche, "_telecharger_historique", side_effect=panne):
            h = marche.historique("IWDA.AS", "10y")
        self.assertEqual(h["prix"], [10.0, 11.0])
        self.assertTrue(h["perime"])
        self.assertEqual(controles.journal()[0]["genre"], "source")


class TestTrouDansLaCourbe(unittest.TestCase):
    def test_indice_saute_le_trou_sans_compter_l_apport_comme_gain(self):
        # 100 investis, valeur inconnue le jour 2 (apport de 50 ce jour-la), 160 le jour 3
        total = [100.0, None, 160.0]
        apports = [100.0, 150.0, 150.0]
        i = pa.indice_performance(total, apports)
        # (160 - 50) / 100 = +10 %, et non +60 %
        self.assertAlmostEqual(i[2], 110.0)


if __name__ == "__main__":
    unittest.main()
