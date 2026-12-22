# -*- coding: utf-8 -*-
"""
Tests de la phase 1 (criteres de la section 10 du cahier des charges).

Lancement, depuis le dossier du projet :

    python -X utf8 -m unittest discover -s code/tests -v

Sans reseau par defaut. LOOKTROUGH_TESTS_RESEAU=1 active en plus les tests
qui interrogent Yahoo et State Street (S&P 500 reel, ~500 titres).
LOOKTROUGH_EXCEL_REEL=<chemin> fait aussi lire le vrai classeur.
"""

import datetime
import json
import os
import subprocess
import unittest
from unittest import mock

import outils_test as O

import base
import import_courtiers
import import_excel
import indices
import marche
import patrimoine as pa
import portefeuille as pf
import reseau


def importer_classeur_test(date="2026-10-18"):
    positions = import_excel.lire_classeur(O.fabriquer_classeur())
    import_excel.proposer(positions, recherche=O.recherche_figee, cotations=O.cotations_figees())
    choix = []
    for p in positions:
        c = next(x for x in p["candidats"] if x["ticker"] == p["choix"])
        choix.append(dict(p, ticker=p["choix"], nom=c["nom"], devise=c["devise"],
                          type=c["type"], place=c["place"]))
    return positions, import_excel.enregistrer(choix, date)


def tableau_fige():
    return pa.tableau_de_bord(fx_historique=None, infos={
        "cotations": O.cotations_figees(), "profils": {}, "changes": O.CHANGES_FIGES})


class Base(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()


# ---------------------------------------------------------------------------
# 1. Import de l'Excel
# ---------------------------------------------------------------------------

class TestImportExcel(Base):
    def test_21_positions_sans_perte(self):
        positions = import_excel.lire_classeur(O.fabriquer_classeur())
        self.assertEqual(len(positions), 21)
        compte = {}
        for p in positions:
            compte[p["enveloppe"]] = compte.get(p["enveloppe"], 0) + 1
        self.assertEqual(compte, {"CTO": 15, "PEA": 5, "CRYPTO": 1})
        # Le titre de section et la ligne TOTAL ne sont pas des positions
        self.assertNotIn("TOTAL PORTEFEUILLE", [p["enveloppe"] for p in positions])

    def test_codes_mic_lus(self):
        positions = {p["code"]: p for p in import_excel.lire_classeur(O.fabriquer_classeur())}
        self.assertEqual(positions["DFNS"]["mic"], "XPAR")
        self.assertEqual(positions["SSUN"]["mic"], "XFRA")
        self.assertIsNone(positions["GPEA"]["mic"])

    def test_tous_rattaches_et_confirmes(self):
        positions, resume = importer_classeur_test()
        for p in positions:
            attendu = O.ticker_attendu(p["code"], p["mic"])
            self.assertEqual(p["choix"], attendu, p["code"])
        self.assertEqual(resume["positions"], 21)
        self.assertEqual(resume["ignorees"], [])
        self.assertEqual(len(pa.positions_initiales()), 21)
        # Le choix suit le cours, pas l'ordre de la table MIC (SPPW.F a un cours faux)
        self.assertEqual(next(p for p in positions if p["code"] == "SPPW")["choix"], "SPPW.DE")

    def test_ticker_fondamentaux_samsung(self):
        positions, _ = importer_classeur_test()
        ssun = next(p for p in positions if p["code"] == "SSUN")
        self.assertEqual(ssun["ticker_fondamentaux"], "005930.KS")
        self.assertIsNotNone(ssun["alerte"])
        self.assertEqual(pa.instrument_par_ticker("SSUN.F")["ticker_fondamentaux"], "005930.KS")

    def test_reimport_sans_doublon(self):
        importer_classeur_test()
        importer_classeur_test()
        self.assertEqual(len(pa.positions_initiales()), 21)
        self.assertEqual(len(pa.instruments()), 21)

    @unittest.skipUnless(os.environ.get("LOOKTROUGH_EXCEL_REEL"), "classeur reel non fourni")
    def test_classeur_reel(self):
        with open(os.environ["LOOKTROUGH_EXCEL_REEL"], "rb") as f:
            positions = import_excel.lire_classeur(f.read())
        self.assertEqual(len(positions), 21)


# ---------------------------------------------------------------------------
# 2. Sommes et poids
# ---------------------------------------------------------------------------

class TestSommes(Base):
    def test_invariants(self):
        importer_classeur_test()
        T = tableau_fige()
        somme_env = sum(e["valeur"] for e in T["enveloppes"] if e["valeur"])
        self.assertAlmostEqual(somme_env, T["valeur_totale"], places=8)
        self.assertAlmostEqual(sum(l["poids_global"] for l in T["lignes"]), 100.0, places=8)
        for code in ("CTO", "PEA", "CRYPTO"):
            self.assertAlmostEqual(sum(l["poids_compte"] for l in T["lignes"] if l["compte"] == code),
                                   100.0, places=8)
        # Valeur attendue recalculee a la main
        attendu = sum(q * c * O.CHANGES_FIGES[d]["taux"] for _, _, _, q, c, d, _, _ in O.LIGNES_CLASSEUR)
        self.assertAlmostEqual(T["valeur_totale"], attendu, places=6)

    def test_categories(self):
        importer_classeur_test()
        T = tableau_fige()
        cat = {l["ticker"]: l["categorie"] for l in T["lignes"]}
        self.assertEqual(cat["GOOGL"], "Actions en direct")
        self.assertEqual(cat["IWDA.AS"], "ETF et fonds")
        self.assertEqual(cat["IGLN.L"], "Matières premières")  # ETC sur l'or (type EQUITY chez Yahoo) : la matière, pas un fonds d'actions
        self.assertEqual(cat["BTC-EUR"], "Crypto")

    def test_ligne_sans_cours_exclue_et_signalee(self):
        importer_classeur_test()
        cot = O.cotations_figees()
        del cot["MA"]
        T = pa.tableau_de_bord(fx_historique=None, infos={"cotations": cot, "profils": {},
                                                          "changes": O.CHANGES_FIGES})
        ma = next(l for l in T["lignes"] if l["ticker"] == "MA")
        self.assertIsNone(ma["valeur"])                       # jamais 0
        self.assertTrue(any("MA" in a for a in T["alertes"]))
        self.assertAlmostEqual(sum(l["poids_global"] for l in T["lignes"] if l["valeur"]), 100.0)


# ---------------------------------------------------------------------------
# 3. PSP5 rattache au S&P 500
# ---------------------------------------------------------------------------

class TestSwap(unittest.TestCase):
    def test_psp5_rattache_sp500(self):
        r = indices.identifier("Amundi PEA S&P 500 UCITS ETF Acc", "PSP5.PA")
        self.assertEqual(r["indice"]["id"], "SP500")
        self.assertIn(r["confiance"], ("Certaine", "Bonne"))

    def test_meud_eabe_approchants(self):
        r = indices.identifier("Amundi Core Stoxx Europe 600 UCITS ETF Acc", "MEUD.MI")
        self.assertEqual((r["indice"]["id"], r["confiance"]), ("STOXX600", "Approchante"))
        r = indices.identifier("Amundi MSCI Europe Climate Paris Aligned UCITS ETF Acc", "EABE.DE")
        self.assertEqual((r["indice"]["id"], r["confiance"]), ("MSCI_EUROPE", "Approchante"))

    @unittest.skipUnless(O.RESEAU, "test reseau (LOOKTROUGH_TESTS_RESEAU=1)")
    def test_composition_sp500_reelle(self):
        import composition
        c = composition.composition_indice("SP500")
        self.assertTrue(480 <= len(c["lignes"]) <= 520)
        self.assertTrue(c["complet"])


# ---------------------------------------------------------------------------
# 4 et 5. Transparence : additivite et titres en double
# ---------------------------------------------------------------------------

def _ligne_pf(ticker, poids, composition):
    return {"ticker": ticker, "poids": poids, "composition": composition,
            "profil": {}, "est_fonds": True, "nom": ticker}


def _compo(lignes, genre="ssga"):
    return {"type_source": genre, "couverture": 100.0, "lignes": lignes, "secteurs": {}, "id": None}


class TestTransparence(unittest.TestCase):
    def setUp(self):
        self.p1 = mock.patch.object(marche, "lot_cotations", return_value={})
        self.p1.start()

    def tearDown(self):
        self.p1.stop()

    def _vue(self, lignes, poids):
        return pf.transparence({"lignes": lignes}, poids=poids)

    def test_global_somme_ponderee_des_enveloppes(self):
        etf_monde = _compo([{"ticker": "AAPL", "poids": 5.0}, {"ticker": "MSFT", "poids": 4.0},
                            {"ticker": "AUTRE", "poids": 91.0}])
        etf_us = _compo([{"ticker": "AAPL", "poids": 7.0}, {"ticker": "NVDA", "poids": 6.0},
                         {"ticker": "RESTE", "poids": 87.0}])
        direct = _compo([{"ticker": "AAPL", "poids": 100.0}], "direct")
        # Valeurs en euros (poids du jour) de chaque ligne, par enveloppe
        cto = {"MONDE": 600.0, "AAPL": 150.0}
        pea = {"US": 400.0, "MONDE": 50.0}
        compos = {"MONDE": etf_monde, "US": etf_us, "AAPL": direct}

        def vue(valeurs):
            lignes = [_ligne_pf(t, 0, compos[t]) for t in valeurs]
            return self._vue(lignes, valeurs)

        v_cto, v_pea = vue(cto), vue(pea)
        global_valeurs = {}
        for d in (cto, pea):
            for t, v in d.items():
                global_valeurs[t] = global_valeurs.get(t, 0.0) + v
        v_glob = vue(global_valeurs)

        w_cto = sum(cto.values()) / sum(global_valeurs.values())
        w_pea = 1.0 - w_cto
        expo = lambda v: {s["ticker"]: s["poids"] for s in v["sous_jacents"]}
        e_cto, e_pea, e_glob = expo(v_cto), expo(v_pea), expo(v_glob)
        for titre in set(e_cto) | set(e_pea):
            attendu = w_cto * e_cto.get(titre, 0.0) + w_pea * e_pea.get(titre, 0.0)
            self.assertAlmostEqual(e_glob[titre], attendu, places=10, msg=titre)

    def test_titre_direct_et_via_etf_une_seule_fois(self):
        lignes = [_ligne_pf("META", 0, _compo([{"ticker": "META", "poids": 100.0}], "direct")),
                  _ligne_pf("PSP5.PA", 0, _compo([{"ticker": "META", "poids": 3.0},
                                                  {"ticker": "X", "poids": 97.0}]))]
        v = self._vue(lignes, {"META": 10.0, "PSP5.PA": 90.0})
        metas = [s for s in v["sous_jacents"] if s["ticker"] == "META"]
        self.assertEqual(len(metas), 1)
        self.assertAlmostEqual(metas[0]["poids"], 10.0 + 90.0 * 0.03)
        self.assertEqual(sorted(metas[0]["via"]), ["META", "PSP5.PA"])
        self.assertIn("META", [d["ticker"] for d in v["doublons"]])

    def test_lignes_perimetre_regroupe(self):
        T = {"lignes": [
            {"ticker": "A", "compte": "CTO", "valeur": 10.0, "quantite": 1.0},
            {"ticker": "A", "compte": "PEA", "valeur": 5.0, "quantite": 2.0},
            {"ticker": "B", "compte": "PEA", "valeur": 7.0, "quantite": 1.0},
            {"ticker": "C", "compte": "PEA", "valeur": None, "quantite": 1.0}]}
        g = {l["ticker"]: l for l in pa.lignes_perimetre("GLOBAL", T)}
        self.assertEqual(g["A"]["valeur"], 15.0)
        self.assertEqual(g["A"]["comptes"], ["CTO", "PEA"])
        self.assertNotIn("C", g)
        self.assertEqual([l["ticker"] for l in pa.lignes_perimetre("COMPTE:CTO", T)], ["A"])


# ---------------------------------------------------------------------------
# 6. P/E harmonique et notation n.s.
# ---------------------------------------------------------------------------

class TestPER(unittest.TestCase):
    def test_moyenne_harmonique(self):
        lignes = []
        for poids, per, bpa in ((50, 10.0, 1), (30, 20.0, 1), (20, 40.0, 1)):
            statut, valeur = pa.statut_per(per, bpa)
            lignes.append({"poids": poids, "per": valeur, "per_statut": statut})
        r = pa.per_harmonique(lignes)
        attendu = 100.0 / (50 / 10.0 + 30 / 20.0 + 20 / 40.0)   # = 14,2857...
        self.assertAlmostEqual(r["valeur"], attendu, places=10)
        self.assertLess(r["valeur"], (50 * 10 + 30 * 20 + 20 * 40) / 100.0)  # < arithmetique (19)
        self.assertEqual(r["couverture"], 100.0)
        self.assertEqual(r["mediane"], 20.0)

    def test_negatifs_exclus_et_couverture(self):
        self.assertEqual(pa.statut_per(None, -3.8), ("n.s.", None))   # Coinbase
        self.assertEqual(pa.statut_per(-5.0, None), ("n.s.", None))
        self.assertEqual(pa.statut_per(None, None), ("n.d.", None))   # Samsung
        self.assertEqual(pa.statut_per(0, 1.0), ("n.s.", None))
        lignes = [{"poids": 62.0, "per": 20.0, "per_statut": "ok"},
                  {"poids": 30.0, "per": None, "per_statut": "n.s."},
                  {"poids": 8.0, "per": None, "per_statut": "n.d."}]
        r = pa.per_harmonique(lignes)
        self.assertAlmostEqual(r["valeur"], 20.0)
        self.assertAlmostEqual(r["couverture"], 62.0)
        self.assertEqual((r["exclues_ns"], r["exclues_nd"]), (1, 1))

    def test_poche_dans_le_tableau(self):
        O.nouvelle_base()
        importer_classeur_test()
        T = tableau_fige()
        coin = next(l for l in T["lignes"] if l["ticker"] == "COIN")
        self.assertEqual(coin["per_statut"], "n.s.")
        ssun = next(l for l in T["lignes"] if l["ticker"] == "SSUN.F")
        self.assertEqual(ssun["per_statut"], "n.d.")     # fondamentaux lus sur 005930.KS
        self.assertEqual(ssun["ticker_fondamentaux"], "005930.KS")
        per = T["stock_picking"]["per"]
        self.assertEqual(per["exclues_ns"], 3)           # COIN, UEC, ALFOR
        self.assertLess(per["couverture"], 100.0)


# ---------------------------------------------------------------------------
# 7. Import CSV sans doublon
# ---------------------------------------------------------------------------

def _sans_reseau(texte):
    return []


class TestImportCSV(Base):
    def setUp(self):
        super().setUp()
        # Les titres du jeu d'essai existent deja : aucun appel a Yahoo
        pa.enregistrer_instrument("TESTA", "Societe Test A", devise="EUR", genre="EQUITY")
        pa.enregistrer_instrument("TESTB", "Societe Test B", devise="USD", genre="EQUITY")

    def fichier(self):
        with open(os.path.join(O.DOSSIER_FIXTURES, "transactions_test.csv"), "rb") as f:
            return f.read()

    def analyser(self):
        return import_courtiers.analyser(self.fichier(), "looktrough_csv", recherche=_sans_reseau)

    def test_double_import(self):
        a1 = self.analyser()
        r1 = import_courtiers.valider(a1, "looktrough_csv")
        self.assertGreater(r1["ajoutees"], 0)
        n = len(pa.transactions())
        a2 = self.analyser()
        self.assertEqual(a2["rapport"]["nouvelle"], 0)
        self.assertEqual(a2["rapport"]["doublon"], r1["ajoutees"])
        r2 = import_courtiers.valider(a2, "looktrough_csv")
        self.assertEqual(r2["ajoutees"], 0)
        self.assertEqual(len(pa.transactions()), n)

    def test_lignes_invalides_signalees(self):
        a = self.analyser()
        statuts = {r["ligne"]: r["statut"] for r in a["lignes"]}
        self.assertIn("erreur", statuts.values())        # ligne volontairement fausse
        self.assertIn("a_rattacher", statuts.values())   # titre sans ticker ni ISIN connu

    def test_detection_automatique(self):
        def lire(nom):
            with open(os.path.join(O.DOSSIER_FIXTURES, nom), "rb") as f:
                return f.read()
        self.assertEqual(import_courtiers.detecter(lire("tr_test.csv")), "trade_republic")
        self.assertEqual(import_courtiers.detecter(lire("bourso_test.csv")), "boursobank")
        self.assertEqual(import_courtiers.detecter(self.fichier()), "looktrough_csv")
        with self.assertRaises(import_courtiers.ErreurImport):
            import_courtiers.analyser(self.fichier(), "trade_republic")   # mauvaise source choisie


class TestTradeRepublic(Base):
    """Extrait anonymise d'un vrai export Trade Republic (structure inchangee)."""

    def setUp(self):
        super().setUp()
        cto = pa.compte_par_code("CTO")["id"]
        # Situation de l'utilisateur apres l'import Excel : IWDA.AS et le titre A
        # sont declares, le second avec une quantite tronquee a 4 decimales.
        self.iwda = pa.enregistrer_instrument("IWDA.AS", "iShares Core MSCI World", devise="EUR", genre="ETF")
        self.aaa = pa.enregistrer_instrument("AAA", "Societe Test", devise="USD", genre="EQUITY")
        pa.enregistrer_instrument("BTC-EUR", "Bitcoin EUR", devise="EUR", genre="CRYPTOCURRENCY")
        for iid, q in ((self.iwda, 0.5), (self.aaa, 0.1499)):
            pa.definir_position_initiale(cto, iid, q, "2026-10-18", source="excel")
            pa.declarer_quantite(cto, iid, q, "2026-10-18", source="excel")
        with open(os.path.join(O.DOSSIER_FIXTURES, "tr_test.csv"), "rb") as f:
            self.octets = f.read()

    def recherche(self, texte):
        return {"IE00B4L5Y983": [{"ticker": "IWDA.L", "place": "London"}]}.get(texte, [])

    def analyser(self, rattachements=None):
        return import_courtiers.analyser(self.octets, "auto", "CTO", rattachements=rattachements,
                                         recherche=self.recherche)

    def test_classement_des_lignes(self):
        a = self.analyser()
        self.assertEqual(a["adaptateur"], "trade_republic")
        par_ligne = {r["ligne"]: r for r in a["lignes"]}
        self.assertEqual(par_ligne[9]["statut"], "ignoree")                    # migration
        self.assertEqual(par_ligne[10]["statut"], "ignoree")
        self.assertEqual(par_ligne[12]["statut"], "ignoree")                   # prepaiement
        self.assertIn("non reconnu", par_ligne[16]["raison"])                  # type inconnu montre
        self.assertEqual(par_ligne[14]["statut"], "a_rattacher")               # fonds non cote
        div = next(r for r in a["lignes"] if r["brut"].get("type") == "DIVIDENDE")
        self.assertAlmostEqual(div["transaction"]["montant"], 0.10)
        self.assertAlmostEqual(div["transaction"]["taxe"], 0.02)

    def test_compte_inconnu_signale(self):
        # Fichier vu : account_type « DEFAULT » partout, aucun avertissement
        self.assertFalse(any("account_type" in a for a in self.analyser()["avertissements"]))
        texte = self.octets.decode("utf-8-sig")
        if "DEFAULT" not in texte:
            self.skipTest("extrait sans colonne account_type")
        self.octets = texte.replace("DEFAULT", "ISA", 1).encode("utf-8")
        self.assertTrue(any("ISA × 1" in a for a in self.analyser()["avertissements"]))

    def test_pea_split_echange(self):
        """Export avec compte-titres, PEA et crypto (structure d'un vrai fichier, valeurs inventees)."""
        entete = ('"datetime","date","account_type","category","type","asset_class","name","symbol","shares","price",'
                  '"amount","fee","tax","currency","original_amount","original_currency","fx_rate","description","transaction_id"')
        def l(dt, compte, cat, genre, classe, isin, parts, prix, montant, ident):
            return '"%s","%s","%s","%s","%s","%s","","%s","%s","%s","%s","","","EUR","","","","","%s"' % (
                dt, dt[:10], compte, cat, genre, classe, isin, parts, prix, montant, ident)
        lignes = [entete,
                  l("2025-01-02T10:00:00Z", "DEFAULT", "CASH", "CUSTOMER_INBOUND", "", "", "", "", "500", "a1"),
                  l("2025-01-03T10:00:00Z", "DEFAULT", "TRADING", "BUY", "STOCK", "US0000000001", "1", "100", "-100", "a2"),
                  l("2025-01-04T10:00:00Z", "DEFAULT", "CORPORATE_ACTION", "STOCK_SPLIT", "STOCK", "US0000000001", "9", "", "", "a3"),
                  l("2025-01-05T10:00:00Z", "DEFAULT", "TRADING", "BUY", "STOCK", "DE0000000001", "2", "10", "-20", "a4"),
                  l("2025-01-06T10:00:00Z", "DEFAULT", "CORPORATE_ACTION", "EXCHANGE", "STOCK", "DE0000000001", "-2", "", "", "a5"),
                  l("2025-01-06T10:00:00Z", "DEFAULT", "CORPORATE_ACTION", "EXCHANGE", "STOCK", "DE0000000002", "2", "", "", "a6"),
                  l("2025-01-07T10:00:00Z", "DEFAULT", "CASH", "TRANSFER_OUT", "", "", "", "", "-150", "a7"),
                  l("2025-01-07T10:00:00Z", "PEA", "CASH", "TRANSFER_IN", "", "", "", "", "150", "a8"),
                  l("2025-01-08T10:00:00Z", "PEA", "TRADING", "BUY", "FUND", "FR0000000001", "1", "140", "-140", "a9"),
                  l("2025-01-09T10:00:00Z", "PEA", "CASH", "PEA_MARKETING", "", "", "", "", "1", "a10"),
                  l("2025-01-10T10:00:00Z", "DEFAULT", "TRADING", "BUY", "CRYPTO", "BTC", "0.001", "50000", "-50", "a11")]
        self.octets = "\n".join(lignes).encode("utf-8")
        pa.creer_compte("PEA-TR", "PEA Trade Republic", "PEA", "Trade Republic")
        E = {e["cle"]: e for e in import_courtiers.enveloppes_du_fichier(self.octets, "trade_republic")}
        self.assertEqual(set(E), {"defaut", "pea", "crypto"})
        self.assertEqual(E["pea"]["proposition"], "PEA-TR")              # meme type, meme courtier
        a = import_courtiers.analyser(self.octets, "trade_republic", recherche=self.recherche,
                                      cibles={"defaut": "CTO", "pea": "PEA-TR", "crypto": "CRYPTO"})
        par_id = {r["brut"]["id_externe"]: r["brut"] for r in a["lignes"] if r["statut"] != "ignoree"}
        self.assertEqual(par_id["tr:a8"]["compte"], "PEA-TR")
        self.assertEqual(par_id["tr:a8"]["type"], "DEPOT")
        self.assertEqual(par_id["tr:a7"]["type"], "RETRAIT")
        self.assertEqual(par_id["tr:a9"]["compte"], "PEA-TR")
        self.assertEqual(par_id["tr:a10"]["type"], "INTERETS")
        self.assertEqual((par_id["tr:a3"]["type"], par_id["tr:a3"]["quantite"], par_id["tr:a3"]["prix"]), ("ACHAT", 9.0, 0.0))
        self.assertEqual((par_id["tr:a5"]["type"], par_id["tr:a5"]["prix"]), ("VENTE", 10.0))   # prix moyen d'achat
        self.assertEqual((par_id["tr:a6"]["type"], par_id["tr:a6"]["prix"]), ("ACHAT", 10.0))
        self.assertEqual(par_id["tr:a11"]["compte"], "CRYPTO")
        self.assertFalse(a["avertissements"])

    def test_pea_sans_enveloppe_signale(self):
        texte = self.octets.decode("utf-8-sig")
        if "DEFAULT" not in texte:
            self.skipTest("extrait sans colonne account_type")
        self.octets = texte.replace("DEFAULT", "PEA", 1).encode("utf-8")
        a = import_courtiers.analyser(self.octets, "trade_republic", recherche=self.recherche, cibles={"defaut": "CTO"})
        self.assertTrue(any("contient un PEA" in x for x in a["avertissements"]))

    def test_enveloppe_a_creer_proposee(self):
        """Aucune enveloppe du bon type a proposer : une nouvelle est proposee, nom compris
        (regression du 13/12 : « 'tuple' object has no attribute 'strip' »)."""
        texte = self.octets.decode("utf-8-sig")
        if "DEFAULT" not in texte:
            self.skipTest("extrait sans colonne account_type")
        self.octets = texte.replace("DEFAULT", "PEA", 1).encode("utf-8")
        pea = pa.compte_par_code("PEA")["id"]
        pa.modifier_compte(pea, courtier="BoursoBank")
        pa.creer_compte("PEA-B2", "Second PEA", "PEA", "BoursoBank")
        E = {e["cle"]: e for e in import_courtiers.enveloppes_du_fichier(self.octets, "trade_republic")}
        n = E["pea"]["a_creer"]
        self.assertIsNone(E["pea"]["proposition"])
        self.assertEqual((n["code"], n["type"], n["nom"]), ("PEA-TR", "PEA", "PEA Trade Republic"))

    def test_rattachements_proposes(self):
        t = {e["cle"]: e for e in self.analyser()["titres"]}
        self.assertEqual(t["IE00B4L5Y983"]["choix"], "IWDA.AS")                # meme racine, autre place
        self.assertEqual(t["US0000000AAA"]["choix"], "AAA")                    # quantite declaree tronquee
        self.assertIn("Quantité", t["US0000000AAA"]["raison"])
        self.assertEqual(t["BTC-EUR"]["choix"], "BTC-EUR")
        self.assertIsNone(t["LU0000000PE1"]["choix"])

    def test_import_complet_et_soldes(self):
        a = self.analyser({"LU0000000PE1": import_courtiers.NON_COTE})
        self.assertEqual(a["rapport"]["a_rattacher"], 0)
        r = import_courtiers.valider(a, "trade_republic")
        self.assertEqual(r["ajoutees"], a["rapport"]["nouvelle"])
        # Reimport : rien de neuf
        self.assertEqual(self.analyser({"LU0000000PE1": import_courtiers.NON_COTE})["rapport"]["nouvelle"], 0)

        # Les especes ne comptent dans aucune enveloppe : elles sont dans la tresorerie
        etats = {e["compte"]["code"]: e for e in pa.etat_comptes(None)}
        self.assertIsNone(etats["CTO"]["solde_especes"])
        crypto = etats["CRYPTO"]
        # La crypto est dans son enveloppe, payee par un transfert interne depuis le CTO
        self.assertEqual([l["instrument"]["ticker"] for l in crypto["lignes"]], ["BTC-EUR"])
        especes = {e["code"]: e["especes"] for e in pa.tresorerie_rapide(None)["par_enveloppe"]}
        self.assertAlmostEqual(especes["CRYPTO"], 0.0, places=6)
        # 500 - 51 - 38,5 + 0,35 - 20 + 0,08 - 91 + (50,5 - 0,5) + 0,6 - 60 + (20 - 1)
        self.assertAlmostEqual(especes["CTO"], 309.53, places=6)
        # L'ISIN est desormais memorise sur l'instrument existant
        self.assertEqual(pa.instrument_par_ticker("IWDA.AS")["isin"], "IE00B4L5Y983")
        self.assertEqual(pa.instrument_par_ticker("LU0000000PE1")["type"], "NON_COTE")
        self.assertEqual(pa.instrument_par_ticker("LU0000000PE1")["exclu"], 1)   # exclu d'office

    def test_reconstruction_de_l_enveloppe(self):
        import_courtiers.valider(self.analyser({"LU0000000PE1": import_courtiers.NON_COTE}), "trade_republic")
        statuts = {l["ticker"]: l["statut"] for l in pa.reconciliation()}
        self.assertEqual(statuts["IWDA.AS"], "ok")
        self.assertEqual(statuts["AAA"], "arrondi")          # 0,15 reconstitue, 0,1499 declare
        self.assertEqual(statuts["LU0000000PE1"], "exclu")          # detenu, exclu des calculs
        resume = pa.reconstruire_compte(pa.compte_par_code("CTO")["id"])
        self.assertEqual(resume, {"supprimees": 2, "corrigees": 0})
        cto = next(e for e in pa.etat_comptes(None) if e["compte"]["code"] == "CTO")
        self.assertEqual(cto["mode"], "transactions")
        q = {l["instrument"]["ticker"]: l["quantite"] for l in cto["lignes"]}
        self.assertAlmostEqual(q["AAA"], 0.15)
        self.assertNotIn("LU0000000PE1", q)
        self.assertAlmostEqual(cto["exclus"][0]["quantite"], 0.6)

    def test_non_cote_valorise_au_dernier_prix(self):
        import_courtiers.valider(self.analyser({"LU0000000PE1": import_courtiers.NON_COTE}), "trade_republic")
        pa.reconstruire_compte(pa.compte_par_code("CTO")["id"])
        infos = {"cotations": {}, "profils": {}, "changes": {"EUR": {"taux": 1.0}}}
        T = pa.tableau_de_bord(fx_historique=None, infos=infos)
        # Par defaut : ni le fonds non cote ni les especes ne sont comptes
        self.assertNotIn("LU0000000PE1", [l["ticker"] for l in T["lignes"]])
        self.assertNotIn("ESPECES:CTO", [l["ticker"] for l in T["lignes"]])
        self.assertEqual([x["ticker"] for x in T["exclus"]], ["LU0000000PE1"])
        self.assertIn("CTO", T["especes_non_suivies"])
        # A la demande, on peut reintegrer le fonds ; les especes, jamais (elles sont a part)
        pa.modifier_instrument(pa.instrument_par_ticker("LU0000000PE1")["id"], exclu=False)
        pa.modifier_compte(pa.compte_par_code("CTO")["id"], suivre_especes=True)
        T = pa.tableau_de_bord(fx_historique=None, infos=infos)
        pe = next(l for l in T["lignes"] if l["ticker"] == "LU0000000PE1")
        self.assertAlmostEqual(pe["valeur"], 60.0)
        self.assertEqual(pe["categorie"], "Non coté")
        self.assertIn("aucune cotation publique", pe["source_cours"])
        self.assertNotIn("ESPECES:CTO", [l["ticker"] for l in T["lignes"]])


class TestBoursoBank(Base):
    def setUp(self):
        super().setUp()
        pa.enregistrer_instrument("FTA.PA", "Fonds test A", devise="EUR", genre="ETF", isin="FR0000000AA1")
        with open(os.path.join(O.DOSSIER_FIXTURES, "bourso_test.csv"), "rb") as f:
            self.octets = f.read()

    def test_lecture_et_frais(self):
        a = import_courtiers.analyser(self.octets, "auto", "PEA", recherche=_sans_reseau)
        self.assertEqual(a["adaptateur"], "boursobank")
        achats = [r for r in a["lignes"] if r["brut"].get("type") == "ACHAT"]
        self.assertEqual(len(achats), 2)
        b = next(r for r in achats if r["brut"]["isin"] == "FR0000000BB2")
        self.assertEqual(b["transaction"]["date"], "2026-10-12")
        self.assertAlmostEqual(b["transaction"]["prix"], 10.0)
        self.assertAlmostEqual(b["transaction"]["frais"], 1.99)            # 101,99 - 10 x 10
        a_ = next(r for r in achats if r["brut"]["isin"] == "FR0000000AA1")
        self.assertEqual(a_["statut"], "nouvelle")                         # ISIN deja connu
        self.assertAlmostEqual(a_["transaction"]["frais"], 0.0)
        coupon = next(r for r in a["lignes"] if r["ligne"] == 4)
        self.assertEqual(coupon["statut"], "ignoree")                      # type jamais vu : pas devine

    def test_deux_exports_identiques(self):
        a = import_courtiers.analyser(self.octets, "boursobank", "PEA",
                                      rattachements={"FR0000000BB2": "FTA.PA"}, recherche=_sans_reseau)
        self.assertEqual(import_courtiers.valider(a, "boursobank")["ajoutees"], 2)
        a2 = import_courtiers.analyser(self.octets, "boursobank", "PEA",
                                       rattachements={"FR0000000BB2": "FTA.PA"}, recherche=_sans_reseau)
        self.assertEqual(a2["rapport"]["doublon"], 2)
        self.assertEqual(import_courtiers.valider(a2, "boursobank")["ajoutees"], 0)


# ---------------------------------------------------------------------------
# 8. Reconciliation
# ---------------------------------------------------------------------------

class TestReconciliation(Base):
    def test_ecart_volontaire_detecte(self):
        cto = pa.compte_par_code("CTO")["id"]
        iid = pa.enregistrer_instrument("GOOGL", "Alphabet", devise="USD", genre="EQUITY")
        pa.declarer_quantite(cto, iid, 1.0, "2026-10-18")
        pa.ajouter_transaction(cto, iid, {"type": "ACHAT", "date": "2026-03-01", "quantite": 0.3,
                                          "prix": 150, "devise": "USD", "taux_change": 0.9})
        pa.ajouter_transaction(cto, iid, {"type": "ACHAT", "date": "2026-06-01", "quantite": 0.4,
                                          "prix": 170, "devise": "USD", "taux_change": 0.9})
        r = pa.reconciliation()
        ligne = next(x for x in r if x["ticker"] == "GOOGL")
        self.assertEqual(ligne["statut"], "ecart")
        self.assertAlmostEqual(ligne["ecart"], 0.3)
        self.assertEqual(ligne["correction"]["date_reference"], "2026-02-28")
        # Application : la quantite reconstituee rejoint la quantite reelle
        pa.appliquer_correction(cto, iid, ligne["correction"]["quantite"], ligne["correction"]["date_reference"])
        etat = next(e for e in pa.etat_comptes(None) if e["compte"]["code"] == "CTO")
        self.assertEqual(etat["mode"], "mixte")
        self.assertAlmostEqual(etat["lignes"][0]["quantite"], 1.0)

    def test_concordance(self):
        cto = pa.compte_par_code("CTO")["id"]
        iid = pa.enregistrer_instrument("MA", "Mastercard")
        pa.declarer_quantite(cto, iid, 0.25, "2026-10-18")
        pa.ajouter_transaction(cto, iid, {"type": "ACHAT", "date": "2026-01-05", "quantite": 0.25,
                                          "prix": 500, "devise": "USD", "taux_change": 0.92})
        self.assertEqual(pa.reconciliation()[0]["statut"], "ok")


# ---------------------------------------------------------------------------
# 9. Persistance apres redemarrage
# ---------------------------------------------------------------------------

class TestPersistance(unittest.TestCase):
    def test_redemarrage(self):
        chemin = O.nouvelle_base()
        importer_classeur_test()
        pa.ajouter_note("META", "Thèse : marges publicitaires.")
        base.enregistrer_correspondance("DFNS.PA", "SP500")
        base.definir_reglage("perimetre_transparence", "COMPTE:PEA")
        with base.ecriture() as c:
            c.execute("INSERT INTO watchlists (nom, cree_le) VALUES ('Semi-conducteurs', '2026-10-18')")
        avant = base.exporter()["tables"]
        base.fermer(sauvegarder=False)

        base.ouvrir(chemin, sauvegarder=False)
        apres = base.exporter()["tables"]
        self.assertEqual(avant, apres)
        self.assertEqual(len(pa.positions_initiales()), 21)
        self.assertEqual(pa.notes("META")[0]["texte"], "Thèse : marges publicitaires.")
        self.assertEqual(indices.correspondances_manuelles()["DFNS.PA"], "SP500")
        self.assertEqual(base.reglage("perimetre_transparence"), "COMPTE:PEA")

    def test_export_import_et_sauvegardes(self):
        O.nouvelle_base()
        importer_classeur_test()
        export = json.loads(json.dumps(base.exporter()))
        with base.ecriture() as c:
            c.execute("DELETE FROM positions_initiales")
        self.assertEqual(len(pa.positions_initiales()), 0)
        base.importer(export)
        self.assertEqual(len(pa.positions_initiales()), 21)
        for _ in range(13):
            base.sauvegarde_auto("test")
        self.assertEqual(len(base.liste_sauvegardes()), base.NB_SAUVEGARDES)

    def test_migration_depuis_ancien_json(self):
        # Les rattachements de l'ancienne version sont repris a la creation de la base
        with mock.patch.object(base.chemins, "FICHIER_CORRESPONDANCES",
                               os.path.join(O.DOSSIER_FIXTURES, "correspondances_anciennes.json")):
            O.nouvelle_base()
        self.assertEqual(base.correspondances().get("CW8.PA"), "MSCI_WORLD")


# ---------------------------------------------------------------------------
# 10. Hors ligne
# ---------------------------------------------------------------------------

class TestHorsLigne(Base):
    def test_cache_horodate_dans_le_fichier(self):
        reseau.ecrire_cache("test:cle", {"a": 1})
        self.assertEqual(reseau.lire_cache("test:cle", 60), {"a": 1})
        chemin = reseau._chemin_cache("test:cle")
        with open(chemin, "w", encoding="utf-8") as f:
            json.dump({"t": 0, "v": {"a": 2}}, f)        # ecrit en 1970, fichier « recent »
        self.assertIsNone(reseau.lire_cache("test:cle", 60))
        self.assertEqual(reseau.lire_cache_perime("test:cle")[0], {"a": 2})

    def test_cotations_perimees_sans_plantage(self):
        importer_classeur_test()
        # Cotations d'il y a trois jours, en cache titre par titre
        for symbole, prix in (("GOOGL", 300.0), ("MA", 600.0)):
            cle = "cotation:" + symbole
            reseau.ecrire_cache(cle, {"symbol": symbole, "regularMarketPrice": prix, "currency": "USD"})
            with open(reseau._chemin_cache(cle), "r", encoding="utf-8") as f:
                entree = json.load(f)
            entree["t"] -= 86400 * 3
            with open(reseau._chemin_cache(cle), "w", encoding="utf-8") as f:
                json.dump(entree, f)

        def panne(*a, **k):
            raise reseau.ErreurReseau("hors ligne")
        with mock.patch.object(reseau, "telecharger", side_effect=panne), \
                mock.patch.object(reseau, "crumb_yahoo", return_value=""):
            q = marche.lot_cotations(["GOOGL", "MA"])
            self.assertTrue(q["GOOGL"]["perime"])
            self.assertEqual(q["GOOGL"]["prix"], 300.0)
            # Aucun taux connu : None, jamais le 1,0 de repli de taux_change()
            if not reseau.lire_cache_perime("change:USDEUR")[0]:
                self.assertIsNone(marche.taux_change_detail("USD", "EUR")["taux"])
            T = pa.tableau_de_bord(fx_historique=None)   # aucune exception
        self.assertIn("GOOGL", T["cotations_perimees"])
        self.assertTrue(T["alertes"])                     # lignes non valorisees signalees


# ---------------------------------------------------------------------------
# Calculs : PRU, XIRR, TWR
# ---------------------------------------------------------------------------

class TestCalculs(unittest.TestCase):
    def test_pru_et_plus_value(self):
        mvts = [
            {"type": "ACHAT", "date": "2026-01-02", "quantite": 10, "prix": 100, "frais": 2, "taxe": 0, "devise": "EUR", "taux_change": 1.0},
            {"type": "ACHAT", "date": "2026-02-02", "quantite": 10, "prix": 120, "frais": 2, "taxe": 0, "devise": "EUR", "taux_change": 1.0},
            {"type": "VENTE", "date": "2026-03-02", "quantite": 5, "prix": 130, "frais": 1, "taxe": 0, "devise": "EUR", "taux_change": 1.0},
            {"type": "DIVIDENDE", "date": "2026-04-02", "montant": 12, "frais": 0, "taxe": 3.6, "devise": "EUR", "taux_change": 1.0},
        ]
        r = pa.reconstituer(None, mvts)
        self.assertAlmostEqual(r["quantite"], 15)
        self.assertAlmostEqual(r["pru"], 2204 / 20)           # vente sans effet sur le PRU
        self.assertAlmostEqual(r["pv_realisee"], (5 * 130 - 1) - 5 * 2204 / 20)
        self.assertAlmostEqual(r["dividendes"], 8.4)

    def test_position_initiale_sans_pru(self):
        r = pa.reconstituer({"quantite": 4, "pru": None, "date_reference": "2026-10-18"},
                            [{"type": "ACHAT", "date": "2026-10-18", "quantite": 1, "prix": 1, "devise": "EUR"},
                             {"type": "ACHAT", "date": "2026-10-20", "quantite": 1, "prix": 1, "devise": "EUR"}])
        self.assertEqual(r["quantite"], 5)                    # l'achat du 18 est deja compris
        self.assertEqual(r["transactions_ignorees"], 1)
        self.assertIsNone(r["pru"])                           # n.d., rien d'extrapole

    def test_vente_a_decouvert_signalee(self):
        r = pa.reconstituer(None, [{"type": "VENTE", "date": "2026-01-01", "quantite": 2, "prix": 10, "devise": "EUR"}])
        self.assertTrue(r["anomalies"])

    def test_xirr(self):
        # 1000 investis, 1100 un an plus tard : 10 %
        self.assertAlmostEqual(pa.xirr([("2025-01-01", -1000), ("2026-01-01", 1100)]), 0.10, places=3)
        self.assertIsNone(pa.xirr([("2025-01-01", 1000), ("2026-01-01", 1100)]))
        # Cas de reference : XIRR Excel = 37,34 %
        flux = [("2008-01-01", -10000), ("2008-03-01", 2750), ("2008-10-30", 4250),
                ("2009-02-15", 3250), ("2009-04-01", 2750)]
        self.assertAlmostEqual(pa.xirr(flux), 0.373362535, places=5)

    def test_twr_neutralise_les_apports(self):
        # +10 % puis +10 %, avec un gros apport au milieu : TWR = 21 %
        points = [("2026-01-01", 0.0, 1000.0), ("2026-06-01", 1100.0, 5000.0), ("2026-12-31", 6710.0, 0.0)]
        self.assertAlmostEqual(pa.twr(points), 0.21, places=10)


# ---------------------------------------------------------------------------
# 11. Rien de personnel dans le depot
# ---------------------------------------------------------------------------

class TestDepot(unittest.TestCase):
    def test_aucune_donnee_patrimoniale_versionnee(self):
        racine = os.path.dirname(O.CODE)
        try:
            fichiers = subprocess.run(["git", "ls-files", "-z"], cwd=racine, capture_output=True,
                                      text=True, encoding="utf-8", check=True).stdout.split("\0")[:-1]
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("git indisponible")
        interdits = (".xlsx", ".db", ".db-wal", ".pdf")
        self.assertFalse([f for f in fichiers if f.lower().endswith(interdits)])
        self.assertNotIn("PROMPT_CLAUDE_CODE.md", fichiers)    # contient les quantites reelles
        # Quantites reelles caracteristiques : listees dans un fichier local, jamais publie
        liste = os.path.join(racine, "partage", "marqueurs-prives.txt")
        marqueurs = open(liste, encoding="utf-8").read().split() if os.path.isfile(liste) else []
        for f in fichiers:
            if marqueurs and f.endswith((".py", ".js", ".html", ".css", ".md", ".json", ".csv", ".bat")):
                with open(os.path.join(racine, f), encoding="utf-8", errors="ignore") as h:
                    texte = h.read()
                for marqueur in marqueurs:
                    self.assertNotIn(marqueur, texte, "%s contient une quantite reelle" % f)


if __name__ == "__main__":
    unittest.main()
