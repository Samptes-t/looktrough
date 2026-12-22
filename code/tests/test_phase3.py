# -*- coding: utf-8 -*-
"""
Tests de la phase 3 (Entreprises), sans reseau.

Les fichiers de donnees/tests/sec/ sont des EXTRAITS FIGES de vrais faits XBRL
publies par la SEC (companyfacts, telecharges le 18/10/2026, etiquettes utiles
seulement, periodes depuis 2019). Les valeurs attendues sont celles des
rapports annuels publies.

    python -X utf8 -m unittest discover -s code/tests -v
"""

import io
import json
import os
import unittest
import zipfile
import xml.etree.ElementTree as ET

import outils_test as O

import entreprises as e
import export_excel


def charger(ticker):
    with open(os.path.join(O.DOSSIER_FIXTURES, "sec", ticker + ".json"), encoding="utf-8") as f:
        return e.normaliser_sec(json.load(f))


def indice(bloc, fin):
    return [p["fin"] for p in bloc["periodes"]].index(fin)


class TestNormalisationSEC(unittest.TestCase):
    def test_apple_exercice_2024(self):
        r = charger("AAPL")
        self.assertEqual((r["devise_comptes"], r["taxonomie"]), ("USD", "us-gaap"))
        A = r["annuel"]
        i = indice(A, "2024-09-28")
        s = A["series"]
        # Chiffres du 10-K 2024 d'Apple
        self.assertEqual(s["chiffre_affaires"][i], 391035000000)
        self.assertEqual(s["resultat_net"][i], 93736000000)
        self.assertEqual(s["bpa"][i], 6.08)
        self.assertEqual(s["flux_exploitation"][i], 118254000000)
        self.assertEqual(s["capex"][i], 9447000000)
        # FCF = flux d'exploitation - |capex|, toujours recalcule
        self.assertEqual(s["fcf"][i], 118254000000 - 9447000000)

    def test_quatrieme_trimestre_calcule_et_signale(self):
        T = charger("AAPL")["trimestriel"]
        j = indice(T, "2025-09-27")             # T4 fiscal 2025 : absent de tout 10-Q
        self.assertTrue(T["periodes"][j]["calcule"])
        self.assertEqual(T["series"]["chiffre_affaires"][j], 102466000000)
        self.assertTrue(T["derives"]["chiffre_affaires"][j])
        self.assertIsNone(T["series"]["bpa"][j])  # le BPA ne s'additionne pas

    def test_microsoft_et_ebitda_non_publie(self):
        A = charger("MSFT")["annuel"]
        i = indice(A, "2025-06-30")
        self.assertEqual(A["series"]["chiffre_affaires"][i], 281724000000)
        # Microsoft ne publie pas ses amortissements sous une etiquette standard : n.d., pas d'estimation
        self.assertIsNone(A["series"]["ebitda"][i])
        self.assertIsNone(A["series"]["dette_nette_ebitda"][i])

    def test_nvidia_rupture_d_etiquette(self):
        r = charger("NVDA")
        ca = [x for x in r["ruptures"] if x["metrique"] == "chiffre_affaires"]
        self.assertTrue(ca)
        self.assertNotEqual(ca[0]["de"], ca[0]["vers"])

    def test_asml_us_gaap_en_euros(self):
        r = charger("ASML")
        self.assertEqual((r["devise_comptes"], r["taxonomie"]), ("EUR", "us-gaap"))
        self.assertIsNone(r["trimestriel"])     # 20-F : pas de trimestres

    def test_sap_ifrs(self):
        r = charger("SAP")
        self.assertEqual((r["devise_comptes"], r["taxonomie"]), ("EUR", "ifrs-full"))
        A = r["annuel"]
        i = indice(A, "2024-12-31")
        self.assertEqual(A["series"]["chiffre_affaires"][i], 34176000000)
        self.assertIsNotNone(A["series"]["ebitda"][i])

    def test_tsmc_amortissements_additionnes(self):
        A = charger("TSM")["annuel"]
        i = indice(A, "2024-12-31")
        # Corporels + incorporels, publies separement par TSMC : somme signalee comme calculee
        self.assertEqual(A["series"]["amortissements"][i], 653610500000 + 9186100000)
        self.assertTrue(A["derives"]["amortissements"][i])


class TestYahoo(unittest.TestCase):
    def test_engie(self):
        with open(os.path.join(O.DOSSIER_FIXTURES, "yahoo_engi.json"), encoding="utf-8") as f:
            r = e.normaliser_yahoo(json.load(f))
        A = r["annuel"]
        self.assertEqual(r["devise_comptes"], "EUR")
        self.assertEqual(len(A["periodes"]), 4)
        i = indice(A, "2025-12-31")
        s = A["series"]
        self.assertGreater(s["capex"][i], 0)                       # Yahoo le donne negatif
        self.assertEqual(s["fcf"][i], s["flux_exploitation"][i] - s["capex"][i])
        self.assertGreater(s["dividendes_verses"][i], 0)


class TestRatios(unittest.TestCase):
    def _bloc(self, **series):
        n = 1
        bloc = {"periodes": [{"fin": "2025-12-31", "libelle": "Ex. 2025"}], "series": {}, "derives": {}, "etiquettes": {}}
        for cle in e.METRIQUES:
            bloc["series"][cle] = [series.get(cle)]
            bloc["derives"][cle] = [False] * n
            bloc["etiquettes"][cle] = [None] * n
        e._calculer_derivees(bloc)
        return bloc["series"]

    def test_definitions(self):
        s = self._bloc(resultat_operationnel=80.0, amortissements=-20.0, dette=300.0, tresorerie=100.0,
                       flux_exploitation=90.0, capex=-30.0, chiffre_affaires=1000.0)
        self.assertEqual(s["ebitda"][0], 100.0)                 # 80 + |20|
        self.assertEqual(s["dette_nette"][0], 200.0)
        self.assertEqual(s["dette_nette_ebitda"][0], 2.0)
        self.assertEqual(s["fcf"][0], 60.0)
        self.assertEqual(s["dette_fcf"][0], 5.0)

    def test_denominateurs_negatifs(self):
        s = self._bloc(resultat_operationnel=-50.0, amortissements=10.0, dette=300.0, tresorerie=0.0,
                       flux_exploitation=10.0, capex=40.0)
        self.assertIsNone(s["dette_nette_ebitda"][0])           # EBITDA negatif : n.s. a l'affichage
        self.assertIsNone(s["dette_fcf"][0])                    # FCF negatif


# Instance XBRL minimale, construite avec les vrais chiffres du 10-K 2025 d'Apple
# (axe produits : « Product » est un sous-total et « Service » apparait deux fois,
# exactement comme dans le depot).
def _instance(faits):
    contextes, elements = [], []
    for k, (etiquette, dims, debut, fin, valeur) in enumerate(faits):
        membres = "".join('<xbrldi:explicitMember dimension="%s">%s</xbrldi:explicitMember>' % d for d in dims)
        segment = "<xbrli:segment>%s</xbrli:segment>" % membres if dims else ""
        contextes.append('<xbrli:context id="c%d"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier>%s'
                         '</xbrli:entity><xbrli:period><xbrli:startDate>%s</xbrli:startDate><xbrli:endDate>%s'
                         '</xbrli:endDate></xbrli:period></xbrli:context>' % (k, segment, debut, fin))
        elements.append('<us-gaap:%s contextRef="c%d" unitRef="usd" decimals="-6">%d</us-gaap:%s>'
                        % (etiquette, k, valeur, etiquette))
    return ('<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi" '
            'xmlns:us-gaap="http://fasb.org/us-gaap/2025">%s%s</xbrli:xbrl>' % ("".join(contextes), "".join(elements))).encode()


CA = "RevenueFromContractWithCustomerExcludingAssessedTax"
AXE = "srt:ProductOrServiceAxis"
APPLE = {  # exercice clos le 27/09/2025
    "us-gaap:ProductMember": 307003000000, "us-gaap:ServiceMember": 109158000000,
    "aapl:IPhoneMember": 209586000000, "aapl:MacMember": 33708000000, "aapl:IPadMember": 28023000000,
    "aapl:WearablesHomeandAccessoriesMember": 35686000000,
}


class TestSegments(unittest.TestCase):
    def faits(self):
        f = [(CA, (), "2024-09-29", "2025-09-27", 416161000000)]
        for membre, v in APPLE.items():
            f.append((CA, ((AXE, membre),), "2024-09-29", "2025-09-27", v))
        f.append((CA, ((AXE, "us-gaap:ServiceMember"),), "2024-09-29", "2025-09-27", 109158000000))  # doublon
        # Un trimestre (ignore) et un fait a deux dimensions inconnues (ignore)
        f.append((CA, ((AXE, "aapl:IPhoneMember"),), "2025-06-29", "2025-09-27", 49000000000))
        f.append((CA, ((AXE, "aapl:MacMember"), ("x:AutreAxis", "x:Truc")), "2024-09-29", "2025-09-27", 1))
        return e.lire_instance(_instance(f), {CA})

    def test_partition_et_sous_total_retire(self):
        axes = e.construire_segments([("2025-10-31", self.faits())], {"aapl:IPhoneMember": "iPhone"})
        P = axes["produits"]
        self.assertEqual(P["sous_totaux_retires"], ["Product"])
        self.assertEqual([m["libelle"] for m in P["membres"]][:2], ["iPhone", "Service"])
        self.assertEqual(len(P["membres"]), 5)                 # Service une seule fois
        self.assertEqual(P["partition"], [True])               # retombe sur 416 161 M$
        self.assertEqual(P["total"], [416161000000])

    def test_membres_renommes_fusionnes(self):
        # Meme activite, renommee d'un rapport a l'autre (cas reel : Nvidia)
        ancien = e.lire_instance(_instance([
            (CA, (), "2022-01-31", "2023-01-29", 26974000000),
            (CA, (("us-gaap:StatementBusinessSegmentsAxis", "nvda:ComputeAndNetworkingMember"),), "2022-01-31", "2023-01-29", 15068000000),
            (CA, (("us-gaap:StatementBusinessSegmentsAxis", "nvda:GraphicsMember"),), "2022-01-31", "2023-01-29", 11906000000)]), {CA})
        recent = e.lire_instance(_instance([
            (CA, (), "2025-01-27", "2026-01-25", 215938000000),
            (CA, (("us-gaap:StatementBusinessSegmentsAxis", "nvda:ComputeNetworkingMember"),), "2025-01-27", "2026-01-25", 193479000000),
            (CA, (("us-gaap:StatementBusinessSegmentsAxis", "nvda:GraphicsMember"),), "2025-01-27", "2026-01-25", 22459000000)]), {CA})
        libelles = {"nvda:ComputeNetworkingMember": "Compute & Networking",
                    "nvda:ComputeAndNetworkingMember": "Compute And Networking"}
        S = e.construire_segments([("2026", recent), ("2023", ancien)], libelles)["segments"]
        self.assertEqual(len(S["membres"]), 2)
        self.assertEqual(S["partition"], [True, True])

    def test_libelles(self):
        lab = (b'<link:linkbase xmlns:link="http://www.xbrl.org/2003/linkbase" xmlns:xlink="http://www.w3.org/1999/xlink">'
               b'<link:labelLink><link:loc xlink:label="loc_a" xlink:href="x.xsd#aapl_IPhoneMember"/>'
               b'<link:label xlink:label="lab_a" xlink:role="http://www.xbrl.org/2003/role/label">iPhone [Member]</link:label>'
               b'<link:label xlink:label="lab_a" xlink:role="http://www.xbrl.org/2003/role/terseLabel">iPhone</link:label>'
               b'<link:labelArc xlink:from="loc_a" xlink:to="lab_a"/></link:labelLink></link:linkbase>')
        self.assertEqual(e.lire_libelles(lab), {"aapl:IPhoneMember": "iPhone"})
        self.assertEqual(e._libelle_membre("us-gaap:ServiceMember", {}), "Service")


class TestExcel(unittest.TestCase):
    def test_classeur_valide_et_numerique(self):
        etats = charger("AAPL")
        etats.update({"metriques": {c: {"libelle": l, "nature": n} for c, (l, n, _t) in e.METRIQUES.items()},
                      "definitions": e.DEFINITIONS, "profondeur": {"annuel": 7, "trimestriel": 12}})
        octets = export_excel.classeur_societe({"nom": "Apple Inc.", "ticker": "AAPL", "devise": "USD"}, etats,
                                               {"ratios": [{"libelle": "Dette / FCF", "valeur": 1.0, "formule": "x",
                                                            "source": "SEC", "periode": "2025"}]}, None)
        z = zipfile.ZipFile(io.BytesIO(octets))
        for nom in z.namelist():
            ET.fromstring(z.read(nom))                       # chaque partie est du XML valide
        noms = [s.get("name") for s in ET.fromstring(z.read("xl/workbook.xml")).iter(
            "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheet")]
        self.assertIn("Compte de résultat annuel", noms)
        self.assertIn("Ratios", noms)
        feuille = z.read("xl/worksheets/sheet2.xml").decode()
        self.assertIn("<v>391035000000.0</v>", feuille)      # un nombre, pas du texte

    def test_noms_de_feuilles(self):
        self.assertEqual(export_excel._nom_feuille("A/B:C*D?" + "x" * 40, []), ("ABCD" + "x" * 40)[:31])
        self.assertEqual(export_excel._nom_feuille("Bilan", ["Bilan"]), "Bilan 2")


if __name__ == "__main__":
    unittest.main()
