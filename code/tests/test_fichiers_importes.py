# -*- coding: utf-8 -*-
"""
Journal des fichiers importes : quel fichier alimente quelle enveloppe, suppression, anciens
imports sans nom, et noms de courtiers proposes a la creation d'une enveloppe.

    python -X utf8 -m unittest discover -s code/tests -v
"""

import os
import shutil
import sqlite3
import tempfile
import unittest

import outils_test as O                                                   # noqa: F401

import base
import import_courtiers as I
import logos
import patrimoine

ENTETE = "date;compte;type;montant;devise;id_externe\n"


def csv(*lignes):
    return (ENTETE + "".join("%s;%s;DEPOT;%s;EUR;%s\n" % l for l in lignes)).encode("utf-8")


A = ("2026-01-05", "CTO", "100", "a")
B = ("2026-02-05", "PEA", "200", "b")
C = ("2026-03-05", "CTO", "300", "c")


class Journal(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        base.ouvrir(os.path.join(self.dossier, "t.db"), sauvegarder=False)
        base.definir_reglage("dossier_sauvegardes", os.path.join(self.dossier, "sauvegardes"))

    def tearDown(self):
        base.fermer(sauvegarder=False)
        shutil.rmtree(self.dossier, ignore_errors=True)

    def importer(self, nom, *lignes):
        return I.valider(I.analyser(csv(*lignes), "looktrough_csv"), "looktrough_csv", nom)

    def ids(self):
        return sorted(r["id_externe"] for r in base.lire("SELECT id_externe FROM transactions"))

    def test_fichier_et_ses_enveloppes(self):
        self.importer("C:\\Users\\x\\Téléchargements\\mon export.csv", A, B, C)
        f, = I.fichiers_importes()["fichiers"]
        self.assertEqual(f["fichier"], "mon export.csv")                  # jamais le chemin
        self.assertEqual([(e["code"], e["nombre"]) for e in f["enveloppes"]], [("CTO", 2), ("PEA", 1)])
        self.assertEqual((f["nombre"], f["propres"], f["debut"], f["fin"]), (3, 3, "2026-01-05", "2026-03-05"))

    def test_supprimer_garde_ce_qu_un_autre_fichier_contient(self):
        self.importer("janvier.csv", A, B)
        self.importer("mars.csv", A, B, C)                                # export plus recent du meme compte
        recent, ancien = I.fichiers_importes()["fichiers"]
        self.assertEqual((recent["nombre"], recent["propres"], ancien["nombre"], ancien["propres"]), (3, 1, 2, 0))
        self.assertEqual(I.supprimer_fichier(ancien["id"]), {"retirees": 0, "gardees": 2})
        self.assertEqual(self.ids(), ["a", "b", "c"])
        self.assertEqual(I.supprimer_fichier(recent["id"]), {"retirees": 3, "gardees": 0})
        self.assertEqual(self.ids(), [])
        self.assertEqual(I.fichiers_importes()["fichiers"], [])
        with self.assertRaises(I.ErreurImport):
            I.supprimer_fichier(recent["id"])
        self.assertTrue(any("avant-suppression" in n for n in os.listdir(os.path.join(self.dossier, "sauvegardes"))))

    def test_saisies_a_la_main_intactes(self):
        cto = patrimoine.compte_par_code("CTO")["id"]
        patrimoine.ajouter_transaction(cto, None, {"type": "DEPOT", "date": "2026-01-01", "montant": 50})
        self.importer("x.csv", A)
        d = I.fichiers_importes()
        self.assertEqual(d["saisies"], [{"code": "CTO", "nombre": 1}])
        I.supprimer_fichier(d["fichiers"][0]["id"])
        self.assertEqual([t["source"] for t in base.lire("SELECT source FROM transactions")], ["saisie"])

    def test_imports_anterieurs_au_journal(self):
        """Regroupes par moment d'import, sans inventer de nom ; un nouvel import ne se les attribue pas."""
        self.importer("x.csv", A, B, C)
        with base.ecriture() as c:
            c.execute("DELETE FROM fichiers_importes")
            c.execute("UPDATE transactions SET cree_le = '2026-10-18T21:02:06' WHERE id_externe = 'a'")
            c.execute("UPDATE transactions SET cree_le = '2026-10-18T21:02:16' WHERE id_externe = 'b'")
            c.execute("UPDATE transactions SET cree_le = '2026-12-14T00:49:25' WHERE id_externe = 'c'")
        self.importer("nouveau.csv", A, ("2026-04-05", "CTO", "400", "d"))
        F = I.fichiers_importes()["fichiers"]
        self.assertEqual([(f["fichier"], f["nombre"], f["propres"]) for f in F],
                         [("nouveau.csv", 2, 1), (None, 1, 1), (None, 2, 1)])
        self.assertEqual(F[2]["importe_le"], "2026-10-18T21:02:06")
        self.assertEqual(len(I.fichiers_importes()["fichiers"]), 3)       # stable a la relecture

    def test_csv_looktrough_ne_propose_pas_d_enveloppe_inutile(self):
        with base.ecriture() as c:
            c.execute("UPDATE comptes SET courtier = 'BoursoBank'")
        e, = I.enveloppes_du_fichier(csv(B), "looktrough_csv")
        self.assertNotIn("a_creer", e)

    def test_enveloppe_supprimee(self):
        self.importer("x.csv", B)
        patrimoine.supprimer_compte(patrimoine.compte_par_code("PEA")["id"])
        self.assertEqual(I.fichiers_importes()["fichiers"], [])
        self.assertEqual(base.lire("SELECT * FROM fichiers_importes"), [])

    def test_export_et_ancienne_sauvegarde(self):
        self.importer("x.csv", A, B)
        copie = base.exporter()
        base.importer(copie)
        self.assertEqual(I.fichiers_importes()["fichiers"][0]["fichier"], "x.csv")
        for t in ("fichiers_importes", "fichiers_transactions"):          # sauvegarde d'une version 2.1
            del copie["tables"][t]
        base.importer(dict(copie, version_schema=8))
        f, = I.fichiers_importes()["fichiers"]
        self.assertEqual((f["fichier"], f["nombre"]), (None, 2))

    def test_migration_d_une_base_2_1(self):
        self.importer("x.csv", A, B)
        chemin = os.path.join(self.dossier, "t.db")
        base.fermer(sauvegarder=False)
        c = sqlite3.connect(chemin)
        c.executescript("DROP TABLE fichiers_transactions; DROP TABLE fichiers_importes; PRAGMA user_version = 8;")
        c.close()
        base.ouvrir(chemin, sauvegarder=False)
        self.assertEqual(self.ids(), ["a", "b"])
        self.assertEqual(I.fichiers_importes()["fichiers"][0]["nombre"], 2)


class Courtiers(unittest.TestCase):
    def test_chaque_nom_propose_retrouve_son_icone(self):
        noms = logos.noms_courtiers()
        self.assertEqual(len(noms), len(logos.COURTIERS))
        for n in noms:
            self.assertEqual(logos.nom_courtier(logos.cle_courtier(n)), n)


if __name__ == "__main__":
    unittest.main()
