# -*- coding: utf-8 -*-
"""
Outils communs aux tests : base jetable, classeur Excel fabrique en memoire,
cotations figees. Aucun test n'a besoin du reseau, sauf ceux marques
explicitement (variable d'environnement LOOKTROUGH_TESTS_RESEAU=1).
"""

import atexit
import io
import os
import shutil
import sys
import tempfile
import zipfile

ICI = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(ICI)
if CODE not in sys.path:
    sys.path.insert(0, CODE)

DOSSIER_FIXTURES = os.path.join(os.path.dirname(CODE), "donnees", "tests")

# Dossier jetable AVANT tout import de chemins.py : la vraie base n'est jamais touchee
_TEMP = tempfile.mkdtemp(prefix="looktrough-tests-")
os.environ["LOOKTROUGH_DOSSIER"] = _TEMP

import base  # noqa: E402
import chemins  # noqa: E402

RESEAU = os.environ.get("LOOKTROUGH_TESTS_RESEAU") == "1"

# Divisions d'actions : aucune par defaut (pas de reseau) ; un test qui en a besoin
# remplace patrimoine.SOURCE_DIVISIONS et appelle patrimoine.oublier_divisions().
import patrimoine  # noqa: E402
if not RESEAU:
    patrimoine.SOURCE_DIVISIONS = lambda ticker: []
    patrimoine.SOURCE_DIVIDENDES = lambda ticker: []
    import secours  # noqa: E402
    secours.ACTIF = False


def nouvelle_base():
    """Base vide dans un sous-dossier neuf ; retourne son chemin."""
    base.fermer(sauvegarder=False)
    dossier = tempfile.mkdtemp(dir=_TEMP)
    base.REGLAGES_DEFAUT["dossier_sauvegardes"] = os.path.join(dossier, "sauvegardes")
    return base.ouvrir(os.path.join(dossier, "test.db"), sauvegarder=False)


def nettoyer():
    base.fermer(sauvegarder=False)
    shutil.rmtree(_TEMP, ignore_errors=True)


atexit.register(nettoyer)   # une seule fois, apres tous les modules de test


# ---------------------------------------------------------------------------
# Classeur de test : meme structure que « Porteufeuille Globale.xlsx »
# (feuille Portefeuille, code sans en-tete, valeurs riches Refinitiv),
# mais quantites FICTIVES : aucune donnee patrimoniale dans le depot.
# ---------------------------------------------------------------------------

LIGNES_CLASSEUR = [
    # enveloppe, code, nom, quantite, cours, devise, categorie, MIC
    ("CTO", "GOOGL", "ALPHABET INC.", 1.5, 340.59, "USD", "Action", "XNAS"),
    ("CTO", "DFNS", "VEDefenseUCITSETFUSDA", 2, 51.607, "EUR", "ETF / Fonds", "XPAR"),
    ("CTO", "AEEM", "AmundiMSCIEMSwp UCITS ETF EURA", 3, 7.491, "EUR", "ETF / Fonds", "XPAR"),
    ("CTO", "META", "META PLATFORMS, INC.", 0.5, 709.325, "USD", "Action", "XNAS"),
    ("CTO", "IGLN", "ISHARES PHYSICAL GOLD ETC", 1, 81.015, "USD", "ETF / Fonds", "XLON"),
    ("CTO", "SPPW", "StSt SPDR MSCI Wld UCITS ETF A", 1, 47.504, "EUR", "ETF / Fonds", "XFRA"),
    ("CTO", "MEUD", "AmuCoStoxEu600 UCITS ETF A", 0.1, 318.25, "EUR", "ETF / Fonds", "XMIL"),
    ("CTO", "IWDA", "iShs CoreMSCI Wld ETF USD A", 2, 130.55, "EUR", "ETF / Fonds", "XAMS"),
    ("CTO", "EOAN", "E.ON SE", 2, 17.78, "EUR", "Action", "XFRA"),
    ("CTO", "EABE", "Amundi MSCI EuClParAlgnd UETFA", 1, 96.87, "EUR", "ETF / Fonds", "XETR"),
    ("CTO", "MA", "MASTERCARD INCORPORATED", 0.5, 617.42, "USD", "Action", "XNYS"),
    ("CTO", "UEC", "URANIUM ENERGY CORP.", 5, 7.91, "USD", "Action", "XNYS"),
    ("CTO", "SSUN", "Samsung Electronics Co., Ltd.", 0.05, 2695, "EUR", "Action", "XFRA"),
    ("CTO", "COIN", "COINBASE GLOBAL, INC.", 0.5, 173.16, "USD", "Action", "XNAS"),
    ("CTO", "ALFOR", "FORSEE POWER SA", 10, 0.145, "EUR", "Action", "XPAR"),
    ("PEA", "ENGI", "ENGIE SA", 3, 23.42, "EUR", "Action", "XPAR"),
    ("PEA", "CSX5", "iShs Core EURO STOXX 50 ETF A", 1, 242.25, "EUR", "ETF / Fonds", "XAMS"),
    ("PEA", "PNAS", "Amun PEA Nasdaq-100 UETF SA", 10, 6.983, "EUR", "ETF / Fonds", "XPAR"),
    ("PEA", "GPEA", "Amundi PEA Global (MSCI ACWI) UCITS ETF Acc", 20, 5.116, "EUR", "ETF / Fonds", None),
    ("PEA", "PSP5", "Amundi PEA S&P 500 UCITS ETF A", 2, 60.35, "EUR", "ETF / Fonds", "XPAR"),
    ("CRYPTO", "BTC", "Bitcoin/Euro FX Cross Rate", 0.001, 72154.11, "EUR", "Crypto", None),
]


def _cellule(ref, valeur, chaines):
    if isinstance(valeur, (int, float)):
        return '<c r="%s"><v>%r</v></c>' % (ref, valeur)
    if valeur not in chaines:
        chaines.append(valeur)
    return '<c r="%s" t="s"><v>%d</v></c>' % (ref, chaines.index(valeur))


def fabriquer_classeur(lignes=LIGNES_CLASSEUR):
    """Octets d'un .xlsx minimal, structure identique au classeur reel."""
    chaines = []
    rangs = []
    entetes = ["Enveloppe", "Titre", "Nom", None, "Quantité", "Prix (devise locale)", "Devise",
               "Taux → EUR", "Prix (€)", "Valeur (€)", "Poids enveloppe", "Poids global", "Catégorie"]
    cellules = "".join(_cellule("%s1" % chr(65 + i), t, chaines) for i, t in enumerate(entetes) if t)
    rangs.append('<row r="1">%s</row>' % cellules)
    numero = 2
    section = None
    for env, code, nom, qte, cours, devise, cat, mic in lignes:
        if env != section:
            rangs.append('<row r="%d">%s</row>' % (numero, _cellule("A%d" % numero, env + " — section", chaines)))
            numero += 1
            section = env
        c = [_cellule("A%d" % numero, env, chaines), _cellule("C%d" % numero, nom, chaines),
             _cellule("D%d" % numero, code, chaines), _cellule("E%d" % numero, qte, chaines),
             _cellule("F%d" % numero, cours, chaines), _cellule("G%d" % numero, devise, chaines),
             _cellule("M%d" % numero, cat, chaines)]
        rangs.append('<row r="%d">%s</row>' % (numero, "".join(c)))
        numero += 1
    rangs.append('<row r="%d">%s%s</row>' % (numero, _cellule("A%d" % numero, "TOTAL PORTEFEUILLE", chaines),
                                              _cellule("J%d" % numero, 1234.5, chaines)))

    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    feuille = '<worksheet %s><sheetData>%s</sheetData></worksheet>' % (ns, "".join(rangs))
    partages = '<sst %s>%s</sst>' % (ns, "".join(
        "<si><t>%s</t></si>" % s.replace("&", "&amp;").replace("<", "&lt;") for s in chaines))
    riches = '<rvData xmlns="http://schemas.microsoft.com/office/spreadsheetml/2017/richdata">%s</rvData>' % "".join(
        "<rv><v>%s (%s:%s)</v></rv>" % (nom.replace("&", "&amp;"), mic, code)
        for _, code, nom, _, _, _, _, mic in lignes if mic)
    classeur = ('<workbook %s xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="Synthèse" sheetId="1" r:id="rId1"/>'
                '<sheet name="Portefeuille" sheetId="2" r:id="rId2"/></sheets></workbook>' % ns)
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Target="worksheets/sheet2.xml"/></Relationships>')
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("xl/workbook.xml", classeur)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", '<worksheet %s><sheetData/></worksheet>' % ns)
        z.writestr("xl/worksheets/sheet2.xml", feuille)
        z.writestr("xl/sharedStrings.xml", partages)
        z.writestr("xl/richData/rdrichvalue.xml", riches)
    return tampon.getvalue()


# ---------------------------------------------------------------------------
# Cotations figees (format de marche.lot_cotations)
# ---------------------------------------------------------------------------

SUFFIXES = {"XNAS": "", "XNYS": "", "XPAR": ".PA", "XAMS": ".AS", "XLON": ".L",
            "XETR": ".DE", "XMIL": ".MI"}


def ticker_attendu(code, mic):
    if code == "SPPW":
        return "SPPW.DE"
    if code == "GPEA":
        return "GPEA.PA"
    if code == "BTC":
        return "BTC-EUR"
    if mic == "XFRA":
        return code + ".F"
    return code + SUFFIXES[mic]


def cotations_figees():
    sortie = {}
    for env, code, nom, qte, cours, devise, cat, mic in LIGNES_CLASSEUR:
        t = ticker_attendu(code, mic)
        genre = {"Action": "EQUITY", "ETF / Fonds": "ETF", "Crypto": "CRYPTOCURRENCY"}[cat]
        if code == "IGLN":
            genre = "EQUITY"  # Yahoo type « EQUITY » cet ETC, verifie le 18/10/2026
        sortie[t] = {"ticker": t, "nom": nom.title(), "prix": cours, "devise": devise,
                     "place": "Test", "type": genre, "variation_jour_pct": 1.0,
                     "devise_comptes": "KRW" if code == "SSUN" else devise,
                     "per": {"GOOGL": 17.0, "META": 26.0, "MA": 34.0, "EOAN": 13.8, "ENGI": 14.4,
                             "COIN": None, "UEC": None, "ALFOR": None}.get(code),
                     "bpa": {"COIN": -3.8, "UEC": -0.1, "ALFOR": -0.5}.get(code),
                     "capitalisation": 1e9, "rendement_dividende": 0.01}
    # Cotation Francfort douteuse, comme constate sur SPPW.F
    sortie["SPPW.F"] = dict(sortie["SPPW.DE"], ticker="SPPW.F", prix=28.21)
    sortie["005930.KS"] = {"ticker": "005930.KS", "nom": "Samsung Electronics Co., Ltd.", "prix": 215500.0,
                           "devise": "KRW", "type": "EQUITY", "devise_comptes": "KRW",
                           "per": None, "bpa": None, "capitalisation": 1.4e15}
    return sortie


def recherche_figee(texte):
    if "samsung" in texte.lower():
        return [{"ticker": "SSUN.F"}, {"ticker": "005930.KS"}]
    if "pea global" in texte.lower() or texte.upper() == "GPEA":
        return [{"ticker": "GPEA.PA"}]
    return []


CHANGES_FIGES = {"EUR": {"taux": 1.0}, "USD": {"taux": 0.9}, "KRW": {"taux": 0.00066}}
