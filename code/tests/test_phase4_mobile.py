# -*- coding: utf-8 -*-
"""
Tests des ajouts de la phase 4 bis, sans reseau :
  * variation du jour par rapport a la cloture de la VEILLE (cas connu, vraie
    reponse Yahoo du 19/10/2026), pre- et apres-marche ;
  * fusion des modifications de watchlists faites sur le telephone
    (derniere modification gagnante, idempotence) ;
  * `chartPreviousClose` jamais utilise comme veille sur une periode longue.

    python -X utf8 -m unittest discover -s code/tests -v
"""

import json
import os
import unittest
from unittest import mock

import outils_test as O

import base
import entreprises
import marche
import mobile
import reseau
import watchlists as wl


def _fixture():
    with open(os.path.join(O.DOSSIER_FIXTURES, "yahoo_veille.json"), encoding="utf-8") as f:
        return json.load(f)


def _quote(symbole):
    return next(q for q in _fixture()["quote"]["quoteResponse"]["result"] if q["symbol"] == symbole)


class TestVariationVeille(unittest.TestCase):
    def test_cas_connu_apple(self):
        # 19/10/2026 : AAPL 343,46 ; veille 342,00 ; ouverture 346,085 ;
        # chartPreviousClose sur 5 jours 336,64 (cloture d'il y a cinq seances).
        c = marche.convertir_cotation(_quote("AAPL"))
        self.assertEqual(c["cloture_veille"], 342.0)
        self.assertAlmostEqual(c["variation_jour"], 1.46, places=6)
        self.assertAlmostEqual(c["variation_jour_pct"], (343.46 / 342.0 - 1) * 100, places=9)
        self.assertAlmostEqual(c["variation_jour_pct"], 0.4269, places=4)
        # ni depuis l'ouverture (-0,76 %), ni depuis chartPreviousClose (+2,03 %)
        self.assertGreater(c["variation_jour_pct"], 0)
        self.assertLess(c["variation_jour_pct"], 1)

    def test_cas_connu_lvmh(self):
        c = marche.convertir_cotation(_quote("MC.PA"))
        self.assertAlmostEqual(c["variation_jour_pct"], (388.45 / 397.0 - 1) * 100, places=9)
        self.assertAlmostEqual(c["variation_jour_pct"], -2.1537, places=4)

    def test_pre_et_apres_marche(self):
        tsm = marche.convertir_cotation(_quote("TSM"))
        self.assertEqual(tsm["pre_marche"]["prix"], 420.0)
        self.assertAlmostEqual(tsm["pre_marche"]["variation_pct"], (420.0 / 412.61 - 1) * 100, places=9)
        self.assertIsNone(tsm["apres_marche"])           # non publie a cette heure-la
        lvmh = marche.convertir_cotation(_quote("MC.PA"))
        self.assertIsNone(lvmh["pre_marche"])             # Paris ne publie pas de pre-marche : n.d.
        self.assertIsNone(lvmh["apres_marche"])

    def test_veille_absente_donne_nd(self):
        q = dict(_quote("AAPL"))
        del q["regularMarketPreviousClose"]
        c = marche.convertir_cotation(q)
        self.assertIsNone(c["variation_jour_pct"])        # pas de repli sur un autre champ
        self.assertIsNone(c["variation_jour"])

    def test_watchlist_transmet_les_colonnes(self):
        O.nouvelle_base()
        i = wl.creer("Test")
        wl.ajouter(i, "TSM")
        wl.ajouter(i, "MC.PA")
        cot = {s: marche.convertir_cotation(_quote(s)) for s in ("TSM", "MC.PA")}
        d = {t["ticker"]: t for t in wl.donnees(i, cotations=cot, courbes={})["titres"]}
        self.assertAlmostEqual(d["TSM"]["variation_pct"], (412.61 / 422.25 - 1) * 100, places=9)
        self.assertEqual(d["TSM"]["pre_marche"]["prix"], 420.0)
        self.assertIsNone(d["MC.PA"]["pre_marche"])
        self.assertIn("pre_marche", [c for c, _ in wl.COLONNES])
        self.assertNotIn("pre_marche", wl.COLONNES_DEFAUT)   # colonne optionnelle

    def test_cours_long_sans_chartpreviousclose(self):
        g = _fixture()["graphique_5j"]["AAPL"]
        with mock.patch.object(reseau, "lire_cache", return_value=None), \
             mock.patch.object(reseau, "ecrire_cache"), \
             mock.patch.object(reseau, "telecharger_json", return_value=g):
            self.assertIsNone(entreprises.cours("AAPL", "1A")["cloture_veille"])
            self.assertEqual(entreprises.cours("AAPL", "1J")["cloture_veille"], 336.64)  # range=1d seulement


def op(i, type_, liste, h, **k):
    return dict({"id": "op%s" % i, "type": type_, "liste": liste, "horodatage": h * 1000}, **k)


class TestFusionTelephone(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()
        self.l = wl.creer("Semis")
        for t, h in (("NVDA", 100), ("ASML", 100), ("TSM", 100)):
            wl.ajouter(self.l, t, quand=h)

    def tickers(self):
        return [t["ticker"] for t in wl.titres(self.l)]

    def test_ajout_retrait_ordre(self):
        r = wl.appliquer_operations([
            op(1, "ajouter", self.l, 200, ticker="AMD"),
            op(2, "retirer", self.l, 201, ticker="NVDA"),
            op(3, "ordonner", self.l, 202, ordre=["TSM", "AMD", "ASML"]),
        ])
        self.assertEqual(r["appliquees"], 3)
        self.assertEqual(self.tickers(), ["TSM", "AMD", "ASML"])
        self.assertEqual(r["ignorees"], [])

    def test_pc_plus_recent_gagne(self):
        wl.retirer(self.l, "ASML", quand=500)             # PC : retrait a 500
        wl.ajouter(self.l, "INTC", quand=500)             # PC : ajout a 500
        wl.ordonner_titres(self.l, ["TSM", "NVDA"], quand=500)
        r = wl.appliquer_operations([
            op(1, "ajouter", self.l, 400, ticker="ASML"),     # telephone, plus ancien : refuse
            op(2, "retirer", self.l, 400, ticker="INTC"),     # idem
            op(3, "ordonner", self.l, 400, ordre=["NVDA", "TSM"]),
        ])
        self.assertEqual(r["appliquees"], 0)
        self.assertEqual(len(r["ignorees"]), 3)
        self.assertEqual(self.tickers(), ["TSM", "NVDA", "INTC"])
        self.assertTrue(all("PC plus récemment" in x["raison"] for x in r["ignorees"]))

    def test_telephone_plus_recent_gagne(self):
        wl.retirer(self.l, "ASML", quand=300)
        r = wl.appliquer_operations([op(1, "ajouter", self.l, 400, ticker="ASML"),
                                     op(2, "retirer", self.l, 400, ticker="NVDA")])
        self.assertEqual(r["appliquees"], 2)
        self.assertEqual(self.tickers(), ["TSM", "ASML"])

    def test_ordre_chronologique_et_idempotence(self):
        ops = [op(2, "retirer", self.l, 300, ticker="AMD"), op(1, "ajouter", self.l, 200, ticker="AMD")]
        r = wl.appliquer_operations(ops)            # rejoue 1 puis 2 : AMD ajoute puis retire
        self.assertNotIn("AMD", self.tickers())
        r2 = wl.appliquer_operations(ops + [op(3, "ajouter", self.l, 50, ticker="AMD")], r["traitees"])
        self.assertEqual(r2["traitees"], ["op3"])   # 1 et 2 deja traitees : sautees
        self.assertNotIn("AMD", self.tickers())     # 3 plus ancien que le retrait (300) : refuse

    def test_liste_supprimee_et_ticker_invalide(self):
        r = wl.appliquer_operations([op(1, "ajouter", 999, 400, ticker="AMD"),
                                     op(2, "ajouter", self.l, 400, ticker="<script>")])
        self.assertEqual([x["raison"] for x in r["ignorees"]], ["liste supprimée sur le PC", "ticker invalide"])

    def test_fusion_garde_les_identifiants(self):
        journal = {"format": "looktrough-modifications", "operations": [op(1, "ajouter", self.l, 400, ticker="AMD")]}
        mobile.fusionner(journal)
        mobile.fusionner(journal)                   # renvoye une seconde fois : sans effet
        self.assertEqual(self.tickers().count("AMD"), 1)
        self.assertEqual(mobile.operations_traitees(), ["op1"])
        with self.assertRaises(mobile.ErreurMobile):
            mobile.fusionner({"operations": []})    # format inconnu

    def test_pc_lit_le_bloc_avec_son_jeton(self):
        base.definir_reglage("mobile_url", "https://looktrough.exemple.workers.dev")
        base.definir_reglage("mobile_jeton_ecriture", "jeton-pc")
        base.definir_reglage("mobile_jeton_modifs", "jeton-tel")
        paquet = {"format": "looktrough-chiffre", "version": 1, "sel": "ab", "iv": "cd", "genere_le": None, "donnees": "ef"}
        appels = []

        def faux(url, corps, methode="POST", entetes=None, **k):
            appels.append((methode, url, entetes))
            return 200, json.dumps(paquet)
        with mock.patch.object(reseau, "envoyer", side_effect=faux):
            self.assertEqual(mobile.lire_modifications(), paquet)
        self.assertEqual(appels[0][0], "GET")
        self.assertEqual(appels[0][2]["Authorization"], "Bearer jeton-pc")
        with mock.patch.object(reseau, "envoyer", return_value=(200, json.dumps({"operations": []}))):
            with self.assertRaises(mobile.ErreurMobile):   # du clair : refuse
                mobile.lire_modifications()


class TestIndicesEtTypes(unittest.TestCase):
    def setUp(self):
        O.nouvelle_base()

    def test_indices_par_defaut_et_saisie(self):
        self.assertEqual([i["ticker"] for i in mobile.indices_suivis()][:2], ["^GSPC", "^IXIC"])
        connus = lambda ts: {t for t in ts if t != "ZZZZQX"}
        r = mobile.definir_indices("^fchi ; CAC 40\n\nBTC-EUR\n^FCHI ; doublon", connus)
        self.assertEqual(r, [{"ticker": "^FCHI", "nom": "CAC 40"}, {"ticker": "BTC-EUR", "nom": "BTC-EUR"}])
        self.assertEqual(mobile.indices_suivis(), r)
        with self.assertRaises(mobile.ErreurMobile):
            mobile.definir_indices("ZZZZQX ; inventé", connus)          # inconnu de Yahoo : refusé
        with self.assertRaises(mobile.ErreurMobile):
            mobile.definir_indices("<b> ; x", connus)                    # symbole invalide
        self.assertEqual(mobile.indices_suivis(), r)                     # rien n'a changé

    def test_type_actif_transmis(self):
        i = wl.creer("Mix")
        wl.ajouter(i, "BTC-EUR")
        cot = {"BTC-EUR": marche.convertir_cotation(_quote("BTC-EUR"))}
        cot["BTC-EUR"]["type"] = "CRYPTOCURRENCY"
        d = wl.donnees(i, cotations=cot, courbes={})["titres"][0]
        self.assertEqual(d["type"], "CRYPTOCURRENCY")


class TestRoutesServeur(unittest.TestCase):
    """Le serveur local répond sur les routes sans réseau (fumée : aucune erreur 500)."""

    def test_routes_sans_reseau(self):
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        import serveur
        O.nouvelle_base()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), serveur.Gestionnaire)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base_url = "http://127.0.0.1:%d" % srv.server_address[1]
            for route in ("/api/etat", "/api/indices", "/api/watchlists", "/api/transactions", "/api/comptes",
                          "/api/mobile/etat", "/", "/tableau.js", "/mobile/"):
                with urllib.request.urlopen(base_url + route, timeout=10) as r:
                    self.assertEqual(r.status, 200, route)
            with mock.patch.object(marche, "lot_cotations", return_value={}):
                with urllib.request.urlopen(base_url + "/api/marches", timeout=10) as r:
                    d = json.loads(r.read())
            self.assertEqual(d["indices"][0]["ticker"], "^GSPC")
            self.assertIsNone(d["indices"][0]["prix"])          # pas de cours : n.d., rien d'inventé
        finally:
            srv.shutdown()
            srv.server_close()


class TestRisquePatrimoine(unittest.TestCase):
    """Patrimoine -> Risque : historiques synthetiques, aucun reseau."""

    def _donnees(self):
        import datetime as dt
        import math
        jours = [(dt.date(2025, 1, 1) + dt.timedelta(days=i)) for i in range(700)]
        ouvres = [d.isoformat() for d in jours if d.weekday() < 5]
        n = len(ouvres)
        def serie(f):
            return [100.0 * f(i) for i in range(n)]
        # A : oscille ; B : suit A deux fois plus fort ; C : calme ; D : cote depuis 60 seances seulement
        a = serie(lambda i: 1 + 0.05 * math.sin(i / 7.0))
        b = serie(lambda i: 1 + 0.10 * math.sin(i / 7.0) + 0.001 * i)
        c = serie(lambda i: 1 + 0.01 * math.sin(i / 3.0))
        # Krach connu sur A et B : -30 % entre les seances 300 et 320, puis rattrapage
        for s_, k in ((a, 0.3), (b, 0.3)):
            for i in range(300, n):
                fact = 1 - k * min(1, (i - 300) / 20) if i < 340 else 1 - k * max(0, 1 - (i - 340) / 40)
                s_[i] *= fact
        histos = {"AAA": {"dates": ouvres, "prix": a}, "BBB": {"dates": ouvres, "prix": b},
                  "CCC": {"dates": ouvres, "prix": c}, "DDD": {"dates": ouvres[-60:], "prix": c[-60:]}}
        def ligne(t, compte, valeur):
            return {"ticker": t, "nom": "Nom " + t, "compte": compte, "valeur": valeur, "est_especes": False,
                    "prix_estime": False, "beta": 1.1}
        tableau = {"lignes": [ligne("AAA", "CTO", 400), ligne("BBB", "CTO", 200), ligne("CCC", "PEA", 300),
                              ligne("DDD", "PEA", 100), ligne("AAA", "PEA", 100),
                              dict(ligne("EUR", "CTO", 50), est_especes=True)],
                   "enveloppes": [{"code": "CTO"}, {"code": "PEA"}]}
        return tableau, (lambda t: histos[t])

    def test_parts_volatilites_et_stress(self):
        import patrimoine as pa
        tableau, lire = self._donnees()
        r = pa.risque_patrimoine("3A", tableau=tableau, historique=lire)
        C = r["capital"]
        self.assertTrue(C["disponible"])
        self.assertEqual(C["historique_court"], ["DDD"])            # ecartee, signalee
        self.assertAlmostEqual(C["couverture"], 1000 / 1100 * 100, places=6)
        self.assertGreater(C["volatilite"], 0)
        self.assertLessEqual(C["volatilite"], C["volatilite_sans_diversification"] + 1e-9)
        # Les parts du risque font 100 % sur la partie couverte, pour le capital et chaque enveloppe
        self.assertAlmostEqual(sum(l["part_risque_capital"] or 0 for l in r["lignes"]), 100.0, places=6)
        for env in ("CTO", "PEA"):
            self.assertAlmostEqual(sum(l["part_risque_enveloppe"] or 0 for l in r["lignes"] if l["compte"] == env), 100.0, places=6)
        # Ecarts poids - part : somme nulle (memes bases)
        self.assertAlmostEqual(sum(l["ecart_capital"] or 0 for l in r["lignes"]), 0.0, places=6)
        # AAA detenu deux fois : sa part du capital est repartie au prorata (400 / 100)
        aaa = [l for l in r["lignes"] if l["ticker"] == "AAA"]
        self.assertAlmostEqual(aaa[0]["part_risque_capital"] / aaa[1]["part_risque_capital"], 4.0, places=6)
        # B, plus volatil et correle, porte plus de risque que son poids
        bbb = [l for l in r["lignes"] if l["ticker"] == "BBB"][0]
        self.assertLess(bbb["ecart_capital"], 0)
        self.assertGreater(bbb["beta_capital"], 1)
        ddd = [l for l in r["lignes"] if l["ticker"] == "DDD"][0]
        self.assertIsNone(ddd["part_risque_capital"])               # pas de chiffre invente
        # La pire periode de stress est le krach connu, avec le detail par enveloppe
        pire = r["stress"][0]
        self.assertLess(pire["amplitude"], -15)
        self.assertEqual([x["enveloppe"] for x in pire["enveloppes"]], ["CTO", "PEA"])
        self.assertIn(pire["principales_baisses"][0]["ticker"], ("AAA", "BBB"))
        self.assertEqual(r["part_cotee"], 1100 / 1150 * 100)


class TestIndicePerformance(unittest.TestCase):
    def test_apports_sans_effet(self):
        import patrimoine as pa
        # Jour 1 : 1000. Jour 2 : +10 %. Jour 3 : apport de 900 sans variation. Jour 4 : +10 %.
        total = [None, 1000.0, 1100.0, 2000.0, 2200.0]
        apports = [0.0, 1000.0, 1000.0, 1900.0, 1900.0]
        ix = pa.indice_performance(total, apports)
        self.assertIsNone(ix[0])
        self.assertEqual(ix[1], 100.0)
        self.assertAlmostEqual(ix[2], 110.0)
        self.assertAlmostEqual(ix[3], 110.0)     # l'apport ne fait pas bouger la courbe
        self.assertAlmostEqual(ix[4], 121.0)
        # Retrait de 500 le jour d'une baisse de 5 % : seule la baisse compte
        ix = pa.indice_performance([1000.0, 450.0], [1000.0, 500.0])
        self.assertAlmostEqual(ix[1], 95.0)



class TestMobileRefonte(unittest.TestCase):
    """Indices de reference de la base 100, icones PNG embarquees, ecrans de l'application."""

    def test_references_coupees_au_debut_de_l_historique(self):
        def serie(t):
            return {"ticker": t, "libelle": "L " + t, "source": "S", "devise": "EUR",
                    "dates": ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"], "prix": [10.0, None, 11.0, 12.0]}
        with mock.patch.object(mobile.patrimoine, "serie_reference", side_effect=serie):
            R = mobile._references(["2024-01-03", "2024-01-04"])
        self.assertEqual(len(R), len(mobile.patrimoine.REFERENCES))
        # La veille du debut est gardee (origine de la base 100), les trous retires, prix numeriques
        self.assertEqual(R[0]["dates"], ["2024-01-01", "2024-01-03", "2024-01-04"])
        self.assertEqual(R[0]["prix"], [10.0, 11.0, 12.0])
        self.assertEqual(mobile._references([]), [])

    def test_reference_muette_n_empeche_pas_les_autres(self):
        def serie(t):
            if t == "IWDA.AS":
                raise reseau.ErreurReseau("injoignable")
            return {"ticker": t, "libelle": t, "source": "S", "dates": ["2024-01-01", "2024-01-02"], "prix": [1.0, 2.0]}
        with mock.patch.object(mobile.patrimoine, "serie_reference", side_effect=serie):
            R = mobile._references(["2024-01-01"])
        self.assertNotIn("IWDA.AS", [r["ticker"] for r in R])
        self.assertEqual(len(R), len(mobile.patrimoine.REFERENCES) - 1)

    def test_worker_embarque_les_icones_png(self):
        source = mobile.module_worker()
        debut = source.index("{", source.index("FICHIERS"))
        self.assertIn('"/icone-192.png"', source)
        self.assertIn('"base64": true', source)
        self.assertIn("atob(", source)       # le Worker decode les fichiers binaires
        manifeste = json.loads(open(os.path.join(mobile.DOSSIER_MOBILE, "public", "manifest.webmanifest"), encoding="utf-8").read())
        tailles = {i["sizes"] for i in manifeste["icons"] if i["type"] == "image/png"}
        self.assertTrue({"192x192", "512x512"} <= tailles)
        self.assertEqual(manifeste["display"], "standalone")
        for n in mobile.FICHIERS_PWA:
            self.assertTrue(os.path.exists(os.path.join(mobile.DOSSIER_MOBILE, "public", n)), n)
        self.assertGreater(debut, 0)

    def test_navigation_sans_onglet_societes(self):
        html = open(os.path.join(mobile.DOSSIER_MOBILE, "public", "index.html"), encoding="utf-8").read()
        ordre = [x.split('"')[0] for x in html.split('data-ecran="')[1:]]
        self.assertEqual(ordre, ["accueil", "repartition", "positions", "transparence", "listes"])
        self.assertIn('apple-mobile-web-app-capable', html)


if __name__ == "__main__":
    unittest.main()
