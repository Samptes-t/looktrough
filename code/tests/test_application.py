# -*- coding: utf-8 -*-
"""
Mode logiciel (fenetre dediee, instance unique, arret a la fermeture) et
actualisation automatique des cours (cotations de moins de 12 s).

    python -X utf8 -m unittest discover -s code/tests -v
"""

import json
import os
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

import outils_test as O

import chemins
import fenetre
import marche
import patrimoine as pa
import serveur


class TestCoursFrais(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()

    def test_fraicheur_transmise_aux_cotations(self):
        cid = pa.compte_par_code("CTO")["id"]
        a = pa.enregistrer_instrument("AAA", "Societe A", devise="EUR", genre="EQUITY")
        pa.ajouter_transaction(cid, a, {"type": "ACHAT", "date": "2026-01-05", "quantite": 1, "prix": 10, "devise": "EUR"})
        vues = []

        def lot(tickers, taille_lot=40, fraicheur=None):
            vues.append(fraicheur)
            return {}
        with mock.patch.object(marche, "lot_cotations", side_effect=lot), \
                mock.patch.object(pa, "volatilite_30j", return_value=None), \
                mock.patch.object(marche, "profils_en_lot", return_value={}):
            pa.tableau_de_bord(fx_historique=None, historique=lambda t: {}, avec_performance=False)
            pa.tableau_de_bord(fx_historique=None, historique=lambda t: {}, avec_performance=False,
                               fraicheur_cours=pa.FRAICHEUR_DIRECT)
        self.assertEqual(vues, [None, 12])          # 30 min par defaut, 12 s en actualisation automatique


class TestInstanceUnique(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), serveur.Gestionnaire)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        try:
            os.remove(chemins.FICHIER_INSTANCE)
        except OSError:
            pass

    def test_instance_reconnue(self):
        self.assertIsNone(fenetre.instance_ouverte())             # aucun fichier
        fenetre.noter_instance(self.port)
        self.assertEqual(fenetre.instance_ouverte(), self.port)   # repond « Looktrough »
        with open(chemins.FICHIER_INSTANCE, "w", encoding="utf-8") as f:
            json.dump({"port": 1, "pid": 0}, f)                   # fichier perime : plus rien sur ce port
        self.assertIsNone(fenetre.instance_ouverte())

    def test_oublier_seulement_la_sienne(self):
        with open(chemins.FICHIER_INSTANCE, "w", encoding="utf-8") as f:
            json.dump({"port": self.port, "pid": os.getpid() + 1}, f)
        fenetre.oublier_instance()
        self.assertTrue(os.path.exists(chemins.FICHIER_INSTANCE))  # celle d'un autre processus : gardee
        fenetre.noter_instance(self.port)
        fenetre.oublier_instance()
        self.assertFalse(os.path.exists(chemins.FICHIER_INSTANCE))

    def test_routes_presence_et_identite(self):
        base_url = "http://127.0.0.1:%d" % self.port
        with urllib.request.urlopen(base_url + "/api/identite", timeout=5) as r:
            self.assertEqual(json.loads(r.read())["logiciel"], "Looktrough")
        with urllib.request.urlopen(base_url + "/api/presence", timeout=5) as r:
            self.assertTrue(json.loads(r.read())["ok"])
        with urllib.request.urlopen(base_url + "/looktrough.ico", timeout=5) as r:
            self.assertEqual(r.read()[:4], b"\0\0\1\0")              # en-tete d'un .ico


class TestSurveillance(unittest.TestCase):
    def test_arret_sans_signe_de_vie(self):
        arrets = []
        s = fenetre.Surveillance(lambda: arrets.append(1))
        s.dernier = time.time() - fenetre.DELAI_PRESENCE - 1
        with mock.patch.object(fenetre.time, "sleep", lambda x: None):
            s._presence()
        self.assertEqual(arrets, [1])

    def test_fenetre_fermee(self):
        arrets = []
        s = fenetre.Surveillance(lambda: arrets.append(1))
        processus = mock.Mock()
        horloge = iter([100.0, 100.0 + fenetre.DUREE_RELAIS + 60])     # ouverte une minute puis fermee
        with mock.patch.object(fenetre, "ouvrir_fenetre", return_value=processus), \
                mock.patch.object(fenetre.time, "time", lambda: next(horloge)):
            s._fenetre("http://127.0.0.1:1/")
        self.assertEqual(arrets, [1])

    def test_relais_a_un_edge_deja_ouvert(self):
        arrets = []
        s = fenetre.Surveillance(lambda: arrets.append(1))
        horloge = iter([100.0, 101.0])                                   # Edge rend la main aussitot
        with mock.patch.object(fenetre, "ouvrir_fenetre", return_value=mock.Mock()), \
                mock.patch.object(fenetre.time, "time", lambda: next(horloge)):
            s._fenetre("http://127.0.0.1:1/")
        self.assertEqual(arrets, [])                                     # le serveur continue


if __name__ == "__main__":
    unittest.main()
