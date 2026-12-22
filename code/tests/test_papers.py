# -*- coding: utf-8 -*-
"""
Papers (compte de paper trading) : edition du logiciel, journal CSV
(Date;Opération;Valeur;Prix;Quantité;Frais), rattachement par le nom prouve par le prix.
Donnees fictives.
"""

import io
import os
import unittest
from unittest import mock

import outils_test as O

import chemins
import import_courtiers as ic
import patrimoine as pa
import serveur

JOURNAL = (
    "Date;Opération;Valeur;Prix;Quantité;Frais\n"
    "10/03/2026;Dividende;Societe Test;0,9;70;0,00\n"
    "05/03/2026;Vente;Societe Test;110;10;1,10\n"
    "05/03/2026;Achat;Societe Test;100,5;20;2,00\n"           # meme jour : l'achat d'abord (sinon vente a decouvert)
    "02/03/2026;Achat;Fonds Test;8,815;200;0,00\n"
    "02/03/2026;Achat;Fonds Test;8,815;200;0,00\n"            # deux ordres identiques : deux lignes
    "01/03/2026;Achat;Societe Test;98;60;0,00\n"
).encode("utf-8")


class TestJournalPaper(unittest.TestCase):
    def test_detection_et_lecture(self):
        self.assertEqual(ic.detecter(JOURNAL), "journal_paper")
        lignes = ic.adaptateur_journal_paper(JOURNAL, {"defaut": "PAPER"})
        self.assertEqual([(l["date"], l["type"], l["nom"]) for l in lignes], [
            ("2026-03-01", "ACHAT", "Societe Test"),
            ("2026-03-02", "ACHAT", "Fonds Test"), ("2026-03-02", "ACHAT", "Fonds Test"),
            ("2026-03-05", "ACHAT", "Societe Test"), ("2026-03-05", "VENTE", "Societe Test"),
            ("2026-03-10", "DIVIDENDE", "Societe Test")])
        self.assertNotEqual(lignes[1]["id_externe"], lignes[2]["id_externe"])
        self.assertAlmostEqual(lignes[-1]["montant"], 63.0)          # 0,9 x 70
        self.assertAlmostEqual(lignes[3]["prix"], 100.5)
        self.assertEqual(lignes[3]["devise"], "EUR")

    def test_vente_reportee_seulement_si_decouvert(self):
        # 60 detenus : la vente de 10 du 05/03 garde sa place du fichier ? Non : dans le
        # fichier elle precede l'achat du jour mais reste couverte -> ordre du fichier retourne
        lignes = ic.adaptateur_journal_paper(JOURNAL, {"defaut": "PAPER"})
        jour = [l["type"] for l in lignes if l["date"] == "2026-03-05"]
        self.assertEqual(jour, ["ACHAT", "VENTE"])
        decouvert = ("Date;Opération;Valeur;Prix;Quantité;Frais\n"
                     "03/06/2025;Achat;Titre X;1;10;0\n03/06/2025;Vente;Titre X;1;10;0\n").encode("utf-8")
        lignes = ic.adaptateur_journal_paper(decouvert, {"defaut": "PAPER"})
        self.assertEqual([l["type"] for l in lignes], ["ACHAT", "VENTE"])   # la vente passe apres l'achat

    def test_cle_par_nom(self):
        self.assertEqual(ic._cle_titre({"nom": "Société  Générale"}), "NOM:SOCIETE GENERALE")
        self.assertEqual(ic._cle_titre({"isin": "FR0000130809", "nom": "x"}), "FR0000130809")


class TestPreuveParLePrix(unittest.TestCase):
    HIST = {"TEST.PA": {"dates": ["2026-03-02", "2026-03-04", "2026-03-05"], "prix": [99.0, 101.0, 100.0], "devise": "EUR"},
            "TEST": {"dates": ["2026-03-04", "2026-03-05"], "prix": [118.0, 118.0], "devise": "USD"},
            "USDEUR=X": {"dates": ["2026-03-04", "2026-03-05"], "prix": [0.85, 0.85], "devise": "EUR"},
            "AUTRE.PA": {"dates": ["2026-03-05"], "prix": [250.0], "devise": "EUR"}}

    def lire(self, t):
        return self.HIST[t]

    def test_concordance(self):
        ok, detail = ic.verifier_prix("TEST.PA", [("2026-03-05", 100.5)], self.lire)
        self.assertTrue(ok)
        self.assertIn("100.5", detail.replace(",", "."))
        ok, _ = ic.verifier_prix("TEST", [("2026-03-05", 100.5)], self.lire)    # 118 $ x 0,85 = 100,3 EUR
        self.assertTrue(ok)
        ok, _ = ic.verifier_prix("AUTRE.PA", [("2026-03-05", 100.5)], self.lire)
        self.assertFalse(ok)

    def test_titre_qui_ne_cotait_pas(self):
        verdict, _ = ic.verifier_prix("TEST.PA", [("2026-02-01", 100.0)], self.lire)
        self.assertIsNone(verdict)                                  # rien de verifiable : pas une preuve

    def test_proposition_retient_le_bon_candidat(self):
        t = {"nom": "Societe Test", "releves": [("2026-03-05", 100.5)], "candidats": [],
             "proposition": None, "raison": None, "verifie": False}
        recherche = lambda q: [{"ticker": "AUTRE.PA", "type": "EQUITY"}, {"ticker": "TEST.PA", "type": "EQUITY"}]
        ic._proposer_par_nom(t, recherche, self.lire)
        self.assertEqual(t["proposition"], "TEST.PA")
        self.assertTrue(t["verifie"])
        t2 = dict(t, proposition=None, verifie=False, candidats=[])
        ic._proposer_par_nom(t2, lambda q: [{"ticker": "AUTRE.PA", "type": "EQUITY"}], self.lire)
        self.assertIsNone(t2["proposition"])                        # rien ne concorde : rien n'est propose


class TestIsinInconnuDeYahoo(unittest.TestCase):
    HIST = TestPreuveParLePrix.HIST

    def titre(self, isin="XX0000000000"):
        return {"cle": isin, "isin": isin, "ticker": "", "nom": "Societe Test", "compte": "CTO", "quantite_nette": 1.0,
                "operations": 1, "dernier_prix": 100.5, "releves": [("2026-03-05", 100.5)]}

    def proposer(self, t, recherche):
        O.nouvelle_base()
        return ic.proposer_rattachements({t["cle"]: t}, {}, recherche=recherche, historique=lambda x: self.HIST[x])[t["cle"]]

    def test_table_des_isin_verifies(self):
        t = self.proposer(self.titre("US02079K3059"), lambda q: [])
        self.assertEqual(t["proposition"], "GOOGL")
        self.assertIn("à confirmer", t["raison"])

    def test_plan_b_par_le_nom(self):
        def recherche(q):
            return [] if q.startswith("XX") else [{"ticker": "AUTRE.PA", "type": "EQUITY"}, {"ticker": "TEST.PA", "type": "EQUITY"}]
        self.assertEqual(self.proposer(self.titre(), recherche)["proposition"], "TEST.PA")

    def test_rien_ne_concorde_rien_n_est_propose(self):
        def recherche(q):
            return [] if q.startswith("XX") else [{"ticker": "AUTRE.PA", "type": "EQUITY"}]
        t = self.proposer(self.titre(), recherche)
        self.assertIsNone(t["proposition"])
        self.assertIn("non coté", t["raison"])

    def test_cotations_voisines_signalees(self):
        def recherche(q):
            return [] if q.startswith("XX") else [{"ticker": "TEST.PA", "type": "EQUITY"}, {"ticker": "TEST", "type": "EQUITY"}]
        self.assertIn("cotation voisine", self.proposer(self.titre(), recherche)["raison"])


class TestEditionPapers(unittest.TestCase):
    def test_page_reduite(self):
        with open(os.path.join(chemins.DOSSIER_WEB, "index.html"), encoding="utf-8") as f:
            html = serveur._page_papers(f.read())
        self.assertIn('data-edition="papers"', html)
        self.assertIn("<h1>Papers</h1>", html)
        self.assertIn('href="papers.ico"', html)
        for page in ("transparence", "watchlists", "entreprises"):
            self.assertIn('class="nav-page hors-papers" data-page="%s"' % page, html)

    def test_un_seul_compte_paper(self):
        with mock.patch.object(chemins, "EDITION", "papers"):
            O.nouvelle_base()
            self.assertEqual([c["code"] for c in pa.comptes()], ["PAPER"])
        O.nouvelle_base()
        self.assertEqual([c["code"] for c in pa.comptes()], ["CTO", "PEA", "CRYPTO"])

    def test_non_cote_reste_dans_les_calculs(self):
        with mock.patch.object(chemins, "EDITION", "papers"):
            O.nouvelle_base()
            iid = ic._instrument({"isin": "", "ticker": "", "nom": "Acheter-Louer", "cle": "NOM:ACHETER-LOUER"}, ic.NON_COTE)
        instr = [i for i in pa.instruments() if i["id"] == iid][0]
        self.assertFalse(instr["exclu"])
        self.assertEqual(instr["code_externe"], "Acheter-Louer")    # reconnu au prochain import


if __name__ == "__main__":
    unittest.main()
