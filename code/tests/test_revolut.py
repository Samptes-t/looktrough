# -*- coding: utf-8 -*-
"""
Import du releve de plus-values Revolut (CSV et PDF) et lecteur PDF.
Donnees FICTIVES, construites sur le modele des vrais fichiers (11/11/2026) :
le vrai releve porte le nom et l'adresse de son titulaire, il ne va pas dans le depot.
"""

import unittest
import zlib

import outils_test as O

import import_courtiers as ic
import lecture_pdf
import patrimoine as pa

CSV = (
    "Income from Sells\n"
    "Date acquired,Date sold,Symbol,Security name,ISIN,Country,Quantity,Cost basis,Gross proceeds,Gross PnL,Currency\n"
    "2025-09-19,2026-03-12,TST,Societe Test,US0000000001,US,0.5,30.00,35.00,5.00,USD\n"
    "2026-01-08,2026-10-12,FND,Fonds S&amp;P Test,IE0000000002,EU,2,200.00,1210.50,1010.50,EUR\n"
    "2026-01-08,2026-11-02,FND,Fonds S&amp;P Test,IE0000000002,EU,1,100.00,110.00,10.00,EUR\n"
    "\n"
    "Other income & fees\n"
    "Date,Symbol,Security name,ISIN,Country,Gross amount,Withholding tax,Net Amount,Currency\n"
    "2025-12-16,TST,Societe Test dividend,US0000000001,US,0.18,€0.02,€0.16,EUR\n"
    "2026-04-30,123456,\"Autre Societe \",FR0000000003,FR,3.12,€0.78,€2.34,EUR\n"
).encode("utf-8")


def _pdf(lignes):
    """PDF minimal : une page, police simple, un (x, y, texte) par morceau de texte."""
    contenu = b"".join(b"BT\n/F1 6 Tf\n1 0 0 1 %.2f %.2f Tm\n(%s)Tj\nET\n" % (x, y, t.encode("latin-1"))
                       for x, y, t in lignes)
    flux = zlib.compress(contenu)
    return (b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
            b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
            + (b"5 0 obj\n<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(flux)) + flux + b"\nendstream\nendobj\n%EOF\n")


ENTETE = [(28, "Date acquired"), (87, "Date sold"), (140, "Symbol"), (205, "Security name"), (451, "ISIN"),
          (519, "Country"), (553, "Quantity"), (604, "Cost basis"), (658, "Gross proceeds"), (724, "Gross PnL"),
          (797, "Fees")]


def _ligne_pdf(y, cellules):
    sortie = []
    for (x, _nom), valeurs in zip(ENTETE, cellules):
        for k, v in enumerate(valeurs if isinstance(valeurs, list) else [valeurs]):
            sortie.append((x if _nom != "Fees" else x - 10, y - 6 * k, v))
    return sortie


PDF = _pdf([(178, 538, "USD Profit and Loss Statement"), (28, 520, "Revolut")] +
           [(x, 376, t) for x, t in ENTETE] +
           _ligne_pdf(361, ["2025-09-19", "2026-03-12", "TST", "Societe Test", "US0000000001", "US", "0.5",
                            ["US$30.00", "\x8025.50", "Rate: 0.85"], ["US$35.00", "\x8030.80", "Rate: 0.88"],
                            ["US$5.00", "\x805.30"], ["US$2.33", "\x801.99"]]) +
           [(28, 330, "Total"), (604, 330, "US$30.00")] +
           [(28, 300, "Date"), (137, 300, "Description"), (252, 300, "Security name"), (757, 300, "ISIN"),
            (876, 300, "Country"), (938, 300, "Gross Amount"), (1012, 300, "Withholding Tax"), (1200, 300, "Net Amount")] +
           [(28, 285, "2025-12-16"), (137, 285, "TST"), (252, 285, "Societe Test dividend"), (757, 285, "US0000000001"),
            (876, 285, "US"), (938, 285, "US$0.22"), (938, 279, "\x800.18"), (938, 273, "Rate: 0.851"),
            (1012, 285, "US$0.03"), (1012, 279, "\x800.02"), (1200, 285, "US$0.19")])


class TestRevolutCsv(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()

    def test_detection_et_lecture(self):
        self.assertEqual(ic.detecter(CSV), "revolut")
        lignes = ic.adaptateur_revolut(CSV, {"defaut": "CTO"})
        avert = [l["_avertissement"] for l in lignes if "_avertissement" in l]
        tx = [l for l in lignes if "_avertissement" not in l]
        self.assertEqual([t["type"] for t in tx], ["ACHAT"] * 3 + ["VENTE"] * 3 + ["DIVIDENDE"] * 2)
        a = tx[0]
        self.assertEqual((a["date"], a["isin"], a["devise"]), ("2025-09-19", "US0000000001", "USD"))
        self.assertAlmostEqual(a["prix"], 60.0)                              # 30 $ / 0,5
        self.assertEqual(tx[1]["nom"], "Fonds S&P Test")                     # entite HTML decodee
        v = [t for t in tx if t["type"] == "VENTE" and t["isin"] == "IE0000000002" and t["quantite"] == 2][0]
        self.assertAlmostEqual(v["prix"], 605.25)                            # 1 210,50 (milliers a virgule) / 2
        d = tx[-1]
        self.assertEqual((d["nom"], d["montant"], d["taxe"], d["devise"]), ("Autre Societe", 3.12, 0.78, "EUR"))
        self.assertEqual(tx[-2]["nom"], "Societe Test")                      # « dividend » retire
        self.assertTrue(any("VENDUS" in a and "Autre Societe" in a for a in avert))
        self.assertTrue(any("frais" in a for a in avert))                    # le CSV n'a pas les frais

    def test_import_sans_doublon_et_plus_value(self):
        choix = {"US0000000001": "NON_COTE", "IE0000000002": "NON_COTE", "FR0000000003": "NON_COTE"}
        a = ic.analyser(CSV, "revolut", "CTO", rattachements=choix, recherche=lambda q: [], historique=lambda t: {})
        self.assertEqual(a["rapport"]["nouvelle"], 8)
        ic.valider(a, "revolut")
        again = ic.analyser(CSV, "revolut", "CTO", rattachements=choix, recherche=lambda q: [], historique=lambda t: {})
        self.assertEqual((again["rapport"]["nouvelle"], again["rapport"]["doublon"]), (0, 8))


class TestRevolutPdf(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()

    def test_lecteur_pdf(self):
        pages = lecture_pdf.pages(PDF)
        self.assertEqual(len(pages), 1)
        self.assertIn((178.0, 538.0, "USD Profit and Loss Statement"), pages[0])
        lignes = lecture_pdf.tableaux(pages, ["Date acquired", "Gross proceeds"])
        self.assertEqual(len(lignes), 1)                                     # « Total » n'est pas une ligne
        c = lignes[0][1]
        self.assertEqual(c["Cost basis"], ["US$30.00", "€25.50", "Rate: 0.85"])
        self.assertEqual(c["Fees"], ["US$2.33", "€1.99"])                    # colonne alignee a droite
        with self.assertRaises(lecture_pdf.ErreurPdf):
            lecture_pdf.pages(b"pas un pdf")

    def test_frais_taux_et_euros_du_releve(self):
        self.assertEqual(ic.detecter(PDF), "revolut")
        tx = [l for l in ic.adaptateur_revolut(PDF, {"defaut": "CTO"}) if "_avertissement" not in l]
        achat, vente, div = tx
        self.assertAlmostEqual(achat["taux_change"], 25.50 / 30.00)          # plus exact que « 0.85 » imprime
        self.assertAlmostEqual(achat["prix"] * achat["quantite"] * achat["taux_change"], 25.50)
        self.assertAlmostEqual(vente["frais"] * vente["taux_change"], 1.99)  # les euros de Revolut, au centime
        self.assertAlmostEqual(div["montant"] * div["taux_change"], 0.18)
        self.assertAlmostEqual(div["taxe"] * div["taux_change"], 0.02)
        # Meme identifiants que le CSV : importer les deux ne double rien
        ids_csv = {l["id_externe"] for l in ic.adaptateur_revolut(CSV, {"defaut": "CTO"}) if "id_externe" in l}
        self.assertTrue({achat["id_externe"], vente["id_externe"], div["id_externe"]} <= ids_csv)

    def test_plus_value_realisee_egale_au_releve(self):
        a = ic.analyser(PDF, "revolut", "CTO", rattachements={"US0000000001": "NON_COTE"},
                        recherche=lambda q: [], historique=lambda t: {})
        ic.valider(a, "revolut")
        i = pa.instrument_par_ticker("US0000000001")
        pa.modifier_instrument(i["id"], exclu=False)
        lignes = [l for e in pa.etat_comptes(None) for l in e["lignes"]]
        self.assertAlmostEqual(sum(l["pv_realisee"] or 0 for l in lignes), 30.80 - 25.50 - 1.99, places=6)
        self.assertAlmostEqual(sum(l["dividendes"] or 0 for l in lignes), 0.18 - 0.02, places=6)


if __name__ == "__main__":
    unittest.main()
