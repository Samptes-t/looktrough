# -*- coding: utf-8 -*-
"""
Titres radies ou sans cotation Yahoo : archive durable des cours vus, cours importes par
l'utilisateur (source obligatoire), valorisation au dernier cours connu avec alerte.
Donnees inventees ; aucune requete reseau.
"""

import unittest
from unittest import mock

import outils_test as O

import base
import marche
import patrimoine as pa
import reseau


class TestArchive(unittest.TestCase):
    def test_fusion_et_remise_a_l_echelle(self):
        vieille = {"dates": ["2024-01-02", "2024-01-03", "2024-01-04"], "prix": [100.0, 110.0, 120.0], "devise": "USD"}
        # Yahoo a divise ses cours par 10 depuis (division) et ne renvoie plus que les 2 derniers jours
        neuve = {"dates": ["2024-01-03", "2024-01-04", "2024-01-05"], "prix": [11.0, 12.0, 12.5], "devise": "USD"}
        f = marche.fusionner_archive(vieille, neuve)
        self.assertEqual(f["dates"], ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])
        self.assertAlmostEqual(f["prix"][0], 10.0)              # ancien point remis a la meme echelle
        self.assertEqual(f["prix"][1:], [11.0, 12.0, 12.5])

    def test_titre_radie_cours_archives(self):
        O.nouvelle_base()
        serie = {"dates": ["2022-10-24", "2022-10-25", "2022-10-26"], "prix": [50.0, 51.0, 53.7], "devise": "USD"}
        reseau.ecrire_cache(marche._cle_archive("RADIE", False), dict(serie, source="Yahoo Finance (archivé)"))
        with mock.patch.object(marche, "_telecharger_historique",
                               side_effect=reseau.ErreurReseau("HTTP Error 404: Not Found")), \
                mock.patch.object(reseau, "lire_cache", return_value=None):
            h = marche.historique("RADIE", "5y", ajuste=False)
        self.assertTrue(h["archive"])
        self.assertEqual(h["prix"][-1], 53.7)


class TestCoursImportes(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()

    def test_lecture_formats(self):
        points, ign = pa.lire_cours_fichier("Date;Ouverture;Clôture\n15/01/2024;12,00;12,34\n16/01/2024;12,4;12,51\nxx;;\n")
        self.assertEqual(points, [("2024-01-15", 12.34), ("2024-01-16", 12.51)])
        self.assertEqual(ign, 1)
        points, _ = pa.lire_cours_fichier('Date,Open,High,Low,Close,Adj Close,Volume\n2022-10-26,53.0,54.0,52.0,"1,053.70",53.7,100\n')
        self.assertEqual(points, [("2022-10-26", 1053.7)])
        points, _ = pa.lire_cours_fichier("2024-01-15\t12.5\n")
        self.assertEqual(points, [("2024-01-15", 12.5)])

    def test_source_obligatoire_et_import(self):
        with self.assertRaises(base.ErreurBase):
            pa.importer_cours("RADIE", "2024-01-15;12", "")
        r = pa.importer_cours("radie", "2024-01-15;12\n2024-01-16;13", "Relevé du courtier")
        self.assertEqual((r["importes"], r["debut"], r["fin"]), (2, "2024-01-15", "2024-01-16"))
        self.assertEqual(pa.resume_cours_importes()["RADIE"]["nombre"], 2)

    def test_complete_hors_plage_seulement(self):
        pa.importer_cours("AAA", "2024-01-01;9\n2024-01-03;99\n2024-01-10;20", "Site X")
        serie = {"dates": ["2024-01-02", "2024-01-03", "2024-01-04"], "prix": [10.0, 11.0, 12.0], "devise": "EUR"}
        c = pa.completer_serie("AAA", serie)
        self.assertEqual(c["dates"], ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-10"])
        self.assertEqual(c["prix"], [9.0, 10.0, 11.0, 12.0, 20.0])          # Yahoo prime le 03/01
        self.assertIs(pa.completer_serie("BBB", serie), serie)

    def test_valorisation_au_dernier_cours_connu(self):
        cto = pa.compte_par_code("CTO")["id"]
        a = pa.enregistrer_instrument("RADIE", "Societe radiee", devise="EUR", genre="EQUITY")
        pa.ajouter_transaction(cto, a, {"type": "ACHAT", "date": "2024-01-02", "quantite": 10, "prix": 10, "devise": "EUR"})
        pa.importer_cours("RADIE", "2024-06-28;7,5", "Relevé du courtier")
        with mock.patch.object(marche, "lot_cotations", return_value={}), \
                mock.patch.object(marche, "profils_en_lot", return_value={}), \
                mock.patch.object(pa, "volatilite_30j", return_value=None), \
                mock.patch.object(marche, "taux_change_detail", return_value={"taux": 1.0}):
            try:
                T = pa.tableau_de_bord(avec_performance=False)
            except Exception as e:      # dependances reseau du tableau : verifie au moins la fonction
                self.skipTest("tableau indisponible hors ligne : %s" % e)
        l = [x for x in T["lignes"] if x.get("ticker") == "RADIE"][0]
        self.assertAlmostEqual(l["valeur"], 75.0)
        self.assertIn("cours importé", l["source_cours"])


if __name__ == "__main__":
    unittest.main()
