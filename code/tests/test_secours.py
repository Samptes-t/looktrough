# -*- coding: utf-8 -*-
"""Sources independantes de Yahoo (BCE, Kraken, Alpha Vantage) et garde-fous sur ses defauts connus."""

import datetime
import os
import time
import unittest
from unittest import mock

import outils_test as O
import chemins
import controle_cours as C
import controles
import marche
import patrimoine as pa
import reseau
import secours

HIER = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
AVANT = (datetime.date.today() - datetime.timedelta(days=2)).isoformat()
XML = """<gesmes:Envelope><Cube><Cube time='%s'><Cube currency='USD' rate='1.25'/><Cube currency='GBP' rate='0.8'/></Cube>
<Cube time='2026-01-02'><Cube currency='USD' rate='1.10'/></Cube></Cube></gesmes:Envelope>""" % HIER


class Base(unittest.TestCase):
    def setUp(self):
        reseau.vider_cache(tout=True)
        controles.vider()
        secours._echecs.clear()
        C._pannes.clear()
        C._demande["t"] = 0.0
        if os.path.exists(chemins.FICHIER_CLES):
            os.remove(chemins.FICHIER_CLES)
        p = mock.patch.object(secours, "ACTIF", True)
        p.start()
        self.addCleanup(p.stop)


class TestBCE(Base):
    def test_taux_croises_et_date(self):
        with mock.patch.object(reseau, "telecharger", return_value=XML):
            self.assertAlmostEqual(secours.taux_bce("USD")["taux"], 0.8)
            self.assertAlmostEqual(secours.taux_bce("USD", "GBP")["taux"], 0.64)
            self.assertEqual(secours.taux_bce("USD")["date"], HIER)
            self.assertIsNone(secours.taux_bce("ZZZ"))
            self.assertIsNone(secours.taux_bce("USD", maintenant=time.time() + 30 * 86400))    # trop ancien

    def test_taux_yahoo_absurde_mais_stable_ecarte(self):
        # Faux depuis plusieurs seances : la mediane de Yahoo ne le voit pas, la BCE si
        h = {"dates": ["a", "b", "c", "d"], "prix": [1.25] * 4, "devise": "EUR"}
        with mock.patch.object(reseau, "telecharger", return_value=XML), mock.patch.object(marche, "historique", return_value=h):
            r = marche.taux_change_detail("USD", "EUR")
        self.assertAlmostEqual(r["taux"], 0.8)
        self.assertEqual((r["source"], r["ecarte_bce"]), ("BCE", True))

    def test_yahoo_muet_puis_les_deux(self):
        muet = mock.Mock(side_effect=reseau.ErreurReseau("muet"))
        with mock.patch.object(marche, "historique", muet), mock.patch.object(reseau, "telecharger", return_value=XML):
            self.assertAlmostEqual(marche.taux_change_detail("GBp", "EUR")["taux"], 0.0125)
        reseau.vider_cache(tout=True)
        with mock.patch.object(marche, "historique", muet), mock.patch.object(reseau, "telecharger", muet):
            self.assertIsNone(marche.taux_change_detail("USD", "EUR")["taux"])       # jamais un taux invente


class TestKraken(Base):
    def test_paires(self):
        self.assertEqual([secours.paire_kraken(t) for t in ("BTC-EUR", "DOGE-USD", "SOL-EUR", "MC.PA", "BRK-B")],
                         ["XBTEUR", "XDGUSD", "SOLEUR", None, None])

    def test_cours_faux_remplace_et_vrai_garde(self):
        autre = lambda t, fraicheur=60: 100.0
        q = {"prix": 101.0, "cloture_veille": 99.0, "variation_jour_pct": 2.0}
        self.assertEqual(controles.controler_cotation("BTC-EUR", q, "CRYPTOCURRENCY", autre=autre), (q, None))
        r, alerte = controles.controler_cotation("BTC-EUR", dict(q, prix=125.0), "CRYPTOCURRENCY", autre=autre)
        self.assertEqual((r["prix"], r["prix_ecarte"], r["cours_controle"]), (100.0, 125.0, "Kraken"))
        self.assertAlmostEqual(r["variation_jour_pct"], (100 / 99 - 1) * 100)
        self.assertIn("Kraken", alerte)

    def test_crypto_absente_de_yahoo(self):
        alertes = []
        with mock.patch.object(secours, "cours_kraken", return_value=50.0):
            r = pa.controler_cotations({}, {"SOL-EUR": "CRYPTOCURRENCY", "MC.PA": "EQUITY"}, alertes)
        self.assertEqual((r["SOL-EUR"]["prix"], r["SOL-EUR"]["devise"], r["SOL-EUR"]["variation_jour_pct"]), (50.0, "EUR", None))
        self.assertNotIn("MC.PA", r)
        with mock.patch.object(secours, "cours_kraken", return_value=None):
            self.assertIsNone(pa.controler_cotations({}, {"SOL-EUR": "CRYPTOCURRENCY"}, [])["SOL-EUR"])

    def test_panne_non_repetee(self):
        appel = mock.Mock(side_effect=reseau.ErreurReseau("muet"))
        with mock.patch.object(reseau, "telecharger_json", appel):
            self.assertIsNone(secours.cours_kraken("BTC-EUR"))
            self.assertIsNone(secours.cours_kraken("BTC-EUR"))
        self.assertEqual(appel.call_count, 1)


def jour_alpha(o, h, b, c):
    return {"1. open": str(o), "2. high": str(h), "3. low": str(b), "4. close": str(c), "5. volume": "1"}


class TestAlphaVantage(Base):
    def test_seance_recopiee_ignoree(self):
        # Constate le 18/12/2026 sur un ETF : la veille recopiee telle quelle
        d = {"Time Series (Daily)": {"2026-12-17": jour_alpha(98, 101, 97, 100), "2026-12-18": jour_alpha(100, 100, 100, 100),
                                     "2026-12-21": jour_alpha(101, 103, 100, 102)}}
        self.assertEqual(C.lire_alpha(d, "2026-12-01"), {"2026-12-17": 100.0, "2026-12-21": 102.0})

    def test_quota_et_inconnu(self):
        with self.assertRaisesRegex(reseau.ErreurReseau, "429"):
            C.lire_alpha({"Information": "standard API rate limit is 25 requests per day"}, "2026-12-01")
        with self.assertRaisesRegex(reseau.ErreurReseau, "404"):
            C.lire_alpha({"Error Message": "Invalid API call"}, "2026-12-01")

    def test_symboles(self):
        self.assertEqual([C.symbole_alpha(t) for t in ("MC.PA", "ASML.AS", "NVDA", "ENEL.MI", "BTC-EUR")],
                         ["MC.PAR", "ASML.AMS", "NVDA", None, None])

    def test_une_source_double_l_autre(self):
        C.enregistrer_cle("ALPHAKEY1", "alphavantage")
        C.enregistrer_cle("eodkey.123", "eodhd")
        alpha = mock.Mock(side_effect=reseau.ErreurReseau("Alpha Vantage : 429 quota atteint"))
        r = C.controler([{"ticker": "MC.PA", "valeur": 9.0}, {"ticker": "ENEL.MI", "valeur": 5.0}], lire_alpha=alpha,
                        lire_eodhd=lambda s, d: {HIER: 100.0}, lire_yahoo=lambda t: {HIER: 100.1}, lire_kraken=lambda t, d: {})
        self.assertEqual([(l["source"], l["statut"]) for l in r["lignes"]], [("EODHD", "ok"), ("EODHD", "ok")])
        self.assertEqual(alpha.call_count, 1)
        self.assertNotIn("ALPHAKEY1", str(C.etat()))

    def test_sans_cle_les_cryptos_sont_controlees(self):
        r = C.controler([{"ticker": "BTC-EUR", "valeur": 2.0}, {"ticker": "MC.PA", "valeur": 1.0}],
                        lire_yahoo=lambda t: {HIER: 103.0}, lire_kraken=lambda t, d: {HIER: 100.0})
        self.assertEqual([l["statut"] for l in r["lignes"]], ["ecart", "cle"])
        self.assertEqual(list(C.ecarts_recents()), ["BTC-EUR"])


class TestSecoursTitres(Base):
    def test_cloture_plus_recente_utilisee_et_datee(self):
        l = {"instrument": {"ticker": "MC.PA", "nom": "LVMH", "type": "EQUITY", "devise": "EUR"}}
        vieux = int(time.time()) - 5 * 86400
        q = {"MC.PA": {"prix": 100.0, "devise": "EUR", "perime": True, "heure_cotation": vieux, "variation_jour_pct": 1.0}}
        reseau.ecrire_cache("controle:alphavantage:MC.PAR", {HIER: 104.0})
        alertes = []
        r = pa.secourir_titres(q, [(None, l)], alertes)["MC.PA"]
        self.assertEqual((r["prix"], r["variation_jour_pct"], r["cours_controle"]), (104.0, None, "Alpha Vantage"))
        self.assertIn("Alpha Vantage", alertes[0])
        # Cotation fraiche : rien ne change ; cours sans rapport (autre titre) : refuse
        frais = {"MC.PA": dict(q["MC.PA"], perime=False)}
        self.assertEqual(pa.secourir_titres(frais, [(None, l)], []), frais)
        reseau.ecrire_cache("controle:alphavantage:MC.PAR", {HIER: 9.0})
        self.assertEqual(pa.secourir_titres(q, [(None, l)], [])["MC.PA"]["prix"], 100.0)

    def test_pence_ramenes(self):
        reseau.ecrire_cache("controle:alphavantage:TSCO.LON", {HIER: 5.31})
        self.assertAlmostEqual(C.cours_secours("TSCO.L", "EQUITY", 530.0, AVANT)["prix"], 531.0)


class TestDefautsYahoo(Base):
    def test_livres_et_pence_melanges(self):
        s = {"dates": ["1", "2", "3", "4", "5"], "prix": [5.0, 5.1, 510.0, 5.2, 520.0], "devise": "GBp"}
        for lu, attendu in zip(controles.unifier_unite(s, "X.L")["prix"], [500.0, 510.0, 510.0, 520.0, 520.0]):
            self.assertAlmostEqual(lu, attendu)
        usd = dict(s, devise="USD")
        self.assertIs(controles.unifier_unite(usd, "X"), usd)

    def test_pic_d_un_titre_retire_seulement_s_il_est_dementi(self):
        s = {"dates": ["1", "2", "3"], "prix": [100.0, 140.0, 101.0]}
        for verdict, reste in ((True, 2), (False, 3), (None, 3)):
            self.assertEqual(len(controles.retirer_pics(s, "MC.PA", "test", dementi=lambda j, p: verdict)["prix"]), reste)

    def test_barre_du_jour_repetee(self):
        with mock.patch.object(marche, "_dementi", return_value=None):
            r = marche._nettoyer("MC.PA", {"dates": ["2026-12-21", "2026-12-22", "2026-12-22"], "prix": [1.0, 2.0, 2.1], "devise": "EUR"})
        self.assertEqual((r["dates"], r["prix"]), (["2026-12-21", "2026-12-22"], [1.0, 2.1]))

    def test_dividende_double_ou_demesure(self):
        d = lambda jour, m: {"date": jour, "instant": time.mktime(time.strptime(jour, "%Y-%m-%d")), "montant": m, "devise": "GBp"}
        cours = {"dates": ["2025-01-01", "2026-09-01"], "prix": [500.0, 500.0]}
        liste = [d("2025-03-01", 5.0), d("2025-09-01", 5.0), d("2025-09-04", 5.0), d("2026-03-01", 5.0), d("2026-06-01", 60.0),
                 d("2026-09-10", 500.0)]
        with mock.patch.object(marche, "historique", return_value=cours):
            r = marche._dividendes_plausibles("X.L", liste)
        self.assertEqual([x["montant"] for x in r], [5.0, 5.0, 5.0, 60.0])       # exceptionnel mais possible : garde
        self.assertEqual(len([e for e in controles.journal() if e["genre"] == "dividende"]), 2)


if __name__ == "__main__":
    unittest.main()
