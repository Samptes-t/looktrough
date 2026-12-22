# -*- coding: utf-8 -*-
"""
import_excel.py — Reprise du classeur Excel « Porteufeuille Globale.xlsx ».

Ce que contient le fichier (inspecte le 18/10/2026, pas suppose)
-----------------------------------------------------------------
* Feuille « Portefeuille » : une ligne par position. Colonne A = enveloppe
  (CTO, PEA, CRYPTO), C = nom, D = code (sans en-tete), E = quantite,
  F = cours en devise locale, G = devise. Les lignes « Sous-total », « TOTAL »
  et les titres de section n'ont pas de quantite numerique et sont ignorees.
* Les codes (SSUN, DFNS, PSP5...) sont des codes Excel/Refinitiv, PAS des
  tickers Yahoo, et le classeur ne contient aucun ISIN.
* En revanche, les « types de donnees boursieres » d'Excel stockent dans
  `xl/richData/rdrichvalue.xml` un libelle de la forme
  « ALPHABET INC. (XNAS:GOOGL) » : le code MIC de la place de cotation.
  C'est ce qui permet de proposer le bon ticker Yahoo presque a coup sur :
  XPAR:DFNS -> DFNS.PA, XAMS:IWDA -> IWDA.AS...

Deroulement
-----------
1. `lire_classeur(octets)`  : positions brutes (aucun acces reseau).
2. `proposer(positions)`    : pour chaque ligne, candidats Yahoo verifies
   par le cours : un candidat dont le cours colle a celui de l'Excel (meme
   devise, ecart < 3 %) est presque certainement le bon.
3. L'utilisateur confirme ou corrige chaque ligne a l'ecran.
4. `enregistrer(choix, date)` : instruments, positions initiales et
   quantites declarees (pour la reconciliation future).
"""

import io
import re
import zipfile
import xml.etree.ElementTree as ET

import base
import marche
import patrimoine
import securite

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
NS_RD = "{http://schemas.microsoft.com/office/spreadsheetml/2017/richdata}"

# Code MIC -> suffixe Yahoo. Les places absentes de cette table restent
# proposees via la recherche Yahoo, avec confirmation.
SUFFIXES_MIC = {
    "XNAS": [""], "XNYS": [""], "XASE": [""], "ARCX": [""], "BATS": [""],
    "XPAR": [".PA"], "XAMS": [".AS"], "XBRU": [".BR"], "XLIS": [".LS"],
    "XETR": [".DE", ".F"], "XFRA": [".F", ".DE"], "XMIL": [".MI"],
    "XLON": [".L"], "XSWX": [".SW"], "XMAD": [".MC"], "XSTO": [".ST"],
    "XHEL": [".HE"], "XCSE": [".CO"], "XOSL": [".OL"], "XWBO": [".VI"],
    "XTSE": [".TO"], "XTKS": [".T"], "XHKG": [".HK"], "XKRX": [".KS"],
    "XASX": [".AX"], "XDUB": [".IR"],
}

ENVELOPPES_CONNUES = {"CTO", "PEA", "CRYPTO", "PEA-PME", "AV"}
TOLERANCE_COURS = 3.0  # % d'ecart toleré entre cours Yahoo et cours de l'Excel


class ErreurImport(Exception):
    pass


# ---------------------------------------------------------------------------
# 1. Lecture du classeur
# ---------------------------------------------------------------------------

def _colonne(ref):
    lettres = re.match(r"([A-Z]+)", ref or "").group(1)
    n = 0
    for c in lettres:
        n = n * 26 + (ord(c) - 64)
    return n - 1


def _feuilles(archive):
    """{nom de feuille: chemin XML} via workbook.xml et ses relations."""
    classeur = ET.fromstring(archive.read("xl/workbook.xml"))
    rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    cibles = {r.get("Id"): r.get("Target") for r in rels}
    sortie = {}
    for f in classeur.iter(NS + "sheet"):
        cible = cibles.get(f.get(NS_REL + "id")) or ""
        cible = cible.lstrip("/")
        if not cible.startswith("xl/"):
            cible = "xl/" + cible
        sortie[f.get("name")] = cible
    return sortie


def _cellules(archive, chemin, partages):
    """[(numero de ligne, {colonne: valeur})] ; valeur = texte brut."""
    lignes = []
    for row in ET.fromstring(archive.read(chemin)).iter(NS + "row"):
        cellules = {}
        for c in row.iter(NS + "c"):
            v = c.find(NS + "v")
            if c.get("t") == "inlineStr":
                texte = "".join(t.text or "" for t in c.iter(NS + "t"))
            elif v is None or v.text is None:
                continue
            elif c.get("t") == "s":
                texte = partages[int(v.text)]
            else:
                texte = v.text
            cellules[_colonne(c.get("r"))] = texte
        lignes.append((int(row.get("r") or 0), cellules))
    return lignes


def _places(archive):
    """{code: (MIC, libelle)} depuis les valeurs riches Refinitiv."""
    if "xl/richData/rdrichvalue.xml" not in archive.namelist():
        return {}
    sortie = {}
    for v in ET.fromstring(archive.read("xl/richData/rdrichvalue.xml")).iter(NS_RD + "v"):
        m = re.match(r"^(.*) \(([A-Z0-9]{4}):([A-Z0-9.\-]+)\)$", (v.text or "").strip())
        if m:
            sortie.setdefault(m.group(3).upper(), (m.group(2), m.group(1)))
    return sortie


def _nombre(texte):
    try:
        return float(texte)
    except (TypeError, ValueError):
        return None


def lire_classeur(octets):
    """
    Positions du classeur : [{enveloppe, code, nom, quantite, cours_excel,
    devise_excel, categorie_excel, mic, ligne}]. Aucun acces reseau.
    """
    try:
        archive = securite.ouvrir_zip(octets)
    except zipfile.BadZipFile:
        raise ErreurImport("Ce fichier n'est pas un classeur .xlsx lisible.")

    partages = []
    if "xl/sharedStrings.xml" in archive.namelist():
        for si in ET.fromstring(archive.read("xl/sharedStrings.xml")).iter(NS + "si"):
            partages.append("".join(t.text or "" for t in si.iter(NS + "t")))

    feuilles = _feuilles(archive)
    nom_feuille = next((n for n in feuilles if n.strip().lower() == "portefeuille"), None)
    if not nom_feuille:
        raise ErreurImport("Feuille « Portefeuille » introuvable (feuilles : %s)."
                           % ", ".join(feuilles))
    lignes = _cellules(archive, feuilles[nom_feuille], partages)

    # En-tetes : on repere les colonnes par leur titre, pas par leur lettre
    entete = None
    for numero, cellules in lignes:
        titres = {v.strip().lower(): k for k, v in cellules.items()}
        if "quantité" in titres and "nom" in titres:
            entete = (numero, titres)
            break
    if not entete:
        raise ErreurImport("En-tête introuvable : la feuille doit contenir les colonnes « Nom » et « Quantité ».")
    titres = entete[1]
    col_env = titres.get("enveloppe", 0)
    col_nom = titres["nom"]
    col_qte = titres["quantité"]
    col_titre = titres.get("titre")
    col_prix = titres.get("prix (devise locale)")
    col_devise = titres.get("devise")
    col_cat = titres.get("catégorie")
    # Le code n'a pas de titre : c'est la colonne libre entre « Nom » et « Quantité »
    titres_par_col = {k: v for v, k in titres.items()}
    col_code = next((c for c in range(col_nom + 1, col_qte) if not titres_par_col.get(c)), None)

    places = _places(archive)
    positions = []
    for numero, cellules in lignes:
        if numero <= entete[0]:
            continue
        enveloppe = (cellules.get(col_env) or "").strip().upper()
        quantite = _nombre(cellules.get(col_qte))
        if not enveloppe or quantite is None or enveloppe.startswith(("SOUS-TOTAL", "TOTAL")):
            continue
        code = (cellules.get(col_code) if col_code is not None else "") or ""
        if not code and col_titre is not None:
            brut = cellules.get(col_titre) or ""
            code = "" if brut.startswith("#") else brut.split("—")[0]
        code = code.strip().upper()
        mic, libelle = places.get(code, (None, None))
        positions.append({
            "ligne": numero,
            "enveloppe": enveloppe,
            "code": code,
            "nom": (cellules.get(col_nom) or libelle or code).strip(),
            "quantite": quantite,
            "cours_excel": _nombre(cellules.get(col_prix)) if col_prix is not None else None,
            "devise_excel": (cellules.get(col_devise) or "").strip().upper() or None if col_devise is not None else None,
            "categorie_excel": cellules.get(col_cat) if col_cat is not None else None,
            "mic": mic,
        })
    return positions


# ---------------------------------------------------------------------------
# 2. Propositions de tickers Yahoo
# ---------------------------------------------------------------------------

def _candidats_bruts(p):
    """Tickers a essayer, du plus probable au moins probable."""
    code = p["code"]
    sortie = []
    if p.get("mic"):
        for suffixe in SUFFIXES_MIC.get(p["mic"], []):
            sortie.append(code + suffixe)
    crypto = (p.get("categorie_excel") or "").lower().startswith("crypto") or "cross rate" in p["nom"].lower()
    if crypto and p.get("devise_excel"):
        sortie.append("%s-%s" % (code, p["devise_excel"]))
    return sortie


def _ecart_cours(cotation, p):
    if not cotation or cotation.get("prix") is None or not p.get("cours_excel"):
        return None
    if p.get("devise_excel") and cotation.get("devise") and cotation["devise"] != p["devise_excel"]:
        return None
    return abs(cotation["prix"] / p["cours_excel"] - 1.0) * 100.0


def proposer(positions, recherche=None, cotations=None):
    """
    Ajoute a chaque position une liste de `candidats` classes et un `choix`
    propose. `recherche` et `cotations` sont injectables pour les tests.
    """
    recherche = recherche or marche.rechercher
    a_coter = []
    for p in positions:
        p["candidats_bruts"] = _candidats_bruts(p)
        if not p["candidats_bruts"]:
            # Ni place ni crypto reconnue : recherche par nom, puis par code
            trouves = recherche(p["nom"]) or recherche(p["code"]) or []
            p["candidats_bruts"] = [r["ticker"] for r in trouves[:6]]
        a_coter.extend(p["candidats_bruts"])

    cot = cotations if cotations is not None else marche.lot_cotations(a_coter)

    for p in positions:
        candidats = []
        for t in p["candidats_bruts"]:
            q = cot.get(t)
            if not q:
                continue
            ecart = _ecart_cours(q, p)
            candidats.append({
                "ticker": t, "nom": q.get("nom"), "place": q.get("place"),
                "devise": q.get("devise"), "cours": q.get("prix"), "type": q.get("type"),
                "ecart_cours": ecart,
                "cours_concorde": ecart is not None and ecart <= TOLERANCE_COURS,
                "devise_comptes": q.get("devise_comptes"),
            })
        # Le cours qui concorde avec l'Excel l'emporte ; a defaut, l'ordre de la table MIC
        candidats.sort(key=lambda c: (not c["cours_concorde"],
                                      c["ecart_cours"] if c["ecart_cours"] is not None else 1e9))
        p["candidats"] = candidats
        meilleur = candidats[0] if candidats else None
        p["choix"] = meilleur["ticker"] if meilleur else None
        if not meilleur:
            p["confiance"] = "aucune"
        elif meilleur["cours_concorde"]:
            p["confiance"] = "cours identique"
        else:
            p["confiance"] = "à vérifier"
        p["ticker_fondamentaux"] = None
        p["alerte"] = None
        if meilleur and meilleur["type"] == "EQUITY" and meilleur.get("devise_comptes") \
                and meilleur["devise"] and meilleur["devise_comptes"] != meilleur["devise"]:
            # Cotation dans une autre devise que les comptes de la societe :
            # GDR/ADR ou double cotation. Capitalisation et P/E de cette
            # ligne sont alors suspects ; on cherche la cotation d'origine.
            p["alerte"] = ("Cotation en %s d'une société qui publie ses comptes en %s : "
                           "les fondamentaux seront lus sur la cotation principale."
                           % (meilleur["devise"], meilleur["devise_comptes"]))
            p["ticker_fondamentaux"] = _cotation_principale(p, meilleur, recherche, cot)
        p.pop("candidats_bruts", None)
    return positions


def _cotation_principale(p, meilleur, recherche, cot):
    """Parmi les resultats de recherche du nom, la cotation dans la devise des comptes."""
    resultats = recherche(meilleur.get("nom") or p["nom"]) or []
    tickers = [r["ticker"] for r in resultats if r["ticker"] != meilleur["ticker"]]
    manquants = [t for t in tickers if t not in cot]
    if manquants:
        try:
            cot.update(marche.lot_cotations(manquants))
        except Exception:
            pass
    for t in tickers:
        q = cot.get(t) or {}
        if q.get("devise") == meilleur["devise_comptes"] and q.get("type") == "EQUITY":
            return t
    return None


# ---------------------------------------------------------------------------
# 3. Enregistrement
# ---------------------------------------------------------------------------

def enregistrer(choix, date_reference):
    """
    choix : [{enveloppe, code, mic, quantite, ticker, nom, devise, type, place,
              ticker_fondamentaux}] tels que confirmes a l'ecran.
    Cree les comptes manquants, les instruments, les positions initiales et
    les quantites declarees. Reimporter remplace les quantites, ne duplique rien.
    """
    resume = {"positions": 0, "comptes_crees": [], "ignorees": []}
    for c in choix:
        if not c.get("ticker"):
            resume["ignorees"].append(c.get("code") or c.get("nom"))
            continue
        compte = patrimoine.compte_par_code(c["enveloppe"])
        if not compte:
            compte = patrimoine.creer_compte(c["enveloppe"], c["enveloppe"],
                                             c["enveloppe"] if c["enveloppe"] in ENVELOPPES_CONNUES else "AUTRE")
            resume["comptes_crees"].append(c["enveloppe"])
        iid = patrimoine.enregistrer_instrument(
            c["ticker"], c.get("nom") or c["ticker"], devise=c.get("devise"),
            genre=c.get("type"), place=c.get("place"),
            ticker_fondamentaux=c.get("ticker_fondamentaux") or "",
            code_externe=c.get("code"), mic=c.get("mic"))
        patrimoine.definir_position_initiale(compte["id"], iid, c["quantite"], date_reference,
                                             source="excel")
        patrimoine.declarer_quantite(compte["id"], iid, c["quantite"], date_reference, source="excel")
        resume["positions"] += 1
    return resume
