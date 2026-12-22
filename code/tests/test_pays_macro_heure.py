# -*- coding: utf-8 -*-
"""
Repartition par pays (pays.py), et heure
d'execution des transactions. Aucun appel reseau : sources simulees.
"""

import json
import unittest
from unittest import mock

import outils_test as O

import patrimoine as pa
import pays
import reseau


class TestPaysSousJacent(unittest.TestCase):
    def setUp(self):
        reseau.vider_cache(tout=True)
        pays.oublier_bases()
        pays._base = {"sedol": {}, "ticker": {}, "date": None}      # base integree vide : on teste la mecanique

    def test_regle_indice_americain(self):
        self.assertEqual(pays.pays_sous_jacent({"source_indice": "SP500", "type_source": "ssga", "devise": "USD"}), ("US", "indice"))

    def test_devise_locale_et_hong_kong(self):
        f = pays.pays_sous_jacent
        self.assertEqual(f({"source_indice": "WORLD_EX_US", "type_source": "ssga", "devise": "KRW"}), ("KR", "devise"))
        self.assertEqual(f({"source_indice": "MSCI_EM", "type_source": "ssga", "devise": "HKD"}), ("CN", "devise"))
        self.assertEqual(f({"source_indice": "WORLD_EX_US", "type_source": "ssga", "devise": "HKD"}), ("HK", "devise"))
        self.assertEqual(f({"source_indice": "MSCI_ACWI", "type_source": "ssga", "devise": "HKD"})[0], None)

    def test_euro_par_place_de_cotation(self):
        pays._base["sedol"]["B929F46"] = "NL"                            # base integree
        l = {"source_indice": "WORLD_EX_US", "type_source": "ssga", "devise": "EUR", "sedol": "B929F46"}
        self.assertEqual(pays.pays_sous_jacent(l), ("NL", "place"))
        self.assertEqual(pays.pays_sous_jacent(dict(l, sedol="XXXXXXX")), (None, "à compléter"))   # jamais devine
        pays._base["sedol"]["YYYYYYY"] = ""                              # cherche, introuvable
        self.assertEqual(pays.pays_sous_jacent(dict(l, sedol="YYYYYYY")), (None, "place inconnue"))

    def test_certificat_en_dollars_verifie_le_nom(self):
        profils = {"IBN": {"pays": "India", "nom": "ICICI Bank Limited"}, "SMSN": {"pays": "United States", "nom": "Autre société"}}
        with mock.patch("marche.profil", side_effect=lambda t: profils.get(t) or {}):
            f = pays.pays_sous_jacent
            self.assertEqual(f({"source_indice": "MSCI_EM", "type_source": "ssga", "devise": "USD", "ticker": "IBN",
                                "nom": "ICICI BANK LTD SPON ADR"}), ("IN", "profil"))
            self.assertIsNone(f({"source_indice": "WORLD_EX_US", "type_source": "ssga", "devise": "USD", "ticker": "SMSN",
                                 "nom": "SAMSUNG ELECTR GDR REG S"})[0])

    def test_openfigi_ligne_composite_et_debit(self):
        def envoyer(corps):
            ids = [j["idValue"] for j in json.loads(corps)]
            return 200, json.dumps([{"data": [{"figi": "B", "compositeFIGI": "A", "exchCode": "GY"},
                                               {"figi": "A", "compositeFIGI": "A", "exchCode": "GR"}]} for _ in ids])
        self.assertEqual(pays.resoudre_sedols(["S1", "S2"], envoyer=envoyer), 0)
        self.assertEqual(pays._connu("sedol", "S1"), "DE")              # code composite GR -> Allemagne
        self.assertEqual(pays.resoudre_sedols(["S3"], envoyer=lambda c: (429, "")), 1)
        self.assertIsNone(pays._connu("sedol", "S3"))
        # La base apprise est ecrite sur disque en un seul fichier et relue
        pays.oublier_bases()
        pays._base = {"sedol": {}, "ticker": {}, "date": None}
        self.assertEqual(pays._connu("sedol", "S2"), "DE")
        # Deja connu : aucune requete
        self.assertEqual(pays.resoudre_sedols(["S1"], envoyer=lambda c: self.fail("requete inutile")), 0)

    def test_base_integree_livree(self):
        pays.oublier_bases()
        b = pays.base_integree()
        self.assertGreater(len(b["sedol"]), 500)
        self.assertTrue(all(v == "" or len(v) == 2 for v in list(b["sedol"].values()) + list(b["ticker"].values())))


class TestRepartition(unittest.TestCase):
    def test_crypto_autre_fonds_ouvert_et_non_identifie(self):
        O.nouvelle_base()
        tableau = {"lignes": [
            {"ticker": "BTC-EUR", "compte": "CRYPTO", "valeur": 100.0, "quantite": 1, "type": "CRYPTOCURRENCY"},
            {"ticker": "ETF.PA", "compte": "PEA", "valeur": 300.0, "quantite": 1, "type": "ETF"},
            {"ticker": "SMSD.IL", "compte": "CTO", "valeur": 100.0, "quantite": 1, "type": "EQUITY"}]}
        compos = {
            "BTC-EUR": {"type": "CRYPTOCURRENCY", "composition": {"type_source": "direct", "lignes": []}},
            "ETF.PA": {"type": "ETF", "composition": {"type_source": "ssga", "origine": "test", "couverture": 90.0, "lignes": [
                {"poids": 60.0, "source_indice": "SP500", "type_source": "ssga", "devise": "USD"},
                {"poids": 30.0, "source_indice": "WORLD_EX_US", "type_source": "ssga", "devise": "JPY"}]}},
            "SMSD.IL": {"type": "EQUITY", "composition": {"type_source": "direct", "lignes": []}}}
        with mock.patch("pays.pays_profil", side_effect=lambda t, n=None: "KR" if t == "SMSD.IL" else None):
            r = pays.repartition("GLOBAL", tableau=tableau, preparer=lambda t, v: compos[t])
        poids = {p["iso"]: round(p["poids"], 6) for p in r["pays"]}
        self.assertEqual(poids, {"US": 36.0, "JP": 18.0, "KR": 20.0})
        self.assertAlmostEqual(r["autre"]["Crypto-actifs"]["poids"], 20.0)
        self.assertAlmostEqual(r["non_identifie"]["composition non détaillée"]["poids"], 6.0)   # 10 % de l'ETF non publie
        total = sum(poids.values()) + 20.0 + 6.0
        self.assertAlmostEqual(total, 100.0)


class TestHeureTransaction(unittest.TestCase):
    def test_normalisation(self):
        self.assertEqual(pa._heure("9h05"), "09:05")
        self.assertEqual(pa._heure("17:30:12"), "17:30")
        self.assertIsNone(pa._heure(""))
        with self.assertRaises(Exception):
            pa._heure("25:00")

    def test_heure_de_paris_en_utc(self):
        self.assertEqual(pa.instant_transaction({"date": "2026-11-18", "heure": "15:30"}), "2026-11-18T14:30Z")
        self.assertEqual(pa.instant_transaction({"date": "2026-07-01", "heure": "15:30"}), "2026-07-01T13:30Z")
        self.assertIsNone(pa.instant_transaction({"date": "2026-07-01"}))

    def test_enregistree_et_relue(self):
        O.nouvelle_base()
        cto = [c for c in pa.comptes() if c["code"] == "CTO"][0]
        pa.ajouter_transaction(cto["id"], None, {"date": "2026-11-18", "type": "DEPOT", "montant": 10, "heure": "9:15"})
        self.assertEqual(pa.transactions(cto["id"])[0]["heure"], "09:15")


if __name__ == "__main__":
    unittest.main()


class TestMatieresPremieres(unittest.TestCase):
    def test_etc_or_contre_mines_d_or(self):
        self.assertEqual(pa.categorie("EQUITY", "iShares Physical Gold ETC"), "Matières premières")
        self.assertEqual(pa.categorie("ETF", "VanEck Gold Miners UCITS ETF"), "ETF et fonds")
        self.assertEqual(pa.categorie("ETF", "iShares Gold Producers UCITS ETF"), "ETF et fonds")
        self.assertEqual(pa.categorie("EQUITY", "Barrick Gold Corporation"), "Actions en direct")
        self.assertEqual(pa.categorie("ETF", "WisdomTree Brent Crude Oil"), "Matières premières")
        import indices
        self.assertIsNone(indices.famille_hors_actions("VanEck Gold Miners UCITS ETF"))   # transparence : des actions


class TestRelevesTransparence(unittest.TestCase):
    def test_releves_et_historique(self):
        O.nouvelle_base()
        sj = [{"ticker": "AAPL", "nom": "Apple", "poids": 5.0}, {"ticker": "MSFT", "nom": "Microsoft", "poids": 4.0},
              {"ticker": None, "nom": "Sans code", "poids": 1.0}]
        pa.enregistrer_releve_transparence("GLOBAL", sj, date="2026-11-27", heure="22:20")
        pa.enregistrer_releve_transparence("GLOBAL", [dict(sj[0], poids=5.5), dict(sj[2], poids=1.2)], date="2026-11-28", heure="09:00")
        self.assertEqual(pa.releve_du_jour("GLOBAL", "2026-11-28"), "09:00")
        # Releve du soir : remplace celui du matin, sans doublon
        pa.enregistrer_releve_transparence("GLOBAL", [dict(sj[0], poids=5.6), dict(sj[1], poids=4.4)], date="2026-11-28", heure="22:20")
        H = pa.historique_transparence("GLOBAL")
        self.assertEqual(H["dates"], ["2026-11-27", "2026-11-28"])
        par = {s["ticker"] or s["nom"]: s["poids"] for s in H["series"]}
        self.assertEqual(par["AAPL"], [5.0, 5.6])
        self.assertEqual(par["MSFT"], [4.0, 4.4])
        self.assertNotIn("Sans code", par)            # absent du dernier releve : pas dans le top affiche

    def test_controle_decouvert(self):
        axe = ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"]
        D = pa.periodes_decouvert(axe, {"PEA": [0.0, -50.0, -120.0, 10.0], "CTO": None})
        self.assertEqual(D, [{"compte": "PEA", "debut": "2026-01-02", "fin": "2026-01-03", "minimum": -120.0, "date_minimum": "2026-01-03"}])


class TestClasseSaisieEtDbnomics(unittest.TestCase):
    def test_classe_a_la_saisie(self):
        profils = {"IGLN.L": {"type": "EQUITY", "nom": "iShares Physical Gold ETC", "prix": 60},
                   "IWDA.AS": {"type": "ETF", "nom": "iShares Core MSCI World UCITS ETF", "prix": 100},
                   "ABX": {"type": "EQUITY", "nom": "Barrick Gold Corporation", "prix": 20}}
        with mock.patch("marche.profil", side_effect=lambda t: profils.get(t) or {}):
            c = pa.classe_instrument("IGLN.L")
            self.assertEqual((c["classe"], c["doute"]), ("Matières premières", True))
            self.assertEqual((pa.classe_instrument("IWDA.AS")["classe"], pa.classe_instrument("IWDA.AS")["doute"]), ("ETF et fonds", False))
            self.assertTrue(pa.classe_instrument("ABX")["doute"])           # « Gold » dans le nom d'une société
            self.assertTrue(pa.classe_instrument("INCONNU")["doute"])

