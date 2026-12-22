# -*- coding: utf-8 -*-
"""Controle des cours par une seconde source (EODHD). Aucun appel reseau : sources simulees."""

import json
import os
import unittest

import outils_test as O  # noqa: F401  (dossier de donnees temporaire)

import chemins
import controle_cours as C
import reseau


class TestSymboles(unittest.TestCase):
    def test_places(self):
        self.assertEqual(C.symbole_eodhd("MC.PA"), "MC.PA")
        self.assertEqual(C.symbole_eodhd("EOAN.DE"), "EOAN.XETRA")
        self.assertEqual(C.symbole_eodhd("SWRD.L"), "SWRD.LSE")
        self.assertEqual(C.symbole_eodhd("NVDA"), "NVDA.US")
        self.assertEqual(C.symbole_eodhd("BRK-B"), "BRK.B.US")
        self.assertEqual(C.symbole_eodhd("BTC-EUR", "CRYPTOCURRENCY"), "BTC-EUR.CC")
        self.assertIsNone(C.symbole_eodhd("LU3176111881"))
        self.assertIsNone(C.symbole_eodhd("X.ZZ"))


class TestComparer(unittest.TestCase):
    def test_derniere_seance_commune(self):
        d, y, e, ecart, note = C.comparer({"2026-11-16": 10.0, "2026-11-17": 10.1}, {"2026-11-16": 10.0, "2026-11-17": 10.0})
        self.assertEqual(d, "2026-11-17")
        self.assertAlmostEqual(ecart, 1.0)
        self.assertIsNone(note)

    def test_pence_et_livres(self):
        _, _, e, ecart, note = C.comparer({"2026-11-17": 7550.0}, {"2026-11-17": 75.5})
        self.assertAlmostEqual(e, 7550.0)
        self.assertAlmostEqual(ecart, 0.0)
        self.assertIn("pence", note)

    def test_sans_seance_commune(self):
        self.assertIsNone(C.comparer({"2026-11-17": 1.0}, {"2026-11-16": 1.0}))


class TestControler(unittest.TestCase):
    def setUp(self):
        reseau.vider_cache(tout=True)
        if os.path.exists(chemins.FICHIER_CLES):
            os.remove(chemins.FICHIER_CLES)

    def test_cle_hors_base_et_masquee(self):
        C.enregistrer_cle("abc123.def456")
        with open(chemins.FICHIER_CLES, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["eodhd"], "abc123.def456")
        self.assertTrue([s for s in C.etat()["sources"] if s["id"] == "eodhd"][0]["cle_enregistree"])
        self.assertNotIn("abc123.def456", json.dumps(C.etat()))
        with self.assertRaises(ValueError):
            C.enregistrer_cle("pas une clé !")
        C.enregistrer_cle("")
        self.assertIsNone(C.lire_cle())

    def test_plus_grosses_lignes_d_abord_et_quota(self):
        appels = []

        def eodhd(sym, depuis):
            appels.append(sym)
            return {"2026-11-17": 100.0}
        lignes = [{"ticker": "A.PA", "valeur": 10.0}, {"ticker": "B.PA", "valeur": 50.0},
                  {"ticker": "C.PA", "valeur": 5.0}, {"ticker": "ESPECES:CTO", "est_especes": True}]
        r = C.controler(lignes, cle="x" * 8, plafond=2, lire_eodhd=eodhd,
                        lire_yahoo=lambda t: {"2026-11-17": 100.0 if t != "A.PA" else 101.0})
        self.assertEqual(appels, ["B.PA", "A.PA"])
        statuts = {l["ticker"]: l["statut"] for l in r["lignes"]}
        self.assertEqual(statuts, {"B.PA": "ok", "A.PA": "ecart", "C.PA": "quota"})
        # Deuxieme passage : les resultats en cache ne coutent aucun appel
        C.controler(lignes[:2], cle="x" * 8, plafond=2, lire_eodhd=eodhd, lire_yahoo=lambda t: {"2026-11-17": 100.0})
        self.assertEqual(len(appels), 2)

    def test_quota_eodhd(self):
        def eodhd(sym, depuis):
            raise reseau.ErreurReseau("https://eodhd.com/api/eod/X -> HTTP Error 402: Payment Required")
        r = C.controler([{"ticker": "A.PA", "valeur": 1.0}, {"ticker": "B.PA", "valeur": 0.5}], cle="x" * 8,
                        lire_eodhd=eodhd, lire_yahoo=lambda t: {})
        self.assertEqual([l["statut"] for l in r["lignes"]], ["quota", "quota"])


if __name__ == "__main__":
    unittest.main()
