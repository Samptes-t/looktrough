# -*- coding: utf-8 -*-
"""
composition.py — Recuperation de la composition reelle d'un indice.

Une fois l'indice identifie par `indices.py`, il faut savoir ce qu'il y a
dedans. Quatre sources, par ordre de qualite decroissante :

  1. "ssga"        Fichier officiel de composition quotidienne publie par
                   State Street (SPDR) au format Excel. Composition INTEGRALE
                   avec les poids exacts. C'est la meilleure source gratuite.
                   Ex. : SPY -> les 503 lignes du S&P 500.

  2. "wikipedia"   Liste des composants sur Wikipedia + ponderation
                   reconstituee par capitalisation boursiere (via Yahoo).
                   Composition integrale, poids approches.
                   Utilise pour CAC 40, DAX, EURO STOXX 50, Nasdaq-100.

  3. "derive"      Composition calculee a partir d'un autre indice
                   (ex. S&P 500 Equal Weight = memes titres, poids 1/N).

  4. "yahoo_top10" Uniquement le top 10 publie par Yahoo Finance, avec un
                   poste "reste du fonds" pour le complement. C'est le mode
                   de repli pour les ETF thematiques et les indices dont
                   aucune composition complete n'est publiee gratuitement.

  5. "composite"   Melange pondere de plusieurs sources (le MSCI World est
                   reconstitue ainsi : ~71,5 % US + ~28,5 % developpes hors US).

Chaque composition indique honnetement si elle est COMPLETE ou PARTIELLE.
"""

import io
import re
import zipfile
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

import indices
import marche
import reseau
import securite

TOUT_ESPACE = re.compile("[\\s\u00a0]+")
CROCHETS = re.compile(r"\[.*?\]")

NS_XL = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
URL_SSGA = ("https://www.ssga.com/us/en/institutional/library-content/products/"
            "fund-data/etfs/us/holdings-daily-us-en-%s.xlsx")
URL_WIKI = "https://en.wikipedia.org/wiki/%s"


# ---------------------------------------------------------------------------
# Lecture d'un fichier Excel (.xlsx) sans dependance externe
# ---------------------------------------------------------------------------

def _lettre_vers_index(ref):
    """'A' -> 0, 'B' -> 1, ... 'AA' -> 26."""
    lettres = re.match(r"([A-Z]+)", ref or "")
    if not lettres:
        return 0
    n = 0
    for c in lettres.group(1):
        n = n * 26 + (ord(c) - 64)
    return n - 1


def lire_xlsx(octets, feuille="xl/worksheets/sheet1.xml"):
    """Retourne la premiere feuille sous forme de liste de listes de chaines."""
    archive = securite.ouvrir_zip(octets)

    partages = []
    if "xl/sharedStrings.xml" in archive.namelist():
        racine = ET.fromstring(archive.read("xl/sharedStrings.xml"))
        for si in racine:
            partages.append("".join(t.text or "" for t in si.iter(NS_XL + "t")))

    if feuille not in archive.namelist():
        feuille = next(n for n in archive.namelist()
                       if n.startswith("xl/worksheets/") and n.endswith(".xml"))

    lignes = []
    for ligne in ET.fromstring(archive.read(feuille)).iter(NS_XL + "row"):
        cellules = {}
        for c in ligne.iter(NS_XL + "c"):
            idx = _lettre_vers_index(c.get("r", ""))
            type_c = c.get("t")
            if type_c == "inlineStr":
                v = "".join(t.text or "" for t in c.iter(NS_XL + "t"))
            else:
                noeud = c.find(NS_XL + "v")
                if noeud is None or noeud.text is None:
                    v = ""
                elif type_c == "s":
                    i = int(noeud.text)
                    v = partages[i] if 0 <= i < len(partages) else ""
                else:
                    v = noeud.text
            cellules[idx] = v
        if cellules:
            largeur = max(cellules) + 1
            lignes.append([cellules.get(i, "") for i in range(largeur)])
        else:
            lignes.append([])
    return lignes


def _nombre(texte):
    try:
        return float(str(texte).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Source 1 : fichiers officiels SPDR / State Street
# ---------------------------------------------------------------------------

def _composition_ssga(ticker_fonds):
    cle = "ssga2:%s" % ticker_fonds          # ssga2 : avec le SEDOL (pays des societes)
    cache = reseau.lire_cache(cle, reseau.TTL_MOYEN)
    if cache is not None:
        return cache
    with reseau.verrou_cle(cle):
        cache = reseau.lire_cache(cle, reseau.TTL_MOYEN)  # telecharge par un autre fil entre-temps ?
        if cache is not None:
            return cache
        return _telecharger_ssga(ticker_fonds, cle)


def _telecharger_ssga(ticker_fonds, cle):

    octets = reseau.telecharger(URL_SSGA % ticker_fonds, brut=True, delai=60)
    lignes = lire_xlsx(octets)

    date_arret = None
    i_entete = None
    for i, ligne in enumerate(lignes[:20]):
        joint = " ".join(str(c) for c in ligne)
        if date_arret is None and "As of" in joint:
            m = re.search(r"As of ([0-9]{1,2}-[A-Za-z]{3}-[0-9]{4})", joint)
            if m:
                date_arret = m.group(1)
        if "Weight" in ligne and ("Ticker" in ligne or "Name" in ligne):
            i_entete = i
            break
    if i_entete is None:
        raise reseau.ErreurReseau("Format SSGA inattendu pour %s" % ticker_fonds)

    entete = [str(c).strip() for c in lignes[i_entete]]
    col = {nom: entete.index(nom) for nom in entete}
    i_nom = col.get("Name", 0)
    i_tic = col.get("Ticker", 1)
    i_pds = col.get("Weight")
    i_dev = col.get("Local Currency")
    i_sedol = col.get("SEDOL")

    sortie = []
    for ligne in lignes[i_entete + 1:]:
        if len(ligne) <= max(i_nom, i_tic, i_pds or 0):
            continue
        poids = _nombre(ligne[i_pds]) if i_pds is not None else None
        nom = str(ligne[i_nom]).strip()
        tic = str(ligne[i_tic]).strip()
        if not poids or poids <= 0 or not nom:
            continue
        # On ecarte le cash, les futures et les lignes techniques
        if tic in ("-", "", "CASH") or re.search(r"CASH|FUTURE|USD |RECEIVABLE", nom.upper()):
            continue
        sortie.append({
            "ticker": tic,
            "nom": nom,
            "poids": poids,
            "devise": str(ligne[i_dev]).strip() if i_dev is not None and len(ligne) > i_dev else None,
            "sedol": str(ligne[i_sedol]).strip() if i_sedol is not None and len(ligne) > i_sedol else None,
        })

    resultat = {"lignes": sortie, "date": date_arret, "complet": True}
    reseau.ecrire_cache(cle, resultat)
    return resultat


# ---------------------------------------------------------------------------
# Source 2 : listes Wikipedia + ponderation par capitalisation
# ---------------------------------------------------------------------------

class _LecteurTables(HTMLParser):
    """Extrait toutes les tables d'une page HTML sous forme de listes."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self._table = None
        self._ligne = None
        self._cellule = None
        self._profondeur = 0

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._profondeur += 1
            if self._profondeur == 1:
                self._table = []
        elif tag == "tr" and self._table is not None:
            self._ligne = []
        elif tag in ("td", "th") and self._ligne is not None:
            self._cellule = []

    def handle_endtag(self, tag):
        if tag == "table":
            if self._profondeur == 1 and self._table is not None:
                self.tables.append(self._table)
                self._table = None
            self._profondeur = max(0, self._profondeur - 1)
        elif tag == "tr" and self._ligne is not None:
            if self._ligne:
                self._table.append(self._ligne)
            self._ligne = None
        elif tag in ("td", "th") and self._cellule is not None:
            self._ligne.append(re.sub(r"\s+", " ", "".join(self._cellule)).strip())
            self._cellule = None

    def handle_data(self, donnee):
        if self._cellule is not None:
            self._cellule.append(donnee)


# Suffixe Yahoo a ajouter selon la place de cotation de l'indice
SUFFIXE_PLACE = {
    "CAC_40": ".PA",
    "DAX": ".DE",
    "EURO_STOXX_50": None,   # la page donne deja des tickers heterogenes
    "Nasdaq-100": "",
}


ENTETES_WIKI = {"User-Agent": "Looktrough/2 (logiciel personnel d'analyse de portefeuille)"}


def _composition_wikipedia(entree):
    page = entree["source"]["page"]
    cle = "wiki:%s" % page
    cache = reseau.lire_cache(cle, reseau.TTL_MOYEN)
    if cache is None:
        try:
            # Wikimedia refuse (429 « automated request ») un User-Agent de navigateur sans
            # navigateur derriere et demande aux programmes de se nommer (constate le 11/12/2026).
            html = reseau.telecharger(URL_WIKI % page, entetes=ENTETES_WIKI, delai=45)
        except reseau.ErreurReseau:
            ancien, _quand = reseau.lire_cache_perime(cle)
            if ancien is None:
                raise
            cache = ancien                       # derniere composition connue plutot que rien
    if cache is None:
        lecteur = _LecteurTables()
        lecteur.feed(html)

        noms_col = [c.lower() for c in entree["source"].get("colonne_ticker", ["Ticker"])]
        meilleure = None
        for table in lecteur.tables:
            if len(table) < 8:
                continue
            entete = [c.lower().strip() for c in table[0]]
            i_tic = next((i for i, c in enumerate(entete)
                          if any(n in c for n in noms_col)), None)
            if i_tic is None:
                continue
            i_nom = next((i for i, c in enumerate(entete)
                          if "company" in c or "name" in c or "security" in c), None)
            # Certaines pages publient directement la ponderation officielle
            # de l'indice (c'est le cas du DAX) : elle vaut mieux que notre
            # reconstitution par capitalisation boursiere.
            i_pds = next((i for i, c in enumerate(entete) if "weight" in c), None)
            if meilleure is None or len(table) > len(meilleure[0]):
                meilleure = (table, i_tic, i_nom, i_pds)

        if meilleure is None:
            raise reseau.ErreurReseau("Aucune table de composants sur la page %s" % page)

        table, i_tic, i_nom, i_pds = meilleure
        brut = []
        for ligne in table[1:]:
            if len(ligne) <= i_tic:
                continue
            tic = TOUT_ESPACE.sub("", ligne[i_tic])
            tic = re.sub(r"\[.*?\]", "", tic).strip()
            if not tic or len(tic) > 12:
                continue
            nom = ligne[i_nom].strip() if i_nom is not None and len(ligne) > i_nom else tic
            poids_publie = None
            if i_pds is not None and len(ligne) > i_pds:
                poids_publie = _nombre(CROCHETS.sub("", ligne[i_pds]))
            brut.append({"ticker": tic, "nom": nom, "poids_publie": poids_publie})
        reseau.ecrire_cache(cle, brut)
    else:
        brut = cache

    if not brut:
        raise reseau.ErreurReseau("Liste vide pour %s" % page)

    # Ponderation par capitalisation boursiere
    suffixe = SUFFIXE_PLACE.get(page, "")
    symboles = []
    for e in brut:
        t = e["ticker"]
        if suffixe and "." not in t:
            t = t + suffixe
        e["ticker_yahoo"] = t
        symboles.append(t)

    # Si la page publie les ponderations officielles, on les utilise telles
    # quelles : c'est la vraie composition de l'indice, pas une approximation.
    publies = [e.get("poids_publie") for e in brut]
    if sum(1 for p in publies if p) >= max(5, len(brut) * 0.8):
        cotations = marche.lot_cotations(symboles)
        lignes = []
        for e in brut:
            if not e.get("poids_publie"):
                continue
            q = cotations.get(e["ticker_yahoo"]) or {}
            lignes.append({
                "ticker": e["ticker_yahoo"],
                "nom": q.get("nom") or e["nom"],
                "poids": e["poids_publie"],
                "devise": q.get("devise"),
            })
        return {"lignes": lignes, "date": None, "complet": True,
                "ponderation": "officielle"}

    cotations = marche.lot_cotations(symboles)

    lignes, total = [], 0.0
    for e in brut:
        q = cotations.get(e["ticker_yahoo"]) or {}
        cap = q.get("capitalisation")
        if cap and cap > 0:
            total += cap
        lignes.append({
            "ticker": e["ticker_yahoo"],
            "nom": q.get("nom") or e["nom"],
            "_cap": cap,
            "devise": q.get("devise"),
        })

    if total <= 0:  # pas de capitalisation disponible : on equipondere
        for l in lignes:
            l["poids"] = 100.0 / len(lignes)
    else:
        connues = [l for l in lignes if l["_cap"]]
        for l in lignes:
            l["poids"] = (l["_cap"] / total * 100.0) if l["_cap"] else 0.0
        # on retire les lignes sans capitalisation trouvee
        lignes = connues

    for l in lignes:
        l.pop("_cap", None)

    return {"lignes": lignes, "date": None, "complet": True}


# ---------------------------------------------------------------------------
# Source 3 : top 10 Yahoo (repli)
# ---------------------------------------------------------------------------

def _composition_yahoo(ticker_fonds):
    fiche = marche.profil(ticker_fonds)
    lignes = []
    for h in fiche.get("top10") or []:
        if h.get("poids"):
            lignes.append({
                "ticker": h.get("ticker"),
                "nom": h.get("nom") or h.get("ticker"),
                "poids": h["poids"],
                "devise": None,
            })
    couverture = sum(l["poids"] for l in lignes)
    return {"lignes": lignes, "date": None, "complet": False,
            "couverture": couverture, "secteurs": fiche.get("secteurs") or {}}


# ---------------------------------------------------------------------------
# Aiguillage principal
# ---------------------------------------------------------------------------

def composition_indice(id_indice, _profondeur=0):
    """
    Retourne la composition d'un indice du registre.

    {
      "id", "nom", "type_source", "date", "complet", "couverture",
      "lignes": [{"ticker","nom","poids","devise"}],
      "note", "secteurs"
    }
    """
    if _profondeur > 3:
        raise reseau.ErreurReseau("Composition circulaire dans le registre")

    entree = indices.indice_par_id(id_indice)
    if not entree:
        raise reseau.ErreurReseau("Indice inconnu : %s" % id_indice)

    source = entree["source"]
    genre = source["type"]
    note = source.get("note")

    if genre == "ssga":
        brut = _composition_ssga(source["ticker"])
        origine = "Fichier officiel SPDR (%s), composition integrale" % source["ticker"].upper()

    elif genre == "wikipedia":
        brut = _composition_wikipedia(entree)
        origine = "Liste Wikipedia + ponderation par capitalisation boursiere"

    elif genre == "yahoo_top10":
        brut = _composition_yahoo(source["ticker"])
        origine = "Top 10 Yahoo Finance (%s)" % source["ticker"]

    elif genre == "derive":
        parent = composition_indice(source["depuis"], _profondeur + 1)
        lignes = [dict(l) for l in parent["lignes"]]
        if source.get("methode") == "equiponderation" and lignes:
            for l in lignes:
                l["poids"] = 100.0 / len(lignes)
        brut = {"lignes": lignes, "date": parent.get("date"),
                "complet": parent.get("complet", False)}
        if source.get("methode") == "equiponderation":
            origine = "Derive de %s (equiponderation)" % source["depuis"]
        else:
            origine = "Approximation : composition de %s" % parent["nom"]

    elif genre == "composite":
        fusion, complet, dates = {}, True, []
        for id_partie, part in source["parties"]:
            sous = composition_indice(id_partie, _profondeur + 1)
            complet = complet and sous.get("complet", False)
            if sous.get("date"):
                dates.append(sous["date"])
            for l in sous["lignes"]:
                cle = (l.get("ticker") or "") + "|" + (l.get("nom") or "")
                if cle in fusion:
                    fusion[cle]["poids"] += l["poids"] * part
                else:
                    copie = dict(l)
                    copie["poids"] = l["poids"] * part
                    fusion[cle] = copie
        brut = {"lignes": sorted(fusion.values(), key=lambda x: -x["poids"]),
                "date": dates[0] if dates else None, "complet": complet}
        origine = "Reconstitution : " + " + ".join(
            "%s %.1f%%" % (p[0], p[1] * 100) for p in source["parties"])

    else:
        raise reseau.ErreurReseau("Type de source inconnu : %s" % genre)

    # Chaque ligne garde l'indice feuille dont elle vient (pays : regle de l'indice,
    # devise locale...) ; une ligne deja marquee (composite, derive) garde sa marque.
    lignes = [dict(l, source_indice=l.get("source_indice") or entree["id"], type_source=l.get("type_source") or genre)
              for l in brut["lignes"] if l.get("poids")]
    total = sum(l["poids"] for l in lignes)

    # Normalisation a 100 % pour les compositions completes
    if brut.get("complet") and total > 0:
        for l in lignes:
            l["poids"] = l["poids"] / total * 100.0
        couverture = 100.0
    else:
        couverture = brut.get("couverture", total)

    return {
        "id": entree["id"],
        "nom": entree["nom"],
        "famille": entree.get("famille"),
        "region": entree.get("region"),
        "devise_indice": entree.get("devise_indice"),
        "type_source": genre,
        "origine": origine,
        "date": brut.get("date"),
        "complet": bool(brut.get("complet")),
        "couverture": couverture,
        "lignes": sorted(lignes, key=lambda x: -x["poids"]),
        "note": note,
        "secteurs": brut.get("secteurs") or {},
    }


def composition_depuis_yahoo(ticker):
    """
    Repli quand aucun indice n'est reconnu : on prend directement le top 10
    publie par Yahoo pour CE fonds precis (cas des ETF thematiques).
    """
    brut = _composition_yahoo(ticker)
    return {
        "id": None,
        "nom": "Top 10 publie par le fonds",
        "famille": None,
        "region": None,
        "devise_indice": None,
        "type_source": "yahoo_top10",
        "origine": "Top 10 Yahoo Finance (%s)" % ticker,
        "date": None,
        "complet": False,
        "couverture": brut.get("couverture", 0.0),
        "lignes": brut["lignes"],
        "note": None,
        "secteurs": brut.get("secteurs") or {},
    }
