# -*- coding: utf-8 -*-
"""Serveur local : seules les requetes du logiciel passent ; fichiers et adresses verifies."""

import http.client
import io
import json
import threading
import unittest
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from unittest import mock

import outils_test as O
import base
import mobile
import patrimoine as pa
import reseau
import securite
import serveur


class TestServeur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        O.nouvelle_base()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), serveur.Gestionnaire)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def req(self, methode, chemin, corps=None, **entetes):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        c.putrequest(methode, chemin, skip_host="Host" in entetes)
        for k, v in entetes.items():
            c.putheader(k.replace("_", "-"), v)
        octets = json.dumps(corps).encode() if corps is not None else b""
        if corps is not None:
            c.putheader("Content-Length", str(len(octets)))
        c.endheaders(octets)
        r = c.getresponse()
        return r.status, r.read(), dict(r.getheaders())

    def test_ordre_venu_d_un_autre_site_refuse(self):
        ordre = {"action": "creer", "code": "PIRATE", "nom": "x"}
        for entetes in ({"Origin": "https://exemple.com"}, {"Origin": "null"}, {"Sec_Fetch_Site": "cross-site"},
                        {"Origin": "http://127.0.0.1:1"}, {"Sec_Fetch_Site": "same-site"}):
            self.assertEqual(self.req("POST", "/api/comptes", ordre, **entetes)[0], 403, entetes)
        self.assertNotIn("PIRATE", [c["code"] for c in pa.comptes()])

    def test_nom_de_domaine_pointe_sur_le_pc_refuse(self):
        self.assertEqual(self.req("GET", "/api/base/exporter", Host="exemple.com:%d" % self.port)[0], 403)
        self.assertEqual(self.req("GET", "/", Host="exemple.com:%d" % self.port)[0], 403)

    def test_le_logiciel_passe(self):
        for hote in ("127.0.0.1", "localhost"):
            h = "%s:%d" % (hote, self.port)
            code = self.req("POST", "/api/reglages", {"cle": "soldes_courtier", "valeur": {}}, Host=h, Origin="http://" + h,
                            Sec_Fetch_Site="same-origin")[0]
            self.assertEqual(code, 200)
        self.assertEqual(self.req("GET", "/api/reglages")[0], 200)                      # lanceur, sans navigateur
        self.assertEqual(self.req("GET", "/", Sec_Fetch_Site="cross-site")[0], 200)     # lien ou favori

    def test_fichiers_hors_du_dossier_web(self):
        for chemin in ("/x\\..\\..\\chemins.py", "/../chemins.py", "/C:chemins.py", "/..\\chemins.py"):
            code, corps, _ = self.req("GET", chemin)
            self.assertIn(code, (403, 404), chemin)
            self.assertNotIn(b"coding", corps)

    def test_entetes_et_script_de_la_page(self):
        code, page, h = self.req("GET", "/")
        self.assertEqual(h["X-Frame-Options"], "DENY")
        self.assertNotIn("Python", h["Server"])
        csp = h["Content-Security-Policy"]
        self.assertEqual(csp, securite.politique_contenu(page.decode("utf-8")))
        self.assertIn("'sha256-", csp)
        self.assertNotIn("unsafe-inline'; img", csp.split("script-src")[1].split(";")[0])

    def test_jetons_absents_des_reglages(self):
        base.definir_reglage("mobile_jeton_ecriture", "SECRET-ECRITURE")
        self.assertNotIn(b"SECRET-ECRITURE", self.req("GET", "/api/reglages")[1])


class TestFichiersEtAdresses(unittest.TestCase):
    def test_https_seulement(self):
        for url in ("file:///C:/Windows/win.ini", "http://exemple.com/x", "ftp://exemple.com/x"):
            with self.assertRaises(reseau.ErreurReseau):
                reseau.telecharger(url)
            with self.assertRaises(reseau.ErreurReseau):
                reseau.envoyer(url, "x")

    def test_jeton_jamais_transmis_a_un_autre_site(self):
        r = urllib.request.Request("https://a.exemple/x", headers={"Authorization": "Bearer z"})
        suivre = lambda url: reseau._Redirections().redirect_request(r, None, 302, "", {}, url)
        with self.assertRaises(reseau.ErreurReseau):
            suivre("https://b.exemple/x")
        with self.assertRaises(reseau.ErreurReseau):
            suivre("http://a.exemple/x")
        self.assertEqual(suivre("https://a.exemple/y").full_url, "https://a.exemple/y")

    def test_autre_serveur_yahoo(self):
        a = "https://query1.finance.yahoo.com/v8/x?query1=1"
        self.assertEqual(reseau._autre_hote(a), "https://query2.finance.yahoo.com/v8/x?query1=1")
        self.assertEqual(reseau._autre_hote(reseau._autre_hote(a)), a)
        self.assertEqual(reseau._autre_hote("https://www.sec.gov/x"), "https://www.sec.gov/x")

    def test_classeur_demesure(self):
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("a.xml", b"0" * 5000)
        self.assertEqual(securite.ouvrir_zip(tampon.getvalue()).namelist(), ["a.xml"])
        with mock.patch.object(securite, "TAILLE_MAX_ZIP", 1000), self.assertRaises(zipfile.BadZipFile):
            securite.ouvrir_zip(tampon.getvalue())

    def test_compte_cloudflare_invalide(self):
        with self.assertRaises(mobile.ErreurMobile):
            mobile.deployer("abc/../../user", "jeton")


if __name__ == "__main__":
    unittest.main()
