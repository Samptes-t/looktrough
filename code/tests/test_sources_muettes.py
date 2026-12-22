# -*- coding: utf-8 -*-
"""
Source muette (coupure reseau, PC sorti de veille, jeton Yahoo perime) :
la page Entreprises garde la derniere donnee connue, signalee, et une reponse
vide n'est jamais mise en cache comme si elle etait vraie.
Constat de decembre 2026 : chiffres cles et comparaisons disparus des jours
durant apres une coupure (fiche vide gardee 3 jours). Sans reseau.
"""

import unittest
from unittest import mock

import outils_test as O  # noqa: F401

import controles
import entreprises
import marche
import reseau


def _coupure(*a, **k):
    raise reseau.ErreurReseau("https://query2.finance.yahoo.com -> <urlopen error [Errno 11001] getaddrinfo failed>")


REPONSE_PROFIL = {"quoteSummary": {"result": [{
    "price": {"longName": "Societe Essai", "currency": "EUR", "quoteType": "EQUITY"},
    "summaryProfile": {"sector": "Technology"},
    "financialData": {"grossMargins": {"raw": 0.5}, "totalRevenue": {"raw": 1000.0}},
}]}}


class Base(unittest.TestCase):
    def setUp(self):
        controles.vider()
        reseau.vider_cache(tout=True)
        self.p = mock.patch.object(reseau, "crumb_yahoo", return_value="jeton")
        self.p.start()

    def tearDown(self):
        self.p.stop()


class TestProfil(Base):
    def test_coupure_sans_fiche_connue_pas_mise_en_cache(self):
        with mock.patch.object(reseau, "telecharger_json", side_effect=_coupure):
            f = marche.profil("ESSAI.PA")
        self.assertTrue(f["indisponible"])
        self.assertIsNone(reseau.lire_cache("profil:ESSAI.PA", reseau.TTL_LONG))
        # La connexion revient : la vraie fiche est lue (pas de fiche vide gardee 3 jours)
        reseau.vider_cache(tout=True)
        with mock.patch.object(reseau, "telecharger_json", return_value=REPONSE_PROFIL):
            f = marche.profil("ESSAI.PA")
        self.assertEqual(f["marge_brute"], 0.5)
        self.assertNotIn("indisponible", f)

    def test_coupure_garde_la_derniere_fiche(self):
        with mock.patch.object(reseau, "telecharger_json", return_value=REPONSE_PROFIL):
            marche.profil("ESSAI.PA")
        with mock.patch.object(reseau, "lire_cache", return_value=None), \
                mock.patch.object(reseau, "telecharger_json", side_effect=_coupure):
            f = marche.profil("ESSAI.PA")
        self.assertTrue(f["perime"])
        self.assertEqual(f["marge_brute"], 0.5)
        self.assertEqual(controles.journal()[0]["genre"], "source")

    def test_jeton_refuse_renegocie_une_fois(self):
        refus = reseau.ErreurReseau("https://query2.finance.yahoo.com/v10/finance/quoteSummary/X -> HTTP Error 401: Unauthorized")
        appels = []

        def repondre(*a, **k):
            appels.append(1)
            if len(appels) == 1:
                raise refus
            return REPONSE_PROFIL
        with mock.patch.object(reseau, "telecharger_json", side_effect=repondre), \
                mock.patch.object(reseau, "oublier_crumb") as oubli:
            f = marche.profil("ESSAI.PA")
        self.assertEqual(len(appels), 2)
        oubli.assert_called_once()
        self.assertEqual(f["marge_brute"], 0.5)


class TestEtats(Base):
    def test_reponse_vide_jamais_gardee(self):
        with mock.patch.object(reseau, "telecharger_json", return_value={"timeseries": {"result": [{"meta": {}, "timestamp": []}]}}):
            with self.assertRaises(reseau.ErreurReseau):
                entreprises._brut_yahoo("ESSAI.PA")
        self.assertIsNone(reseau.lire_cache("yahoo:etats2:ESSAI.PA", entreprises.TTL_ETATS))

    def test_coupure_garde_les_derniers_etats(self):
        bon = {"timeseries": {"result": [{"meta": {"type": ["annualTotalRevenue"]}, "timestamp": [1],
                                          "annualTotalRevenue": [{"asOfDate": "2025-12-31", "reportedValue": {"raw": 10.0}}]}]}}
        with mock.patch.object(reseau, "telecharger_json", return_value=bon):
            entreprises._brut_yahoo("ESSAI.PA")
        with mock.patch.object(reseau, "lire_cache", return_value=None), \
                mock.patch.object(reseau, "telecharger_json", side_effect=_coupure):
            self.assertEqual(entreprises._brut_yahoo("ESSAI.PA"), bon)

    def test_cours_coupure_derniere_serie(self):
        serie = {"chart": {"result": [{"meta": {"currency": "EUR"}, "timestamp": [1, 2],
                                        "indicators": {"quote": [{"close": [10.0, 11.0]}]}}]}}
        with mock.patch.object(reseau, "telecharger_json", return_value=serie):
            entreprises.cours("ESSAI.PA", "1A")
        with mock.patch.object(reseau, "lire_cache", return_value=None), \
                mock.patch.object(reseau, "telecharger_json", side_effect=_coupure):
            c = entreprises.cours("ESSAI.PA", "1A")
        self.assertTrue(c["perime"])
        self.assertEqual(c["prix"], [10.0, 11.0])


if __name__ == "__main__":
    unittest.main()
