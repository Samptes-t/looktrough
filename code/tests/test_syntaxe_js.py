# -*- coding: utf-8 -*-
"""
Garde-fou sur le JavaScript de l'interface (node n'est pas installe : pas
d'analyse syntaxique complete). Detecte l'erreur la plus frequente dans un code
en francais : une apostrophe d'elision non echappee dans une chaine entre
apostrophes, par exemple 'aujourd'hui' au lieu de 'aujourd\\'hui', qui casse
tout le fichier au chargement.

    python -X utf8 -m unittest discover -s code/tests -v
"""

import glob
import os
import re
import unittest

import outils_test as O

LETTRE = "A-Za-zÀ-ÿ"
# lettre, apostrophe, lettre — sans barre oblique inverse devant l'apostrophe
ELISION = re.compile("[" + LETTRE + "]'[" + LETTRE + "]")


def _fichiers():
    racine = O.CODE
    # monde.js : donnees generees (JSON entre guillemets doubles), pas du code ecrit a la main
    return ([f for f in glob.glob(os.path.join(racine, "web", "*.js")) if not f.endswith("monde.js")]
            + glob.glob(os.path.join(racine, "mobile", "public", "*.js"))
            + [os.path.join(racine, "mobile", "worker.js")])


def _code_sans_commentaires(texte):
    # Commentaires /* ... */ remplaces par autant de lignes vides (numeros conserves)
    texte = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), texte, flags=re.S)
    lignes = []
    for ligne in texte.splitlines():
        lignes.append(re.sub(r"(^|\s)//.*$", "", ligne))
    return lignes


class TestApostrophesJs(unittest.TestCase):
    def test_aucune_elision_non_echappee(self):
        fautes = []
        for f in _fichiers():
            with open(f, encoding="utf-8") as fh:
                lignes = _code_sans_commentaires(fh.read())
            for n, ligne in enumerate(lignes, 1):
                if ELISION.search(ligne):
                    fautes.append("%s:%d  %s" % (os.path.relpath(f, O.CODE), n, ligne.strip()[:90]))
        self.assertEqual(fautes, [], "Apostrophe non échappée dans une chaîne JavaScript :\n" + "\n".join(fautes))

    def test_le_garde_fou_detecte_bien(self):
        self.assertTrue(ELISION.search("x = '<span>aujourd'hui</span>';"))
        self.assertFalse(ELISION.search("x = '<span>aujourd\\'hui</span>';"))


class TestListeDeRecherche(unittest.TestCase):
    def test_la_liste_defile(self):
        """Une regle ajoutee plus bas avec « overflow: hidden » avait supprime le defilement (31/12/2026)."""
        import re
        for nom in ("style.css", os.path.join("beta", "design.css")):
            with open(os.path.join(O.CODE, "web", nom), encoding="utf-8") as f:
                regles = re.findall(r"(?m)^\.suggestions(?:\.visible)? *\{([^}]*)\}", f.read())
            valeurs = [v.strip() for r in regles for v in re.findall(r"overflow(?:-y)?: *([^;]+)", r)]
            self.assertNotIn("hidden", valeurs, nom)


if __name__ == "__main__":
    unittest.main()
