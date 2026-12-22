# -*- coding: utf-8 -*-
"""
Tests de la phase 2 (watchlists) et des ajouts au tableau de bord, sans reseau.

    python -X utf8 -m unittest discover -s code/tests -v
"""

import unittest

import outils_test as O

import base
import patrimoine as pa
import watchlists as wl


class Base(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()


class TestListes(Base):
    def test_creer_renommer_dupliquer_supprimer(self):
        a = wl.creer("Semi-conducteurs")
        b = wl.creer("Défense")
        self.assertEqual([l["nom"] for l in wl.listes()], ["Semi-conducteurs", "Défense"])
        wl.renommer(a, "Semis")
        for t in ("NVDA", "ASML", "TSM"):
            wl.ajouter(a, t)
        wl.colorer(a, "ASML", "vert")
        copie = wl.dupliquer(a)
        self.assertEqual([t["ticker"] for t in wl.titres(copie)], ["NVDA", "ASML", "TSM"])
        self.assertEqual({t["ticker"]: t["couleur"] for t in wl.titres(copie)}["ASML"], "vert")
        self.assertEqual(wl.listes()[-1]["nom"], "Semis (copie)")
        wl.supprimer(a)
        self.assertNotIn(a, [l["id"] for l in wl.listes()])
        self.assertEqual(base.lire("SELECT * FROM watchlist_titres WHERE watchlist_id = ?", (a,)), [])  # cascade
        self.assertEqual(len(wl.titres(copie)), 3)   # la copie est independante
        self.assertTrue(b)

    def test_listes_illimitees(self):
        for i in range(60):
            wl.creer("Liste %d" % i)
        self.assertEqual(len(wl.listes()), 60)

    def test_ordre_des_listes_et_des_titres(self):
        a, b, c = wl.creer("A"), wl.creer("B"), wl.creer("C")
        wl.ordonner_listes([c, a, b])
        self.assertEqual([l["nom"] for l in wl.listes()], ["C", "A", "B"])
        for t in ("AAA", "BBB", "CCC", "DDD"):
            wl.ajouter(a, t)
        wl.ordonner_titres(a, ["DDD", "AAA", "CCC", "BBB"])
        self.assertEqual([t["ticker"] for t in wl.titres(a)], ["DDD", "AAA", "CCC", "BBB"])
        # Ordre partiel : les titres non cites gardent leur rang relatif, a la fin
        wl.ordonner_titres(a, ["BBB"])
        self.assertEqual([t["ticker"] for t in wl.titres(a)], ["BBB", "DDD", "AAA", "CCC"])

    def test_doublon_et_ticker_invalide(self):
        a = wl.creer("A")
        self.assertTrue(wl.ajouter(a, "msft"))
        self.assertFalse(wl.ajouter(a, "MSFT"))
        with self.assertRaises(base.ErreurBase):
            wl.ajouter(a, "pas un ticker !")
        with self.assertRaises(base.ErreurBase):
            wl.colorer(a, "MSFT", "fuchsia")

    def test_colonnes_par_liste(self):
        a, b = wl.creer("A"), wl.creer("B")
        self.assertEqual(wl.listes()[0]["colonnes"], wl.COLONNES_DEFAUT)
        wl.definir_colonnes(a, ["nom", "prix", "inconnue", "volume"])
        par_id = {l["id"]: l for l in wl.listes()}
        self.assertEqual(par_id[a]["colonnes"], ["nom", "prix", "volume"])
        self.assertEqual(par_id[b]["colonnes"], wl.COLONNES_DEFAUT)
        with self.assertRaises(base.ErreurBase):
            wl.definir_colonnes(a, ["inconnue"])

    def test_persistance_apres_redemarrage(self):
        chemin = O.nouvelle_base()
        a = wl.creer("Suivi")
        wl.ajouter(a, "AAPL")
        wl.colorer(a, "AAPL", "rouge")
        wl.definir_colonnes(a, ["nom", "per"])
        base.fermer(sauvegarder=False)
        base.ouvrir(chemin, sauvegarder=False)
        l = wl.listes()[0]
        self.assertEqual((l["nom"], l["colonnes"]), ("Suivi", ["nom", "per"]))
        self.assertEqual(wl.titres(a)[0]["couleur"], "rouge")


class TestCSV(Base):
    def test_aller_retour(self):
        a = wl.creer("A")
        for t, c in (("AAPL", "vert"), ("MC.PA", ""), ("^GSPC", "rouge")):
            wl.ajouter(a, t)
            if c:
                wl.colorer(a, t, c)
        csv_texte = wl.exporter_csv(a)
        b = wl.creer("B")
        r = wl.importer_csv(b, csv_texte.encode("utf-8-sig"))
        self.assertEqual(r["ajoutes"], 3)
        self.assertEqual([(t["ticker"], t["couleur"] or "") for t in wl.titres(b)],
                         [("AAPL", "vert"), ("MC.PA", ""), ("^GSPC", "rouge")])
        # Reimport : rien de neuf
        self.assertEqual(wl.importer_csv(b, csv_texte.encode())["deja_presents"], 3)

    def test_tickers_inconnus_refuses(self):
        a = wl.creer("A")
        r = wl.importer_csv(a, b"AAPL\nZZZZZZ\n!!\n", verifier=lambda ts: {"AAPL"})
        self.assertEqual(r["ajoutes"], 1)
        self.assertEqual(sorted(r["refuses"]), ["!!", "ZZZZZZ"])


class TestDonnees(Base):
    def test_lignes_sans_reseau(self):
        a = wl.creer("A")
        wl.ajouter(a, "COIN")
        wl.ajouter(a, "MA")
        wl.ajouter(a, "XXXX")
        cot = {"COIN": {"nom": "Coinbase", "prix": 173.16, "devise": "USD", "per": None, "bpa": -3.8,
                        "variation_jour": -10.6, "variation_jour_pct": -5.79, "rendement_dividende": 0.0},
               "MA": {"nom": "Mastercard", "prix": 617.42, "devise": "USD", "per": 33.9, "bpa": 18.2,
                      "rendement_dividende": 0.0056}}
        d = wl.donnees(a, cotations=cot, courbes={})
        par = {t["ticker"]: t for t in d["titres"]}
        self.assertTrue(par["COIN"]["per_ns"])            # benefices negatifs : n.s.
        self.assertIsNone(par["COIN"]["per"])
        self.assertAlmostEqual(par["MA"]["rendement"], 0.56)
        self.assertFalse(par["XXXX"]["trouve"])            # introuvable : signale, pas invente
        self.assertIsNone(par["XXXX"]["prix"])


class TestTableauDeBord(Base):
    def test_volatilite_30j(self):
        prix = [100.0 * (1.01 if i % 2 else 0.99) ** 1 for i in range(40)]
        v = pa.volatilite_30j("X", historique=lambda t: {"prix": prix})
        self.assertGreater(v, 0)
        self.assertIsNone(pa.volatilite_30j("X", historique=lambda t: {"prix": prix[:10]}))

    def test_historique_capital(self):
        cto = pa.compte_par_code("CTO")["id"]
        pa.modifier_compte(cto, suivre_especes=True)
        a = pa.enregistrer_instrument("AAA", "Societe A", devise="EUR", genre="EQUITY")
        pa.ajouter_transaction(cto, None, {"type": "DEPOT", "date": "2026-01-02", "montant": 1000, "devise": "EUR"})
        pa.ajouter_transaction(cto, a, {"type": "ACHAT", "date": "2026-01-05", "quantite": 10, "prix": 50,
                                        "frais": 1, "devise": "EUR"})
        serie = {"dates": ["2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07"],
                 "prix": [48.0, 50.0, 55.0, 60.0], "devise": "EUR"}
        h = pa.historique_capital(fx_historique=None, historique=lambda t: serie)
        par_date = dict(zip(h["dates"], h["total"]))
        # Les especes ne comptent jamais dans une enveloppe, meme avec l'ancien reglage
        self.assertNotIn("2026-01-02", par_date)                               # le depot seul n'ouvre rien
        self.assertAlmostEqual(par_date["2026-01-05"], 500.0)                  # 10 x 50
        self.assertAlmostEqual(par_date["2026-01-07"], 600.0)
        self.assertAlmostEqual(h["apports"][-1], 501.0)                        # l'achat (frais compris) est l'apport

    def test_composition_par_classe(self):
        """Valeur par classe et par jour : la somme des classes redonne la valeur de l'enveloppe."""
        cto = pa.compte_par_code("CTO")["id"]
        pa.modifier_compte(cto, suivre_especes=True)
        a = pa.enregistrer_instrument("AAA", "Societe A", devise="EUR", genre="EQUITY")
        b = pa.enregistrer_instrument("BBB", "Fonds B", devise="EUR", genre="ETF")
        pa.ajouter_transaction(cto, None, {"type": "DEPOT", "date": "2026-01-02", "montant": 1000, "devise": "EUR"})
        pa.ajouter_transaction(cto, a, {"type": "ACHAT", "date": "2026-01-05", "quantite": 10, "prix": 50, "devise": "EUR"})
        pa.ajouter_transaction(cto, b, {"type": "ACHAT", "date": "2026-01-06", "quantite": 2, "prix": 100, "devise": "EUR"})
        serie = {"dates": ["2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07"],
                 "prix": [50.0, 50.0, 100.0, 100.0], "devise": "EUR"}
        h = pa.historique_capital(fx_historique=None, historique=lambda t: serie)
        c = h["composition"]["CTO"]
        self.assertEqual(sorted(c), ["Actions en direct", "ETF et fonds"])   # pas d'especes : elles sont a part
        for j, total in enumerate(h["par_compte"]["CTO"]):
            if total is not None:
                self.assertAlmostEqual(sum(c[k][j] for k in c), total)
        j = h["dates"].index("2026-01-07")
        self.assertAlmostEqual(c["Actions en direct"][j], 1000.0)               # 10 x 100
        self.assertAlmostEqual(c["ETF et fonds"][j], 200.0)

    def test_historique_sans_especes(self):
        """Especes non suivies (defaut) : les achats sont les apports, les interets ignores."""
        cto = pa.compte_par_code("CTO")["id"]
        a = pa.enregistrer_instrument("AAA", "Societe A", devise="EUR", genre="EQUITY")
        pa.ajouter_transaction(cto, None, {"type": "DEPOT", "date": "2026-01-02", "montant": 1000, "devise": "EUR"})
        pa.ajouter_transaction(cto, None, {"type": "INTERETS", "date": "2026-01-03", "montant": 5, "devise": "EUR"})
        pa.ajouter_transaction(cto, a, {"type": "ACHAT", "date": "2026-01-05", "quantite": 10, "prix": 50,
                                        "frais": 1, "devise": "EUR"})
        serie = {"dates": ["2026-01-05", "2026-01-07"], "prix": [50.0, 60.0], "devise": "EUR"}
        h = pa.historique_capital(fx_historique=None, historique=lambda t: serie)
        self.assertEqual(h["dates"][0], "2026-01-05")          # pas de courbe vide avant le premier achat
        self.assertAlmostEqual(h["total"][-1], 600.0)
        self.assertAlmostEqual(h["apports"][-1], 501.0)


class TestCorrelationsActifs(Base):
    def test_matrice_tous_actifs(self):
        import datetime as dt
        jours = [(dt.date(2025, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(400)]
        ouvres = [d for d in jours if dt.date.fromisoformat(d).weekday() < 5]
        a = [100 * (1.01 if i % 2 else 0.99) ** (i % 7) for i in range(len(ouvres))]
        series = {
            "AAA": {"dates": ouvres, "prix": a},
            "BBB": {"dates": ouvres, "prix": [2 * x for x in a]},   # meme rendements que AAA
            "BTC": {"dates": jours, "prix": [50 + (i % 5) for i in range(len(jours))]},
            "NEUF": {"dates": ouvres[-10:], "prix": [10 + i for i in range(10)]},   # trop recent
        }
        def ligne(t, compte, especes=False, valeur=100.0, estime=False):
            return {"ticker": t, "nom": "Nom " + t, "compte": compte, "categorie": "Actions en direct",
                    "est_especes": especes, "valeur": valeur, "poids_global": 0.2, "prix_estime": estime}
        tableau = {"lignes": [ligne("AAA", "PEA"), ligne("AAA", "CTO"), ligne("BBB", "CTO"), ligne("BTC", "CTO"),
                              ligne("NEUF", "CTO"), ligne("EUR", "CTO", especes=True), ligne("PE", "CTO", estime=True),
                              ligne("SANS", "CTO")]}
        r = pa.correlations_actifs(tableau, historique=lambda t: series.get(t, {"dates": [], "prix": []}))
        un_an = [m for m in r["matrices"] if m["periode"] == "1 an"][0]
        self.assertEqual(un_an["tickers"], ["AAA", "BBB", "BTC", "NEUF"])   # dedoublonne, sans especes ni prix estime
        i, j = un_an["tickers"].index("AAA"), un_an["tickers"].index("BBB")
        self.assertAlmostEqual(un_an["matrice"][i][j], 1.0, places=6)
        k = un_an["tickers"].index("NEUF")
        self.assertIsNone(un_an["matrice"][i][k])   # 9 rendements communs < seuil : vide, pas invente
        self.assertEqual(r["comptes"]["AAA"], ["PEA", "CTO"])
        self.assertAlmostEqual(r["poids"]["AAA"], 0.4)
        self.assertEqual(r["sans_historique"], ["SANS"])


if __name__ == "__main__":
    unittest.main()
