# -*- coding: utf-8 -*-
"""
Tests de la phase 4 (acces mobile), sans reseau ni compte Cloudflare.

Le chiffrement (WebCrypto) et le Worker (JavaScript) sont testes dans le
navigateur ; ici : publication simulee aupres de l'API Cloudflare, garde-fous
contre l'envoi de donnees en clair, et absence de secrets enregistres.
"""

import json
import unittest
from unittest import mock

import outils_test as O

import base
import mobile
import reseau

PAQUET = {"format": "looktrough-chiffre", "version": 1, "sel": "00ff", "iv": "aXY=",
          "genere_le": "2026-10-19T09:00:00", "donnees": "Y2hpZmZyZQ=="}


class Base(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()


class FauxCloudflare:
    """Imite les reponses de l'API Cloudflare documentee (enveloppe success/result)."""

    def __init__(self, sous_domaine="exemple", kv_existant=False):
        self.appels = []
        self.sous_domaine = sous_domaine
        self.kv_existant = kv_existant

    def __call__(self, url, corps, methode="POST", entetes=None, **_k):
        self.appels.append((methode, url, corps, dict(entetes or {})))
        chemin = url.replace(mobile.API, "")
        def ok(resultat):
            return 200, json.dumps({"success": True, "errors": [], "result": resultat})
        if chemin.startswith("/accounts/") and "/storage/kv/namespaces" in chemin and methode == "GET":
            return ok([{"id": "kv123", "title": mobile.TITRE_KV}] if self.kv_existant else [])
        if chemin.endswith("/storage/kv/namespaces") and methode == "POST":
            return ok({"id": "kvneuf", "title": json.loads(corps)["title"]})
        if "/workers/scripts/" in chemin and methode == "PUT":
            return ok({"id": mobile.NOM_WORKER})
        if chemin.endswith("/subdomain") and methode == "POST":
            return ok({"enabled": True})
        if chemin.endswith("/workers/subdomain") and methode == "GET":
            return ok({"subdomain": self.sous_domaine} if self.sous_domaine else {})
        if chemin.endswith("/api/instantane") and methode == "PUT":
            return 200, '{"ok": true}'
        return 404, json.dumps({"success": False, "errors": [{"code": 7003, "message": "inconnu"}]})


class TestPublication(Base):
    def test_deploiement_complet(self):
        faux = FauxCloudflare()
        with mock.patch.object(reseau, "envoyer", side_effect=faux):
            e = mobile.deployer("compte42", "jeton-api-secret")
        self.assertEqual(e["url"], "https://looktrough.exemple.workers.dev")
        methodes = [(m, u.replace(mobile.API, "").split("?")[0]) for m, u, _c, _h in faux.appels]
        self.assertEqual(methodes, [
            ("GET", "/accounts/compte42/storage/kv/namespaces"),
            ("POST", "/accounts/compte42/storage/kv/namespaces"),
            ("PUT", "/accounts/compte42/workers/scripts/looktrough"),
            ("POST", "/accounts/compte42/workers/scripts/looktrough/subdomain"),
            ("GET", "/accounts/compte42/workers/subdomain")])
        # Toutes les requetes portent le jeton en Bearer
        self.assertTrue(all(h.get("Authorization") == "Bearer jeton-api-secret" for _m, _u, _c, h in faux.appels))
        # Le module : multipart, metadata avec liaisons KV et secrets, partie module ES
        _m, _u, corps, entetes = faux.appels[2]
        self.assertTrue(entetes["Content-Type"].startswith("multipart/form-data; boundary="))
        texte = corps.decode("utf-8")
        self.assertIn('Content-Type: application/javascript+module', texte)
        metadata = json.loads(texte.split('name="metadata"')[1].split("\r\n\r\n", 1)[1].split("\r\n--", 1)[0])
        self.assertEqual(metadata["main_module"], "worker.js")
        types = {b["name"]: b["type"] for b in metadata["bindings"]}
        self.assertEqual(types, {"INSTANTANES": "kv_namespace", "JETON_ECRITURE": "secret_text",
                                 "JETON_LECTURE": "secret_text", "JETON_MODIFS": "secret_text"})
        # Trois jetons distincts : le telephone n'a jamais celui du PC
        jetons = {b["name"]: b.get("text") for b in metadata["bindings"] if b["type"] == "secret_text"}
        self.assertEqual(len(set(jetons.values())), 3)
        self.assertIn("&modifs=" + jetons["JETON_MODIFS"], e["lien_telephone"])
        self.assertNotIn(jetons["JETON_ECRITURE"], e["lien_telephone"])
        self.assertEqual(metadata["bindings"][0]["namespace_id"], "kvneuf")
        # Le jeton d'API n'est enregistre nulle part
        self.assertNotIn("jeton-api-secret", json.dumps(base.exporter()))
        # Le lien du telephone porte le jeton de lecture
        self.assertTrue(e["lien_telephone"].startswith("https://looktrough.exemple.workers.dev/#lecture="))

    def test_republication_reutilise_kv_et_jetons(self):
        faux = FauxCloudflare(kv_existant=True)
        with mock.patch.object(reseau, "envoyer", side_effect=faux):
            mobile.deployer("compte42", "j")
            lecture = base.reglage("mobile_jeton_lecture")
            mobile.deployer("compte42", "j")
        self.assertEqual(base.reglage("mobile_kv"), "kv123")
        self.assertEqual(base.reglage("mobile_jeton_lecture"), lecture)   # le telephone reste configure
        self.assertEqual([m for m, _u, _c, _h in faux.appels].count("POST"), 2)  # pas de nouveau KV

    def test_sans_sous_domaine(self):
        faux = FauxCloudflare(sous_domaine=None)
        with mock.patch.object(reseau, "envoyer", side_effect=faux):
            with self.assertRaises(mobile.ErreurMobile) as ctx:
                mobile.deployer("compte42", "j")
        self.assertIn("sous-domaine", str(ctx.exception))

    def test_erreur_cloudflare_lisible(self):
        def refus(url, corps, methode="POST", entetes=None, **_k):
            return 403, json.dumps({"success": False, "errors": [{"code": 10000, "message": "Authentication error"}]})
        with mock.patch.object(reseau, "envoyer", side_effect=refus):
            with self.assertRaises(mobile.ErreurMobile) as ctx:
                mobile.deployer("compte42", "mauvais")
        self.assertIn("Authentication error", str(ctx.exception))


class TestInstantane(Base):
    def _deployer(self):
        with mock.patch.object(reseau, "envoyer", side_effect=FauxCloudflare()):
            mobile.deployer("compte42", "j")

    def test_seul_un_paquet_chiffre_part(self):
        self._deployer()
        for mauvais in ({"patrimoine": {}}, dict(PAQUET, format="autre"), dict(PAQUET, iv=""),
                        dict(PAQUET, lignes=[])):
            with self.assertRaises(mobile.ErreurMobile):
                mobile.publier(mauvais)

    def test_en_tete_attendu_par_le_worker(self):
        self._deployer()
        faux = FauxCloudflare()
        # Ordre des cles volontairement melange : publier() remet l'ordre attendu
        desordre = {k: PAQUET[k] for k in ("donnees", "iv", "sel", "version", "genere_le", "format")}
        with mock.patch.object(reseau, "envoyer", side_effect=faux):
            e = mobile.publier(desordre)
        _m, url, corps, entetes = faux.appels[-1]
        self.assertTrue(url.endswith("/api/instantane"))
        self.assertTrue(corps.startswith('{"format": "looktrough-chiffre"'))   # verifie par worker.js
        self.assertEqual(entetes["Authorization"], "Bearer " + base.reglage("mobile_jeton_ecriture"))
        self.assertTrue(e["derniere_publication"])

    def test_publication_impossible_avant_deploiement(self):
        with self.assertRaises(mobile.ErreurMobile):
            mobile.publier(PAQUET)


class TestModule(unittest.TestCase):
    def test_fichiers_embarques_sans_secret(self):
        source = mobile.module_worker()
        debut = source.index("const FICHIERS = ") + len("const FICHIERS = ")
        fin = source.index(";\nconst CLE_KV")
        fichiers = json.loads(source[debut:fin])
        for nom in mobile.FICHIERS_PWA:
            self.assertIn("/" + nom, fichiers)
        self.assertIn("/", fichiers)
        # Ni jeton, ni compte, ni donnee patrimoniale dans le code publie
        for interdit in ("Bearer ey", "mobile_jeton", "GOOGL", "CTO —"):
            self.assertNotIn(interdit, source)


if __name__ == "__main__":
    unittest.main()
