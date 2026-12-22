# -*- coding: utf-8 -*-
"""
Societes europeennes : chiffre d'affaires publie par Yahoo sous OperatingRevenue (TotalRevenue
absent depuis fin 2026), et lecture des rapports annuels officiels ESEF (xBRL-JSON).
Donnees fictives reprenant la forme des vraies reponses (LVMH, 11/12/2026). Sans reseau.
"""

import unittest

import outils_test as O  # noqa: F401

import entreprises
import esef


def _serie(type_, points):
    return {"meta": {"type": [type_]}, "timestamp": [1],
            type_: [{"asOfDate": d, "currencyCode": "EUR", "reportedValue": {"raw": v}} for d, v in points]}


class TestChiffreAffairesEuropeen(unittest.TestCase):
    def test_operating_revenue_en_repli(self):
        donnees = {"timeseries": {"result": [
            _serie("annualOperatingRevenue", [("2024-12-31", 84682e6), ("2025-12-31", 80807e6)]),
            _serie("annualOperatingIncome", [("2024-12-31", 19577e6), ("2025-12-31", 17668e6)]),
            _serie("annualNetIncomeCommonStockholders", [("2024-12-31", 12550e6), ("2025-12-31", 11000e6)]),
        ]}}
        r = entreprises.normaliser_yahoo(donnees)
        A = r["annuel"]
        self.assertEqual([p["fin"] for p in A["periodes"]], ["2024-12-31", "2025-12-31"])
        self.assertEqual(A["series"]["chiffre_affaires"], [84682e6, 80807e6])
        self.assertEqual(A["etiquettes"]["chiffre_affaires"], ["OperatingRevenue", "OperatingRevenue"])
        self.assertAlmostEqual(A["series"]["marge_operationnelle"][1], 17668 / 80807 * 100)
        self.assertNotIn("_ca_exploitation", A["series"])

    def test_total_revenue_prioritaire(self):
        donnees = {"timeseries": {"result": [
            _serie("annualTotalRevenue", [("2025-12-31", 100.0)]),
            _serie("annualOperatingRevenue", [("2025-12-31", 90.0)]),
        ]}}
        A = entreprises.normaliser_yahoo(donnees)["annuel"]
        self.assertEqual(A["series"]["chiffre_affaires"], [100.0])
        self.assertEqual(A["etiquettes"]["chiffre_affaires"], ["TotalRevenue"])


class TestEsef(unittest.TestCase):
    RAPPORT = {"facts": {
        "f1": {"value": "84683000000", "dimensions": {"concept": "ifrs-full:Revenue", "entity": "lei:X",
               "period": "2024-01-01T00:00:00/2025-01-01T00:00:00", "unit": "iso4217:EUR"}},
        "f2": {"value": "86153000000", "dimensions": {"concept": "ifrs-full:Revenue", "entity": "lei:X",
               "period": "2023-01-01T00:00:00/2024-01-01T00:00:00", "unit": "iso4217:EUR"}},
        # Segment (axe supplementaire) : pas le chiffre du groupe
        "f3": {"value": "1000", "dimensions": {"concept": "ifrs-full:Revenue", "entity": "lei:X",
               "period": "2024-01-01T00:00:00/2025-01-01T00:00:00", "unit": "iso4217:EUR",
               "ifrs-full:SegmentsAxis": "lvmh:Mode"}},
        # Semestre : ecarte
        "f4": {"value": "40000000000", "dimensions": {"concept": "ifrs-full:Revenue", "entity": "lei:X",
               "period": "2024-01-01T00:00:00/2024-07-01T00:00:00", "unit": "iso4217:EUR"}},
        # Concept moins prefere pour le meme exercice : ne remplace pas Revenue
        "f5": {"value": "1", "dimensions": {"concept": "ifrs-full:RevenueFromContractsWithCustomers", "entity": "lei:X",
               "period": "2024-01-01T00:00:00/2025-01-01T00:00:00", "unit": "iso4217:EUR"}},
        "f6": {"value": "12550000000", "dimensions": {"concept": "ifrs-full:ProfitLossAttributableToOwnersOfParent",
               "entity": "lei:X", "period": "2024-01-01T00:00:00/2025-01-01T00:00:00", "unit": "iso4217:EUR"}},
    }}

    def test_faits_du_groupe_sur_un_an(self):
        f = esef.extraire_faits(self.RAPPORT)
        self.assertEqual(f["devise"], "EUR")
        self.assertEqual(f["valeurs"]["chiffre_affaires"], {"2024-12-31": 84683e6, "2023-12-31": 86153e6})
        self.assertEqual(f["valeurs"]["resultat_net"], {"2024-12-31": 12550e6})
        self.assertEqual(f["concepts"]["chiffre_affaires"], "ifrs-full:Revenue")

    def test_fin_exercice_borne_exclusive(self):
        self.assertEqual(esef._fin_exercice("2024-01-01T00:00:00/2025-01-01T00:00:00"), ("2024-12-31", 366))
        self.assertEqual(esef._fin_exercice("2025-01-01"), (None, None))


if __name__ == "__main__":
    unittest.main()
