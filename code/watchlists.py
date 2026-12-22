# -*- coding: utf-8 -*-
"""
watchlists.py — Listes de valeurs a suivre (phase 2).

Listes illimitees, chacune avec ses titres dans un ordre choisi, une
couleur par titre et ses colonnes affichees. Tout est en base
(tables `watchlists` et `watchlist_titres`) : on retrouve ses listes a
chaque ouverture.

Les cotations viennent de Yahoo, par lots de 40 (`marche.lot_cotations`).
Elles sont DIFFEREES (15 a 20 minutes selon la place) : il n'existe pas de
temps reel fiable et gratuit, et l'interface le dit.
"""

import csv
import io
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import base
import marche

# Colonnes disponibles : (cle, titre). L'ordre est celui de l'affichage.
COLONNES = (
    ("nom", "Nom"), ("ticker", "Ticker"), ("place", "Place"), ("prix", "Prix"),
    ("variation", "Var. jour"), ("variation_pct", "Var. jour %"), ("volume", "Volume"),
    ("capitalisation", "Capitalisation"), ("per", "P/E"), ("rendement", "Rdt div."),
    ("haut52", "Plus haut 52 s"), ("bas52", "Plus bas 52 s"), ("courbe", "1 mois"),
    ("pre_marche", "Pré-marché"), ("apres_marche", "Après-marché"),
    ("portefeuille", "En portefeuille"),
)
COLONNES_DEFAUT = ["nom", "prix", "variation_pct", "variation", "courbe", "per",
                   "capitalisation", "portefeuille"]
COULEURS = ("", "rouge", "orange", "vert", "bleu", "violet")
FRAICHEUR = 12  # secondes : l'interface rafraichit toutes les 15 s


def _cles_valides(colonnes):
    connues = {c for c, _ in COLONNES}
    return [c for c in (colonnes or []) if c in connues]


def _ticker(t):
    t = (t or "").strip().upper()
    if not t or len(t) > 24 or not re.match(r"^[A-Z0-9^][A-Z0-9.\-=^]*$", t):
        raise base.ErreurBase("Ticker invalide : %s" % (t or "vide"))
    return t


# ---------------------------------------------------------------------------
# Listes
# ---------------------------------------------------------------------------

def listes():
    sortie = base.lire("""SELECT w.*, (SELECT COUNT(*) FROM watchlist_titres t
                                     WHERE t.watchlist_id = w.id) AS nombre
                          FROM watchlists w ORDER BY w.ordre, w.id""")
    for l in sortie:
        try:
            l["colonnes"] = _cles_valides(json.loads(l["colonnes"])) if l["colonnes"] else list(COLONNES_DEFAUT)
        except ValueError:
            l["colonnes"] = list(COLONNES_DEFAUT)
    return sortie


def creer(nom):
    nom = (nom or "").strip() or "Nouvelle liste"
    ordre = base.lire_un("SELECT COALESCE(MAX(ordre), -1) + 1 AS o FROM watchlists")["o"]
    with base.ecriture() as c:
        cur = c.execute("INSERT INTO watchlists (nom, ordre, colonnes, cree_le) VALUES (?,?,?,?)",
                        (nom, ordre, json.dumps(COLONNES_DEFAUT), base._maintenant()))
        return cur.lastrowid


def renommer(liste_id, nom):
    nom = (nom or "").strip()
    if not nom:
        raise base.ErreurBase("Nom vide.")
    with base.ecriture() as c:
        c.execute("UPDATE watchlists SET nom = ? WHERE id = ?", (nom, liste_id))


def dupliquer(liste_id):
    source = base.lire_un("SELECT * FROM watchlists WHERE id = ?", (liste_id,))
    if not source:
        raise base.ErreurBase("Liste introuvable.")
    ordre = base.lire_un("SELECT COALESCE(MAX(ordre), -1) + 1 AS o FROM watchlists")["o"]
    with base.ecriture() as c:
        cur = c.execute("INSERT INTO watchlists (nom, ordre, colonnes, cree_le) VALUES (?,?,?,?)",
                        (source["nom"] + " (copie)", ordre, source["colonnes"], base._maintenant()))
        nouvel = cur.lastrowid
        c.execute("""INSERT INTO watchlist_titres (watchlist_id, ticker, ordre, couleur)
                     SELECT ?, ticker, ordre, couleur FROM watchlist_titres WHERE watchlist_id = ?""",
                  (nouvel, liste_id))
    return nouvel


def supprimer(liste_id):
    with base.ecriture() as c:
        c.execute("DELETE FROM watchlists WHERE id = ?", (liste_id,))


def ordonner_listes(ids):
    with base.ecriture() as c:
        for rang, i in enumerate(ids):
            c.execute("UPDATE watchlists SET ordre = ? WHERE id = ?", (rang, int(i)))


def definir_colonnes(liste_id, colonnes):
    cles = _cles_valides(colonnes)
    if not cles:
        raise base.ErreurBase("Choisissez au moins une colonne.")
    with base.ecriture() as c:
        c.execute("UPDATE watchlists SET colonnes = ? WHERE id = ?", (json.dumps(cles), liste_id))
    return cles


# ---------------------------------------------------------------------------
# Titres
# ---------------------------------------------------------------------------

def titres(liste_id):
    return base.lire("SELECT * FROM watchlist_titres WHERE watchlist_id = ? ORDER BY ordre, id",
                     (liste_id,))


def ajouter(liste_id, ticker, quand=None):
    """
    Ajoute un titre en fin de liste. Retourne False s'il y etait deja.
    `quand` : horodatage de la decision (secondes UTC) ; maintenant par defaut.
    """
    ticker = _ticker(ticker)
    quand = time.time() if quand is None else quand
    ordre = base.lire_un("SELECT COALESCE(MAX(ordre), -1) + 1 AS o FROM watchlist_titres WHERE watchlist_id = ?",
                         (liste_id,))["o"]
    with base.ecriture() as c:
        cur = c.execute("INSERT OR IGNORE INTO watchlist_titres (watchlist_id, ticker, ordre, modifie_le) "
                        "VALUES (?,?,?,?)", (liste_id, ticker, ordre, quand))
        if cur.rowcount == 1:
            c.execute("DELETE FROM watchlist_retraits WHERE watchlist_id = ? AND ticker = ?", (liste_id, ticker))
        return cur.rowcount == 1


def retirer(liste_id, ticker, quand=None):
    ticker = (ticker or "").upper()
    quand = time.time() if quand is None else quand
    with base.ecriture() as c:
        cur = c.execute("DELETE FROM watchlist_titres WHERE watchlist_id = ? AND ticker = ?", (liste_id, ticker))
        if cur.rowcount:
            c.execute("INSERT OR REPLACE INTO watchlist_retraits (watchlist_id, ticker, retire_le) VALUES (?,?,?)",
                      (liste_id, ticker, quand))


def ordonner_titres(liste_id, tickers, quand=None):
    """Nouvel ordre complet (glisser-deposer). Les titres absents gardent leur rang relatif, a la fin."""
    rang = {t.upper(): i for i, t in enumerate(tickers)}
    actuels = titres(liste_id)
    actuels.sort(key=lambda t: (rang.get(t["ticker"], len(rang)), t["ordre"]))
    with base.ecriture() as c:
        for i, t in enumerate(actuels):
            c.execute("UPDATE watchlist_titres SET ordre = ? WHERE id = ?", (i, t["id"]))
        c.execute("UPDATE watchlists SET ordre_modifie_le = ? WHERE id = ?",
                  (time.time() if quand is None else quand, liste_id))


# ---------------------------------------------------------------------------
# Modifications faites sur le telephone (phase 4 bis)
# ---------------------------------------------------------------------------

TYPES_OPERATIONS = ("ajouter", "retirer", "ordonner")
MAX_OPERATIONS = 2000


def _date(secondes):
    return time.strftime("%d/%m/%Y %H:%M", time.localtime(secondes))


def appliquer_operations(operations, deja_traitees=()):
    """
    Fusionne le journal du telephone (dechiffre par le navigateur du PC).

    Chaque operation : {"id", "type": ajouter|retirer|ordonner, "liste": id de
    watchlist, "ticker" ou "ordre": [tickers], "horodatage": millisecondes UTC
    (horloge du telephone)}.

    Regle de conflit : la DERNIERE modification gagne, a l'horodatage pres.
      * ajouter  : refuse si le PC a retire ce titre APRES ;
      * retirer  : refuse si le PC a (re)ajoute ce titre APRES ;
      * ordonner : refuse si le PC a reordonne la liste APRES.
    Les operations sont rejouees dans l'ordre chronologique. Une operation deja
    traitee (son `id` est dans `deja_traitees`) est sautee : le telephone peut
    renvoyer son journal sans risque de double application.

    Retourne {"appliquees", "ignorees": [{id, type, ticker, raison}], "traitees": [ids]}.
    """
    deja = set(deja_traitees or ())
    valides, ignorees, traitees, appliquees = [], [], [], 0
    for op in (operations or [])[:MAX_OPERATIONS]:
        if not isinstance(op, dict) or not isinstance(op.get("id"), str) or op["id"] in deja:
            continue
        if op.get("type") not in TYPES_OPERATIONS or not isinstance(op.get("horodatage"), (int, float)):
            ignorees.append({"id": op["id"], "type": op.get("type"), "ticker": op.get("ticker"),
                             "raison": "opération illisible"})
            traitees.append(op["id"])
            continue
        valides.append(op)
    valides.sort(key=lambda o: o["horodatage"])

    def refuser(op, raison):
        ignorees.append({"id": op["id"], "type": op["type"], "ticker": op.get("ticker"), "raison": raison})

    for op in valides:
        traitees.append(op["id"])
        quand = op["horodatage"] / 1000.0
        try:
            liste_id = int(op.get("liste"))
        except (TypeError, ValueError):
            refuser(op, "liste inconnue")
            continue
        liste = base.lire_un("SELECT * FROM watchlists WHERE id = ?", (liste_id,))
        if not liste:
            refuser(op, "liste supprimée sur le PC")
            continue
        if op["type"] == "ordonner":
            if (liste.get("ordre_modifie_le") or 0) > quand:
                refuser(op, "liste réordonnée sur le PC plus récemment (%s)" % _date(liste["ordre_modifie_le"]))
                continue
            ordonner_titres(liste_id, [str(t) for t in op.get("ordre") or []], quand)
            appliquees += 1
            continue
        try:
            ticker = _ticker(op.get("ticker"))
        except base.ErreurBase:
            refuser(op, "ticker invalide")
            continue
        present = base.lire_un("SELECT * FROM watchlist_titres WHERE watchlist_id = ? AND ticker = ?",
                               (liste_id, ticker))
        if op["type"] == "ajouter":
            if present:
                continue                    # deja la : rien a faire, ce n'est pas un conflit
            retrait = base.lire_un("SELECT retire_le FROM watchlist_retraits WHERE watchlist_id = ? AND ticker = ?",
                                   (liste_id, ticker))
            if retrait and retrait["retire_le"] > quand:
                refuser(op, "retiré sur le PC plus récemment (%s)" % _date(retrait["retire_le"]))
                continue
            ajouter(liste_id, ticker, quand)
            appliquees += 1
        else:
            if not present:
                continue
            if (present.get("modifie_le") or 0) > quand:
                refuser(op, "ajouté sur le PC plus récemment (%s)" % _date(present["modifie_le"]))
                continue
            retirer(liste_id, ticker, quand)
            appliquees += 1
    return {"appliquees": appliquees, "ignorees": ignorees, "traitees": traitees}


def colorer(liste_id, ticker, couleur):
    if couleur not in COULEURS:
        raise base.ErreurBase("Couleur inconnue : %s" % couleur)
    with base.ecriture() as c:
        c.execute("UPDATE watchlist_titres SET couleur = ? WHERE watchlist_id = ? AND ticker = ?",
                  (couleur or None, liste_id, (ticker or "").upper()))


# ---------------------------------------------------------------------------
# Donnees de marche
# ---------------------------------------------------------------------------

def _courbe(ticker):
    """Cours de cloture ajustes du dernier mois, pour la mini-courbe."""
    try:
        h = marche.historique(ticker, "1mo")
        return {"dates": h["dates"], "prix": h["prix"]}
    except Exception:
        return None


def donnees(liste_id, fraicheur=FRAICHEUR, cotations=None, courbes=None):
    """
    Lignes affichables d'une liste : cotation, mini-courbe, et l'heure de la
    donnee. `cotations` et `courbes` sont injectables (tests sans reseau).
    """
    lignes = titres(liste_id)
    tickers = [t["ticker"] for t in lignes]
    if cotations is None:
        cotations = marche.lot_cotations(tickers, fraicheur=fraicheur) if tickers else {}
    if courbes is None:
        with ThreadPoolExecutor(max_workers=6) as pool:
            courbes = dict(zip(tickers, pool.map(_courbe, tickers)))
    sortie = []
    for t in lignes:
        q = cotations.get(t["ticker"]) or {}
        sortie.append({
            "ticker": t["ticker"], "ordre": t["ordre"], "couleur": t["couleur"] or "",
            "trouve": bool(q),
            "nom": q.get("nom") or t["ticker"], "place": q.get("place"), "devise": q.get("devise"),
            "type": q.get("type") or None,      # EQUITY, ETF, CRYPTOCURRENCY... (Yahoo quoteType)
            "prix": q.get("prix"), "variation": q.get("variation_jour"),
            "variation_pct": q.get("variation_jour_pct"), "volume": q.get("volume"),
            "cloture_veille": q.get("cloture_veille"), "etat_marche": q.get("etat_marche"),
            "pre_marche": q.get("pre_marche"), "apres_marche": q.get("apres_marche"),
            "capitalisation": q.get("capitalisation"),
            # P/E : meme notation que le patrimoine (n.s. si benefices negatifs)
            "per": q.get("per") if isinstance(q.get("per"), (int, float)) and q.get("per") > 0 else None,
            "per_ns": (isinstance(q.get("bpa"), (int, float)) and q.get("bpa") < 0)
                      or (isinstance(q.get("per"), (int, float)) and q.get("per") <= 0),
            "rendement": q["rendement_dividende"] * 100.0
                         if isinstance(q.get("rendement_dividende"), (int, float)) else None,
            "haut52": q.get("plus_haut_52s"), "bas52": q.get("plus_bas_52s"),
            "heure_cotation": q.get("heure_cotation"), "differe_minutes": q.get("differe_minutes"),
            "perime": bool(q.get("perime")), "horodatage_cache": q.get("horodatage_cache"),
            "courbe": (courbes or {}).get(t["ticker"]),
        })
    return {"liste_id": liste_id, "titres": sortie, "horodatage": base._maintenant()}


# ---------------------------------------------------------------------------
# Import / export CSV
# ---------------------------------------------------------------------------

def exporter_csv(liste_id):
    sortie = io.StringIO()
    ecrivain = csv.writer(sortie, delimiter=";")
    ecrivain.writerow(["ticker", "couleur"])
    for t in titres(liste_id):
        ecrivain.writerow([t["ticker"], t["couleur"] or ""])
    return sortie.getvalue()


def importer_csv(liste_id, octets, verifier=None):
    """
    Ajoute les tickers d'un CSV (colonne « ticker », ou premiere colonne).
    `verifier(tickers)` renvoie ceux qui existent chez Yahoo ; les autres
    sont refuses et listes dans le rapport, jamais ajoutes en silence.
    """
    texte = octets.decode("utf-8-sig", errors="replace")
    premiere = texte.splitlines()[0] if texte.strip() else ""
    separateur = ";" if premiere.count(";") >= premiere.count(",") else ","
    lignes = list(csv.reader(io.StringIO(texte), delimiter=separateur))
    if not lignes:
        raise base.ErreurBase("Fichier vide.")
    entete = [c.strip().lower() for c in lignes[0]]
    if "ticker" in entete or "symbole" in entete:
        i = entete.index("ticker") if "ticker" in entete else entete.index("symbole")
        j = entete.index("couleur") if "couleur" in entete else None
        corps = lignes[1:]
    else:
        i, j, corps = 0, None, lignes
    demandes = []
    for l in corps:
        if len(l) > i and l[i].strip():
            demandes.append((l[i].strip().upper(), (l[j].strip().lower() if j is not None and len(l) > j else "")))
    valides, invalides = [], []
    for t, c in demandes:
        try:
            valides.append((_ticker(t), c if c in COULEURS else ""))
        except base.ErreurBase:
            invalides.append(t)
    existants = verifier([t for t, _ in valides]) if verifier else {t for t, _ in valides}
    ajoutes, deja = 0, 0
    for t, c in valides:
        if t not in existants:
            invalides.append(t)
            continue
        if ajouter(liste_id, t):
            ajoutes += 1
            if c:
                colorer(liste_id, t, c)
        else:
            deja += 1
    return {"ajoutes": ajoutes, "deja_presents": deja, "refuses": invalides}
