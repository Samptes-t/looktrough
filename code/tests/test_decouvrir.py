# -*- coding: utf-8 -*-
"""Page Discover : lecture de la liste officielle du Nikkei et classement du jour (sans reseau)."""

import unittest

import outils_test as O  # noqa: F401

import decouvrir as D


class TestDecouvrir(unittest.TestCase):
    def test_lire_nikkei(self):
        page = """<tr>
                        <td>4062</td>
                        <td>IBIDEN CO., LTD.</td>
                </tr><tr><td>285A</td><td>KIOXIA HOLDINGS &amp; CO</td></tr><tr><td>4062</td><td>doublon</td></tr>"""
        self.assertEqual(D.lire_nikkei(page), [("4062.T", "IBIDEN CO., LTD."), ("285A.T", "KIOXIA HOLDINGS & CO")])

    def test_ticker_classe_actions(self):
        self.assertEqual(D._ticker_yahoo("BRK.B"), "BRK-B")
        self.assertEqual(D._ticker_yahoo("MC.PA"), "MC.PA")
        self.assertEqual(D._ticker_yahoo("AAPL"), "AAPL")

    def test_classement_sans_inventer(self):
        cot = [{"ticker": "A", "prix": 10, "variation_jour_pct": 5.0},
               {"ticker": "B", "prix": 10, "variation_jour_pct": -2.0},
               {"ticker": "C", "prix": 10, "variation_jour_pct": None},           # pas de variation lue
               {"ticker": "D", "prix": 10, "variation_jour_pct": 9.0, "perime": True},   # ancien cours
               {"ticker": "E", "prix": 10, "variation_jour_pct": 0.0},
               {"ticker": "F", "prix": 10, "variation_jour_pct": 1.0}]
        c = D.classement(cot, nombre=5)
        self.assertEqual([q["ticker"] for q in c["hausses"]], ["A", "F"])
        self.assertEqual([q["ticker"] for q in c["baisses"]], ["B"])
        self.assertEqual((c["classes"], c["ecartes"], c["en_hausse"], c["en_baisse"]), (4, 2, 2, 1))


class TestExpositionsIndirectes(unittest.TestCase):
    """Discover → vos 10 premières expositions via vos fonds (12/12/2026)."""

    def _resultat(self):
        def sj(t, nom, poids, sources, pays="Etats-Unis", **x):
            return dict({"ticker": t, "nom": nom, "poids": poids, "sources": sources, "via": list(sources), "pays": pays}, **x)
        return {
            "valeur_perimetre": 10000.0, "calcule_le": "12/12/2026 19:00",
            "lignes": [{"ticker": "META", "nom": "Meta Platforms, Inc.", "composition": {"type_source": "direct"}},
                       {"ticker": "GOOGL", "nom": "Alphabet Inc.", "composition": {"type_source": "direct"}},
                       {"ticker": "IWDA.L", "nom": "iShares Core MSCI World", "composition": {"type_source": "composite"}},
                       {"ticker": "CSSX5E.MI", "nom": "Euro Stoxx 50", "composition": {"type_source": "wikipedia"}}],
            "transparence": {"sous_jacents": [
                sj("META", "META PLATFORMS INC CLASS A", 8.0, {"META": 7.5, "IWDA.L": 0.5}),
                sj(None, "OR", 7.0, {"IGLN.L": 7.0}, pays="Or", matiere="or"),
                sj("AAPL", "APPLE INC", 3.0, {"IWDA.L": 1.0, "PSP5.PA": 2.0}),
                sj("GOOG", "ALPHABET INC CL C", 2.0, {"IWDA.L": 2.0}),          # même société que GOOGL détenue
                sj("ASML.AS", "ASML Holding", 1.5, {"CSSX5E.MI": 1.5}, pays="Zone euro"),
                sj("OR", "L'OREAL", 1.0, {"CSSX5E.MI": 1.0}, pays="Zone euro"),  # code local : pas de cours sûr
            ]},
        }

    def test_selection_et_effet(self):
        cot = {"AAPL": {"prix": 200.0, "variation_jour_pct": 2.0, "nom": "Apple Inc."},
               "ASML.AS": {"prix": 900.0, "variation_jour_pct": -1.0, "perime": True},
               "OR": {"prix": 30.0, "variation_jour_pct": 5.0}}
        E = D.expositions_indirectes(self._resultat(), cot)
        self.assertEqual([x["ticker"] for x in E["lignes"]], ["AAPL", "ASML.AS", "OR"])
        a = E["lignes"][0]
        self.assertEqual(a["nom"], "Apple Inc.")
        self.assertEqual([v["ticker"] for v in a["via"]], ["PSP5.PA", "IWDA.L"])   # plus forte contribution d'abord
        self.assertAlmostEqual(a["montant"], 300.0)
        self.assertAlmostEqual(a["effet"], 300.0 * 2.0 / 102.0)
        self.assertIsNone(E["lignes"][1]["variation_pct"])      # ancien cours : jamais affiché comme du jour
        self.assertEqual(E["lignes"][2]["raison"], "cotation non reconnue avec certitude")
        self.assertIsNone(E["lignes"][2]["variation_pct"])      # « OR » à Paris n'est pas le ticker US OR
        self.assertAlmostEqual(E["effet_total"], a["effet"])
        self.assertAlmostEqual(E["poids_total"], 5.5)

    def test_classes_regroupees_et_ticker_yahoo(self):
        R = self._resultat()
        R["lignes"] = R["lignes"][:1] + R["lignes"][2:]            # Alphabet plus détenue en direct
        R["transparence"]["sous_jacents"] += [
            {"ticker": "GOOGL", "nom": "ALPHABET INC CL A", "poids": 2.5, "sources": {"IWDA.L": 2.5}, "pays": "Etats-Unis"},
            {"ticker": "BRK.B", "nom": "BERKSHIRE HATHAWAY INC CL B", "poids": 0.2, "sources": {"IWDA.L": 0.2}, "pays": "Etats-Unis"}]
        E = D.expositions_indirectes(R, {}, nombre=10)
        alpha = [x for x in E["lignes"] if x["ticker"] in ("GOOG", "GOOGL")]
        self.assertEqual(len(alpha), 1)
        self.assertAlmostEqual(alpha[0]["poids"], 4.5)
        self.assertIn("BRK-B", [x["ticker"] for x in E["lignes"]])

    def test_cle_societe(self):
        self.assertEqual(D.cle_societe("ALPHABET INC CL C"), D.cle_societe("Alphabet Inc."))
        self.assertEqual(D.cle_societe("MASTERCARD INC   A"), D.cle_societe("Mastercard Incorporated"))
        self.assertEqual(D.cle_societe("E.ON SE"), "EON")
        self.assertEqual(D.cle_societe("L'Oréal S.A."), D.cle_societe("LOREAL"))
        self.assertNotEqual(D.cle_societe("Meta Platforms"), D.cle_societe("Microsoft Corp"))


if __name__ == "__main__":
    unittest.main()
