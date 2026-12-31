# -*- coding: utf-8 -*-
"""
Mises a jour (maj.py) et premiere ouverture chez une autre personne.

    python -X utf8 -m unittest discover -s code/tests -v
"""

import hashlib
import io
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

import outils_test as O

import base
import chemins
import maj
import version

sys.path.insert(0, os.path.join(O.CODE, "outils"))


def publication(tag="v9.0.0", nom=None, **fichier):
    f = {"name": nom or maj.PAQUET, "size": 10, "digest": "sha256:" + "a" * 64,
         "browser_download_url": maj.PREFIXE_PAQUET + tag + "/" + (nom or maj.PAQUET)}
    f.update(fichier)
    return {"tag_name": tag, "body": "- Une nouveaute", "published_at": "2026-12-31T10:00:00Z", "assets": [f]}


class TestVersionPubliee(unittest.TestCase):
    def test_numeros(self):
        self.assertEqual(maj.numero("v2.10.0"), (2, 10, 0))
        self.assertGreater(maj.numero("2.10.0"), maj.numero("2.9.9"))
        for faux in ("", None, "2.1", "v2.1.0-beta", "2.1.0; rm"):
            self.assertIsNone(maj.numero(faux))
        self.assertIsNotNone(maj.numero(version.VERSION))

    def test_paquet_accepte_seulement_depuis_le_depot_et_avec_empreinte(self):
        self.assertEqual(maj.lire_version(publication())["paquet"]["sha256"], "a" * 64)
        for mauvais in ({"browser_download_url": "https://github.com/autre/depot/releases/download/v9.0.0/x.zip"},
                        {"browser_download_url": "http://exemple.fr/x.zip"}, {"digest": None}, {"digest": "md5:abc"},
                        {"nom": "Autre.zip"}):
            self.assertIsNone(maj.lire_version(publication(**mauvais))["paquet"], mauvais)
        self.assertIsNone(maj.lire_version(dict(publication(), draft=True)))
        self.assertIsNone(maj.lire_version({"message": "Not Found"}))

    def test_etat(self):
        with mock.patch.object(maj, "derniere", return_value=maj.lire_version(publication())):
            E = maj.etat()
            self.assertTrue(E["disponible"])
            self.assertFalse(E["installable"])           # version en sources : rien a remplacer
        for tag in ("v" + version.VERSION, "v0.0.1"):    # jamais de retour en arriere
            with mock.patch.object(maj, "derniere", return_value=maj.lire_version(publication(tag))):
                self.assertFalse(maj.etat()["disponible"])
        with mock.patch.object(maj, "derniere", return_value=None):      # hors ligne
            self.assertFalse(maj.etat()["disponible"])

    def test_fichier_altere_refuse(self):
        bon = b"programme"
        paquet = {"adresse": maj.PREFIXE_PAQUET + "x", "taille": len(bon), "sha256": hashlib.sha256(bon).hexdigest()}
        with mock.patch.object(maj.reseau, "telecharger", return_value=bon):
            self.assertEqual(maj.telecharger_paquet(paquet), bon)
        with mock.patch.object(maj.reseau, "telecharger", return_value=b"programmE"):
            self.assertRaises(maj.ErreurMaj, maj.telecharger_paquet, paquet)


class TestEchange(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()
        self.dossier = tempfile.mkdtemp(dir=O._TEMP)
        self.exe = self.fichier("Looktrough.exe", b"ancien")
        maj._etat.update(etape="repos", erreur=None)
        maj._relance["commande"] = None
        self.patch = mock.patch.object(chemins, "MAC", False)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        maj._etat.update(etape="repos", erreur=None)
        maj._relance["commande"] = None

    def fichier(self, nom, contenu=b"x"):
        chemin = os.path.join(self.dossier, nom)
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        with open(chemin, "wb") as f:
            f.write(contenu)
        return chemin

    def lire(self, chemin):
        with open(chemin, "rb") as f:
            return f.read()

    def derouler(self, contenu_zip, essai=None):
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w") as z:
            z.writestr("Looktrough/Looktrough.exe", contenu_zip)
        arrets = []
        with mock.patch.object(maj, "derniere", return_value=maj.lire_version(publication(nom="Looktrough-Windows.zip"))), \
                mock.patch.object(maj, "PAQUET", "Looktrough-Windows.zip"), \
                mock.patch.object(maj, "programme", return_value=self.exe), \
                mock.patch.object(maj, "telecharger_paquet", return_value=tampon.getvalue()), \
                mock.patch.object(maj, "essayer", side_effect=essai), mock.patch.object(maj.time, "sleep"):
            d = maj.lire_version(publication(nom="Looktrough-Windows.zip"))
            maj.derniere.return_value = d
            maj._derouler(lambda: arrets.append(1))
        return arrets

    def test_mise_a_jour_reussie(self):
        self.assertEqual(self.derouler(b"MZ nouveau"), [1])
        self.assertEqual(self.lire(self.exe), b"MZ nouveau")
        self.assertEqual(maj._etat["etape"], "redemarrage")
        self.assertEqual(maj._relance["commande"][0], self.exe)
        self.assertTrue(any("avant-maj" in s["nom"] for s in base.liste_sauvegardes()))
        maj.nettoyer(cible=self.exe, ressources=self.dossier)
        self.assertEqual(os.listdir(self.dossier), ["Looktrough.exe"])

    def test_echec_ancienne_version_intacte(self):
        for contenu, essai in ((b"MZ nouveau", maj.ErreurMaj("ne demarre pas")), (b"pas un programme", None)):
            maj._etat.update(etape="repos", erreur=None)
            self.assertEqual(self.derouler(contenu, essai), [])
            self.assertEqual(maj._etat["etape"], "echec")
            self.assertEqual(os.listdir(self.dossier), ["Looktrough.exe"])
            self.assertEqual(self.lire(self.exe), b"ancien")
            self.assertFalse(maj.relancer())

    def test_fenetre_fermee_pendant_l_installation(self):
        """Le programme ne quitte pas avant la fin de l'echange, et la nouvelle version s'ouvrira."""
        fin = []
        with mock.patch.object(maj, "_derouler", side_effect=lambda a: (threading.Event().wait(0.3), fin.append(1))):
            maj.installer(lambda: None)
            maj.attendre()
        self.assertEqual(fin, [1])

    def test_echange_rate_ancien_remis(self):
        with mock.patch.object(maj.time, "sleep"):
            self.assertRaises(OSError, maj.remplacer, self.exe, os.path.join(self.dossier, "absent.exe"))
        self.assertEqual(self.lire(self.exe), b"ancien")

    def test_menage_ne_touche_que_les_anciens_programmes(self):
        gardes = [self.fichier(n) for n in (
            "looktrough.db", "cles_api.json", "sauvegardes/looktrough-1.json", "cache/x.json",
            "20260101-101010/mes notes.txt",             # bon nom, mais pas un deballage du programme
            "20260601-101010/Looktrough.exe", "20260701-101010/Looktrough.exe")]         # en cours, plus recent
        vieux = self.fichier("20260301-101010/Looktrough.exe")
        self.fichier("20260301-101010/web/app.js")
        maj.nettoyer(cible=self.exe, ressources=os.path.join(self.dossier, "20260601-101010"))
        self.assertFalse(os.path.exists(os.path.dirname(vieux)))
        for g in gardes + [self.exe]:
            self.assertTrue(os.path.exists(g), g)


    @unittest.skipUnless(os.name == "nt", "chemins abreges de Windows")
    def test_menage_avec_un_chemin_abrege(self):
        """Nuitka donne au programme le chemin court de Windows (« 207A37~1 »), constate le 31/12/2026."""
        import ctypes
        self.fichier("20260601-101010/Looktrough.exe")
        vieux = self.fichier("20260301-101010/Looktrough.exe")
        long_, tampon = os.path.join(self.dossier, "20260601-101010"), ctypes.create_unicode_buffer(600)
        ctypes.windll.kernel32.GetShortPathNameW(long_, tampon, 600)
        if "~" not in os.path.basename(tampon.value):
            self.skipTest("noms courts desactives sur ce disque")
        maj.nettoyer(cible=self.exe, ressources=tampon.value)
        self.assertFalse(os.path.exists(vieux))
        self.assertTrue(os.path.exists(os.path.join(long_, "Looktrough.exe")))


class TestPremiereOuverture(unittest.TestCase):
    """Chez quelqu'un d'autre : une base creee toute seule, vide, dans SON dossier."""

    def test_base_vide(self):
        O.nouvelle_base()
        for table in ("transactions", "positions_initiales", "instruments", "correspondances", "details_titres"):
            self.assertEqual(base.lire_un("SELECT COUNT(*) AS n FROM " + table)["n"], 0, table)

    def test_dossier_propre_a_chaque_session(self):
        code = "import chemins, base; print(base.ouvrir(sauvegarder=False))"
        vus = set()
        for personne in ("Alice", "Bob"):
            local = os.path.join(tempfile.mkdtemp(dir=O._TEMP), personne)
            env = {k: v for k, v in os.environ.items() if k not in ("LOOKTROUGH_DOSSIER", "LOOKTROUGH_EDITION")}
            env.update(LOCALAPPDATA=local, HOME=local, PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, "-c", code], cwd=O.CODE, env=env, capture_output=True, text=True, encoding="utf-8")
            chemin = r.stdout.strip()
            self.assertTrue(os.path.isfile(chemin), r.stderr)
            self.assertTrue(os.path.realpath(chemin).startswith(os.path.realpath(local)), chemin)
            vus.add(chemin)
        self.assertEqual(len(vus), 2)


class TestPublication(unittest.TestCase):
    def test_nouveautes_decrites(self):
        import publier_version
        self.assertTrue(publier_version.notes(version.VERSION))
        self.assertIsNone(publier_version.notes("0.0.1"))


if __name__ == "__main__":
    unittest.main()
