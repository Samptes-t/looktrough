# -*- coding: utf-8 -*-
"""Logos des societes (logos.py) : cache disque, absence retenue, hors ligne, tickers refuses. Sans reseau."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import outils_test as O  # noqa: F401

import chemins
import logos
import reseau

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50


class TestLogos(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        self.p = mock.patch.object(chemins, "DOSSIER_CACHE", self.dossier)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.dossier, ignore_errors=True)

    def test_telecharge_une_fois(self):
        appels = []
        def tel(url):
            appels.append(url)
            return PNG
        self.assertEqual(logos.logo("MC.PA", tel), PNG)
        self.assertEqual(logos.logo("MC.PA", lambda u: self.fail("reseau")), PNG)
        self.assertEqual(appels, ["https://assets.parqet.com/logos/symbol/MC.PA?format=png"])

    def test_isin_en_premier_puis_repli(self):
        vus = []
        def tel(url):
            vus.append(url)
            if "parqet" in url:
                raise reseau.ErreurReseau("x -> HTTP Error 404: Not Found")
            return PNG
        self.assertEqual(logos.logo("TTE.PA", tel, isin="FR0000120271"), PNG)
        self.assertEqual(vus, ["https://assets.parqet.com/logos/isin/FR0000120271?format=png",
                               "https://assets.parqet.com/logos/symbol/TTE.PA?format=png",
                               "https://financialmodelingprep.com/image-stock/TTE.PA.png"])

    def test_absent_retenu(self):
        def tel(url):
            raise reseau.ErreurReseau("x -> HTTP Error 404: Not Found")
        self.assertIsNone(logos.logo("ZZZZ", tel))
        self.assertIsNone(logos.logo("ZZZZ", lambda u: self.fail("reseau")))

    def test_hors_ligne_ne_conclut_pas(self):
        def tel(url):
            raise reseau.ErreurReseau("x -> getaddrinfo failed")
        self.assertIsNone(logos.logo("AAPL", tel))
        self.assertEqual(logos.logo("AAPL", lambda u: PNG), PNG)      # retente plus tard

    def test_crypto_par_coingecko_seulement(self):
        """BTC-EUR : le bitcoin (rang 1), jamais la societe au ticker BTC de Parqet ou FMP."""
        vus = []
        def lire_json(url):
            vus.append(url)
            return {"coins": [
                {"symbol": "BTCP", "market_cap_rank": 1179, "large": "https://img/btcp.png"},
                {"symbol": "BTC", "market_cap_rank": 404, "large": "https://img/ebtc.png"},
                {"symbol": "BTC", "market_cap_rank": 1, "large": "https://img/bitcoin.png"},
                {"symbol": "BTC", "market_cap_rank": None, "large": "https://img/inconnu.png"}]}
        telecharges = []
        def tel(url):
            telecharges.append(url)
            return PNG
        self.assertEqual(logos.logo("BTC-EUR", tel, lire_json=lire_json), PNG)
        self.assertEqual(telecharges, ["https://img/bitcoin.png"])
        self.assertTrue(vus[0].endswith("query=BTC"))
        self.assertFalse(any("parqet" in u or "financialmodelingprep" in u for u in telecharges))

    def test_crypto_inconnue_reste_un_monogramme(self):
        self.assertIsNone(logos.logo("ZZZ-EUR", lambda u: self.fail("pas d'image approchante"),
                                     lire_json=lambda u: {"coins": [{"symbol": "ZZZX", "market_cap_rank": 5, "large": "x"}]}))
        # reponse inattendue : pas d'absence retenue, on reessaiera
        self.assertIsNone(logos.logo("YYY-EUR", lambda u: PNG, lire_json=lambda u: {"coins": "?"}))
        self.assertEqual(logos.logo("YYY-EUR", lambda u: PNG, lire_json=lambda u: {"coins": [
            {"symbol": "YYY", "market_cap_rank": 3, "large": "https://img/y.png"}]}), PNG)

    def test_courtiers(self):
        self.assertEqual(logos.cle_courtier("Trade Republic"), "trade_republic")
        self.assertEqual(logos.cle_courtier("trade_republic"), "trade_republic")    # source d'import
        self.assertEqual(logos.cle_courtier("Mon PEA chez Boursorama"), "boursobank")
        for rien in ("", None, "saisie", "excel", "Banque inconnue"):
            self.assertIsNone(logos.cle_courtier(rien))
        self.assertEqual(logos.nom_courtier("boursobank"), "BoursoBank")
        vus = []
        def lire_json(url):
            vus.append(url)
            return {"results": [{"artworkUrl512": "https://is1.mzstatic.com/x/AppIcon.png/512x512bb.jpg"}]}
        telecharges = []
        self.assertEqual(logos.logo_courtier("trade_republic", lambda u: telecharges.append(u) or PNG, lire_json), PNG)
        self.assertIn("id=1410703839", vus[0])
        self.assertEqual(telecharges, ["https://is1.mzstatic.com/x/AppIcon.png/128x128bb.png"])
        self.assertIsNone(logos.logo_courtier("inconnu", lambda u: self.fail("reseau")))

    def test_refus(self):
        for t in ("", "^GSPC", "../etc/passwd", "a b"):
            self.assertIsNone(logos.logo(t, lambda u: self.fail("reseau")))
        self.assertIsNone(logos.logo("XX", lambda u: b"<html>pas une image"))

    def test_fichier_reste_dans_le_cache(self):
        logos.logo("BRK-B", lambda u: PNG)
        self.assertTrue(os.path.exists(os.path.join(self.dossier, logos.SOUS_DOSSIER, "BRK-B.img")))


if __name__ == "__main__":
    unittest.main()
