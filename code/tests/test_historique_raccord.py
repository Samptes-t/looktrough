# -*- coding: utf-8 -*-
"""
Historiques de cours : mise a jour incrementale (5 derniers jours raccordes a la
serie connue) acceptee seulement si elle est prouvee exacte.
"""

import time
import unittest
from unittest import mock

import outils_test as O  # noqa: F401  (dossier jetable)

import marche
import reseau

CONNUE = {"dates": ["2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30"],
          "prix": [100.0, 101.0, 102.0, 103.0, 104.0], "devise": "EUR"}


class TestRaccord(unittest.TestCase):
    def test_raccord_exact(self):
        recent = {"dates": ["2026-10-28", "2026-10-29", "2026-10-30", "2026-11-02"],
                  "prix": [102.0, 103.0, 104.5, 105.0], "devise": "EUR"}     # 30/10 lue en seance : 104 -> 104,5
        s = marche._raccorder(CONNUE, recent)
        self.assertEqual(s["dates"], CONNUE["dates"][:2] + recent["dates"])
        self.assertEqual(s["prix"], [100.0, 101.0, 102.0, 103.0, 104.5, 105.0])

    def test_dividende_ou_division_refuse(self):
        # Cours ajustes reecrits depuis (dividende) : les seances communes different
        recent = {"dates": ["2026-10-28", "2026-10-29", "2026-11-02"], "prix": [101.2, 102.2, 104.0], "devise": "EUR"}
        self.assertIsNone(marche._raccorder(CONNUE, recent))

    def test_serie_mensuelle_refusee(self):
        # range=max renvoie des clotures mensuelles : aucune seance commune avec 5 jours quotidiens
        mensuelle = {"dates": ["2026-08-01", "2026-09-01", "2026-10-01"], "prix": [1.0, 2.0, 3.0], "devise": "USD"}
        recent = {"dates": ["2026-10-28", "2026-10-29", "2026-10-30"], "prix": [3.1, 3.2, 3.3], "devise": "USD"}
        self.assertIsNone(marche._raccorder(mensuelle, recent))

    def test_devise_differente_refusee(self):
        recent = dict(CONNUE, devise="USD")
        self.assertIsNone(marche._raccorder(CONNUE, recent))

    def test_historique_utilise_le_raccord(self):
        cle = "hist:TEST.PA:5y"
        with mock.patch.object(reseau, "lire_cache", return_value=None), \
                mock.patch.object(reseau, "lire_cache_perime", return_value=(CONNUE, time.time() - 20 * 3600)), \
                mock.patch.object(reseau, "ecrire_cache") as ecrire, \
                mock.patch.object(marche, "_telecharger_historique") as telecharger:
            telecharger.return_value = {"dates": ["2026-10-28", "2026-10-29", "2026-10-30", "2026-11-02"],
                                        "prix": [102.0, 103.0, 104.0, 105.0], "devise": "EUR"}
            h = marche.historique("TEST.PA", "5y")
        telecharger.assert_called_once_with("TEST.PA", "5d", True)     # 5 jours seulement
        self.assertEqual(h["prix"][-1], 105.0)
        # La serie du cache, puis l'archive durable (titres radies) : rien d'autre
        self.assertEqual([c[0][0] for c in ecrire.call_args_list], [cle, "archive:TEST.PA:ajuste"])

    def test_profondeur_quotidienne(self):
        self.assertEqual(marche.PROFONDEUR_QUOTIDIENNE, "10y")          # jamais « max » (mensuel)


if __name__ == "__main__":
    unittest.main()
