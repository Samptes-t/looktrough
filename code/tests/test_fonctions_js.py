# -*- coding: utf-8 -*-
"""
Garde-fou : toute fonction appelee dans l'interface (web/*.js) doit etre
definie quelque part. Sans node, rien d'autre ne le verifie : le 09/11/2026,
la suppression de blocPerformance() a casse le tableau de bord (« Valorisation
impossible : blocPerformance is not defined ») sans qu'aucun test ne bronche.

Les fonctions du projet sont en camelCase (chargerPatrimoine, blocPerformance) :
seuls ces noms sont controles, ce qui ecarte les mots des textes affiches.
Un appel garde par `typeof nom === 'function'` est accepte.
"""

import glob
import os
import re
import unittest

import outils_test as O


def _code(texte):
    texte = re.sub(r"/\*.*?\*/", "", texte, flags=re.S)
    texte = re.sub(r"(^|[^:\\])//[^\n]*", r"\1", texte)
    for guillemet in ("'", '"', "`"):
        texte = re.sub(guillemet + r"(?:\\.|[^" + guillemet + r"\\\n])*" + guillemet, "''", texte)
    return texte


def _lire(chemin):
    with open(chemin, encoding="utf-8") as f:
        return f.read()


class TestNomsGlobauxUniques(unittest.TestCase):
    def test_pas_de_doublon_entre_fichiers(self):
        # Les scripts partagent un seul espace global : un second « var X » ou
        # « function X » ecrase le premier sans erreur (vu le 11/11/2026 : MOIS_COURTS).
        vus, doublons = {}, []
        for f in sorted(glob.glob(os.path.join(O.CODE, "web", "*.js"))):
            for nom in set(re.findall(r"^(?:var|function)\s+([A-Za-z_$][\w$]*)", _lire(f), re.M)):
                if nom in vus:
                    doublons.append("%s (%s et %s)" % (nom, vus[nom], os.path.basename(f)))
                vus[nom] = os.path.basename(f)
        self.assertEqual(doublons, [])


class TestFonctionsDefinies(unittest.TestCase):
    def test_aucun_appel_orphelin(self):
        fichiers = glob.glob(os.path.join(O.CODE, "web", "*.js"))
        code = "\n".join(_code(_lire(f)) for f in fichiers)
        definies = set(re.findall(r"function\s+([A-Za-z_$][\w$]*)", code))
        definies |= set(re.findall(r"(?:var|let|const)\s+([A-Za-z_$][\w$]*)\s*=", code))
        definies |= set(re.findall(r"window\.([A-Za-z_$][\w$]*)\s*=", code))
        for liste in re.findall(r"function\s*[\w$]*\s*\(([^)]*)\)", code):
            definies |= {p.strip() for p in liste.split(",") if p.strip()}
        gardees = set(re.findall(r"typeof\s+([A-Za-z_$][\w$]*)\s*===?\s*''", code))
        appelees = set(re.findall(r"(?<![\w$.])([a-z][a-z0-9]*[A-Z][\w$]*)\s*\(", code))
        orphelines = sorted(appelees - definies - gardees - {"parseInt", "parseFloat", "isNaN", "isFinite",
                                                             "setTimeout", "clearTimeout", "setInterval", "clearInterval",
                                                             "encodeURIComponent", "decodeURIComponent",
                                                             "requestAnimationFrame", "getComputedStyle", "structuredClone"})
        self.assertEqual(orphelines, [], "Fonctions appelées mais définies nulle part : %s" % orphelines)

    def test_aucun_appel_orphelin_mot_simple(self):
        """Meme controle pour les noms d'un seul mot (indicateur(), teinte()...) : le 25/11/2026,
        deux aides retirees avec les vues Synthese et Risque ont casse la Transparence."""
        fichiers = glob.glob(os.path.join(O.CODE, "web", "*.js"))
        code = "\n".join(_code(_lire(f)) for f in fichiers)
        definies = set(re.findall(r"function\s+([A-Za-z_$][\w$]*)", code))
        definies |= set(re.findall(r"(?:var|let|const)\s+([A-Za-z_$][\w$]*)\s*=", code))
        definies |= set(re.findall(r"window\.([A-Za-z_$][\w$]*)\s*=", code))
        for liste in re.findall(r"function\s*[\w$]*\s*\(([^)]*)\)", code):
            definies |= {p.strip() for p in liste.split(",") if p.strip()}
        appelees = set(re.findall(r"(?<![\w$.'\"])([a-z][a-z0-9]*)\s*\(", code))
        mots_du_langage = {"if", "for", "while", "switch", "catch", "function", "return", "typeof", "await",
                           "fetch", "alert", "confirm", "prompt", "async", "in", "of", "new", "delete", "void",
                           "else", "do", "case", "throw", "yield", "url", "rgba", "rgb", "translate", "rotate",
                           "scale", "calc", "var", "repeat", "minmax", "matrix", "blur", "brightness"}
        orphelines = sorted(appelees - definies - mots_du_langage)
        self.assertEqual(orphelines, [], "Fonctions (un mot) appelées mais définies nulle part : %s" % orphelines)


if __name__ == "__main__":
    unittest.main()
