# -*- coding: utf-8 -*-
"""
patrimoine.py — Suivi du patrimoine reel : comptes, positions, transactions.

Deux facons de decrire un compte, combinables :

  * MODE POSITIONS : des quantites a une date (import de l'Excel, saisie).
    Valorisation, poids et analyse sont exacts ; la performance ne l'est pas,
    faute d'historique : elle est affichee « n.d. » sauf si un PRU est fourni.
  * MODE TRANSACTIONS : achats, ventes, dividendes, frais, depots, retraits.
    On en deduit quantites, prix de revient, plus-values, dividendes encaisses,
    rendement pondere dans le temps (TWR) et taux de rendement interne (XIRR).
  * MODE MIXTE : une position initiale a une date D, puis les transactions
    posterieures a D. C'est la porte de sortie quand l'historique d'un
    courtier est incomplet. Les transactions anterieures ou egales a D sont
    ignorees dans le calcul (elles sont deja dans la position initiale) mais
    servent a la reconciliation.

Les fonctions de calcul (`reconstituer`, `xirr`, `twr`, `per_harmonique`...)
sont pures : elles ne lisent ni la base ni le reseau, ce qui permet de les
tester sur des cas connus.

Conventions
-----------
* Montants de transaction dans la devise de la transaction ; `taux_change`
  = nombre d'euros pour une unite de cette devise.
* Le PRU d'une position initiale est saisi en euros.
* Le prix de revient suit la methode du PRU moyen pondere (methode fiscale
  francaise) : une vente ne modifie pas le PRU des titres restants.
* Une donnee absente vaut None, jamais 0. L'interface l'affiche « n.d. ».
"""

import bisect
import calendar
import csv
import datetime
import hashlib
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor

import base
import calculs
import controle_cours
import controles
import indices
import logos
import marche
import secours

# Especes negatives de moins de 50 centimes : reste d'arrondi (le courtier arrondit
# quantite x prix au centime, operation par operation), pas un versement manquant.
DECOUVERT_MIN = 0.50

TYPES_TRANSACTION = ("ACHAT", "VENTE", "DIVIDENDE", "DEPOT", "RETRAIT",
                     "FRAIS", "TAXE", "INTERETS")
TYPES_AVEC_TITRE = ("ACHAT", "VENTE", "DIVIDENDE")
TYPES_ESPECES = ("DEPOT", "RETRAIT")

CATEGORIES = ("Actions en direct", "ETF et fonds", "Crypto", "Non coté", "Liquidités", "Autres")


# Quantites declarees : l'Excel les arrondit ou les tronque a 4 decimales
# (0,012345 titre y devient 0,0123). Un ecart inferieur a une unite de la
# 4e decimale est un ecart d'arrondi : il est affiche comme tel, pas masque.
TOLERANCE_ARRONDI = 1e-4


def ecart_d_arrondi(declaree, reconstituee):
    return abs((declaree or 0.0) - (reconstituee or 0.0)) < TOLERANCE_ARRONDI + 1e-12


def _aujourdhui():
    return datetime.date.today().isoformat()


def _date(texte):
    return datetime.date.fromisoformat(str(texte)[:10])


def _nombre(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(" ", "").replace(" ", "").replace(",", "."))
    except ValueError:
        return None


# ===========================================================================
# 1. Acces a la base
# ===========================================================================

def comptes():
    return base.lire("SELECT * FROM comptes ORDER BY ordre, id")


def sources_principales():
    """{compte_id: source d'import la plus frequente} (hors saisie et classeur Excel)."""
    lignes = base.lire("SELECT compte_id, source, COUNT(*) AS n FROM transactions "
                       "WHERE source IS NOT NULL AND source NOT IN ('saisie', 'excel') "
                       "GROUP BY compte_id, source ORDER BY n DESC")
    sortie = {}
    for l in lignes:
        sortie.setdefault(l["compte_id"], l["source"])
    return sortie


def compte_par_code(code):
    return base.lire_un("SELECT * FROM comptes WHERE code = ?", ((code or "").upper(),))


def creer_compte(code, nom, genre="AUTRE", courtier=None):
    code = (code or "").strip().upper()
    if not code:
        raise base.ErreurBase("Le code du compte est obligatoire.")
    ordre = (base.lire_un("SELECT COALESCE(MAX(ordre), -1) + 1 AS o FROM comptes") or {}).get("o", 0)
    with base.ecriture() as c:
        c.execute("INSERT INTO comptes (code, nom, type, courtier, ordre, cree_le) VALUES (?,?,?,?,?,?)",
                  (code, nom or code, (genre or "AUTRE").upper(), courtier, ordre, base._maintenant()))
    return compte_par_code(code)


def modifier_compte(compte_id, nom=None, courtier=None, suivre_especes=None):
    with base.ecriture() as c:
        if suivre_especes is not None:
            c.execute("UPDATE comptes SET suivre_especes = ? WHERE id = ?", (1 if suivre_especes else 0, compte_id))
        if nom is not None:
            c.execute("UPDATE comptes SET nom = ? WHERE id = ?", (nom, compte_id))
        if courtier is not None:
            c.execute("UPDATE comptes SET courtier = ? WHERE id = ?", (courtier, compte_id))


def cloturer_compte(compte_id):
    """
    Archive une enveloppe videe (vendue, transferee) au lieu de la supprimer : ses
    transactions restent, donc sa contribution a l'historique du capital, au TWR et aux
    variations passees aussi. Elle quitte seulement les listes d'enveloppes actives.
    Refuse si elle detient encore quelque chose.
    """
    env = {e["id"]: e for e in etat_enveloppes()}.get(int(compte_id))
    if env is None:
        raise base.ErreurBase("Enveloppe introuvable.")
    if not env["vide"]:
        raise base.ErreurBase("L'enveloppe %s détient encore des titres ou des espèces : elle ne peut pas être clôturée."
                              % env["code"])
    with base.ecriture() as c:
        c.execute("UPDATE comptes SET cloture_le = ? WHERE id = ?", (_aujourdhui(), compte_id))


def rouvrir_compte(compte_id):
    with base.ecriture() as c:
        c.execute("UPDATE comptes SET cloture_le = NULL WHERE id = ?", (compte_id,))


def etat_enveloppes(fx_historique="reseau", etats=None, tresorerie=None):
    """
    Pour chaque enveloppe : est-elle videe (plus aucun titre, exclus compris, et
    tresorerie connue nulle a DECOUVERT_MIN pres) apres avoir servi, et est-elle cloturee ?
    Une enveloppe cloturee qui detient de nouveau quelque chose (nouvel import) redevient
    active d'elle-meme. Sans cours de bourse : rapide.
    """
    if fx_historique == "reseau":
        fx_historique = _fx_historique_reseau   # defini plus bas dans le module
    etats = etats if etats is not None else etat_comptes(fx_historique)
    tresorerie = tresorerie if tresorerie is not None else tresorerie_rapide(fx_historique)
    especes = {e["code"]: e["especes"] for e in tresorerie.get("par_enveloppe") or []}
    sortie = []
    for e in etats:
        c = e["compte"]
        code = c["code"]
        detient = any(abs(l["quantite"]) > 1e-12 for l in e["lignes"]) or bool(e["exclus"])
        solde = especes.get(code, 0.0)          # aucun depot ni retrait saisi : aucune tresorerie connue
        sans_especes = solde is not None and abs(solde) < DECOUVERT_MIN
        vide = e["mode"] != "vide" and not detient and sans_especes
        sortie.append({"id": c["id"], "code": code, "nom": c["nom"], "vide": vide,
                       "cloture_le": c.get("cloture_le"),
                       "cloturee": bool(c.get("cloture_le")) and vide,
                       "especes": solde, "nb_transactions": len([t for t in transactions(c["id"])])})
    return sortie


def supprimer_compte(compte_id):
    with base.ecriture() as c:
        c.execute("DELETE FROM comptes WHERE id = ?", (compte_id,))


def instruments():
    """Instruments, avec le resume de leurs cours importes (`cours_importes` : nombre, debut, fin,
    sources) et le dernier jour archive (`archive_jusquau`) quand il en existe un."""
    lignes = base.lire("SELECT * FROM instruments ORDER BY nom")
    resume = resume_cours_importes()
    for i in lignes:
        i["cours_importes"] = resume.get(i["ticker"])
    return lignes


def instrument_par_ticker(ticker):
    return base.lire_un("SELECT * FROM instruments WHERE ticker = ?", ((ticker or "").upper(),))


def enregistrer_instrument(ticker, nom, devise=None, genre=None, place=None, isin=None,
                           ticker_fondamentaux=None, code_externe=None, mic=None):
    """Cree l'instrument, ou complete celui qui existe deja. Retourne son id."""
    ticker = (ticker or "").strip().upper()
    if not ticker:
        raise base.ErreurBase("Ticker manquant.")
    existant = instrument_par_ticker(ticker)
    with base.ecriture() as c:
        if existant:
            c.execute("""UPDATE instruments SET nom = COALESCE(?, nom), devise = COALESCE(?, devise),
                         type = COALESCE(?, type), place = COALESCE(?, place),
                         isin = COALESCE(?, isin), code_externe = COALESCE(?, code_externe),
                         mic = COALESCE(?, mic) WHERE id = ?""",
                      (nom, devise, genre, place, isin, code_externe, mic, existant["id"]))
            if ticker_fondamentaux is not None:
                c.execute("UPDATE instruments SET ticker_fondamentaux = ? WHERE id = ?",
                          (ticker_fondamentaux.strip().upper() or None, existant["id"]))
            return existant["id"]
        cur = c.execute("""INSERT INTO instruments (ticker, nom, isin, devise, type, place,
                           ticker_fondamentaux, code_externe, mic, exclu, cree_le)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                        (ticker, nom or ticker, isin, devise, genre, place,
                         (ticker_fondamentaux or "").strip().upper() or None,
                         code_externe, mic, 1 if genre == "NON_COTE" else 0, base._maintenant()))
        return cur.lastrowid


def modifier_instrument(instrument_id, **champs):
    autorises = ("nom", "isin", "ticker_fondamentaux", "devise", "type", "place", "exclu")
    with base.ecriture() as c:
        for cle, val in champs.items():
            if cle in autorises:
                if cle == "ticker_fondamentaux":
                    val = (val or "").strip().upper() or None
                if cle == "exclu":
                    val = 1 if val else 0
                c.execute("UPDATE instruments SET %s = ? WHERE id = ?" % cle, (val, instrument_id))


def definir_position_initiale(compte_id, instrument_id, quantite, date_reference,
                              pru=None, source="saisie"):
    q = _nombre(quantite)
    if q is None:
        raise base.ErreurBase("Quantité invalide.")
    _date(date_reference)  # validation du format
    with base.ecriture() as c:
        c.execute("""INSERT INTO positions_initiales
                     (compte_id, instrument_id, quantite, pru, devise_pru, date_reference, source)
                     VALUES (?,?,?,?, 'EUR', ?, ?)
                     ON CONFLICT (compte_id, instrument_id) DO UPDATE SET
                       quantite = excluded.quantite, pru = excluded.pru,
                       date_reference = excluded.date_reference, source = excluded.source""",
                  (compte_id, instrument_id, q, _nombre(pru), str(date_reference)[:10], source))


def supprimer_position_initiale(position_id):
    with base.ecriture() as c:
        c.execute("DELETE FROM positions_initiales WHERE id = ?", (position_id,))


def declarer_quantite(compte_id, instrument_id, quantite, date, source="saisie"):
    with base.ecriture() as c:
        c.execute("""INSERT OR REPLACE INTO quantites_declarees
                     (compte_id, instrument_id, quantite, date, source) VALUES (?,?,?,?,?)""",
                  (compte_id, instrument_id, float(quantite), str(date)[:10], source))


def empreinte_transaction(t):
    """
    Identifiant stable d'une transaction sans identifiant fourni par le
    courtier : le meme fichier reimporte donne la meme empreinte, donc
    aucun doublon.
    """
    champs = [str(t.get(k) if t.get(k) is not None else "") for k in
              ("compte", "date", "type", "ticker", "isin", "quantite", "prix", "montant", "devise")]
    return "auto:" + hashlib.sha256("|".join(champs).encode("utf-8")).hexdigest()[:24]


def _heure(texte):
    """Heure d'execution facultative : « 9:05 », « 09h05 », « 0905 » -> « 09:05 » ; vide -> None."""
    texte = str(texte or "").strip().lower().replace("h", ":")
    if not texte:
        return None
    m = re.fullmatch(r"(\d{1,2})(?::?(\d{2}))?(?::\d{2})?", texte)
    if not m or int(m.group(1)) > 23 or int(m.group(2) or 0) > 59:
        raise base.ErreurBase("Heure invalide : %s (format attendu HH:MM)" % texte)
    return "%02d:%02d" % (int(m.group(1)), int(m.group(2) or 0))


def _decalage_paris(jour):
    """Heures d'avance de Paris sur UTC ce jour-la : 2 en ete (dernier dimanche de mars ->
    dernier dimanche d'octobre), 1 sinon. Sans base de fuseaux (absente de Windows)."""
    d = _date(jour)

    def dernier_dimanche(mois):
        x = datetime.date(d.year, mois, 31)
        return x - datetime.timedelta(days=(x.weekday() + 1) % 7)
    return 2 if dernier_dimanche(3) <= d < dernier_dimanche(10) else 1


def instant_transaction(t):
    """« aaaa-mm-jjTHH:MMZ » (UTC) d'une transaction a heure connue, sinon None."""
    if not t.get("heure"):
        return None
    h, m = (int(x) for x in t["heure"].split(":"))
    moment = (datetime.datetime.combine(_date(t["date"]), datetime.time(h, m))
              - datetime.timedelta(hours=_decalage_paris(t["date"])))
    return moment.strftime("%Y-%m-%dT%H:%MZ")


def valider_transaction(t):
    """Controle et normalise une transaction. Leve ErreurBase si elle est inexploitable."""
    genre = (t.get("type") or "").strip().upper()
    if genre not in TYPES_TRANSACTION:
        raise base.ErreurBase("Type de transaction inconnu : %s" % (t.get("type") or "vide"))
    try:
        d = _date(t.get("date")).isoformat()
    except (TypeError, ValueError):
        raise base.ErreurBase("Date invalide : %s (format attendu AAAA-MM-JJ)" % t.get("date"))
    sortie = {
        "type": genre, "date": d,
        "quantite": _nombre(t.get("quantite")),
        "prix": _nombre(t.get("prix")),
        "frais": _nombre(t.get("frais")) or 0.0,
        "taxe": _nombre(t.get("taxe")) or 0.0,
        "montant": _nombre(t.get("montant")),
        "devise": (t.get("devise") or "EUR").strip().upper() if (t.get("devise") or "").strip() != "GBp" else "GBp",
        "taux_change": _nombre(t.get("taux_change")),
        "note": t.get("note"),
        "heure": _heure(t.get("heure")),
    }
    if genre in ("ACHAT", "VENTE"):
        if not sortie["quantite"] or sortie["quantite"] <= 0:
            raise base.ErreurBase("Un achat ou une vente demande une quantité positive.")
        if sortie["prix"] is None or sortie["prix"] < 0:
            raise base.ErreurBase("Un achat ou une vente demande un prix unitaire.")
    elif sortie["montant"] is None:
        raise base.ErreurBase("Le type %s demande un montant." % genre)
    if sortie["devise"] == "EUR":
        sortie["taux_change"] = 1.0
    return sortie


def ajouter_transaction(compte_id, instrument_id, t, source="saisie", id_externe=None):
    """
    Enregistre une transaction. Retourne True si elle a ete ajoutee, False si
    une transaction de meme `id_externe` existait deja (reimport).
    """
    v = valider_transaction(t)
    if v["type"] in TYPES_AVEC_TITRE and not instrument_id:
        raise base.ErreurBase("Le type %s doit porter sur un titre." % v["type"])
    with base.ecriture() as c:
        cur = c.execute("""INSERT OR IGNORE INTO transactions
            (compte_id, instrument_id, date, type, quantite, prix, frais, taxe, montant,
             devise, taux_change, id_externe, source, note, cree_le, heure)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (compte_id, instrument_id, v["date"], v["type"], v["quantite"], v["prix"],
             v["frais"], v["taxe"], v["montant"], v["devise"], v["taux_change"],
             id_externe, source, v["note"], base._maintenant(), v["heure"]))
        return cur.rowcount == 1


def supprimer_transaction(transaction_id):
    with base.ecriture() as c:
        c.execute("DELETE FROM transactions WHERE id = ?", (transaction_id,))


# ---------------------------------------------------------------------------
# Divisions d'actions (splits) : protocole unique, pour tous les titres et courtiers
# ---------------------------------------------------------------------------
# Les cours historiques de Yahoo sont corriges APRES COUP de chaque division : le cours
# de NVIDIA du 03/06/2024 (1 150 $) apparait a 115 $. Une quantite enregistree avant la
# division (0,02 titre) doit donc etre exprimee dans la MEME unite (0,2 titre) pour que
# quantite x cours redonne la vraie valeur. Sinon : capital sous-evalue (NVDA, /10) ou
# gonfle (Atos, regroupement 1:10000, x10000), et TWR absurde.
# Regle appliquee A LA LECTURE (rien n'est modifie dans la base) : une quantite datee
# AVANT une division est multipliee par son ratio, son prix unitaire divise d'autant ;
# le montant paye (quantite x prix) est inchange, au centime. Source : la liste de Yahoo
# (marche.divisions), la meme qui corrige ses cours. La ligne « division » d'un courtier
# (titres recus sans paiement, NOTE_DIVISION) est alors neutralisee pour ne pas compter
# la division deux fois ; si Yahoo ne connait pas cette division, la ligne reste, et
# reste juste puisque ses cours ne sont pas corriges non plus.

NOTE_DIVISION = "Division d'actions"
NOTE_ECHANGE = "Échange de titres"   # changement d'ISIN : prix comptable (prix moyen d'achat), pas un prix de marche
GENRES_SANS_DIVISION = ("CRYPTOCURRENCY", "NON_COTE", "CURRENCY", "INDEX")
FENETRE_DIVISION_COURTIER = 7          # jours d'ecart toleres entre la ligne du courtier et Yahoo
DUREE_MEMOIRE_DIVISIONS = 3600
_divisions_memoire = {}
SOURCE_DIVISIONS = marche.divisions    # remplacee dans les tests (pas de reseau)


def divisions_titres(tickers):
    """{ticker: [divisions]} (liste vide : aucune ; absent : source muette). En memoire 1 h."""
    maintenant = time.time()
    a_lire = [t for t in dict.fromkeys(tickers) if t and
              maintenant - _divisions_memoire.get(t, (0, None))[0] > DUREE_MEMOIRE_DIVISIONS]
    if a_lire:
        def une(t):
            try:
                return SOURCE_DIVISIONS(t)
            except Exception:
                return None
        with ThreadPoolExecutor(max_workers=6) as pool:
            for t, d in zip(a_lire, pool.map(une, a_lire)):
                if d is not None:
                    _divisions_memoire[t] = (maintenant, d)
    return {t: _divisions_memoire[t][1] for t in tickers if t in _divisions_memoire}


def oublier_divisions():
    _divisions_memoire.clear()


def facteur_division(divisions, date):
    """Produit des ratios des divisions posterieures a `date` (AAAA-MM-JJ) : 1.0 sans division."""
    f = 1.0
    for d in divisions or ():
        if str(date)[:10] < d["date"]:
            f *= d["ratio"]
    return f


def _divisions_des_lignes(lignes):
    """Divisions des titres concernes par ces lignes (cotes, hors crypto, change, non cote)."""
    tickers = [l["ticker"] for l in lignes if l.get("ticker") and "=" not in l["ticker"]
               and (l.get("genre_instrument") or "").upper() not in GENRES_SANS_DIVISION]
    return divisions_titres(tickers) if tickers else {}


def _ajuster_divisions(lignes):
    """Exprime chaque quantite dans l'unite d'aujourd'hui (voir plus haut). Garde les valeurs
    enregistrees dans quantite_brute / prix_brut et decrit l'ajustement dans `division`.

    Ligne « titres recus » d'un courtier pour une division connue de Yahoo : les titres
    detenus avant sont deja multiplies par le ratio ; la ligne ne garde que l'ECART entre ce
    que le courtier a credite et ce que le ratio prevoit (0 pour une division exacte, NVIDIA
    10:1 ; l'arrondi reel pour une attribution gratuite avec rompus). Le chiffre du courtier
    prime ainsi toujours quand il existe."""
    divs = _divisions_des_lignes(lignes)
    if not divs:
        return lignes
    for l in lignes:
        D = divs.get(l.get("ticker"))
        if not D:
            continue
        if (l.get("type") == "ACHAT" and not l.get("prix") and (l.get("note") or "").startswith(NOTE_DIVISION)):
            jour = datetime.date.fromisoformat(str(l["date"])[:10])
            connue = [d for d in D if abs((datetime.date.fromisoformat(d["date"]) - jour).days) <= FENETRE_DIVISION_COURTIER]
            if connue:
                e = connue[0]
                # Titres detenus juste avant la division, dans l'unite d'avant (valeurs enregistrees)
                avant = sum((x.get("quantite_brute", x.get("quantite")) or 0.0) * (1 if x["type"] == "ACHAT" else -1)
                            for x in lignes if x is not l and x.get("compte_id") == l.get("compte_id")
                            and x.get("instrument_id") == l.get("instrument_id") and x["type"] in ("ACHAT", "VENTE")
                            and str(x["date"])[:10] < e["date"]
                            and not (x["type"] == "ACHAT" and not x.get("prix")
                                     and (x.get("note") or "").startswith(NOTE_DIVISION)))
                ecart = (l.get("quantite") or 0.0) - avant * (e["ratio"] - 1)
                if abs(ecart) < 1e-6 * max(1.0, abs(avant * e["ratio"])):
                    ecart = 0.0
                plus_tard = facteur_division([d for d in D if d["date"] > e["date"]], "0000-01-01")
                l["quantite_brute"] = l.get("quantite")
                l["quantite"] = ecart * plus_tard
                nom = "division" if e["ratio"] > 1 else "regroupement"
                l["division"] = ("ligne du courtier neutralisée : %s %s du %s déjà prise en compte (Yahoo)" % (
                    nom, e["libelle"], e["date"]) if not ecart else
                    "%s %s du %s (Yahoo) : le courtier a crédité %s titre(s), le ratio en prévoyait %s ; "
                    "écart de %s titre(s) retenu (chiffre du courtier)" % (
                        nom, e["libelle"], e["date"], ("%.6g" % l["quantite_brute"]).replace(".", ","),
                        ("%.6g" % (avant * (e["ratio"] - 1))).replace(".", ","), ("%+.6g" % ecart).replace(".", ",")))
                continue
        f = facteur_division(D, l["date"])
        if abs(f - 1) < 1e-12 or l.get("quantite") in (None, 0):
            continue
        l["quantite_brute"], l["prix_brut"] = l["quantite"], l.get("prix")
        l["quantite"] = l["quantite"] * f
        if l.get("prix") is not None:
            l["prix"] = l["prix"] / f
        apres = [d for d in D if str(l["date"])[:10] < d["date"]]
        l["division"] = "quantité × %s (%s, source Yahoo)" % (
            ("%.6g" % f).replace(".", ","), ", ".join("%s %s du %s" % (
                "division" if d["ratio"] > 1 else "regroupement", d["libelle"], d["date"]) for d in apres))
    return lignes


def pour_affichage(lignes):
    """Lignes a montrer et a modifier : valeurs telles que saisies ou importees, l'ajustement
    pour divisions d'actions restant decrit dans `division` (et la valeur ajustee a cote)."""
    for l in lignes:
        if "quantite_brute" in l:
            l["quantite_ajustee"], l["quantite"] = l["quantite"], l["quantite_brute"]
            if "prix_brut" in l:
                l["prix_ajuste"], l["prix"] = l["prix"], l["prix_brut"]
            if l.get("pru") is not None and "pru_brut" in l:
                l["pru"] = l["pru_brut"]
    return lignes


def transactions(compte_id=None, brutes=False):
    """Transactions, quantites exprimees dans l'unite d'aujourd'hui (divisions d'actions,
    voir _ajuster_divisions). `brutes=True` : telles qu'enregistrees."""
    sql = """SELECT t.*, i.ticker, i.nom AS nom_instrument, i.type AS genre_instrument, c.code AS compte
             FROM transactions t JOIN comptes c ON c.id = t.compte_id
             LEFT JOIN instruments i ON i.id = t.instrument_id"""
    if compte_id:
        lignes = base.lire(sql + " WHERE t.compte_id = ? ORDER BY t.date, t.id", (compte_id,))
    else:
        lignes = base.lire(sql + " ORDER BY t.date, t.id")
    return lignes if brutes else _ajuster_divisions(lignes)


def positions_initiales(compte_id=None):
    sql = """SELECT p.*, i.ticker, i.nom AS nom_instrument, i.type AS genre_instrument, c.code AS compte
             FROM positions_initiales p JOIN instruments i ON i.id = p.instrument_id
             JOIN comptes c ON c.id = p.compte_id"""
    if compte_id:
        lignes = base.lire(sql + " WHERE p.compte_id = ? ORDER BY i.nom", (compte_id,))
    else:
        lignes = base.lire(sql + " ORDER BY c.ordre, i.nom")
    # Quantite declaree a une date anterieure a une division : meme regle que les transactions
    divs = _divisions_des_lignes(lignes)
    for p in lignes:
        f = facteur_division(divs.get(p["ticker"]), p["date_reference"])
        if abs(f - 1) > 1e-12:
            p["quantite_brute"] = p["quantite"]
            p["quantite"] = p["quantite"] * f
            if p.get("pru") is not None:
                p["pru_brut"] = p["pru"]
                p["pru"] = p["pru"] / f
            p["division"] = "quantité × %s (divisions postérieures au %s, source Yahoo)" % (
                ("%.6g" % f).replace(".", ","), p["date_reference"])
    return lignes


def notes(ticker):
    return base.lire("SELECT * FROM notes WHERE ticker = ? ORDER BY date DESC, id DESC",
                     ((ticker or "").upper(),))


def ajouter_note(ticker, texte):
    texte = (texte or "").strip()
    if not texte:
        raise base.ErreurBase("Note vide.")
    with base.ecriture() as c:
        c.execute("INSERT INTO notes (ticker, texte, date) VALUES (?,?,?)",
                  ((ticker or "").upper(), texte, base._maintenant()))
    return notes(ticker)


def supprimer_note(note_id):
    with base.ecriture() as c:
        c.execute("DELETE FROM notes WHERE id = ?", (note_id,))


def tickers_avec_note():
    return {r["ticker"] for r in base.lire("SELECT DISTINCT ticker FROM notes")}


# --- Details optionnels d'un titre (pays choisi, objectifs, conviction, revue) ------------

CHAMPS_DETAILS = ("pays", "objectif_haut", "objectif_bas", "conviction", "date_revue")
SEUIL_PROCHE_OBJECTIF = 5.0     # % : « ! » quand le cours est a moins de 5 % d'un objectif


# --- Cours hors Yahoo : archive des cours vus, cours importes par l'utilisateur ------------

def _nombre_souple(texte):
    """« 1 234,56 », « 1,234.56 », « 1234.56 € » -> 1234.56 ; None si illisible."""
    t = re.sub(r"[^0-9,.\-]", "", str(texte or ""))
    if not t:
        return None
    if "," in t and "." in t:
        t = t.replace(",", "") if t.rfind(".") > t.rfind(",") else t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def _date_souple(texte):
    t = (texte or "").strip().strip('"')
    for motif, ordre in ((r"^(\d{4})-(\d{2})-(\d{2})", (1, 2, 3)), (r"^(\d{2})[/.-](\d{2})[/.-](\d{4})", (3, 2, 1)),
                         (r"^(\d{2})/(\d{2})/(\d{2})$", None)):
        m = re.match(motif, t)
        if m and ordre:
            return "%s-%s-%s" % tuple(m.group(i) for i in ordre)
    return None


MOTS_CLOTURE = ("clôture", "cloture", "close", "dernier", "price", "cours", "prix", "clot")


def lire_cours_fichier(texte):
    """
    Lignes « date ; cours » d'un fichier ou d'un copier-coller (export d'un site ou d'un
    courtier). Separateur ; , ou tabulation ; dates AAAA-MM-JJ ou JJ/MM/AAAA. Avec un en-tete,
    la colonne de cloture est reconnue par son nom (Close, Clôture, Dernier, Price…), sinon
    c'est la 2e colonne. Retourne ([(date, prix)], lignes ignorees).
    """
    lignes = [l for l in (texte or "").replace("\r", "").split("\n") if l.strip()]
    if not lignes:
        return [], 0
    sep = max((";", "\t", ","), key=lambda c: lignes[0].count(c))
    colonne = 1
    lignes = [[c.strip() for c in r] for r in csv.reader(lignes, delimiter=sep)]
    entete = [c.lower() for c in lignes[0]]
    if not _date_souple(entete[0]):
        for i, nom in enumerate(entete[1:], start=1):
            if any(m in nom for m in MOTS_CLOTURE) and "adj" not in nom:
                colonne = i
                break
        lignes = lignes[1:]
    points, ignorees = {}, 0
    for champs in lignes:
        d = _date_souple(champs[0]) if champs else None
        p = _nombre_souple(champs[colonne]) if len(champs) > colonne else None
        if d and p is not None and p > 0:
            points[d] = p
        else:
            ignorees += 1
    return sorted(points.items()), ignorees


def importer_cours(ticker, texte, source):
    """Enregistre les cours d'un titre (un cours deja importe a la meme date est remplace)."""
    ticker = (ticker or "").strip().upper()
    source = (source or "").strip()
    if not ticker:
        raise base.ErreurBase("Titre manquant.")
    if not source:
        raise base.ErreurBase("Indiquez la source de ces cours (site, relevé du courtier…).")
    points, ignorees = lire_cours_fichier(texte)
    if not points:
        raise base.ErreurBase("Aucune ligne « date ; cours » lisible dans ce fichier.")
    maintenant = base._maintenant()
    with base.ecriture() as c:
        c.executemany("INSERT OR REPLACE INTO cours_importes (ticker, date, prix, source, importe_le) VALUES (?,?,?,?,?)",
                      [(ticker, d, p, source, maintenant) for d, p in points])
    return {"ticker": ticker, "importes": len(points), "ignorees": ignorees, "debut": points[0][0], "fin": points[-1][0]}


def cours_importes(ticker):
    lignes = base.lire("SELECT date, prix, source FROM cours_importes WHERE ticker = ? ORDER BY date", ((ticker or "").upper(),))
    return {"dates": [l["date"] for l in lignes], "prix": [l["prix"] for l in lignes],
            "sources": sorted({l["source"] for l in lignes})}


def resume_cours_importes():
    return {r["ticker"]: r for r in base.lire(
        """SELECT ticker, COUNT(*) AS nombre, MIN(date) AS debut, MAX(date) AS fin, GROUP_CONCAT(DISTINCT source) AS sources
           FROM cours_importes GROUP BY ticker""")}


def supprimer_cours_importes(ticker):
    with base.ecriture() as c:
        c.execute("DELETE FROM cours_importes WHERE ticker = ?", ((ticker or "").upper(),))


def completer_serie(ticker, serie):
    """
    Serie Yahoo (ou archivee) completee par les cours importes, AVANT son debut et APRES sa
    fin seulement (Yahoo prime ou il cote). Les cours importes sont ceux cotes a leur date :
    ramenes dans l'unite d'aujourd'hui (divisions publiees). Sans aucun cours importe, la
    serie est rendue telle quelle.
    """
    imp = cours_importes(ticker) if ticker else None
    if not imp or not imp["dates"]:
        return serie
    serie = serie or {}
    dates, prix = list(serie.get("dates") or []), list(serie.get("prix") or [])
    D = divisions_titres([ticker]).get(ticker) or []
    premiere, derniere = (dates[0][:10], dates[-1][:10]) if dates else (None, None)
    avant = [(d, p / facteur_division(D, d)) for d, p in zip(imp["dates"], imp["prix"]) if premiere is None or d < premiere]
    apres = [(d, p / facteur_division(D, d)) for d, p in zip(imp["dates"], imp["prix"]) if derniere is not None and d > derniere]
    return dict(serie, dates=[d for d, _ in avant] + dates + [d for d, _ in apres],
                prix=[p for _, p in avant] + prix + [p for _, p in apres],
                sources_importees=imp["sources"], devise=serie.get("devise"))


def dernier_cours_connu(ticker):
    """Dernier cours sans Yahoo en direct (titre radie) : importe ou archive, le plus recent.
    {date, prix, source} ou None. Lecture locale uniquement."""
    candidats = []
    imp = cours_importes(ticker)
    if imp["dates"]:
        D = divisions_titres([ticker]).get(ticker) or []
        candidats.append({"date": imp["dates"][-1], "prix": imp["prix"][-1] / facteur_division(D, imp["dates"][-1]),
                          "source": "cours importé (%s)" % ", ".join(imp["sources"])})
    arch = marche.archive_cours(ticker, ajuste=False)
    if arch:
        candidats.append({"date": arch["dates"][-1][:10], "prix": arch["prix"][-1], "devise": arch.get("devise"),
                          "source": "Yahoo Finance, archivé"})
    return max(candidats, key=lambda c: c["date"]) if candidats else None


def details_titres():
    """{ticker: details} de tous les titres renseignes."""
    return {r["ticker"]: r for r in base.lire("SELECT * FROM details_titres")}


def details_titre(ticker):
    return base.lire_un("SELECT * FROM details_titres WHERE ticker = ?", ((ticker or "").upper(),))


def enregistrer_details(ticker, champs):
    """Enregistre (ou efface si tout est vide) les details d'un titre. Retourne les details ou None."""
    ticker = (ticker or "").strip().upper()
    if not ticker:
        raise base.ErreurBase("Titre manquant.")
    v = {}
    pays_choisi = (champs.get("pays") or "").strip().upper()
    if pays_choisi and not re.fullmatch(r"[A-Z]{2}", pays_choisi):
        raise base.ErreurBase("Pays : code à 2 lettres attendu (FR, NL, US…).")
    v["pays"] = pays_choisi or None
    for cle in ("objectif_haut", "objectif_bas"):
        n = _nombre(champs.get(cle))
        if n is not None and n <= 0:
            raise base.ErreurBase("Un objectif de cours doit être positif.")
        v[cle] = n
    if v["objectif_haut"] and v["objectif_bas"] and v["objectif_bas"] >= v["objectif_haut"]:
        raise base.ErreurBase("L'objectif à la baisse doit être inférieur à l'objectif à la hausse.")
    conv = _nombre(champs.get("conviction"))
    if conv is not None and conv not in (1, 2, 3, 4, 5):
        raise base.ErreurBase("Conviction : de 1 à 5.")
    v["conviction"] = int(conv) if conv is not None else None
    revue = (champs.get("date_revue") or "").strip()
    if revue:
        try:
            datetime.date.fromisoformat(revue)
        except ValueError:
            raise base.ErreurBase("Date de revue invalide (AAAA-MM-JJ).")
    v["date_revue"] = revue or None
    with base.ecriture() as c:
        if all(v[k] is None for k in CHAMPS_DETAILS):
            c.execute("DELETE FROM details_titres WHERE ticker = ?", (ticker,))
            return None
        c.execute("""INSERT INTO details_titres (ticker, pays, objectif_haut, objectif_bas, conviction, date_revue, modifie_le)
                     VALUES (?,?,?,?,?,?,?)
                     ON CONFLICT(ticker) DO UPDATE SET pays=excluded.pays, objectif_haut=excluded.objectif_haut,
                     objectif_bas=excluded.objectif_bas, conviction=excluded.conviction,
                     date_revue=excluded.date_revue, modifie_le=excluded.modifie_le""",
                  (ticker, v["pays"], v["objectif_haut"], v["objectif_bas"], v["conviction"], v["date_revue"],
                   base._maintenant()))
    return details_titre(ticker)


def supprimer_details(ticker):
    with base.ecriture() as c:
        c.execute("DELETE FROM details_titres WHERE ticker = ?", ((ticker or "").upper(),))


def alertes_details(d, prix, aujourd_hui=None):
    """
    Signaux d'un titre d'apres ses details et son cours (meme devise que les objectifs) :
    objectif atteint ou franchi, cours a moins de SEUIL_PROCHE_OBJECTIF %, revue echue.
    [{"niveau": "atteint" | "proche" | "revue", "texte"}] ; liste vide sans signal.
    """
    if not d:
        return []
    sortie = []
    if isinstance(prix, (int, float)) and prix > 0:
        haut, bas = d.get("objectif_haut"), d.get("objectif_bas")
        if haut:
            ecart = (haut / prix - 1) * 100.0
            if prix >= haut:
                sortie.append({"niveau": "atteint", "texte": "Objectif à la hausse atteint (%s ; cours %s)" % (
                    _fr(haut), _fr(prix))})
            elif ecart <= SEUIL_PROCHE_OBJECTIF:
                sortie.append({"niveau": "proche", "texte": "À %s %% de l'objectif à la hausse (%s)" % (
                    _fr(ecart, 1), _fr(haut))})
        if bas:
            ecart = (1 - bas / prix) * 100.0
            if prix <= bas:
                sortie.append({"niveau": "atteint", "texte": "Seuil à la baisse franchi (%s ; cours %s)" % (
                    _fr(bas), _fr(prix))})
            elif ecart <= SEUIL_PROCHE_OBJECTIF:
                sortie.append({"niveau": "proche", "texte": "À %s %% du seuil à la baisse (%s)" % (
                    _fr(ecart, 1), _fr(bas))})
    revue = d.get("date_revue")
    if revue and revue <= (aujourd_hui or _aujourdhui()):
        sortie.append({"niveau": "revue", "texte": "Revue de la thèse prévue le %s" % revue})
    return sortie


def _fr(x, decimales=2):
    return ("%.*f" % (decimales, x)).replace(".", ",")


# ===========================================================================
# 2. Calculs purs
# ===========================================================================

def _taux(t, fx_historique):
    """Taux EUR d'une transaction : celui fourni, sinon cours historique (signale)."""
    if t.get("taux_change"):
        return t["taux_change"], False
    if (t.get("devise") or "EUR") == "EUR":
        return 1.0, False
    if fx_historique:
        taux = fx_historique(t["devise"], t["date"])
        if taux:
            return taux, True
    return None, True


def reconstituer(position_initiale, mouvements, fx_historique=None):
    """
    Etat d'une ligne (un titre dans un compte) a partir de sa position
    initiale eventuelle et de ses transactions.

    position_initiale : {"quantite", "pru" (EUR, optionnel), "date_reference"} ou None
    mouvements        : transactions de ce titre (ACHAT, VENTE, DIVIDENDE)
    fx_historique     : fonction (devise, date) -> taux EUR, pour les
                        transactions saisies sans taux de change

    Retourne quantite, cout_total, pru (EUR), plus-value realisee,
    dividendes encaisses, frais, et la liste des anomalies rencontrees.
    """
    quantite = 0.0
    cout = 0.0          # prix de revient total des titres detenus, en EUR
    cout_connu = True
    pv_realisee = 0.0
    dividendes = 0.0
    frais_total = 0.0
    taux_estimes = 0
    anomalies = []
    date_debut = None
    ignorees = 0
    dernier = None   # dernier prix de transaction : seule valeur d'un titre non cote

    if position_initiale:
        quantite = float(position_initiale["quantite"])
        date_debut = position_initiale["date_reference"]
        if position_initiale.get("pru") is not None:
            cout = quantite * float(position_initiale["pru"])
        else:
            cout_connu = False

    for t in sorted(mouvements, key=lambda x: (x["date"], x.get("id") or 0)):
        if date_debut and t["date"] <= date_debut:
            ignorees += 1  # deja comprise dans la position initiale
            continue
        taux, estime = _taux(t, fx_historique)
        taux_estimes += 1 if estime else 0
        frais = (t.get("frais") or 0.0) + (t.get("taxe") or 0.0)
        if t["type"] in ("ACHAT", "VENTE") and t.get("prix") is not None:
            dernier = {"prix": t["prix"], "devise": t.get("devise") or "EUR", "date": t["date"]}

        if t["type"] == "ACHAT":
            if taux is None:
                cout_connu = False
            else:
                cout += (t["quantite"] * t["prix"] + frais) * taux
                frais_total += frais * taux
            quantite += t["quantite"]

        elif t["type"] == "VENTE":
            if t["quantite"] > quantite + 1e-9:
                anomalies.append("Vente de %g titres le %s alors que %g seulement sont détenus"
                                 % (t["quantite"], t["date"], quantite))
            part = min(1.0, t["quantite"] / quantite) if quantite > 0 else 1.0
            cout_sorti = cout * part
            if taux is None or not cout_connu:
                cout_connu = cout_connu and taux is not None
                pv = None
            else:
                produit = (t["quantite"] * t["prix"] - frais) * taux
                pv = produit - cout_sorti
                frais_total += frais * taux
            if pv is None:
                pv_realisee = None
            elif pv_realisee is not None:
                pv_realisee += pv
            cout -= cout_sorti
            quantite -= t["quantite"]

        elif t["type"] == "DIVIDENDE":
            if taux is not None:
                dividendes += (t["montant"] - (t.get("taxe") or 0.0) - (t.get("frais") or 0.0)) * taux

    if abs(quantite) < 1e-9:
        quantite = 0.0
    return {
        "quantite": quantite,
        "cout_total": cout if cout_connu else None,
        "pru": (cout / quantite) if (cout_connu and quantite > 1e-12) else None,
        "pv_realisee": pv_realisee if cout_connu else None,
        "dividendes": dividendes,
        "frais": frais_total,
        "taux_estimes": taux_estimes,
        "transactions_ignorees": ignorees,
        "anomalies": anomalies,
        "dernier_prix": dernier,
    }


def xirr(flux, essais=100):
    """
    Taux de rendement interne annualise d'une suite de flux datés.

    flux : [(date AAAA-MM-JJ, montant)], du point de vue de l'investisseur :
           negatif quand il investit, positif quand il recoit (la valeur
           actuelle du portefeuille compte comme un flux positif final).

    Newton, puis dichotomie si Newton ne converge pas. Retourne None si le
    taux n'existe pas (flux tous du meme signe) : on n'invente rien.
    """
    flux = [(_date(d), float(m)) for d, m in flux if m]
    if len(flux) < 2 or not any(m > 0 for _, m in flux) or not any(m < 0 for _, m in flux):
        return None
    t0 = min(d for d, _ in flux)
    points = [((d - t0).days / 365.0, m) for d, m in flux]
    if max(a for a, _ in points) <= 0:
        return None

    def vna(r):
        return sum(m / (1.0 + r) ** a for a, m in points)

    def derivee(r):
        return sum(-a * m / (1.0 + r) ** (a + 1.0) for a, m in points)

    r = 0.1
    for _ in range(essais):
        try:
            f, df = vna(r), derivee(r)
        except (OverflowError, ZeroDivisionError):
            break
        if df == 0:
            break
        nouveau = r - f / df
        if nouveau <= -0.9999:
            break
        if abs(nouveau - r) < 1e-10:
            return nouveau
        r = nouveau

    bas, haut = -0.9999, 100.0
    try:
        f_bas, f_haut = vna(bas), vna(haut)
    except OverflowError:
        return None
    if f_bas * f_haut > 0:
        return None
    for _ in range(300):
        milieu = (bas + haut) / 2.0
        f_milieu = vna(milieu)
        if abs(f_milieu) < 1e-9:
            return milieu
        if f_bas * f_milieu < 0:
            haut = milieu
        else:
            bas, f_bas = milieu, f_milieu
    return (bas + haut) / 2.0


def twr(points):
    """
    Rendement pondere dans le temps (TWR).

    points : [(date, valeur_avant_flux, flux_externe)], tries par date.
             valeur_avant_flux = valeur du portefeuille ce jour-la, flux non
             compris ; flux_externe = argent apporte (+) ou retire (-) ce
             jour-la. Le dernier point porte la valeur actuelle et un flux nul.

    TWR = produit des (V_k+1 / (V_k + F_k)) - 1. Il neutralise l'effet des
    apports et retraits : c'est la mesure qui juge la gestion, la ou le XIRR
    juge l'experience reelle de l'investisseur.
    """
    if len(points) < 2:
        return None
    produit = 1.0
    for (d0, v0, f0), (d1, v1, f1) in zip(points, points[1:]):
        base_periode = (v0 or 0.0) + (f0 or 0.0)
        if base_periode <= 1e-9:
            continue  # periode sans capital investi : rien a mesurer
        if v1 is None:
            return None
        produit *= v1 / base_periode
    return produit - 1.0


def statut_per(per, bpa):
    """
    ('ok', per) si le P/E est significatif ; ('n.s.', None) si les benefices
    sont negatifs (le ratio n'a pas de sens, ce n'est pas une donnee
    manquante) ; ('n.d.', None) si l'information est absente.
    """
    if isinstance(per, (int, float)) and per > 0:
        return "ok", float(per)
    if (isinstance(per, (int, float)) and per <= 0) or (isinstance(bpa, (int, float)) and bpa < 0):
        return "n.s.", None
    return "n.d.", None


def per_harmonique(lignes):
    """
    P/E moyen pondere d'un groupe de lignes : MOYENNE HARMONIQUE ponderee.

        P/E = Σ poids / Σ (poids / P/E)

    C'est le P/E du groupe vu comme une seule societe (capitalisation
    detenue rapportee aux benefices detenus). La moyenne arithmetique donne
    trop de poids aux titres chers et surestime le P/E du portefeuille.

    lignes : [{"poids", "per_statut", "per"}]. Seules les lignes au P/E
    significatif entrent dans le calcul ; `couverture` dit quelle part du
    poids elles representent.
    """
    total = sum(l["poids"] for l in lignes if l.get("poids"))
    valides = [l for l in lignes if l.get("per_statut") == "ok" and l.get("poids")]
    poids_valides = sum(l["poids"] for l in valides)
    if not valides or not total:
        return {"valeur": None, "mediane": None, "couverture": 0.0 if total else None,
                "nombre": 0, "exclues_ns": sum(1 for l in lignes if l.get("per_statut") == "n.s."),
                "exclues_nd": sum(1 for l in lignes if l.get("per_statut") == "n.d.")}
    return {
        "valeur": poids_valides / sum(l["poids"] / l["per"] for l in valides),
        "mediane": mediane([l["per"] for l in valides]),
        "couverture": poids_valides / total * 100.0,
        "nombre": len(valides),
        "exclues_ns": sum(1 for l in lignes if l.get("per_statut") == "n.s."),
        "exclues_nd": sum(1 for l in lignes if l.get("per_statut") == "n.d."),
    }


def moyenne_ponderee(lignes, cle):
    """Moyenne ponderee des valeurs disponibles, avec la part du poids couverte."""
    total = sum(l["poids"] for l in lignes if l.get("poids"))
    valides = [l for l in lignes if isinstance(l.get(cle), (int, float)) and l.get("poids")]
    pv = sum(l["poids"] for l in valides)
    if not valides or not pv:
        return {"valeur": None, "couverture": 0.0 if total else None}
    return {"valeur": sum(l["poids"] * l[cle] for l in valides) / pv,
            "couverture": pv / total * 100.0 if total else None}


def mediane(valeurs):
    v = sorted(x for x in valeurs if isinstance(x, (int, float)))
    if not v:
        return None
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2.0


def categorie(genre, nom, est_vehicule=None):
    """Actions en direct / ETF et fonds / Matieres premieres / Crypto / Autres.
    Un ETC (ou ETF) qui detient une matiere premiere (or physique...) est une matiere
    premiere, pas un fonds d'actions ; un ETF « Gold Miners » reste un fonds d'actions."""
    genre = (genre or "").upper()
    if genre == "CRYPTOCURRENCY":
        return "Crypto"
    if genre == "NON_COTE":
        return "Non coté"
    if indices.est_matiere_premiere(genre, nom):
        return "Matières premières"
    if genre in ("ETF", "MUTUALFUND"):
        return "ETF et fonds"
    if genre == "EQUITY":
        vehicule = indices.est_vehicule_cote(nom or "") if est_vehicule is None else est_vehicule
        return "ETF et fonds" if vehicule else "Actions en direct"
    return "Autres"


# ===========================================================================
# 3. Etat des comptes (base -> positions reconstituees)
# ===========================================================================

_series_change = {}     # devise -> (heure de lecture, serie) : une lecture par minute, pas une par transaction


# ---------------------------------------------------------------------------
# Dividendes : comptes au jour du DETACHEMENT, pas a celui du paiement
# ---------------------------------------------------------------------------
# Le jour du detachement, le cours baisse du montant du dividende ; l'argent n'arrive que
# des jours ou des semaines plus tard. Compter le dividende au paiement fabrique une fausse
# perte, puis un faux gain. Le total ne change pas, seule sa date est juste.
# Rien n'est suppose : un paiement saisi n'est rattache a un detachement publie par Yahoo que si
# les montants concordent (quantite detenue la veille x montant brut par titre), aux retenues
# a la source pres. Sinon il reste compte a sa date de paiement, comme avant.

DELAI_PAIEMENT_MAX = 120            # jours entre detachement et paiement (Japon : environ 3 mois)
ATTENTE_PAIEMENT_MAX = 60           # au-dela, un dividende jamais saisi n'est plus « a recevoir »
PART_VERSEE = (0.45, 1.03)          # paiement saisi / brut publie : impots deduits, arrondis de change
ARRONDI_PAIEMENT = 0.01             # ... au centime pres (0,04 EUR verses pour 0,0385 : fractions d'action)
DUREE_MEMOIRE_DIVIDENDES = 600
_dividendes_memoire = {}
SOURCE_DIVIDENDES = marche.dividendes    # remplacee dans les tests (pas de reseau)


def dividendes_titres(tickers):
    """{ticker: [dividendes detaches]} ; absent : source muette. En memoire 10 min."""
    maintenant = time.time()
    a_lire = [t for t in dict.fromkeys(tickers) if t and
              maintenant - _dividendes_memoire.get(t, (0, None))[0] > DUREE_MEMOIRE_DIVIDENDES]
    if a_lire:
        def une(t):
            try:
                return SOURCE_DIVIDENDES(t)
            except Exception:
                return None
        with ThreadPoolExecutor(max_workers=6) as pool:
            for t, d in zip(a_lire, pool.map(une, a_lire)):
                _dividendes_memoire[t] = (maintenant, d)      # un echec aussi : nouvel essai dans 10 min
    return {t: _dividendes_memoire[t][1] for t in tickers if (_dividendes_memoire.get(t) or (0, None))[1] is not None}


def rattacher_dividendes(etats, lire=None, fx_historique=None, maintenant=None):
    """
    Pose etat["dividendes_detaches"], la liste des dividendes a compter au detachement :
    {instrument_id, ticker, nom, date (detachement), instant (UTC), jour (a Paris), quantite,
     par_titre, devise, brut (EUR), paye_le (None : pas encore saisi), montant (EUR : net saisi,
     sinon brut publie), transactions (ids), ouvert (la seance de detachement a commence)}.
    Les transactions rattachees recoivent "detachement" (cette fiche).
    """
    maintenant = time.time() if maintenant is None else maintenant
    lire = lire or dividendes_titres
    aujourd_hui = marche.jour_paris(maintenant)
    concernes = {}
    for e in etats:
        e["dividendes_detaches"] = []
        for t in e["transactions"]:
            t.pop("detachement", None)
        for l in e["lignes"]:
            i = l["instrument"]
            if (i.get("type") or "").upper() in GENRES_SANS_DIVISION or "=" in (i.get("ticker") or "="):
                continue
            siennes = [t for t in e["transactions"] if t["instrument_id"] == i["id"]]
            if abs(l["quantite"]) > 1e-12 or any(t["type"] == "DIVIDENDE" for t in siennes) or \
                    any((_date(aujourd_hui) - _date(t["date"])).days <= ATTENTE_PAIEMENT_MAX for t in siennes):
                concernes.setdefault(i["ticker"], []).append((e, l, siennes))
    if not concernes:
        return etats
    publies = lire(sorted(concernes)) or {}
    for ticker, positions in concernes.items():
        for e, l, siennes in positions:
            _rattacher(e, l, siennes, publies.get(ticker) or [], fx_historique, aujourd_hui, maintenant)
    for e in etats:
        e["dividendes_detaches"].sort(key=lambda d: d["instant"])
    return etats


def _rattacher(e, l, siennes, publies, fx_historique, aujourd_hui, maintenant):
    init = l.get("position_initiale")
    iid = l["instrument"]["id"]

    def detenue_la_veille(jour):
        q = init["quantite"] if init and init["date_reference"] < jour else 0.0
        for t in siennes:
            if t["date"] < jour and t["type"] in ("ACHAT", "VENTE") and not (init and t["date"] <= init["date_reference"]):
                q += t["quantite"] if t["type"] == "ACHAT" else -t["quantite"]
        return q

    def fiche(d):
        q = detenue_la_veille(d["date"])
        if q <= 1e-9 or (init and d["date"] <= init["date_reference"]):
            return None
        devise, facteur = d.get("devise") or "EUR", 1.0
        if devise == "GBp":
            devise, facteur = "GBP", 0.01
        taux = 1.0 if devise == "EUR" else (fx_historique(devise, d["date"]) if fx_historique else None)
        if not taux:
            return None
        return {"instrument_id": iid, "ticker": l["instrument"]["ticker"], "nom": l["instrument"].get("nom"),
                "date": d["date"], "jour": marche.jour_paris(d["instant"]),
                # 5 min apres l'ouverture : le premier cours sans le dividende est alors connu
                "instant": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(d["instant"] + 300)),
                "quantite": q, "par_titre": d["montant"], "devise": d.get("devise") or "EUR",
                "brut": q * d["montant"] * taux * facteur, "paye_le": None, "transactions": [],
                "montant": q * d["montant"] * taux * facteur, "ouvert": d["instant"] <= maintenant}

    depuis = (_date(min([t["date"] for t in siennes] + ([init["date_reference"]] if init else [aujourd_hui])))).isoformat()
    fiches = [f for f in (fiche(d) for d in publies if depuis < d["date"] <= aujourd_hui) if f]
    paiements = {}
    for t in siennes:
        if t["type"] == "DIVIDENDE" and t.get("montant") and not (init and t["date"] <= init["date_reference"]):
            paiements.setdefault(t["date"], []).append(t)
    pris, orphelins = set(), []
    for jour in sorted(paiements):
        verse = net = 0.0
        for t in paiements[jour]:
            taux = _taux(t, fx_historique)[0]
            if taux is None:
                verse = None
                break
            verse += t["montant"] * taux
            net += (t["montant"] - (t.get("frais") or 0.0) - (t.get("taxe") or 0.0)) * taux
        choix = None if not verse or verse <= 0 else next(
            (f for f in reversed(fiches) if f["date"] not in pris and f["date"] <= jour
             and (_date(jour) - _date(f["date"])).days <= DELAI_PAIEMENT_MAX
             and PART_VERSEE[0] * f["brut"] - ARRONDI_PAIEMENT <= verse <= PART_VERSEE[1] * f["brut"] + ARRONDI_PAIEMENT), None)
        if not choix:
            orphelins.append(jour)
            continue
        pris.add(choix["date"])
        choix.update(paye_le=jour, montant=net, transactions=[t["id"] for t in paiements[jour]])
        for t in paiements[jour]:
            t["detachement"] = choix
        e["dividendes_detaches"].append(choix)
    for f in fiches:
        # Detache, pas encore saisi. Un paiement posterieur non rattache est peut-etre le sien :
        # dans le doute, on ne compte pas deux fois.
        if f["date"] in pris or (_date(aujourd_hui) - _date(f["date"])).days > ATTENTE_PAIEMENT_MAX \
                or any(o >= f["date"] for o in orphelins):
            continue
        e["dividendes_detaches"].append(f)


def dividendes_a_recevoir(etats):
    """Dividendes detaches dont le paiement n'est pas encore saisi (brut publie par Yahoo)."""
    return [{"compte": e["compte"]["code"], "ticker": d["ticker"], "nom": d["nom"], "date": d["date"],
             "quantite": d["quantite"], "par_titre": d["par_titre"], "devise": d["devise"], "brut": d["brut"]}
            for e in etats for d in e.get("dividendes_detaches") or [] if not d["paye_le"] and d["ouvert"]]


def _fx_historique_reseau(devise, date):
    """Taux EUR d'une devise a une date passee (cloture du jour ou precedente)."""
    connu = _series_change.get(devise)
    if connu and time.time() - connu[0] < 60:
        h = connu[1]
    else:
        try:
            h = marche.historique("%sEUR=X" % devise, marche.PROFONDEUR_QUOTIDIENNE, ajuste=False)
        except Exception:
            return None
        _series_change[devise] = (time.time(), h)
    return _valeur_a_date(h, date)


def _valeur_a_date(h, date):
    meilleur = None
    for d, p in zip(h.get("dates") or [], h.get("prix") or []):
        if d <= date:
            meilleur = p
        else:
            break
    return meilleur


def etat_comptes(fx_historique=_fx_historique_reseau):
    """
    Reconstitue chaque compte : lignes detenues (quantite, PRU...) et mode.
    Ne touche pas au reseau sauf pour les transactions sans taux de change.
    """
    tous = comptes()
    inits = positions_initiales()
    trans = transactions()
    instr = {i["id"]: i for i in instruments()}

    exclus_ids = {i for i, x in instr.items() if x.get("exclu")}

    sortie = []
    for compte in tous:
        cid = compte["id"]
        mes_inits = {p["instrument_id"]: p for p in inits if p["compte_id"] == cid}
        toutes = [t for t in trans if t["compte_id"] == cid]
        titres = set(mes_inits) | {t["instrument_id"] for t in toutes if t["instrument_id"]}
        # Titres exclus des calculs : leurs mouvements ne comptent ni dans la
        # valeur ni dans la performance (mais restent pour le solde especes).
        mes_trans = [t for t in toutes if t["instrument_id"] not in exclus_ids]

        lignes, exclus = [], []
        for iid in sorted(titres & exclus_ids):
            mouvements = [t for t in toutes if t["instrument_id"] == iid and t["type"] in TYPES_AVEC_TITRE]
            r = reconstituer(mes_inits.get(iid), mouvements, fx_historique)
            if abs(r["quantite"]) > 1e-12:
                exclus.append({"ticker": instr[iid]["ticker"], "nom": instr[iid]["nom"],
                               "quantite": r["quantite"], "compte": compte["code"]})
        for iid in titres - exclus_ids:
            mouvements = [t for t in mes_trans if t["instrument_id"] == iid
                          and t["type"] in TYPES_AVEC_TITRE]
            etat = reconstituer(mes_inits.get(iid), mouvements, fx_historique)
            etat["instrument"] = instr[iid]
            etat["position_initiale"] = mes_inits.get(iid)
            etat["nb_transactions"] = len(mouvements)
            lignes.append(etat)

        if mes_inits and mes_trans:
            mode = "mixte"
        elif mes_trans:
            mode = "transactions"
        elif mes_inits:
            mode = "positions"
        else:
            mode = "vide"

        # Les especes ne comptent JAMAIS dans une enveloppe (choix de l'utilisateur,
        # 05/11/2026) : valeur, gain et TWR portent sur les titres seuls ; la
        # tresorerie est montree a part (tresorerie_rapide, onglet Tresorerie).
        # L'ancien reglage `suivre_especes` n'a plus d'effet.
        especes_suivies = False
        if not especes_suivies:
            # Sans suivi des especes, les mouvements purement monetaires
            # (depots, retraits, interets, frais isoles) ne concernent pas les titres.
            mes_trans = [t for t in mes_trans if t["instrument_id"]]
        sortie.append({
            "compte": compte,
            "mode": mode,
            "lignes": lignes,
            "exclus": exclus,
            "transactions": mes_trans,
            "especes_suivies": especes_suivies,
            "solde_especes": solde_especes(toutes, fx_historique) if especes_suivies else None,
        })
    return sortie


def solde_especes(mouvements, fx_historique=None):
    """Solde en EUR du compte especes, quand depots et retraits sont saisis."""
    solde = 0.0
    for t in mouvements:
        taux, _ = _taux(t, fx_historique)
        if taux is None:
            return None
        frais = (t.get("frais") or 0.0) + (t.get("taxe") or 0.0)
        genre = t["type"]
        if genre == "DEPOT":
            solde += (t["montant"] - frais) * taux
        elif genre == "RETRAIT":
            solde -= (t["montant"] + frais) * taux
        elif genre == "ACHAT":
            solde -= (t["quantite"] * t["prix"] + frais) * taux
        elif genre == "VENTE":
            solde += (t["quantite"] * t["prix"] - frais) * taux
        elif genre in ("DIVIDENDE", "INTERETS"):
            solde += (t["montant"] - frais) * taux
        elif genre in ("FRAIS", "TAXE"):
            solde -= t["montant"] * taux
    return solde


def gain_sur_versements(etat, valeur_titres, exclus_ids, fx_historique=None):
    """
    Le calcul des banques et courtiers (« plus-value / montant investi ») :

        gain = valeur des titres + especes non investies - versements nets
        rendement = gain / versements nets

    versements nets = depots - retraits - cout net des titres exclus (private
    equity). Memes regles que tresorerie_enveloppes. Une vente qui paie un achat
    n'y change rien. Contrairement au TWR, ce rendement depend du moment des
    versements : un gros versement recent dilue les gains passes.
    None si l'enveloppe n'a pas de depot saisi, a des positions declarees sans
    transactions, ou si un versement manque (especes negatives).
    """
    if etat["mode"] != "transactions":
        return None
    mouv = transactions(etat["compte"]["id"])
    if not any(t["type"] == "DEPOT" for t in mouv):
        return None
    engage, interets = 0.0, 0.0
    for t in mouv:
        taux, _ = _taux(t, fx_historique)
        if taux is None:
            return None
        frais = (t.get("frais") or 0.0) + (t.get("taxe") or 0.0)
        if t["type"] == "DEPOT":
            engage += (t["montant"] - frais) * taux
        elif t["type"] == "RETRAIT":
            engage -= (t["montant"] + frais) * taux
        elif t["type"] == "INTERETS":
            interets += (t["montant"] - frais) * taux
        if t.get("instrument_id") in exclus_ids:
            if t["type"] == "ACHAT":
                engage -= (t["quantite"] * t["prix"] + frais) * taux
            elif t["type"] == "VENTE":
                engage += (t["quantite"] * t["prix"] - frais) * taux
            elif t["type"] == "DIVIDENDE":
                engage += (t["montant"] - frais) * taux
    especes = solde_especes(mouv, fx_historique)
    if especes is None or especes < -DECOUVERT_MIN or engage <= 1e-9:
        return None
    gain = valeur_titres + especes - engage
    return {"versements": engage, "especes": especes, "gain": gain, "interets": interets,
            "pct": gain / engage * 100.0, "pct_hors_interets": (gain - interets) / engage * 100.0}


def tresorerie_rapide(fx_historique=_fx_historique_reseau):
    """
    Especes reconstituees de chaque enveloppe (sans cours de bourse : rapide),
    pour l'encart « Tresorerie » du tableau de bord. Une enveloppe sans aucun
    versement saisi n'a pas de solde connu (None) ; un solde negatif signale
    un versement manquant. Les especes ne font partie d'aucune enveloppe.
    """
    par_enveloppe, total, complet = [], 0.0, True
    for c in comptes():
        mouv = transactions(c["id"])
        if not any(t["type"] in ("DEPOT", "RETRAIT") for t in mouv):
            continue
        solde = solde_especes(mouv, fx_historique)
        if solde is not None and abs(solde) < 0.005:
            solde = 0.0                     # reste d'arrondi des conversions, pas de l'argent
        manquant = solde is not None and solde < -DECOUVERT_MIN
        par_enveloppe.append({"code": c["code"], "especes": solde, "versement_manquant": manquant})
        if solde is None or manquant:
            complet = False
        else:
            total += solde
    return {"par_enveloppe": par_enveloppe, "total": total if par_enveloppe and complet else None}


def tresorerie_enveloppes(tableau=None, fx_historique=_fx_historique_reseau):
    """
    Ce que chaque enveloppe a REELLEMENT rapporte, a partir de l'argent verse :

        gain reel = valeur des titres + especes reconstituees - versements nets

    Versements nets = depots - retraits (un transfert interne entre enveloppes
    y figure des deux cotes et s'annule dans le total). Especes = solde de TOUS
    les mouvements d'argent du compte (solde_especes), qu'elles soient suivies
    ou non dans le tableau de bord. Contrairement aux « apports nets » sans
    suivi des especes, un achat paye par une vente n'est pas un nouvel apport.

    Lignes exclues des calculs (private equity) : leur cout net est retire du
    capital engage — l'argent parti hors du perimetre n'est ni gagne ni perdu.
    Interets des especes : montres a part (pas de la performance).
    Garde-fous : especes negatives = un versement manque ; positions declarees
    sans transactions = non calculable ; ecart au solde releve chez le courtier.
    """
    tableau = tableau or tableau_de_bord(avec_performance=False)
    instr = {i["id"]: i for i in instruments()}
    avec_inits = {p["compte_id"] for p in positions_initiales()}
    releves = base.reglage("soldes_courtier") or {}
    sortie = []
    for c in comptes():
        mouv = transactions(c["id"])
        if not mouv and c["id"] not in avec_inits:
            continue
        e = {"code": c["code"], "compte_id": c["id"], "nom": c["nom"], "depots": 0.0, "retraits": 0.0, "transferts_internes": 0.0,
             "interets": 0.0, "cout_exclus": 0.0, "nb_depots": 0, "alertes": []}
        for t in mouv:
            taux, _ = _taux(t, fx_historique)
            if taux is None:
                e["alertes"].append("Taux de change inconnu le %s : non calculable." % t["date"])
                continue
            frais = (t.get("frais") or 0.0) + (t.get("taxe") or 0.0)
            interne = "transfert interne" in (t.get("note") or "").lower()
            if t["type"] == "DEPOT":
                e["depots"] += (t["montant"] - frais) * taux
                e["nb_depots"] += 1
                if interne:
                    e["transferts_internes"] += (t["montant"] - frais) * taux
            elif t["type"] == "RETRAIT":
                e["retraits"] += (t["montant"] + frais) * taux
                if interne:
                    e["transferts_internes"] -= (t["montant"] + frais) * taux
            elif t["type"] == "INTERETS":
                e["interets"] += (t["montant"] - frais) * taux
            if t.get("instrument_id") and (instr.get(t["instrument_id"]) or {}).get("exclu"):
                if t["type"] == "ACHAT":
                    e["cout_exclus"] += (t["quantite"] * t["prix"] + frais) * taux
                elif t["type"] == "VENTE":
                    e["cout_exclus"] -= (t["quantite"] * t["prix"] - frais) * taux
                elif t["type"] == "DIVIDENDE":
                    e["cout_exclus"] -= (t["montant"] - frais) * taux
        lignes = [l for l in tableau["lignes"] if l["compte"] == c["code"] and not l.get("est_especes")]
        sans_valeur = [l["nom"] for l in lignes if l["valeur"] is None]
        e["valeur_titres"] = None if sans_valeur else sum(l["valeur"] for l in lignes)
        e["especes"] = solde_especes(mouv, fx_historique)
        e["versements_nets"] = e["depots"] - e["retraits"]
        e["capital_engage"] = e["versements_nets"] - e["cout_exclus"]
        if c["id"] in avec_inits:
            e["alertes"].append("Positions déclarées sans leurs transactions : l'argent qui les a payées est inconnu, "
                                "gain réel non calculable.")
        if sans_valeur:
            e["alertes"].append("Sans cours : %s." % ", ".join(sans_valeur))
        e["versement_manquant"] = e["especes"] is not None and e["especes"] < -DECOUVERT_MIN
        if e["versement_manquant"]:
            e["alertes"].append(("Les achats dépassent l'argent versé de %.2f € : un versement manque "
                                 "(à saisir ci-dessous, à sa date). Le gain reste juste ; le rendement attend "
                                 "ce versement." % -e["especes"]).replace(".", ",", 1))
        calculable = (c["id"] not in avec_inits and e["valeur_titres"] is not None and e["especes"] is not None
                      and not any(a.startswith("Taux") for a in e["alertes"]))
        e["calculable"] = calculable
        e["valeur"] = e["valeur_titres"] + e["especes"] if calculable else None
        e["gain"] = e["valeur"] - e["capital_engage"] if calculable else None
        e["gain_hors_interets"] = e["gain"] - e["interets"] if calculable else None
        e["rendement"] = (e["gain"] / e["capital_engage"] * 100.0
                          if calculable and not e["versement_manquant"] and e["capital_engage"] > 1e-9 else None)
        r = releves.get(c["code"]) if isinstance(releves, dict) else None
        if r and isinstance(r.get("montant"), (int, float)):
            e["releve"] = r
            e["ecart_releve"] = e["especes"] - r["montant"] if e["especes"] is not None else None
        sortie.append(e)

    total = {k: sum(e[k] for e in sortie) for k in ("depots", "retraits", "transferts_internes", "interets",
                                                       "cout_exclus", "versements_nets", "capital_engage")}
    ok = sortie and all(e["calculable"] for e in sortie)
    for k in ("valeur_titres", "especes", "valeur", "gain", "gain_hors_interets"):
        total[k] = sum(e[k] for e in sortie) if ok else None
    complet = ok and not any(e["versement_manquant"] for e in sortie)
    total["rendement"] = total["gain"] / total["capital_engage"] * 100.0 if complet and total["capital_engage"] > 1e-9 else None
    return {"enveloppes": sortie, "total": total, "date": tableau.get("date"),
            "valeur_totale_tableau": tableau.get("valeur_totale")}


# ===========================================================================
# 4. Valorisation et tableau de bord
# ===========================================================================

# Age maximal d'une cotation pour l'actualisation automatique de l'interface
# (toutes les 15 s) : un seul appel groupe a Yahoo par cycle.
FRAICHEUR_DIRECT = 12


def _infos_marche(tickers, fraicheur=None):
    """Cotations (groupees) et profils (beta, industrie) des tickers demandes.
    `fraicheur` : age maximal des cotations en cache, en secondes (30 min par defaut)."""
    tickers = sorted(set(t for t in tickers if t))
    cotations = marche.lot_cotations(tickers, fraicheur=fraicheur) if tickers else {}
    profils = marche.profils_en_lot(tickers) if tickers else {}
    return cotations, profils


def controler_cotations(cotations, genres, alertes):
    """
    Chaque cotation d'une ligne detenue passe par controles.controler_cotation :
    une valeur invraisemblable n'est gardee que confirmee par une seconde lecture
    (barres horaires, clotures quotidiennes), sinon ecartee et signalee.
    """
    sortie = dict(cotations)
    quotidien = lambda t: marche.historique(t, "1mo", ajuste=False)
    for ticker, genre in genres.items():
        if not cotations.get(ticker) and controles.est_crypto(ticker, genre):     # absente chez Yahoo : Kraken
            cotations = dict(cotations, **{ticker: {"ticker": ticker, "type": "CRYPTOCURRENCY", "prix": None, "devise": ticker[-3:]}})
    for ticker, q in cotations.items():
        if not q:
            continue
        verifiee, alerte = controles.controler_cotation(ticker, q, genres.get(ticker), marche.historique_intrajour,
                                                        quotidien, secours.cours_kraken)
        sortie[ticker] = verifiee if verifiee.get("prix") is not None or q.get("prix") is not None else None
        if alerte:
            alertes.append(alerte)
    return sortie


def secourir_titres(cotations, detenues, alertes):
    """
    Action ou ETF sans cotation a jour chez Yahoo : derniere cloture d'une seconde source
    (controle_cours, si une cle est enregistree), quand elle est plus recente que le dernier
    cours connu. Datee et signalee ; la variation du jour reste inconnue (n.d.).
    """
    sortie, a_lire = dict(cotations), []
    for _, l in detenues:
        i, q = l["instrument"], cotations.get(l["instrument"]["ticker"]) or {}
        genre = (i.get("type") or "").upper()
        if (q.get("prix") is not None and not q.get("perime")) or genre in GENRES_SANS_DIVISION:
            continue
        if q.get("prix") is not None:
            connu = {"prix": q["prix"], "devise": q.get("devise"), "date": marche.jour_paris(q["heure_cotation"])
                     if q.get("heure_cotation") else "0000-00-00"}
        else:
            connu = dernier_cours_connu(i["ticker"])
        if not connu or "importé" in connu.get("source", ""):       # cours choisi par l'utilisateur
            continue
        s = controle_cours.cours_secours(i["ticker"], genre, connu["prix"], connu["date"])
        if not s:
            a_lire.append((i["ticker"], genre))
            continue
        sortie[i["ticker"]] = dict(q, ticker=i["ticker"], nom=q.get("nom") or i.get("nom"), type=q.get("type") or genre, prix=s["prix"],
                                   devise=connu.get("devise") or i.get("devise"), cours_controle=s["source"], perime=True,
                                   seance_du_jour=None, variation_jour=None, variation_jour_pct=None, cloture_veille=None)
        alertes.append("%s : Yahoo ne donne pas de cours à jour, valorisé à la clôture du %s (%s) ; variation du jour n.d."
                       % (i["ticker"], "/".join(reversed(s["date"].split("-"))), s["source"]))
    controle_cours.demander_secours(a_lire)
    return sortie


def _fx(devises, devise_ref="EUR"):
    return {d: marche.taux_change_detail(d, devise_ref) for d in set(devises) if d}


# ---------------------------------------------------------------------------
# Variation du jour : de minuit a 23 h 59, heure de Paris, toutes enveloppes
# ---------------------------------------------------------------------------
# Une seule regle, la meme sur le telephone (mobile.js, calculJour) :
#
#     variation = valeur maintenant - valeur a minuit - argent net place aujourd'hui
#
#   valeur a minuit = quantite a minuit x dernier cours connu a minuit x change a minuit.
#   - titre de bourse : cloture officielle de la veille s'il a cote aujourd'hui (a Paris),
#     sinon son cours actuel (il n'a pas bouge depuis minuit) ; une place qui vient de
#     fermer garde donc sa variation jusqu'a minuit ;
#   - crypto et change, cotes la nuit : cours de minuit a Paris (marche.cours_a_minuit).
#   argent net place = achats (frais compris) - ventes (nettes) - dividendes, du jour ;
#   un dividende compte le jour de son detachement (rattacher_dividendes), celui ou le cours
#   baisse : brut publie tant que le paiement n'est pas saisi, net recu ensuite.
#   En % : sur la valeur a minuit + les achats du jour (le capital engage dans la journee).

NOTES_NEUTRES = (NOTE_ECHANGE, NOTE_DIVISION)    # ni achat ni vente : titres deja detenus a minuit


def _changes_du_jour(changes, fraicheur=None):
    """Complete les changes (vers l'euro) avec le cours du moment, le meme que celui du telephone,
    et `taux_minuit`. Le cours du moment n'est retenu que s'il confirme le taux controle (3 %)."""
    paires = {d: "%sEUR=X" % ("GBP" if d == "GBp" else d) for d in changes if d and d != "EUR"}
    if not paires:
        return changes
    cotations = marche.lot_cotations(sorted(set(paires.values())), fraicheur=fraicheur)
    sortie = dict(changes)
    for d, paire in paires.items():
        c, q, facteur = dict(changes[d] or {}), cotations.get(paire) or {}, 0.01 if d == "GBp" else 1.0
        prix = q.get("prix")
        if not c.get("taux") or not prix or abs(prix * facteur / c["taux"] - 1.0) > 0.03:
            continue
        c.update(taux=prix * facteur, perime=bool(q.get("perime")), taux_minuit=prix * facteur)
        if q.get("seance_du_jour"):      # sinon (week-end) : le change n'a pas bouge depuis minuit
            c["taux_minuit"] = (marche.cours_a_minuit(paire) or q.get("cloture_veille") or prix) * facteur
        sortie[d] = c
    return sortie


def mouvements_du_jour(etat, changes, jour):
    """
    Operations d'une enveloppe datees de `jour` (a Paris), en euros :
    [{instrument_id, ticker, instant (UTC) ou None, dq, paye}] ; dq : titres recus (+) ou
    cedes (-) ; paye : argent place (+) ou retire (-), frais compris. Une division ou un
    echange de titres n'est pas un mouvement d'argent : ces titres etaient deja detenus.
    """
    inits = {l["instrument"]["id"]: l["position_initiale"] for l in etat["lignes"] if l.get("position_initiale")}
    tickers = {l["instrument"]["id"]: l["instrument"]["ticker"] for l in etat["lignes"]}
    sortie = []
    for t in etat["transactions"]:
        iid, detache = t["instrument_id"], t.get("detachement")
        if (detache["jour"] if detache else t["date"]) != jour or iid not in tickers \
                or (t.get("note") or "").startswith(NOTES_NEUTRES):
            continue
        if iid in inits and t["date"] <= inits[iid]["date_reference"]:
            continue                     # deja comprise dans la position initiale
        taux = _taux(t, None)[0] or (changes.get(t.get("devise")) or {}).get("taux")
        frais = (t.get("frais") or 0.0) + (t.get("taxe") or 0.0)
        dq, paye = 0.0, None
        if t["type"] == "ACHAT":
            dq, paye = t["quantite"], None if t.get("prix") is None else t["quantite"] * t["prix"] + frais
        elif t["type"] == "VENTE":
            dq, paye = -t["quantite"], None if t.get("prix") is None else frais - t["quantite"] * t["prix"]
        elif t["type"] == "DIVIDENDE":
            paye = frais - t["montant"]
        elif t["type"] in ("FRAIS", "TAXE"):
            paye = t["montant"]
        else:
            continue
        sortie.append({"instrument_id": iid, "ticker": tickers[iid], "dq": dq,
                       "instant": detache["instant"] if detache else instant_transaction(t),
                       "paye": paye * taux if (paye is not None and taux) else None, "detache": bool(detache)})
    for d in etat.get("dividendes_detaches") or []:
        if d["paye_le"] or d["jour"] != jour:
            continue
        taux = 1.0 if d["devise"] == "EUR" else (changes.get(d["devise"]) or {}).get("taux")
        sortie.append({"instrument_id": d["instrument_id"], "ticker": d["ticker"], "dq": 0.0, "instant": d["instant"],
                       "paye": -(d["quantite"] * d["par_titre"] * taux if taux else d["brut"]), "detache": True})
    return sortie


def mouvements_en_vigueur(mouvements, q, maintenant=None):
    """Un dividende ne compte qu'une fois son titre cote sans lui : avant l'ouverture (ou si la
    place n'ouvre pas), le cours n'a pas encore baisse. Meme regle dans mobile.js, mouvementsDe."""
    ici = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(maintenant))
    return [m for m in mouvements if not m.get("detache")
            or (m["instant"] <= ici and (q or {}).get("seance_du_jour") is not False)]


def calcul_jour(quantite, prix, taux, prix_minuit, taux_minuit, mouvements=()):
    """
    Variation du jour d'un titre, en euros (regle ci-dessus). None si une donnee manque.
    {"euros", "base" (capital engage, denominateur du %), "change" (part due aux devises)}
    """
    if any(m["paye"] is None for m in mouvements):
        return None
    q_minuit = quantite - sum(m["dq"] for m in mouvements)
    if abs(q_minuit) < 1e-9:
        q_minuit = 0.0
    if (q_minuit and not (prix_minuit and taux_minuit)) or (quantite and not (prix and taux)):
        return None
    a_minuit = q_minuit * prix_minuit * taux_minuit if q_minuit else 0.0
    maintenant = quantite * prix * taux if quantite else 0.0
    return {"euros": maintenant - a_minuit - sum(m["paye"] for m in mouvements),
            "base": a_minuit + sum(m["paye"] for m in mouvements if m["dq"] > 0),
            "change": q_minuit * prix_minuit * (taux - taux_minuit) if (q_minuit and taux) else 0.0}


def prix_de_minuit(q):
    """Dernier cours connu a minuit (Paris) d'une cotation : voir la regle ci-dessus."""
    prix, pct = q.get("prix"), q.get("variation_jour_pct")
    if prix is None:
        return None
    if q.get("seance_du_jour") is False:
        return prix
    if q.get("prix_minuit"):
        return q["prix_minuit"]
    return prix / (1.0 + pct / 100.0) if isinstance(pct, (int, float)) and pct > -100 else None


def tableau_de_bord(fx_historique=_fx_historique_reseau, infos=None, historique=None,
                    avec_performance=True, fraicheur_cours=None):
    """
    Le tableau de bord complet de l'onglet Patrimoine.

    `infos` permet d'injecter cotations, profils et changes (tests sans
    reseau) : {"cotations": {...}, "profils": {...}, "changes": {devise: {...}}}.
    Dans ce cas, aucun historique n'est telecharge non plus (performance
    calculee sur les seuls prix de transaction).
    `fraicheur_cours` : age maximal des cotations (actualisation automatique) ;
    profils et changes gardent leur cache habituel.
    """
    if infos is not None and historique is None:
        historique = lambda ticker: {}
    etats = etat_comptes(fx_historique)
    if infos is None or infos.get("dividendes") is not None:
        rattacher_dividendes(etats, None if infos is None else lambda _t: infos["dividendes"], fx_historique)
    detenues = [(e, l) for e in etats for l in e["lignes"] if abs(l["quantite"]) > 1e-12]
    # Titres entierement vendus aujourd'hui : plus de ligne, mais leur journee compte
    jour = marche.jour_paris()
    actifs_du_jour = {(e["compte"]["id"], t["instrument_id"]) for e in etats for t in e["transactions"] if t["date"] == jour}
    soldees = [(e, l) for e in etats for l in e["lignes"]
               if abs(l["quantite"]) <= 1e-12 and (e["compte"]["id"], l["instrument"]["id"]) in actifs_du_jour]

    tickers = {l["instrument"]["ticker"] for _, l in soldees}
    for _, l in detenues:
        tickers.add(l["instrument"]["ticker"])
        if l["instrument"].get("ticker_fondamentaux"):
            tickers.add(l["instrument"]["ticker_fondamentaux"])

    if infos is None:
        cotations, profils = _infos_marche(tickers, fraicheur_cours)
        devises = {(q.get("devise") or "") for q in cotations.values()}
        devises |= {(l["instrument"].get("devise") or "") for _, l in detenues}
        changes = _changes_du_jour(_fx(devises), fraicheur_cours)
    else:
        cotations, profils = infos.get("cotations") or {}, infos.get("profils") or {}
        changes = infos.get("changes") or {}

    avec_note = tickers_avec_note()
    details = details_titres()
    lignes = []
    alertes = []
    for devise, c in sorted(changes.items()):
        if c.get("ecarte"):
            alertes.append("Change %s → EUR : dernier taux lu invraisemblable, écarté ; taux de la séance "
                           "précédente utilisé (voir Données et sauvegardes › Contrôles)." % devise)
        elif c.get("source") == "BCE":
            alertes.append("Change %s → EUR : %s, taux officiel de la BCE du %s utilisé."
                           % (devise, "taux Yahoo invraisemblable" if c.get("ecarte_bce") else "Yahoo ne répond pas",
                              "/".join(reversed(c["date_bce"].split("-")))))
    if infos is None:
        cotations = controler_cotations(cotations, {l["instrument"]["ticker"]: l["instrument"].get("type")
                                                    for _, l in detenues}, alertes)
        cotations = secourir_titres(cotations, detenues, alertes)
        ecarts = controle_cours.ecarts_recents()
        for t in sorted({l["instrument"]["ticker"] for _, l in detenues} & set(ecarts)):
            alertes.append("%s : la clôture du %s diffère de %+.1f %% entre Yahoo et %s (voir Données et sauvegardes › "
                           "Contrôle des cours)." % (t, "/".join(reversed(ecarts[t]["date"].split("-"))),
                                                     ecarts[t]["ecart_pct"], ecarts[t]["source"]))
        for t, q in list(cotations.items()):     # la crypto cote la nuit : son cours de minuit a Paris
            if q and q.get("type") == "CRYPTOCURRENCY" and q.get("seance_du_jour"):
                cotations[t] = dict(q, prix_minuit=marche.cours_a_minuit(t))
    mouvements = {e["compte"]["id"]: mouvements_du_jour(e, changes, jour) for e in etats}
    siens_de = lambda etat, l: mouvements_en_vigueur(
        [m for m in mouvements[etat["compte"]["id"]] if m["instrument_id"] == l["instrument"]["id"]],
        cotations.get(l["instrument"]["ticker"]))
    for etat, l in detenues:
        lignes.append(_ligne_valorisee(etat, l, cotations, profils, changes, avec_note, alertes, siens_de(etat, l)))
        d = details.get(lignes[-1]["ticker"])
        lignes[-1]["details"] = d
        lignes[-1]["alertes_details"] = alertes_details(d, lignes[-1].get("prix"))
    for etat in etats:
        # Un solde nul (enveloppe CRYPTO alimentee par transferts internes) n'apporte rien
        if etat["especes_suivies"] and (etat["solde_especes"] is None or abs(etat["solde_especes"]) >= 0.005):
            lignes.append(_ligne_especes(etat))

    ventes_du_jour = []
    for etat, l in soldees:
        siens = siens_de(etat, l)
        if not siens:
            continue
        q = cotations.get(l["instrument"]["ticker"]) or {}
        devise = q.get("devise") or l["instrument"].get("devise")
        c = {"taux": 1.0} if devise == "EUR" else (changes.get(devise) or {})
        j = calcul_jour(0.0, None, c.get("taux"), prix_de_minuit(q), c.get("taux_minuit") or c.get("taux"), siens)
        ventes_du_jour.append({
            "compte": etat["compte"]["code"], "ticker": l["instrument"]["ticker"], "nom": l["instrument"]["nom"],
            "devise": devise, "quantite": 0.0, "valeur": 0.0, "soldee": True,
            "categorie": categorie((q.get("type") or l["instrument"].get("type") or "").upper(), l["instrument"]["nom"]),
            "variation_jour_eur": j["euros"] if j else None, "base_jour": j["base"] if j else None})

    # --- Poids ------------------------------------------------------------
    valorisees = [l for l in lignes if l["valeur"] is not None]
    total = sum(l["valeur"] for l in valorisees)
    par_compte = {}
    for l in valorisees:
        par_compte[l["compte"]] = par_compte.get(l["compte"], 0.0) + l["valeur"]
    for l in lignes:
        if l["valeur"] is None:
            l["poids_global"] = l["poids_compte"] = None
            continue
        l["poids_global"] = l["valeur"] / total * 100.0 if total else None
        tc = par_compte.get(l["compte"])
        l["poids_compte"] = l["valeur"] / tc * 100.0 if tc else None

    actions = [l for l in lignes if l["categorie"] == "Actions en direct"]
    if actions and infos is None:
        with ThreadPoolExecutor(max_workers=6) as pool:
            for l, v in zip(actions, pool.map(lambda l: volatilite_30j(l["ticker"]), actions)):
                l["volatilite_30j"] = v

    non_valorisees = [l for l in lignes if l["valeur"] is None]
    if non_valorisees:
        alertes.append("%d ligne(s) sans cours ni change disponible, exclue(s) des totaux : %s"
                       % (len(non_valorisees), ", ".join(l["ticker"] for l in non_valorisees)))

    # --- Synthese par compte ---------------------------------------------
    enveloppes = []
    sources = sources_principales()
    for etat in etats:
        code = etat["compte"]["code"]
        cle_courtier = logos.cle_courtier(etat["compte"].get("courtier")) or logos.cle_courtier(sources.get(etat["compte"]["id"]))
        siennes = [l for l in valorisees if l["compte"] == code]
        valeur = sum(l["valeur"] for l in siennes)
        enveloppes.append({
            "id": etat["compte"]["id"], "code": code, "nom": etat["compte"]["nom"],
            "type": etat["compte"]["type"], "courtier": etat["compte"].get("courtier"),
            # Banque / courtier reconnu (logo) : le champ « Courtier » s'il est rempli, sinon la
            # source de la plupart des transactions importees de l'enveloppe
            "courtier_cle": cle_courtier,
            "courtier_nom": logos.nom_courtier(cle_courtier),
            "mode": etat["mode"],
            "valeur": valeur if siennes else (0.0 if not etat["lignes"] else None),
            "poids": valeur / total * 100.0 if total and siennes else None,
            "nombre_lignes": len([l for l in lignes if l["compte"] == code]),
            "variation_jour": _variation(siennes + [v for v in ventes_du_jour if v["compte"] == code]),
            "beta": moyenne_ponderee([dict(l, poids=l["poids_compte"]) for l in siennes], "beta"),
            "solde_especes": etat["solde_especes"],
            "performance": performance_compte(etat, siennes, fx_historique, historique)
                           if etat["mode"] in ("transactions", "mixte") and avec_performance else
                           {"disponible": False, "raison": "Non calculée ici."}
                           if etat["mode"] in ("transactions", "mixte") else
                           {"disponible": False,
                            "raison": "Mode positions : sans historique de transactions, "
                                      "la performance réelle n'est pas calculable."},
        })

    # Enveloppe videe (tout vendu ou transfere) : a proposer de cloturer ou de supprimer
    tresorerie = tresorerie_rapide(fx_historique) if infos is None else None
    statuts = {s["code"]: s for s in etat_enveloppes(fx_historique, etats, tresorerie or {})}
    for env in enveloppes:
        s = statuts.get(env["code"]) or {}
        env["vide"], env["cloturee"], env["cloture_le"] = s.get("vide", False), s.get("cloturee", False), s.get("cloture_le")

    # Variation du jour d'une enveloppe hors normes : expliquee ligne par ligne
    for env in enveloppes:
        alerte = controles.expliquer_enveloppe(env["code"], env["variation_jour"],
                                               [l for l in valorisees if l["compte"] == env["code"]],
                                               crypto=env["type"] == "CRYPTO" or env["code"] == "CRYPTO")
        if alerte:
            alertes.append(alerte)

    # Rendement « comme la banque » : gain sur les vrais versements (espèces comprises)
    exclus_ids = {i["id"] for i in instruments() if i.get("exclu")}
    for env, etat in zip(enveloppes, etats):
        perf = env["performance"]
        if perf.get("disponible") and env["valeur"] is not None:
            perf["sur_versements"] = gain_sur_versements(etat, env["valeur"], exclus_ids, fx_historique)

    # --- Repartitions ----------------------------------------------------
    def repartition(cle):
        r = {}
        for l in valorisees:
            r[l[cle] or "Inconnue"] = r.get(l[cle] or "Inconnue", 0.0) + l["valeur"]
        return [{"nom": k, "valeur": v, "poids": v / total * 100.0 if total else None}
                for k, v in sorted(r.items(), key=lambda x: -x[1])]

    # Concentration : un meme titre detenu dans deux comptes est une seule ligne
    par_titre = {}
    for l in valorisees:
        if l.get("est_especes"):
            continue
        par_titre[l["ticker"]] = par_titre.get(l["ticker"], 0.0) + l["poids_global"]
    concentration, equivalent = calculs.indice_herfindahl(list(par_titre.values()))

    dividendes = [l for l in valorisees if l.get("dividendes_annuels") is not None]

    return {
        "date": datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
        "devise": "EUR",
        "valeur_totale": total if valorisees else None,
        "variation_jour": _variation(valorisees + ventes_du_jour),
        # De quoi refaire le meme calcul sur le telephone, avec des cours plus frais
        "jour": {
            "date": jour, "minuit": marche.minuit_paris(),
            "cours_minuit": {t: q["prix_minuit"] for t, q in cotations.items() if q and q.get("prix_minuit")},
            "change_minuit": {d: c["taux_minuit"] for d, c in changes.items() if (c or {}).get("taux_minuit")},
            "dividendes": sum(-m["paye"] for e in etats for m in mouvements[e["compte"]["id"]] if m["detache"] and m["paye"]
                              and mouvements_en_vigueur([m], cotations.get(m["ticker"]))),
            "mouvements": [dict({k: m[k] for k in ("ticker", "instant", "dq", "paye", "detache")}, compte=e["compte"]["code"])
                           for e in etats for m in mouvements[e["compte"]["id"]]],
            "soldees": ventes_du_jour,
        },
        "dividendes_a_recevoir": dividendes_a_recevoir(etats),
        "enveloppes": enveloppes,
        "lignes": sorted(lignes, key=lambda l: -(l["valeur"] or 0)),
        "top10": sorted(valorisees, key=lambda l: -l["valeur"])[:10],
        "repartition_enveloppes": [{"nom": e["code"], "valeur": e["valeur"], "poids": e["poids"]}
                                   for e in enveloppes if e["valeur"]],
        "repartition_classes": repartition("categorie"),
        "repartition_devises": repartition("devise"),
        "concentration": {"herfindahl": concentration, "equivalent_lignes": equivalent},
        "beta": moyenne_ponderee([dict(l, poids=l["poids_global"]) for l in valorisees], "beta"),
        "dividendes_annuels_estimes": sum(l["dividendes_annuels"] for l in dividendes) if dividendes else None,
        "rendement_estime": (sum(l["dividendes_annuels"] for l in dividendes) / total * 100.0)
                            if dividendes and total else None,
        "stock_picking": poche_stock_picking(valorisees, total),
        "alertes": alertes,
        "exclus": [x for e in etats for x in e["exclus"]],
        "especes_non_suivies": [e["compte"]["code"] for e in etats
                                if not e["especes_suivies"] and any(t["type"] in TYPES_ESPECES
                                                                    for t in transactions(e["compte"]["id"]))],
        "tresorerie": tresorerie,
        "cotations_perimees": sorted({l["ticker"] for l in lignes if l.get("cours_perime")}),
    }


def _ligne_especes(etat):
    """Solde du compte especes, reconstitue a partir des mouvements importes."""
    code = etat["compte"]["code"]
    solde = etat["solde_especes"]
    return {
        "compte": code, "compte_id": etat["compte"]["id"], "instrument_id": None,
        "ticker": "ESPECES:" + code, "ticker_fondamentaux": None, "source_fondamentaux": None,
        "nom": "Espèces " + code, "isin": None, "quantite": None, "prix": None, "devise": "EUR",
        "taux": 1.0, "taux_perime": False, "prix_eur": None, "valeur": solde,
        "categorie": "Liquidités", "type": "ESPECES", "place": None, "secteur": None,
        "industrie": None, "capitalisation_eur": None, "per": None, "per_statut": "n.d.",
        "per_prevu": None, "beta": None, "variation_jour_pct": 0.0 if solde is not None else None,
        "variation_jour_eur": 0.0 if solde is not None else None, "rendement_dividende": None,
        "dividendes_annuels": None, "pru": None, "cout_total": None, "pv_latente": None,
        "pv_latente_pct": None, "pv_realisee": None, "dividendes_encaisses": None,
        "heure_cotation": None, "differe_minutes": None, "cours_perime": False,
        "horodatage_cache": None,
        "source_cours": "Solde reconstitué à partir des dépôts, retraits, achats, ventes, "
                        "dividendes, intérêts et frais importés",
        "prix_estime": None, "a_une_note": False, "nb_transactions": None,
        "transactions_ignorees": None, "est_especes": True,
    }


def volatilite_30j(ticker, historique=None):
    """
    Volatilite des 30 dernieres seances, annualisee (ecart-type des
    rendements journaliers x racine de 252), sur les cours ajustes : un
    detachement de dividende n'est pas une variation de prix. None si
    l'historique est trop court.
    """
    try:
        h = historique(ticker) if historique else marche.historique(ticker, "3mo")
    except Exception:
        return None
    prix = (h.get("prix") or [])[-31:]
    if len(prix) < 21:
        return None
    return calculs.volatilite_annualisee(calculs.rendements(prix))


def mouvement_moyen(gains, base):
    """
    Mouvement moyen des titres : moyenne des variations de chaque titre EN VALEUR ABSOLUE,
    ponderee par sa valeur a la veille = somme(|gain du titre|) / valeur de la veille.

    Repond a « le capital n'a presque pas bouge : journee calme, ou fortes variations qui se
    compensent ? ». Meme denominateur que la variation du capital, donc comparable : toujours
    superieur ou egal a |variation|, et hausses - baisses = gain net.
    `gains` : un gain en euros par TITRE (un titre detenu dans deux enveloppes n'en fait qu'un).
    """
    hausses = sum(g for g in gains if g > 0)
    baisses = -sum(g for g in gains if g < 0)
    return {"mouvement_pct": (hausses + baisses) / base * 100.0 if base and base > 1e-9 else None,
            "hausses": hausses, "baisses": baisses}


def _variation(lignes):
    """Variation du jour en euros et en %, sur les lignes dont on connait le cours de minuit."""
    connues = [l for l in lignes if l.get("variation_jour_eur") is not None]
    if not connues:
        return {"euros": None, "pct": None, "couverture": 0.0}
    veille = sum(l["valeur"] - l["variation_jour_eur"] if l.get("base_jour") is None else l["base_jour"] for l in connues)
    euros = sum(l["variation_jour_eur"] for l in connues)
    total = sum(l["valeur"] for l in lignes if l["valeur"] is not None)
    par_titre = {}
    for l in connues:
        par_titre[l["ticker"]] = par_titre.get(l["ticker"], 0.0) + l["variation_jour_eur"]
    return {"euros": euros, "pct": euros / veille * 100.0 if veille else None,
            **mouvement_moyen(par_titre.values(), veille),
            "change": sum(l.get("variation_jour_change_eur") or 0.0 for l in connues),
            "couverture": sum(l["valeur"] for l in connues) / total * 100.0 if total else None}


def _ligne_valorisee(etat, l, cotations, profils, changes, avec_note, alertes, mouvements=()):
    instr = l["instrument"]
    ticker = instr["ticker"]
    tf = instr.get("ticker_fondamentaux")
    q = cotations.get(ticker) or {}
    p = profils.get(ticker) or {}
    qf = cotations.get(tf) or {} if tf else q
    pf = profils.get(tf) or {} if tf else p

    devise = q.get("devise") or instr.get("devise")
    prix = q.get("prix")
    prix_estime = None
    hors_cote = dernier_cours_connu(ticker) if prix is None and not q else None
    if hors_cote:
        # Plus de cotation Yahoo (titre radie, rachete, ticker change ?) : dernier cours connu,
        # date et source a l'appui ; jamais presente comme un cours du jour.
        prix, devise = hors_cote["prix"], hors_cote.get("devise") or devise
        prix_estime = hors_cote["date"]
        if "archivé" in hors_cote["source"]:
            alertes.append("%s (%s) : aucune cotation Yahoo ; valorisé au dernier cours connu du %s (%s). "
                           "Titre radié, racheté ou ticker changé (ou source momentanément muette) ? Si la cotation "
                           "a cessé, enregistrez sa sortie (vente au prix de l'offre, "
                           "ou à 0 en cas de faillite) ou importez ses cours (Patrimoine › Positions et transactions › "
                           "Instruments)." % (instr["nom"], ticker, hors_cote["date"], hors_cote["source"]))
    elif prix is None and l.get("dernier_prix"):
        # Aucune cotation publique (fonds non cote) : on montre le dernier prix
        # REELLEMENT paye, date et signale. Ce n'est pas une valeur de marche.
        prix, devise = l["dernier_prix"]["prix"], l["dernier_prix"]["devise"]
        prix_estime = l["dernier_prix"]["date"]
    change = (changes.get(devise) or {}) if devise else {}
    if not change.get("taux") and devise == "EUR":
        change = {"taux": 1.0}
    taux = change.get("taux")
    valeur = l["quantite"] * prix * taux if (prix is not None and taux) else None

    var_pct = q.get("variation_jour_pct")
    # Variation du JOUR : une place qui n'a pas encore coté aujourd'hui (avant
    # l'ouverture, le week-end) ne bouge pas ; la variation de sa dernière
    # séance appartient à la veille et n'est pas recomptée.
    var_derniere_seance = var_pct
    if q.get("seance_du_jour") is False and prix_estime is None:
        var_pct = 0.0
    elif q.get("prix_minuit") and prix:
        var_pct = (prix / q["prix_minuit"] - 1.0) * 100.0       # crypto : depuis minuit a Paris
    # En euros : change et operations du jour compris (le % ci-dessus reste celui du cours)
    jour = None
    if valeur is not None and isinstance(var_pct, (int, float)):
        jour = calcul_jour(l["quantite"], prix, taux, prix_de_minuit(q), change.get("taux_minuit") or taux, mouvements)

    genre = (q.get("type") or instr.get("type") or "").upper()
    cat = categorie(genre, q.get("nom") or instr["nom"])
    statut, per = statut_per(qf.get("per"), qf.get("bpa"))

    # Capitalisation : dans la devise de la cotation qui la fournit
    cap = qf.get("capitalisation")
    devise_cap = qf.get("devise")
    cap_eur = None
    if isinstance(cap, (int, float)) and cap > 0 and devise_cap:
        taux_cap = (changes.get(devise_cap) or {}).get("taux")
        if taux_cap is None and devise_cap != devise:
            taux_cap = marche.taux_change_detail(devise_cap, "EUR").get("taux")
        cap_eur = cap * taux_cap if taux_cap else None

    rdt = qf.get("rendement_dividende")
    if rdt is None:
        rdt = pf.get("rendement_dividende")

    # Marges (Yahoo, douze derniers mois) : marge de FCF = FCF / chiffre d'affaires
    ca, fcf = pf.get("chiffre_affaires"), pf.get("flux_tresorerie_libre")
    marge_fcf = fcf / ca * 100.0 if (isinstance(ca, (int, float)) and ca > 0
                                      and isinstance(fcf, (int, float))) else None
    # Yahoo renvoie 0,0 quand la marge manque (vu sur Uranium Energy, deficitaire) : absence, pas zero
    marge_nette = pf.get("marge_nette") * 100.0 if pf.get("marge_nette") else None

    pru = l.get("pru")
    pv_latente = (valeur - l["cout_total"]) if (valeur is not None and l.get("cout_total") is not None) else None

    if tf:
        source_fond = "Fondamentaux lus sur %s (la cotation %s n'est pas celle de la société)" % (tf, ticker)
    else:
        source_fond = None

    if l["anomalies"]:
        alertes.extend("%s / %s : %s" % (etat["compte"]["code"], ticker, a) for a in l["anomalies"])

    return {
        "compte": etat["compte"]["code"],
        "compte_id": etat["compte"]["id"],
        "instrument_id": instr["id"],
        "ticker": ticker,
        "ticker_fondamentaux": tf,
        "source_fondamentaux": source_fond,
        "nom": instr["nom"] or q.get("nom") or ticker,
        "isin": instr.get("isin"),
        "quantite": l["quantite"],
        "prix": prix,
        "devise": devise,
        "taux": taux,
        "taux_perime": change.get("perime", False),
        "prix_eur": prix * taux if (prix is not None and taux) else None,
        "valeur": valeur,
        "categorie": cat,
        "type": genre,
        "place": q.get("place") or instr.get("place"),
        "secteur": pf.get("secteur") if cat == "Actions en direct" else None,
        "industrie": pf.get("industrie") if cat == "Actions en direct" else None,
        "capitalisation_eur": cap_eur,
        "per": per,
        "per_statut": statut,
        "per_prevu": qf.get("per_prevu"),
        # Yahoo renvoie 0,0 quand il n'a pas de beta (ETF) : c'est une absence
        "beta": pf.get("beta_yahoo") if pf.get("beta_yahoo") else None,
        "marge_nette": marge_nette if cat == "Actions en direct" else None,
        "marge_fcf": marge_fcf if cat == "Actions en direct" else None,
        "volatilite_30j": None,   # completee plus bas pour les actions
        "variation_jour_pct": var_pct,
        "variation_jour_eur": jour["euros"] if jour else None,
        "variation_jour_change_eur": jour["change"] if jour else None,
        "base_jour": jour["base"] if jour else None,
        "seance_du_jour": q.get("seance_du_jour"),
        "variation_derniere_seance_pct": var_derniere_seance,
        "etat_marche": q.get("etat_marche"),          # REGULAR : place ouverte en ce moment
        "decalage_place": q.get("decalage_place"),
        "rendement_dividende": rdt * 100.0 if isinstance(rdt, (int, float)) else None,
        "dividendes_annuels": valeur * rdt if (valeur is not None and isinstance(rdt, (int, float))) else None,
        "pru": pru,
        "cout_total": l.get("cout_total"),
        "pv_latente": pv_latente,
        "pv_latente_pct": pv_latente / l["cout_total"] * 100.0 if (pv_latente is not None and l["cout_total"]) else None,
        "pv_realisee": l.get("pv_realisee"),
        "dividendes_encaisses": l.get("dividendes") if l.get("nb_transactions") else None,
        "heure_cotation": q.get("heure_cotation"),
        "differe_minutes": q.get("differe_minutes"),
        "cours_perime": bool(q.get("perime")),
        "horodatage_cache": q.get("horodatage_cache"),
        "source_cours": (q["cours_controle"] if q.get("cours_controle") in controle_cours.NOMS.values() else "Yahoo Finance") if q else (
            "Dernier cours connu du %s, %s (plus coté chez Yahoo)" % (prix_estime, hors_cote["source"]) if hors_cote else
            "Dernière transaction du %s (aucune cotation publique)" % prix_estime if prix_estime else None),
        "prix_estime": prix_estime,
        "a_une_note": ticker in avec_note,
        "nb_transactions": l.get("nb_transactions"),
        "transactions_ignorees": l.get("transactions_ignorees"),
    }


def poche_stock_picking(lignes, total):
    """Statistiques de la poche « actions en direct » (onglet Synthese de l'Excel)."""
    actions = [l for l in lignes if l["categorie"] == "Actions en direct"]
    valeur = sum(l["valeur"] for l in actions)
    if not actions or not valeur:
        return {"nombre": 0, "valeur": 0.0, "poids": 0.0}
    for l in actions:
        l["_poids_poche"] = l["valeur"] / valeur * 100.0
    pondere = [dict(l, poids=l["_poids_poche"]) for l in actions]
    caps = [l for l in pondere if l.get("capitalisation_eur")]
    premiere = max(actions, key=lambda l: l["valeur"])
    return {
        "nombre": len(actions),
        "valeur": valeur,
        "poids": valeur / total * 100.0 if total else None,
        "capitalisation_moyenne": moyenne_ponderee(pondere, "capitalisation_eur"),
        "capitalisation_mediane": mediane([l["capitalisation_eur"] for l in caps]),
        "per": per_harmonique(pondere),
        "beta": moyenne_ponderee(pondere, "beta"),
        "premiere_position": {"nom": premiere["nom"], "ticker": premiere["ticker"],
                              "poids_global": premiere["poids_global"]},
    }


# ===========================================================================
# 5. Performance d'un compte (modes transactions et mixte)
# ===========================================================================

def flux_externes(etat, valeur_initiale=None, fx_historique=None):
    """
    Flux du point de vue de l'investisseur, pour le XIRR et le TWR.

    * Compte avec depots/retraits saisis : seuls ces mouvements sont
      externes ; achats, ventes et dividendes restent dans le compte.
    * Sinon : chaque achat est un apport, chaque vente et chaque dividende
      un retrait (l'argent sort du perimetre suivi).
    La position initiale d'un compte mixte compte comme un apport de sa
    valeur de marche a la date de reference.
    Une transaction en devise sans taux fourni (releve de compte Revolut) est
    convertie au change historique du jour (`fx_historique`).
    """
    flux = []  # (date, montant apporte au portefeuille)
    debut = None
    if valeur_initiale:
        debut, montant = valeur_initiale
        flux.append((debut, montant))
    for t in etat["transactions"]:
        if debut and t["date"] <= debut:
            continue
        taux, _ = _taux(t, fx_historique)
        if taux is None:
            return None
        frais = (t.get("frais") or 0.0) + (t.get("taxe") or 0.0)
        if etat["especes_suivies"]:
            if t["type"] == "DEPOT":
                flux.append((t["date"], t["montant"] * taux))
            elif t["type"] == "RETRAIT":
                flux.append((t["date"], -t["montant"] * taux))
            elif t["type"] == "INTERETS":
                # Interets du compte especes (Trade Republic...) : rémunération de la
                # tresorerie, pas performance des placements -> traites comme un apport.
                flux.append((t["date"], (t["montant"] - frais) * taux))
        else:
            if t["type"] == "ACHAT":
                flux.append((t["date"], (t["quantite"] * t["prix"] + frais) * taux))
            elif t["type"] == "VENTE":
                flux.append((t["date"], -(t["quantite"] * t["prix"] - frais) * taux))
            elif t["type"] == "DIVIDENDE":
                flux.append((t["date"], -(t["montant"] - frais) * taux))
            elif t["type"] in ("FRAIS", "TAXE") and t["instrument_id"]:
                flux.append((t["date"], t["montant"] * taux))
    return flux


def performance_compte(etat, lignes_valorisees, fx_historique=_fx_historique_reseau, historique=None):
    """
    XIRR et TWR d'un compte. Le TWR demande la valeur du compte a chaque
    date de flux : elle est reconstituee avec les cours de cloture REELS
    (non ajustes) et les changes du jour. Si un cours manque, le TWR est
    declare non calculable plutot qu'approche.
    """
    historique = historique or (lambda t: marche.historique(t, marche.PROFONDEUR_QUOTIDIENNE, ajuste=False))
    lignes_valorisees = [l for l in lignes_valorisees if not l.get("est_especes")]
    valeur_actuelle = sum(l["valeur"] for l in lignes_valorisees)
    if etat["solde_especes"] is not None:
        valeur_actuelle += etat["solde_especes"]
    if any(l["valeur"] is None for l in lignes_valorisees):
        return {"disponible": False, "raison": "Une ligne n'a pas de cours : valeur actuelle inconnue."}

    instr = {l["instrument"]["id"]: l["instrument"] for l in etat["lignes"]}
    inits = [l["position_initiale"] for l in etat["lignes"] if l.get("position_initiale")]

    # Tous les historiques du compte d'un coup, en parallele (et non un par un au fil des dates)
    def lire(t):
        try:
            return historique(t)
        except Exception:
            return {}
    tickers = sorted({i["ticker"] for i in instr.values()})
    with ThreadPoolExecutor(max_workers=6) as pool:
        cache_hist = dict(zip(tickers, pool.map(lire, tickers)))

    def cours(iid, date):
        t = instr[iid]["ticker"]
        if t not in cache_hist:
            try:
                cache_hist[t] = historique(t)
            except Exception:
                cache_hist[t] = {}
        h = cache_hist[t]
        prix = _valeur_a_date(h, date)
        devise = h.get("devise") or instr[iid].get("devise") or "EUR"
        if prix is None:
            # Titre sans historique de cours (non cote) : dernier prix de transaction connu
            prix, devise = _dernier_prix_transaction(etat, iid, date)
        taux = 1.0 if devise == "EUR" else (fx_historique(devise, date) if fx_historique else None)
        if prix is None or taux is None:
            return None
        return prix * taux

    valeur_initiale = None
    if inits:
        date_d = max(p["date_reference"] for p in inits)
        v0 = 0.0
        for p in inits:
            c = cours(p["instrument_id"], date_d)
            if c is None:
                return {"disponible": False,
                        "raison": "Cours du %s introuvable pour %s : performance non calculable."
                                  % (date_d, instr[p["instrument_id"]]["ticker"])}
            v0 += p["quantite"] * c
        valeur_initiale = (date_d, v0)

    flux = flux_externes(etat, valeur_initiale, fx_historique)
    if flux is None:
        return {"disponible": False, "raison": "Taux de change manquant sur une transaction."}
    if not flux:
        return {"disponible": False, "raison": "Aucun flux."}

    aujourd_hui = _aujourdhui()
    taux_xirr = xirr([(d, -m) for d, m in flux] + [(aujourd_hui, valeur_actuelle)])

    # TWR : un dividende compte a son detachement (le XIRR, lui, garde la date de l'argent recu).
    # `sortants` : dividendes qui quittent le compte ce jour-la, compris dans la valeur d'avant flux.
    flux_t, sortants, detaches = [], {}, etat.get("dividendes_detaches") or []
    if etat["especes_suivies"]:
        flux_t = list(flux)
    else:
        debut_t = valeur_initiale[0] if valeur_initiale else None
        flux_t = flux_externes(dict(etat, transactions=[t for t in etat["transactions"] if t["type"] != "DIVIDENDE"]),
                               valeur_initiale, fx_historique)
        for t in etat["transactions"]:
            if t["type"] == "DIVIDENDE" and not (debut_t and t["date"] <= debut_t):
                d = t["detachement"]["date"] if t.get("detachement") else t["date"]
                net = (t["montant"] - (t.get("frais") or 0.0) - (t.get("taxe") or 0.0)) * _taux(t, fx_historique)[0]
                flux_t.append((d, -net))
                sortants[d] = sortants.get(d, 0.0) + net
        flux_t.sort(key=lambda x: x[0])
    en_attente = sum(d["montant"] for d in detaches if not d["paye_le"] and d["ouvert"])

    # Valeur du compte a chaque date de flux, avant le flux
    dates = sorted({d for d, _ in flux_t})
    points = []
    especes = 0.0
    for d in dates:
        v = 0.0
        for iid in instr:
            q = _quantite_avant(etat, iid, d, valeur_initiale)
            if abs(q) > 1e-12:
                c = cours(iid, d)
                if c is None:
                    points = None
                    break
                v += q * c
        if points is None:
            break
        if etat["especes_suivies"]:
            v += solde_especes([t for t in etat["transactions"] if t["date"] < d], None) or 0.0
            v += sum(x["montant"] for x in detaches if x["paye_le"] and x["date"] <= d <= x["paye_le"])
        points.append((d, v + sortants.get(d, 0.0), sum(m for dd, m in flux_t if dd == d)))
    taux_twr = None
    if points is not None:
        points.append((aujourd_hui, valeur_actuelle + en_attente, 0.0))
        taux_twr = twr(points)

    investi = sum(m for _, m in flux if m > 0)
    retire = -sum(m for _, m in flux if m < 0)
    # Annualiser quelques semaines d'historique donne des chiffres absurdes
    # (-0,9 % en une semaine devient -38 % « par an ») : sous un an, on
    # affiche le rendement de la periode, sans l'annualiser.
    jours = (_date(aujourd_hui) - _date(flux[0][0])).days
    annualise = jours >= 365
    if taux_xirr is not None and not annualise:
        taux_xirr = (1.0 + taux_xirr) ** (jours / 365.0) - 1.0
    return {
        "disponible": True,
        "depuis": flux[0][0],
        "jours": jours,
        "xirr_annualise": annualise,
        "xirr": taux_xirr * 100.0 if taux_xirr is not None else None,
        "twr": taux_twr * 100.0 if taux_twr is not None else None,
        "investi": investi,
        "retire": retire,
        "gain": valeur_actuelle + retire - investi,
        "note": ("Depuis la position initiale du %s, valorisée au cours de clôture de ce jour."
                 % valeur_initiale[0]) if valeur_initiale else None,
    }


def _dernier_prix_transaction(etat, iid, date):
    meilleur = (None, "EUR")
    for t in etat["transactions"]:
        if t["instrument_id"] == iid and t["type"] in ("ACHAT", "VENTE") and t["date"] <= date \
                and t.get("prix") is not None:
            meilleur = (t["prix"], t.get("devise") or "EUR")
    return meilleur


def _quantite_avant(etat, iid, date, valeur_initiale):
    """Quantite detenue a la cloture de la veille de `date`."""
    debut = valeur_initiale[0] if valeur_initiale else None
    q = 0.0
    for l in etat["lignes"]:
        if l["instrument"]["id"] == iid and l.get("position_initiale") and l["position_initiale"]["date_reference"] < date:
            q = l["position_initiale"]["quantite"]
    for t in etat["transactions"]:
        if t["instrument_id"] != iid or t["date"] >= date or (debut and t["date"] <= debut):
            continue
        if t["type"] == "ACHAT":
            q += t["quantite"]
        elif t["type"] == "VENTE":
            q -= t["quantite"]
    return q


# ===========================================================================
# 6. Reconciliation
# ===========================================================================

def reconciliation():
    """
    Compare, pour chaque quantite declaree, ce que les transactions seules
    permettent de reconstituer a la meme date. Chaque ecart est signale avec
    la position initiale corrective qui le comblerait. Rien n'est masque :
    meme un ecart minuscule apparait (seuil 1e-6 titre).
    """
    sortie = []
    declarees = base.lire("""SELECT d.*, i.ticker, i.nom AS nom_instrument, i.type AS genre_instrument, c.code AS compte
                             FROM quantites_declarees d JOIN instruments i ON i.id = d.instrument_id
                             JOIN comptes c ON c.id = d.compte_id ORDER BY c.ordre, i.nom, d.date""")
    divs = _divisions_des_lignes(declarees)
    for d in declarees:                      # meme unite que les transactions (divisions d'actions)
        d["quantite"] = d["quantite"] * facteur_division(divs.get(d["ticker"]), d["date"])
    trans = transactions()
    comptes_avec_transactions = {t["compte_id"] for t in trans}
    inits = {(p["compte_id"], p["instrument_id"]): p for p in positions_initiales()}

    for d in declarees:
        if d["compte_id"] not in comptes_avec_transactions:
            continue  # rien a comparer : compte en mode positions
        mouvements = [t for t in trans if t["compte_id"] == d["compte_id"]
                      and t["instrument_id"] == d["instrument_id"] and t["date"] <= d["date"]]
        q = 0.0
        for t in mouvements:
            if t["type"] == "ACHAT":
                q += t["quantite"]
            elif t["type"] == "VENTE":
                q -= t["quantite"]
        ecart = d["quantite"] - q
        # Veille de la premiere transaction du titre ; a defaut, du compte entier
        premiere = min((t["date"] for t in mouvements), default=None) or min(
            (t["date"] for t in trans if t["compte_id"] == d["compte_id"]), default=None)
        correction = None
        arrondi = abs(ecart) > 1e-9 and ecart_d_arrondi(d["quantite"], q)
        if abs(ecart) > 1e-9 and not arrondi:
            veille = (_date(premiere) - datetime.timedelta(days=1)).isoformat() if premiere else d["date"]
            # Enregistree telle quelle, puis exprimee a la lecture apres les divisions posterieures a `veille`
            correction = {"quantite": ecart / facteur_division(divs.get(d["ticker"]), veille), "date_reference": veille}
        sortie.append({
            "compte": d["compte"], "compte_id": d["compte_id"],
            "instrument_id": d["instrument_id"], "ticker": d["ticker"], "nom": d["nom_instrument"],
            "date": d["date"], "declaree": d["quantite"], "reconstituee": q,
            "ecart": ecart, "nb_transactions": len(mouvements),
            "statut": "ecart" if correction else ("arrondi" if arrondi else "ok"),
            "position_initiale": inits.get((d["compte_id"], d["instrument_id"])),
            "correction": correction,
        })

    # Titres presents dans les transactions mais jamais declares : soit
    # entierement vendus (rien a controler), soit detenus a l'insu des
    # declarations (a verifier).
    connus = {(d["compte_id"], d["instrument_id"]) for d in declarees}
    nets = {}
    for t in trans:
        cle = (t["compte_id"], t["instrument_id"])
        if t["instrument_id"] and cle not in connus and t["type"] in ("ACHAT", "VENTE"):
            e = nets.setdefault(cle, {"t": t, "q": 0.0, "n": 0})
            e["q"] += t["quantite"] if t["type"] == "ACHAT" else -t["quantite"]
            e["n"] += 1
    for (cid, iid), e in nets.items():
        t = e["t"]
        q = 0.0 if abs(e["q"]) < 1e-9 else e["q"]
        exclu = bool((instrument_par_ticker(t["ticker"]) or {}).get("exclu"))
        sortie.append({"compte": t["compte"], "compte_id": cid, "instrument_id": iid,
                       "ticker": t["ticker"], "nom": t["nom_instrument"], "date": None,
                       "declaree": None, "reconstituee": q, "ecart": None, "nb_transactions": e["n"],
                       "statut": "solde" if q == 0.0 else ("exclu" if exclu else "non_declare"),
                       "correction": None})
    return sortie


def reconstruire_compte(compte_id):
    """
    Fait reposer une enveloppe sur ses transactions.

    Pour chaque titre declare : si les transactions retrouvent la quantite
    (aux arrondis pres), la position initiale est supprimee ; sinon elle est
    remplacee par la position corrective (l'ecart, la veille de la premiere
    transaction). Les quantites declarees sont conservees pour les controles
    suivants. L'enveloppe passe ainsi en mode transactions, ou mixte s'il
    reste des corrections.
    """
    base.sauvegarde_auto("avant-reconstruction")
    lignes = [l for l in reconciliation() if l["compte_id"] == compte_id and l["date"]]
    # Pour chaque titre, la declaration la plus recente fait foi
    derniere = {}
    for l in lignes:
        if l["instrument_id"] not in derniere or l["date"] > derniere[l["instrument_id"]]["date"]:
            derniere[l["instrument_id"]] = l
    resume = {"supprimees": 0, "corrigees": 0}
    for iid, l in derniere.items():
        if l["correction"]:
            definir_position_initiale(compte_id, iid, l["correction"]["quantite"],
                                      l["correction"]["date_reference"], source="reconciliation")
            resume["corrigees"] += 1
        else:
            with base.ecriture() as c:
                c.execute("DELETE FROM positions_initiales WHERE compte_id = ? AND instrument_id = ?",
                          (compte_id, iid))
            resume["supprimees"] += 1
    return resume


def appliquer_correction(compte_id, instrument_id, quantite, date_reference):
    """Remplace la position initiale par la position corrective proposee."""
    definir_position_initiale(compte_id, instrument_id, quantite, date_reference,
                              source="reconciliation")


# ===========================================================================
# 7. Perimetres (pour la transparence)
# ===========================================================================

def lignes_perimetre(perimetre, tableau):
    """
    Lignes d'un perimetre, pretes pour `rapport.produire(mode="quantite")`.

    perimetre : "GLOBAL", "COMPTE:<code>" ou "LIGNE:<ticker>".
    Un meme titre detenu dans plusieurs comptes est regroupe : la
    transparence raisonne par titre, et ses poids sont ceux du jour
    (quantites x cours), ce qui respecte la regle des poids dates.
    """
    lignes = [l for l in tableau["lignes"] if l["valeur"] is not None and not l.get("est_especes")
              and l.get("type") != "NON_COTE"]
    p = (perimetre or "GLOBAL").upper()
    if p.startswith("COMPTE:"):
        lignes = [l for l in lignes if l["compte"] == p.split(":", 1)[1]]
    elif p.startswith("LIGNE:"):
        lignes = [l for l in lignes if l["ticker"] == p.split(":", 1)[1]]
    regroupe = {}
    for l in lignes:
        e = regroupe.setdefault(l["ticker"], {"ticker": l["ticker"], "valeur": 0.0,
                                              "quantite": 0.0, "comptes": []})
        e["valeur"] += l["valeur"]
        e["quantite"] += l["quantite"]
        if l["compte"] not in e["comptes"]:
            e["comptes"].append(l["compte"])
    return list(regroupe.values())


# ===========================================================================
# 8. Evolution du capital
# ===========================================================================

def baisse_reelle(dates, pct, eur):
    """
    Baisse REELLE depuis le plus haut (drawdown) d'un perimetre (capital ou
    enveloppe), a partir de ses variations du jour (variations_quotidiennes).

    * % : indice de performance (variations enchainees, TWR) rapporte a son plus
      haut atteint jusque-la. Un versement ou un retrait n'est ni une hausse ni
      une baisse.
    * euros : somme EXACTE des gains et pertes du jour depuis le jour du plus haut
      (versements exclus). C'est l'argent reellement perdu depuis ce sommet.
    Rien n'est extrapole : un jour sans variation connue est saute.
    Retourne la serie (%, alignee sur `dates`), la baisse actuelle et la pire.
    """
    serie = [None] * len(dates)
    niveau, sommet, i_sommet = None, None, None
    cumul = [0.0] * len(dates)              # gain cumule (EUR), versements exclus
    c = 0.0
    pire, en_cours = None, None
    for i, p in enumerate(pct):
        c += (eur[i] or 0.0) if p is not None else 0.0
        cumul[i] = c
        if p is None:
            continue
        niveau = (niveau if niveau is not None else 100.0) * (1.0 + p / 100.0)
        if sommet is None or niveau >= sommet:
            if en_cours is not None and en_cours["retour"] is None:
                en_cours["retour"] = dates[i]
            sommet, i_sommet, en_cours = niveau, i, None
            serie[i] = 0.0
            continue
        baisse = (niveau / sommet - 1.0) * 100.0
        serie[i] = baisse
        if en_cours is None:
            en_cours = {"pct": 0.0, "sommet": dates[i_sommet], "i_sommet": i_sommet, "creux": None,
                        "perte_eur": 0.0, "retour": None}
        if baisse < en_cours["pct"]:
            en_cours["pct"], en_cours["creux"] = baisse, dates[i]
            en_cours["perte_eur"] = cumul[i] - cumul[i_sommet]
        if pire is None or en_cours["pct"] < pire["pct"]:
            pire = en_cours
    if sommet is None:
        return None
    dernier = max(i for i, p in enumerate(pct) if p is not None)
    sortie_pire = None
    if pire is not None:
        sortie_pire = {k: pire[k] for k in ("pct", "sommet", "creux", "perte_eur", "retour")}
    return {
        "serie": serie,
        "actuelle_pct": serie[dernier] or 0.0,
        "actuelle_eur": cumul[dernier] - cumul[i_sommet],
        "sommet": dates[i_sommet],
        "au": dates[dernier],
        "pire": sortie_pire,
    }


def top_positions(valeur_titres, total, titres, garde, nombre=10):
    """
    Les `nombre` plus grosses positions d'aujourd'hui et leur part du capital (titres, hors
    especes) chaque jour, avec les quantites REELLEMENT detenues ce jour-la. Un meme titre
    detenu dans plusieurs enveloppes est additionne. Aux dates retenues pour l'affichage.
    """
    dernier = len(total) - 1
    while dernier > 0 and not total[dernier]:
        dernier -= 1
    classes = sorted((iid for iid in valeur_titres if valeur_titres[iid][dernier] > 1e-9),
                     key=lambda iid: -valeur_titres[iid][dernier])[:nombre]
    series = []
    for iid in classes:
        v = valeur_titres[iid]
        series.append({"ticker": titres[iid]["ticker"], "nom": titres[iid].get("nom") or titres[iid]["ticker"],
                       # pas encore (ou plus) detenue ce jour-la : vide, pas 0 %
                       "poids": [(v[j] / total[j] * 100.0) if total[j] and total[j] > 1e-9 and v[j] > 1e-9 else None
                                 for j in garde]})
    return {"series": series}


def periodes_decouvert(axe, especes_compte):
    """
    Controle de la courbe « Valeur et versements » : les especes reconstituees d'une
    enveloppe ne peuvent pas etre negatives (on n'achete pas avec de l'argent non verse).
    Chaque periode a decouvert revele un depot manquant ou date trop tard ; sur cette
    periode, la valeur (titres + especes) et les versements sont decales d'autant (le
    gain, difference des deux, reste juste). Retourne [{compte, debut, fin, minimum, date_minimum}].
    """
    sortie = []
    for code, serie in (especes_compte or {}).items():
        if not serie:
            continue
        courant = None
        for d, v in zip(axe, serie):
            if v is not None and v < -DECOUVERT_MIN:
                if courant is None:
                    courant = {"compte": code, "debut": d[:10], "fin": d[:10], "minimum": v, "date_minimum": d[:10]}
                courant["fin"] = d[:10]
                if v < courant["minimum"]:
                    courant["minimum"], courant["date_minimum"] = v, d[:10]
            elif courant is not None:
                sortie.append(courant)
                courant = None
        if courant is not None:
            sortie.append(courant)
    return sortie


def preuve_gain(tableau=None):
    """
    Preuve du gain affiche par « Valeur et versements », par deux calculs INDEPENDANTS :
      A. tresorerie : titres + especes reconstituees - versements nets (hors interets) ;
      B. ligne par ligne, sans especes ni versements : latent + realise + dividendes - frais isoles.
    Ils doivent coincider au centime si toutes les transactions sont saisies. S'y ajoutent
    les especes reconstituees de chaque enveloppe, a comparer au solde du courtier (seul
    controle externe : il prouve qu'aucune transaction ne manque).
    """
    tableau = tableau or tableau_de_bord(avec_performance=False)
    tr = tresorerie_enveloppes(tableau)
    rc = reconciliation_gain(tableau)
    par_code = {e["code"]: e for e in rc.get("enveloppes") or []}
    enveloppes = []
    for e in tr["enveloppes"]:
        r = par_code.get(e["code"]) or {}
        b = None
        if r and None not in (r.get("latent"), r.get("realise"), r.get("dividendes")):
            b = r["latent"] + r["realise"] + r["dividendes"] - (r.get("frais_isoles") or 0.0)
        a = e.get("gain_hors_interets")
        enveloppes.append({"code": e["code"], "methode_tresorerie": a, "methode_lignes": b,
                           "ecart": (a - b) if a is not None and b is not None else None,
                           "especes": e.get("especes"), "releve": (e.get("releve") or {}).get("montant"),
                           "ecart_releve": e.get("ecart_releve"), "calculable": e.get("calculable")})
    a = sum(x["methode_tresorerie"] for x in enveloppes if x["methode_tresorerie"] is not None)
    b = sum(x["methode_lignes"] for x in enveloppes if x["methode_lignes"] is not None)
    complet = all(x["methode_tresorerie"] is not None and x["methode_lignes"] is not None for x in enveloppes)
    return {"enveloppes": enveloppes, "methode_tresorerie": a if complet else None, "methode_lignes": b if complet else None,
            "ecart": (a - b) if complet else None, "interets": tr["total"].get("interets"), "date": tr.get("date")}


def periodes_stress_reelles(variations, indices_axe, valeur_titres, investi_titres, titres, nombre=5, seuil=-3.0):
    """
    Pires baisses de VOTRE capital reel (pas du portefeuille d'aujourd'hui rejoue sur le
    passe) : episodes du plus haut au creux de l'indice de performance (variations du
    jour enchainees, versements sans effet), au moins `seuil` %, les `nombre` plus
    profonds. Pour chacun :
      * capital : baisse en % et euros reellement perdus (somme des gains du jour) ;
      * chaque enveloppe : sa variation reelle sur la meme fenetre, % et euros ;
      * principales pertes : les titres REELLEMENT detenus a ce moment qui ont le plus
        perdu en euros = variation de valeur - argent ajoute pendant la fenetre
        (achats - ventes - dividendes). Un titre achete apres le creux n'y figure pas.
    """
    dates, pct, eur = variations["dates"], variations["capital"]["pct"], variations["capital"]["eur"]
    episodes, niveau, sommet, i_sommet, courant = [], None, None, None, None
    for i, p in enumerate(pct):
        if p is None:
            continue
        niveau = (niveau if niveau is not None else 100.0) * (1.0 + p / 100.0)
        if sommet is None or niveau >= sommet:
            if courant:
                courant["retour"] = i
                episodes.append(courant)
                courant = None
            sommet, i_sommet = niveau, i
            continue
        baisse = (niveau / sommet - 1.0) * 100.0
        if courant is None:
            courant = {"sommet": i_sommet, "creux": i, "pct": baisse, "retour": None}
        elif baisse < courant["pct"]:
            courant["creux"], courant["pct"] = i, baisse
    if courant:
        episodes.append(courant)
    episodes = sorted((x for x in episodes if x["pct"] <= seuil), key=lambda x: x["pct"])[:nombre]

    def enchaine(serie_pct, serie_eur, a, b):
        f, somme, vu = 1.0, 0.0, False
        for j in range(a + 1, b + 1):
            if serie_pct[j] is not None:
                f *= 1.0 + serie_pct[j] / 100.0
                somme += serie_eur[j] or 0.0
                vu = True
        return ((f - 1.0) * 100.0, somme) if vu else (None, None)

    sortie = []
    for x in episodes:
        a, b = x["sommet"], x["creux"]
        _, perte = enchaine(pct, eur, a, b)
        comptes = {}
        for c, v in variations["comptes"].items():
            cp, ce = enchaine(v["pct"], v["eur"], a, b)
            comptes[c] = {"pct": cp, "eur": ce}
        ja, jb = indices_axe[a], indices_axe[b]
        pertes = []
        for iid, vals in valeur_titres.items():
            if not vals[ja] and not vals[jb]:
                continue
            ajoute = investi_titres[iid][jb] - investi_titres[iid][ja]
            resultat = (vals[jb] - vals[ja]) - ajoute
            expose = vals[ja] + max(ajoute, 0.0)        # argent reellement expose pendant la baisse
            pertes.append({"ticker": titres[iid]["ticker"], "nom": titres[iid].get("nom") or titres[iid]["ticker"],
                           "eur": resultat, "pct": resultat / expose * 100.0 if expose > 1e-9 else None,
                           "achete_pendant": vals[ja] < 1e-9})
        pertes.sort(key=lambda r: r["eur"])
        sortie.append({
            "sommet": dates[a], "creux": dates[b], "retour": dates[x["retour"]] if x["retour"] is not None else None,
            "pct": x["pct"], "eur": perte, "comptes": comptes,
            "jours_baisse": (_date(dates[b]) - _date(dates[a])).days,
            "jours_retour": (_date(dates[x["retour"]]) - _date(dates[b])).days if x["retour"] is not None else None,
            "principales_pertes": [r for r in pertes if r["eur"] < -0.005][:3],
        })
    return sortie


def mouvements_quotidiens(variations, positions, titres):
    """
    Ajoute a chaque perimetre de variations_quotidiennes() le mouvement moyen des titres de
    chaque jour (voir mouvement_moyen) : "mouvement", "hausses", "baisses".

    `titres` : {enveloppe: (valeurs, investis)}, chacun {titre: [par jour de l'axe]} ; gain d'un
    titre = variation de valeur - argent net investi dans la journee (frais et dividendes compris).
    `positions` : place de chaque jour garde sur l'axe complet. Jour sans variation connue : None.
    """
    def gains(codes, i):
        g = {}
        for c in codes:
            valeurs, investis = titres[c]
            for iid, v in valeurs.items():
                x = investis[iid]
                d = (v[i] - x[i]) - ((v[i - 1] - x[i - 1]) if i else 0.0)
                if d:
                    g[iid] = g.get(iid, 0.0) + d
        return g.values()

    for serie, codes in [(variations["capital"], list(titres))] + [
            (variations["comptes"][c], [c]) for c in variations["comptes"] if c in titres]:
        jours = []
        for k, i in enumerate(positions):
            pct, eur, base = serie["pct"][k], serie["eur"][k], serie["base"][k]
            jours.append(None if pct is None or eur is None else mouvement_moyen(gains(codes, i), base))
        serie["mouvement"] = [j and j["mouvement_pct"] for j in jours]
        serie["hausses"] = [j and j["hausses"] for j in jours]
        serie["baisses"] = [j and j["baisses"] for j in jours]
    for serie in [variations["capital"]] + list(variations["comptes"].values()):
        serie.pop("base", None)
    return variations


def variations_quotidiennes(axe, total, apports, par_compte, apports_compte):
    """
    Variation de CHAQUE jour, pour le capital et chaque enveloppe, sur la serie
    complete (jamais echantillonnee) :

        gain du jour (EUR) = V(t) - V(t-1) - F(t)      F(t) = apports(t) - apports(t-1)
        variation (%)      = gain du jour / V(t-1)

    Meme convention que indice_performance() : un versement ou un achat paye
    par un apport ne compte pas comme une hausse ; le premier jour d'une
    enveloppe compare le soir a l'argent apporte. La somme des enveloppes
    redonne donc le capital, au centime, chaque jour.
    Seuls les jours ou au moins une enveloppe a une valeur sont gardes.
    """
    def serie(valeurs, flux):
        pct, eur, bases = [], [], []
        ouverte = False                      # une valeur a deja ete connue
        for i in range(len(axe)):
            v, v0 = valeurs[i], (valeurs[i - 1] if i else None)
            apport = flux[i] - (flux[i - 1] if i else 0.0)
            # Apres un TROU (cours inconnu la veille), un achat n'ouvre pas l'enveloppe : le gain
            # du jour est inconnu. Le compter contre le seul achat donnait des +400 %.
            premier, ouverte = v is not None and not ouverte, ouverte or v is not None
            if premier and v0 is None and apport > 1e-9:
                # Premier jour de l'enveloppe : resultat du soir contre l'argent
                # apporte (comme indice_performance) ; les sommes tombent juste
                eur.append(v - apport)
                pct.append((v - apport) / apport * 100.0)
                bases.append(apport)
                continue
            if v is None or v0 is None or v0 <= 1e-9:
                pct.append(None)
                eur.append(None)
                bases.append(None)
                continue
            g = v - v0 - apport
            eur.append(g)
            pct.append(g / v0 * 100.0)
            bases.append(v0)
        return {"pct": pct, "eur": eur, "base": bases}
    capital = serie(total, apports)
    comptes = {c: serie(par_compte[c], apports_compte[c]) for c in par_compte}
    garde = [i for i in range(len(axe)) if total[i] is not None]
    return {
        "dates": [axe[i] for i in garde],
        "capital": {k: [v[i] for i in garde] for k, v in capital.items()},
        "comptes": {c: {k: [v[i] for i in garde] for k, v in d.items()} for c, d in comptes.items()},
        "note": "Gain du jour = valeur du soir − valeur de la veille − versements nets du jour ; "
                "variation = gain du jour / valeur de la veille. Cours de clôture réels (Yahoo), "
                "le dernier jour au cours du moment.",
    }


def indice_performance(total, apports):
    """
    Performance PURE du capital, base 100 : rendement pondere dans le temps
    (meme convention que twr()), chaine jour par jour sur la serie complete.

        r(t) = (V(t) - F(t)) / V(t-1) - 1,   F(t) = apports(t) - apports(t-1)

    V(t) inclut l'argent apporte le jour t : on le retire avant de mesurer la
    variation du jour. Les apports et retraits n'ont donc aucun effet sur la
    courbe. None tant que le capital n'a pas de valeur.

    La base 100 est la veille du premier jour (rien d'investi) : le premier
    jour compte comme les autres, r = V / apport - 1. Sans cela, un achat a
    200 EUR valorise 196 EUR le soir disparaissait de la performance.
    """
    indice, niveau, precedent, i_prec = [], None, None, None
    for i, v in enumerate(total):
        if v is None:
            indice.append(None if niveau is None else niveau)
            continue
        if niveau is None:
            premier_apport = apports[i] - (apports[i - 1] if i > 0 else 0.0)
            niveau = 100.0 * v / premier_apport if premier_apport > 1e-9 else 100.0
        elif precedent and precedent > 1e-9:
            # Flux depuis le dernier jour de valeur CONNUE (un trou peut couvrir un apport)
            flux = apports[i] - apports[i_prec]
            niveau *= (v - flux) / precedent
        precedent, i_prec = v, i
        indice.append(niveau)
    return indice


# Volatilite ANNUELLE glissante du capital : 12 mois calendaires, 150 rendements au moins
FENETRES_VOLATILITE = {"1A": (365, 150)}

# Indices de reference pour la courbe base 100 : des ETF CAPITALISANTS cotes en
# euros (cours ajustes : dividendes reinvestis, frais de l'ETF deduits), pour
# comparer a armes egales avec un portefeuille en euros qui encaisse ses
# dividendes. Un indice de prix (^GSPC...) ignore les dividendes. Cotations
# verifiees le 02/11/2026 (EUR, ETF, 10 ans de clotures quotidiennes).
REFERENCES = (
    ("IWDA.AS", "MSCI World"),
    ("IUSQ.DE", "MSCI ACWI (monde + émergents)"),
    ("SXR8.DE", "S&P 500"),
    ("SXRV.DE", "Nasdaq-100"),
    ("CSX5.AS", "Euro Stoxx 50"),
    ("CACC.PA", "CAC 40 (depuis déc. 2018)"),
)


def serie_reference(ticker):
    """Clotures ajustees d'un ETF de reference (liste REFERENCES seulement)."""
    libelles = dict(REFERENCES)
    if ticker not in libelles:
        raise base.ErreurBase("Indice de référence inconnu : %s" % ticker)
    h = marche.historique(ticker, marche.PROFONDEUR_QUOTIDIENNE, ajuste=True)
    return {"ticker": ticker, "libelle": libelles[ticker], "dates": h.get("dates") or [], "prix": h.get("prix") or [],
            "devise": h.get("devise"),
            "source": "Yahoo Finance, clôtures ajustées (dividendes réinvestis) de l'ETF %s" % ticker}


def baisses_depuis_sommet(dates, indice):
    """
    Baisse du capital depuis son plus haut (%), jour par jour, sur l'indice de
    performance (TWR : un retrait ou un apport n'est pas une baisse), et la
    pire baisse : sommet, creux, retour au sommet (None si pas encore).
    """
    serie, sommet, j_sommet = [None] * len(dates), None, None
    pire = {"valeur": 0.0, "sommet": None, "creux": None, "retour": None}
    en_cours = None
    for j, v in enumerate(indice):
        if not v:
            continue
        if sommet is None or v >= sommet:
            if en_cours and en_cours["valeur"] < 0 and en_cours["retour"] is None:
                en_cours["retour"] = dates[j]
            sommet, j_sommet, en_cours = v, j, None
            serie[j] = 0.0
            continue
        baisse = (v / sommet - 1.0) * 100.0
        serie[j] = baisse
        if en_cours is None:
            en_cours = {"valeur": 0.0, "sommet": dates[j_sommet], "creux": None, "retour": None}
        if baisse < en_cours["valeur"]:
            en_cours["valeur"], en_cours["creux"] = baisse, dates[j]
        if en_cours["valeur"] < pire["valeur"]:
            pire = en_cours
    return serie, (pire if pire["creux"] else None)


def volatilite_glissante(dates, indice, jours, obs_min, effectifs=None):
    """
    Volatilite annualisee REALISEE du capital (positions reellement detenues
    chaque jour), en %, sur une fenetre glissante de `jours` jours calendaires.

    Rendements quotidiens de l'indice de performance (TWR : apports et retraits
    sans effet) ; ecart-type (n - 1) x racine du nombre de rendements par an
    observe dans la fenetre (n x 365 / jours). Le capital peut contenir de la
    crypto (cotee 7 j/7) : on annualise par le rythme reellement observe, pas
    par 252. None tant que la fenetre deborde avant le debut de l'historique ou
    compte moins de `obs_min` rendements.
    """
    from collections import deque
    ordinal = [datetime.date.fromisoformat(d).toordinal() for d in dates]
    sortie = [None] * len(dates)
    debut = next((j for j, v in enumerate(indice) if v), None)
    if debut is None:
        return sortie
    fenetre, s, s2 = deque(), 0.0, 0.0
    for j in range(len(dates)):
        a, b = (indice[j - 1], indice[j]) if j else (None, None)
        if a and b and a > 0:
            r = b / a - 1.0
            fenetre.append((ordinal[j], r))
            s, s2 = s + r, s2 + r * r
        while fenetre and fenetre[0][0] <= ordinal[j] - jours:
            _, r = fenetre.popleft()
            s, s2 = s - r, s2 - r * r
        n = len(fenetre)
        if ordinal[j] - jours < ordinal[debut] or n < max(obs_min, 2):
            continue
        variance = max((s2 - s * s / n) / (n - 1), 0.0)
        sortie[j] = math.sqrt(variance * n * 365.0 / jours) * 100.0
        if effectifs is not None:
            effectifs[j] = n
    return sortie


# Intervalle de confiance a 95 % d'une volatilite estimee sur n rendements :
# erreur relative de l'ecart-type ~ 1 / racine(2 (n - 1)) pour des rendements
# normaux. Les rendements reels ont des queues plus epaisses : c'est une borne
# basse de l'incertitude, a lire comme un ordre de grandeur.
Z_95 = 1.96


def marge_relative(n):
    return Z_95 / math.sqrt(2.0 * (n - 1)) if n and n > 1 else None


def _rendements_quotidiens(dates, indice):
    """[(date, ordinal, rendement)] de l'indice de performance, jours consecutifs connus."""
    sortie = []
    for j in range(1, len(dates)):
        a, b = indice[j - 1], indice[j]
        if a and b and a > 0:
            sortie.append((dates[j], datetime.date.fromisoformat(dates[j]).toordinal(), b / a - 1.0))
    return sortie


def rendements_par_an(rendements):
    """Rythme observe (la crypto cote 7 j/7, les actions 5) ; None sur moins d'un mois."""
    if len(rendements) < 2:
        return None
    jours = rendements[-1][1] - rendements[0][1]
    return len(rendements) * 365.0 / jours if jours >= 28 else None


LAMBDA_EWMA = 0.94          # RiskMetrics (J.P. Morgan, 1996), donnees quotidiennes
AMORCE_EWMA = 40            # rendements avant le premier point affiche


def volatilite_ewma(dates, indice, lam=LAMBDA_EWMA, amorce=AMORCE_EWMA):
    """
    Volatilite REACTIVE : moyenne exponentielle des rendements au carre,
    variance(t) = lam x variance(t-1) + (1 - lam) x r(t)^2, annualisee au rythme
    observe. Le rendement du jour pese 6 %, celui d'il y a un mois ~1,7 % :
    un choc se voit tout de suite, puis s'estompe. Amorcee sur la moyenne des
    `amorce` premiers rendements au carre (rien n'est affiche avant).
    Taille d'echantillon equivalente : (1 + lam) / (1 - lam) ~ 32 rendements.
    """
    sortie = [None] * len(dates)
    R = _rendements_quotidiens(dates, indice)
    par_an = rendements_par_an(R)
    if par_an is None or len(R) <= amorce:
        return sortie, None
    position = {d: j for j, d in enumerate(dates)}
    variance = sum(r * r for _, _, r in R[:amorce]) / amorce
    for d, _, r in R[amorce:]:
        variance = lam * variance + (1.0 - lam) * r * r
        sortie[position[d]] = math.sqrt(variance * par_an) * 100.0
    return sortie, (1.0 + lam) / (1.0 - lam)


def volatilite_mensuelle(dates, indice, minimum=10):
    """
    Volatilite REALISEE de chaque mois civil (ecart-type n - 1 des rendements du
    mois, annualise au rythme observe sur tout l'historique), avec son
    intervalle de confiance a 95 %. Un mois de moins de `minimum` rendements
    n'est pas estime ; le mois en cours est marque comme tel.
    """
    R = _rendements_quotidiens(dates, indice)
    par_an = rendements_par_an(R)
    if par_an is None:
        return []
    mois = {}
    for d, _, r in R:
        mois.setdefault(d[:7], []).append(r)
    en_cours = dates[-1][:7] if dates else None
    sortie = []
    for m in sorted(mois):
        rs = mois[m]
        n = len(rs)
        if n < minimum:
            continue
        moyenne = sum(rs) / n
        sigma = math.sqrt(sum((r - moyenne) ** 2 for r in rs) / (n - 1) * par_an) * 100.0
        marge = marge_relative(n)
        sortie.append({"mois": m, "volatilite": sigma, "rendements": n, "bas": sigma * (1 - marge),
                       "haut": sigma * (1 + marge), "en_cours": m == en_cours})
    return sortie


JOURS_INTRAJOUR = 31          # fenetre de la courbe a plusieurs points par jour (periode « 1 mois »)

# Courbes a plusieurs points par jour, par periode : instants UTC, plage et barres de Yahoo.
FINESSES = {
    "1M": {"instants": None, "plage": "1mo", "intervalle": "60m", "jours": JOURS_INTRAJOUR,
           "texte": "valeur à 3 instants par jour (%s, heure de Paris en hiver), cours horaires de Yahoo "
                    "(dernière barre d'une heure terminée à l'instant)"},
    "1S": {"instants": None, "plage": "1mo", "intervalle": "60m", "jours": 7, "pas": 120,
           "texte": "valeur toutes les 2 heures, cours horaires de Yahoo (dernière barre d'une heure terminée)"},
    "1J": {"instants": None, "plage": "5d", "intervalle": "5m", "jours": None, "pas": 10,
           "texte": "valeur toutes les 10 minutes, cours de Yahoo par barres de 5 minutes (dernière barre "
                    "terminée à l'instant)"},
}


def _instants_finesse(f):
    return marche.instants_tous_les(f["pas"]) if f.get("pas") else marche.INSTANTS_INTRAJOUR


def debut_derniere_seance(maintenant=None):
    """Courbe « 1 jour » : la derniere journee de semaine dont 7 h UTC (ouverture europeenne,
    8 h a Paris en hiver) est passee, de 0 h a 24 h UTC. Le samedi, le dimanche et le lundi
    avant 7 h : le vendredi (les variations du week-end, crypto, sont dans la courbe « 1S »)."""
    t = datetime.datetime.fromtimestamp(maintenant if maintenant is not None else time.time(), datetime.timezone.utc)
    jour = t.date() if t.hour >= 7 else t.date() - datetime.timedelta(days=1)
    while jour.weekday() >= 5:
        jour -= datetime.timedelta(days=1)
    return jour.isoformat()


def _epoch(instant):
    return calendar.timegm(time.strptime(instant, "%Y-%m-%dT%H:%MZ"))


def bornes_jour_paris(jour):
    """(minuit, minuit suivant) de cette date a Paris, en instants UTC « aaaa-mm-jjTHH:MMZ »."""
    midi = calendar.timegm(time.strptime(jour, "%Y-%m-%d")) + 12 * 3600
    ecrire = lambda t: time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(t))
    return ecrire(marche.minuit_paris(midi)), ecrire(marche.minuit_paris(midi + 86400))


def change_du_soir(h):
    """
    Serie de change quotidienne Yahoo (« USDEUR=X ») recalee sur le SOIR.

    Constate le 12/11/2026 en comparant aux barres d'une heure : la « cloture »
    datee du jour J est le cours de minuit (Londres) AU DEBUT de J, pas celui du
    soir. Pour valoriser a la cloture de J, le bon taux est donc celui date du
    jour de cotation suivant. Le dernier point (jour en cours) garde le sien.
    """
    dates, prix = h.get("dates") or [], h.get("prix") or []
    if len(dates) < 2:
        return h
    return dict(h, dates=list(dates), prix=list(prix[1:]) + [prix[-1]])


def serie_en_euros(h, lire=None):
    """
    Serie de cours convertie en euros AU CHANGE DE CHAQUE JOUR (jamais le change du jour
    applique a tout l'historique) : pour un investisseur en euros, le risque d'une action
    americaine comprend celui du dollar. Change du soir (change_du_soir), dernier taux connu
    a chaque date. Change introuvable : la serie est rendue telle quelle, avec
    « change_manquant » (le calcul le signale au lieu de l'inventer).
    """
    devise = (h or {}).get("devise") or "EUR"
    if devise == "EUR" or not h.get("dates"):
        return h
    facteur = 0.01 if devise == "GBp" else 1.0
    devise = "GBP" if devise == "GBp" else devise
    try:
        fx = change_du_soir((lire or (lambda t: marche.historique(t, "5y", ajuste=False)))("%sEUR=X" % devise))
    except Exception:
        fx = {}
    dates_fx, taux = fx.get("dates") or [], fx.get("prix") or []
    if not dates_fx:
        return dict(h, change_manquant=devise)
    prix = []
    for d, p in zip(h["dates"], h["prix"]):
        i = bisect.bisect_right(dates_fx, d[:10] + "\uffff") - 1
        prix.append(p * taux[i] * facteur if (p is not None and i >= 0 and taux[i]) else None)
    return dict(h, prix=prix, devise="EUR", devise_origine=devise)


def _fusion_intrajour(jour, ticker, debut, intrajour=None):
    """
    Serie quotidienne avant `debut`, points intra-journaliers ensuite (marche.historique_intrajour).
    Sans cours horaires (titre peu cote, source muette) : la cloture du jour, placee a
    l'instant de la cloture americaine du jour (jamais avant qu'elle soit connue).
    """
    jour = jour or {}
    try:
        intra = (intrajour or marche.historique_intrajour)(ticker)
    except Exception:
        intra = None
    dates, prix = [], []
    for d, p in zip(jour.get("dates") or [], jour.get("prix") or []):
        if d < debut:
            dates.append(d)
            prix.append(p)
    if intra and intra.get("dates"):
        for d, p in zip(intra["dates"], intra["prix"]):
            if d >= debut:
                dates.append(d)
                prix.append(p)
    else:
        dernier = marche.INSTANTS_INTRAJOUR[-1]
        for d, p in zip(jour.get("dates") or [], jour.get("prix") or []):
            if d >= debut:
                dates.append(d + "T" + dernier + "Z")
                prix.append(p)
    return {"dates": dates, "prix": prix, "devise": jour.get("devise") or (intra or {}).get("devise")}


NOTE_VERSEMENTS = ("Versements : dépôts moins retraits réellement saisis (un transfert interne entre "
                   "enveloppes s'annule dans le total), moins le coût net des titres exclus (private equity). "
                   "Valeur : titres + espèces non investies reconstituées à partir de toutes les transactions. "
                   "Vendre un titre pour en acheter un autre n'est donc pas un versement. Une enveloppe sans "
                   "dépôt saisi garde l'ancienne règle (achats moins ventes et dividendes).")


def _tresorerie_jour(e, axe, depart, exclus_ids, taux_transaction, cle_mouvement=None):
    """
    Pour la vue « Valeur et apports » : (versements cumules, especes) de l'enveloppe
    a chaque date de l'axe, a partir de TOUTES ses transactions (depots, retraits,
    interets, achats, ventes, dividendes, frais, titres exclus compris). Memes regles
    que tresorerie_enveloppes : versements = depots - retraits - cout net des titres
    exclus ; especes = solde de tous les mouvements d'argent.
    None si l'enveloppe n'a aucun depot saisi, a des positions declarees sans
    transactions (l'argent qui les a payees est inconnu), ou finit a decouvert
    (un versement manque) : l'ancienne regle des apports s'applique alors.
    """
    if any(l.get("position_initiale") for l in e["lignes"]):
        return None
    cle = cle_mouvement or (lambda t: t["date"])
    mouv = sorted(transactions(e["compte"]["id"]), key=lambda t: (cle(t), t["id"]))
    if not any(t["type"] == "DEPOT" for t in mouv):
        return None
    vers, esp = [None] * len(axe), [None] * len(axe)
    engage, cash, k = 0.0, 0.0, 0
    for i, d in enumerate(axe):
        while k < len(mouv) and cle(mouv[k]) <= d:
            t = mouv[k]
            k += 1
            tx = taux_transaction(t)
            frais = (t.get("frais") or 0.0) + (t.get("taxe") or 0.0)
            genre = t["type"]
            if genre == "DEPOT":
                engage += (t["montant"] - frais) * tx
                cash += (t["montant"] - frais) * tx
            elif genre == "RETRAIT":
                engage -= (t["montant"] + frais) * tx
                cash -= (t["montant"] + frais) * tx
            elif genre == "ACHAT":
                cash -= (t["quantite"] * t["prix"] + frais) * tx
            elif genre == "VENTE":
                cash += (t["quantite"] * t["prix"] - frais) * tx
            elif genre in ("DIVIDENDE", "INTERETS"):
                cash += (t["montant"] - frais) * tx
            elif genre in ("FRAIS", "TAXE"):
                cash -= t["montant"] * tx
            if t.get("instrument_id") in exclus_ids:
                if genre == "ACHAT":
                    engage -= (t["quantite"] * t["prix"] + frais) * tx
                elif genre == "VENTE":
                    engage += (t["quantite"] * t["prix"] - frais) * tx
                elif genre == "DIVIDENDE":
                    engage += (t["montant"] - frais) * tx
        if d >= depart:
            vers[i], esp[i] = engage, cash
    if cash < -DECOUVERT_MIN:
        return None
    return vers, esp


# ---------------------------------------------------------------------------
# Recalage des cours historiques sur les prix d'execution
# ---------------------------------------------------------------------------
# Deuxieme garde-fou, apres les divisions publiees : Yahoo corrige parfois ses cours passes
# d'operations qu'il ne publie pas (Atos, restructuration de 2024 : cours du 18/06/2024
# affiche 83,80 alors que 1,1305 EUR ont ete payes, soit 11 305 dans l'unite d'apres le
# regroupement 1:10000). Le prix reellement paye est la seule verite : pour chaque achat ou
# vente, k = cloture Yahoo du jour (en EUR) / prix d'execution (en EUR). Normalement k ~ 1
# (ecart de seance). Si, sur une periode de detention, tous les k s'accordent loin de 1, la
# serie Yahoo est dans une autre unite sur cette periode : ses cours y sont divises par k.
# Le saut de la serie qui marque le changement d'unite est cherche entre deux regimes ; s'il
# est introuvable, c'est signale. Rien n'est estime : le facteur vient des executions.

ECART_SEANCE = math.log(1.25)       # ecart toleré entre execution et cloture du jour
ECART_SAUT = math.log(1.5)          # tolerance sur le saut cherche (seances agitees comprises)


def recalages_cours(serie, operations, change, aujourd_hui):
    """
    `serie` : {"dates", "prix"} de Yahoo (devise du titre) ; `operations` : [{"date", "quantite"
    (signee : + achat, - vente), "prix_eur"}] triees ; `change(date)` : EUR pour une unite de la
    devise de la serie (None si inconnu). Renvoie (segments, avertissements) : segments =
    [(debut, fin_exclue, facteur)] a appliquer aux cours (facteur = 1/k).
    """
    dates, prix = serie.get("dates") or [], serie.get("prix") or []
    if len(dates) < 2 or not operations:
        return [], []

    def cloture(jour):
        i = bisect.bisect_right(dates, jour + "\uffff") - 1     # derniere valeur du jour (instants compris)
        if i < 0 or (datetime.date.fromisoformat(jour) - datetime.date.fromisoformat(dates[i][:10])).days > 5:
            return None
        return prix[i]

    # Periodes de detention (quantite cumulee revenue a zero = periode close)
    periodes, courante, q = [], [], 0.0
    for o in operations:
        courante.append(o)
        q += o["quantite"]
        if q <= 1e-9 * max(1.0, max(abs(x["quantite"]) for x in courante)):
            periodes.append((courante, True))
            courante, q = [], 0.0
    if courante:
        periodes.append((courante, False))

    def saut(debut, fin, cible):
        """Seance de (debut, fin] dont la variation est la plus proche de `cible` (log), ou None."""
        meilleur = None
        for i in range(1, len(dates)):
            if dates[i][:10] <= debut or dates[i][:10] > fin or not prix[i - 1] or prix[i - 1] <= 0 or not prix[i]:
                continue
            r = math.log(prix[i] / prix[i - 1])
            if meilleur is None or abs(r - cible) < abs(meilleur[1] - cible):
                meilleur = (dates[i][:10], r)
        return meilleur[0] if meilleur and abs(meilleur[1] - cible) < ECART_SAUT else None

    segments, avertissements = [], []
    for ops, close in periodes:
        mesures = []
        for o in ops:
            jour = o["date"][:10]
            c, fx = cloture(jour), change(jour)
            if c and fx and o.get("prix_eur") and o["prix_eur"] > 0:
                mesures.append((jour, math.log(c * fx / o["prix_eur"])))
        if not mesures:
            continue
        # Regimes : executions consecutives qui s'accordent entre elles
        regimes = [[mesures[0]]]
        for m in mesures[1:]:
            moyenne = sum(x[1] for x in regimes[-1]) / len(regimes[-1])
            if abs(m[1] - moyenne) <= ECART_SEANCE:
                regimes[-1].append(m)
            else:
                regimes.append([m])
        logk = [sum(x[1] for x in r) / len(r) for r in regimes]
        if all(abs(l) <= ECART_SEANCE for l in logk):
            continue
        debut = ops[0]["date"][:10]
        fin_periode = (datetime.date.fromisoformat(ops[-1]["date"][:10]) + datetime.timedelta(days=1)).isoformat() \
            if close else None
        for i, r in enumerate(regimes):
            if i + 1 < len(regimes):
                suivant, cible = regimes[i + 1][0][0], logk[i + 1] - logk[i]
                fin = saut(r[-1][0], suivant, cible)
                if not fin:
                    fin = suivant
                    avertissements.append("cours de Yahoo changés d'unité entre le %s et le %s sans saut repérable : "
                                          "variation de cette période peu fiable" % (r[-1][0], suivant))
            elif fin_periode:
                fin = fin_periode
            else:
                # Position encore detenue : la serie doit revenir a l'unite reelle (k = 1) avant aujourd'hui
                # Sans ce retour : rien n'est recale (la valeur du jour doit rester celle du cours actuel),
                # l'ecart est signale (prix saisi dans une autre devise ou unite ?).
                fin = saut(r[-1][0], aujourd_hui, -logk[i]) if abs(logk[i]) > ECART_SEANCE else None
                if abs(logk[i]) > ECART_SEANCE and not fin:
                    avertissements.append("prix d'exécution depuis le %s éloignés des cours Yahoo (rapport %s) : "
                                          "prix saisi dans une autre devise ou unité ? Courbe non recalée" % (
                                              regimes[i][0][0], ("%.3g" % math.exp(logk[i])).replace(".", ",")))
            if abs(logk[i]) > ECART_SEANCE and fin:
                segments.append((debut, fin, math.exp(-logk[i])))
            debut = fin or debut
    return segments, avertissements


def historique_capital(fx_historique=_fx_historique_reseau, historique=None, points_max=900, intrajour=False,
                       historique_intrajour=None, dividendes=None):
    """
    Valeur quotidienne de chaque enveloppe, reconstituee a partir des
    positions et transactions : quantites detenues a la cloture x cours de
    cloture REELS (non ajustes) x change du jour, plus le solde especes.

    On ne trace rien avant la premiere donnee connue d'une enveloppe : une
    enveloppe en mode positions n'a d'histoire qu'a partir de sa date de
    reference. Les apports nets cumules (argent depose moins argent retire,
    ou achats moins ventes sans compte especes) sont traces a cote : l'ecart
    entre les deux courbes est le gain, pas les versements.

    `composition` : valeur de chaque classe (Actions en direct, ETF et fonds,
    Crypto..., especes suivies en « Liquidites ») par enveloppe et par jour ;
    la somme des classes redonne `par_compte`.

    `intrajour=True` (ou "1M") : meme calcul, mais sur le dernier mois la valeur est prise a
    plusieurs instants par jour (marche.INSTANTS_INTRAJOUR) au lieu de la seule
    cloture. Les dates y sont alors des instants UTC « aaaa-mm-jjTHH:MMZ » (un
    achat du jour s'applique au premier instant du jour). Seule la fenetre est
    renvoyee (plus le point qui la precede, reference de la periode).
    "1S" : derniers 7 jours, un point toutes les 2 heures ; "1J" : derniere seance
    (debut_derniere_seance), un point toutes les 10 minutes (FINESSES), de minuit a minuit
    heure de Paris : son premier point est la valeur a minuit, le meme depart que la
    « variation du jour » du tableau de bord.

    Dividendes : comptes a leur detachement (rattacher_dividendes). `a_recevoir` : dividendes
    detaches et pas encore encaisses a cette date, a ajouter a la valeur pour lire un gain ;
    `apports_indice` : apports corriges de la meme facon, pour l'indice de performance.
    """
    finesse = None
    if intrajour:
        finesse = intrajour if intrajour in FINESSES else "1M"
        F = FINESSES[finesse]
        instants = _instants_finesse(F)
        if historique_intrajour is None:
            historique_intrajour = lambda t: marche.historique_intrajour(t, instants, F["plage"], F["intervalle"])
    etats = etat_comptes(fx_historique)
    if historique is None or dividendes is not None:
        rattacher_dividendes(etats, None if dividendes is None else lambda _t: dividendes, fx_historique)
    aujourd_hui = _aujourdhui()

    # Instruments a suivre et date de depart de chaque enveloppe
    departs, instruments_suivis = {}, {}
    for e in etats:
        dates = [t["date"] for t in e["transactions"] if e["especes_suivies"] or t["instrument_id"]]
        dates += [l["position_initiale"]["date_reference"] for l in e["lignes"] if l.get("position_initiale")]
        if dates:
            departs[e["compte"]["code"]] = min(dates)
        for l in e["lignes"]:
            instruments_suivis[l["instrument"]["id"]] = l["instrument"]
    if not departs:
        return {"disponible": False, "raison": "Aucune position ni transaction."}
    debut = min(departs.values())

    annees = (_date(aujourd_hui) - _date(debut)).days / 365.0
    periode = "5y" if annees < 4.5 else marche.PROFONDEUR_QUOTIDIENNE
    def lire_complete(t):
        try:
            h = marche.historique(t, periode, ajuste=False)
        except Exception:
            h = None
        h = completer_serie(t, h)          # cours importes par l'utilisateur, hors plage Yahoo
        if not h or not h.get("dates"):
            raise base.ErreurBase("Aucun cours pour %s" % t)
        return h
    lire = historique or lire_complete
    debut_fenetre = fin_fenetre = None
    if intrajour:
        if finesse == "1J":
            debut_fenetre, fin_fenetre = bornes_jour_paris(debut_derniere_seance())
        else:
            debut_fenetre = (_date(aujourd_hui) - datetime.timedelta(days=F["jours"])).isoformat()
        lire_quotidien = lire
        lire = lambda t: _fusion_intrajour(lire_quotidien(t), t, debut_fenetre, historique_intrajour)

    def charger(instr):
        # Deux essais : un refus passager de la source (trop de demandes) ne doit pas
        # faire disparaitre un titre de la courbe jusqu'au prochain calcul.
        for essai in range(2):
            try:
                return instr["id"], lire(instr["ticker"])
            except Exception:
                if essai == 0 and historique is None:
                    time.sleep(1.5)
        return instr["id"], {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        series = dict(pool.map(charger, instruments_suivis.values()))

    # Changes : une serie par devise
    devises = {(series[i].get("devise") or instruments_suivis[i].get("devise") or "EUR") for i in series}
    devises |= {(t.get("devise") or "EUR") for e in etats for t in e["transactions"]}   # transactions en devise
    devises = {"GBP" if d == "GBp" else d for d in devises}
    changes = {}
    for d in devises - {"EUR"}:
        try:
            changes[d] = change_du_soir(marche.historique("%sEUR=X" % d, periode, ajuste=False)) \
                if historique is None else {}
            if intrajour and historique is None:
                changes[d] = _fusion_intrajour(changes[d], "%sEUR=X" % d, debut_fenetre, historique_intrajour)
        except Exception:
            changes[d] = {}

    # Axe des dates : toutes les seances connues depuis le debut (+ aujourd'hui)
    axe = set()
    for h in series.values():
        axe.update(d for d in (h.get("dates") or []) if d >= debut)
    axe.update(t["date"] for e in etats for t in e["transactions"])
    axe.add(aujourd_hui)
    if intrajour:
        # Dans la fenetre, seuls les instants comptent : un achat du jour s'applique au premier
        axe = {d for d in axe if d < debut_fenetre or "T" in d}
        if finesse == "1J":
            axe.add(debut_fenetre)       # valeur a minuit, meme si rien ne cote la nuit
    axe = sorted(d for d in axe if debut <= d and d[:10] <= aujourd_hui)

    def curseur(h):
        """Renvoie une fonction date -> derniere valeur connue a cette date. Recherche
        dichotomique : juste dans n'importe quel ordre de lecture. (L'ancien curseur ne faisait
        qu'avancer ; partage entre enveloppes, il valorisait un titre ou une devise deja lus
        jusqu'a aujourd'hui par une enveloppe precedente au DERNIER cours, a toutes les dates.)"""
        dates, valeurs = h.get("dates") or [], h.get("prix") or []

        def valeur(d):
            i = bisect.bisect_right(dates, d) - 1
            return valeurs[i] if i >= 0 else None
        return valeur

    cours = {i: curseur(h) for i, h in series.items()}
    taux = {d: curseur(h) for d, h in changes.items()}
    lacunes = set()

    def valeur_titre(iid, q, d, prix_tx):
        """q titres de iid a la date d, en euros ; None si cours ou change manquant."""
        prix = cours[iid](d) if iid in cours else None
        if prix is not None and iid in recalages:
            jour = d[:10]
            for debut_r, fin_r, k in recalages[iid]:
                if debut_r <= jour < fin_r:
                    prix *= k
                    break
        devise = (series.get(iid) or {}).get("devise") or instruments_suivis[iid].get("devise") or "EUR"
        if prix is None and iid in prix_tx:
            prix, devise = prix_tx[iid]          # titre non cote : dernier prix paye
        if prix is None:
            lacunes.add(instruments_suivis[iid]["ticker"])
            return None
        facteur = 1.0
        if devise == "GBp":
            devise, facteur = "GBP", 0.01
        fx = 1.0 if devise == "EUR" else (taux[devise](d) if devise in taux else None)
        if fx is None:
            lacunes.add(devise)
            return None
        return q * prix * fx * facteur

    def taux_transaction(t):
        """Taux EUR d'une transaction : le sien, sinon le change du jour (jamais 1 $ = 1 EUR en silence)."""
        tx = _taux(t, None)[0]
        if tx is not None:
            return tx
        devise, facteur = (t.get("devise") or "EUR"), 1.0
        if devise == "GBp":
            devise, facteur = "GBP", 0.01
        r = _valeur_a_date(changes.get(devise) or {}, t["date"])
        if r is None:
            lacunes.add(devise)
            return 1.0
        return r * facteur

    def cle_mouvement(t):
        """Moment ou une transaction s'applique. Courbe a plusieurs points par jour : a son heure
        d'execution si elle est connue (instant UTC), sinon au premier instant du jour (sa date)."""
        if intrajour and t["date"] >= debut_fenetre:     # avant la fenetre : axe quotidien, la date suffit
            return instant_transaction(t) or t["date"]
        return t["date"]

    # Recalage des cours sur les prix d'execution (voir recalages_cours)
    recalages, notes_recalage = {}, []
    for iid, h in series.items():
        if not h.get("dates"):
            continue
        devise_s = h.get("devise") or instruments_suivis[iid].get("devise") or "EUR"
        coef = 0.01 if devise_s == "GBp" else 1.0
        devise_s = "GBP" if devise_s == "GBp" else devise_s

        def change_serie(jour, devise_s=devise_s, coef=coef):
            if devise_s == "EUR":
                return coef
            r = _valeur_a_date(changes.get(devise_s) or {}, jour)
            return r * coef if r else None
        ops = sorted(({"date": t["date"], "quantite": t["quantite"] if t["type"] == "ACHAT" else -t["quantite"],
                       "prix_eur": t["prix"] * taux_transaction(t)}
                      for e in etats for t in e["transactions"]
                      if t["instrument_id"] == iid and t["type"] in ("ACHAT", "VENTE")
                      and t.get("quantite") and t.get("prix")
                      and not (t.get("note") or "").startswith((NOTE_ECHANGE, NOTE_DIVISION))),
                     key=lambda o: o["date"])
        if not ops or any(l.get("position_initiale") for e in etats for l in e["lignes"] if l["instrument"]["id"] == iid):
            continue                     # position initiale : quantite de depart sans execution a comparer
        segs, avert = recalages_cours(h, ops, change_serie, aujourd_hui)
        if segs:
            recalages[iid] = segs
            notes_recalage.append({"ticker": instruments_suivis[iid]["ticker"], "nom": instruments_suivis[iid].get("nom"),
                                   "segments": [{"debut": a_, "fin": b_, "facteur": k_} for a_, b_, k_ in segs],
                                   "avertissements": avert})
        elif avert:
            notes_recalage.append({"ticker": instruments_suivis[iid]["ticker"], "nom": instruments_suivis[iid].get("nom"),
                                   "segments": [], "avertissements": avert})

    # Classe de chaque titre (meme regle que le tableau de bord) : valeur par classe et par jour
    classes = {i: categorie(instr.get("type"), instr.get("nom")) for i, instr in instruments_suivis.items()}
    par_compte, composition, apports_compte = {}, {}, {}
    apports = [0.0] * len(axe)
    apports_perf, apports_perf_compte = [0.0] * len(axe), {}
    a_recevoir, a_recevoir_compte = [0.0] * len(axe), {}
    # Vue « Valeur et apports » : vrais versements et especes reconstituees (voir
    # _tresorerie_jour) ; une enveloppe sans versements saisis garde la regle des apports.
    versements, especes_tot = [0.0] * len(axe), [0.0] * len(axe)
    versements_compte, especes_compte = {}, {}
    exclus_ids = {i["id"] for i in instruments() if i.get("exclu")}
    # Par titre REELLEMENT detenu, chaque jour : valeur (EUR) et argent net investi (achats -
    # ventes - dividendes, frais compris), toutes enveloppes. Sert aux periodes de stress reelles :
    # perte d'un titre sur une fenetre = variation de valeur - argent ajoute pendant la fenetre.
    valeur_titres = {i: [0.0] * len(axe) for i in instruments_suivis}
    investi_titres = {i: [0.0] * len(axe) for i in instruments_suivis}
    titres_compte = {}          # les memes, enveloppe par enveloppe (mouvement moyen des titres)
    # Repartition ENTRE cryptos (vue « Cryptos » de l'evolution de la repartition) : valeur de
    # chaque crypto-actif, toutes enveloppes ; un jour au cours inconnu reste un trou (None).
    valeur_crypto = {i: [0.0] * len(axe) for i, c in classes.items() if c == "Crypto"}
    trous_crypto = set()
    for e in etats:
        code = e["compte"]["code"]
        if code not in departs:
            continue
        tresor = _tresorerie_jour(e, axe, departs[code], exclus_ids, taux_transaction, cle_mouvement)
        inits = {l["instrument"]["id"]: l["position_initiale"] for l in e["lignes"] if l.get("position_initiale")}
        a_appliquer = sorted(inits.items(), key=lambda x: x[1]["date_reference"])
        mouvements = sorted(e["transactions"], key=lambda t: (cle_mouvement(t), t["id"]))
        quantites, prix_tx, investi = {}, {}, {}
        valeurs_t, investis_t = titres_compte.setdefault(code, ({}, {}))
        especes, flux_cumul, k = 0.0, 0.0, 0
        valeurs, compo, flux_c, flux_p = [], [], [], []
        a_recevoir_compte[code] = [0.0] * len(axe)
        # Dividendes comptes au detachement : [du, au[ = detache mais pas encore encaisse
        detaches = [dict(x, du=x["instant"] if intrajour and x["instant"] >= debut_fenetre else x["date"],
                         au=min(cle_mouvement(t) for t in e["transactions"] if t["id"] in x["transactions"])
                         if x["paye_le"] else None)
                    for x in e.get("dividendes_detaches") or [] if x["ouvert"]]
        a_detacher = sorted(detaches, key=lambda x: x["du"])
        for i_date, d in enumerate(axe):
            if d < departs[code]:
                valeurs.append(None)
                compo.append(None)
                flux_c.append(0.0)
                flux_p.append(0.0)
                continue
            # Positions initiales : appliquees une fois, a leur date ; leur
            # valeur de marche ce jour-la compte comme un apport.
            while a_appliquer and a_appliquer[0][1]["date_reference"] <= d:
                iid, p = a_appliquer.pop(0)
                quantites[iid] = quantites.get(iid, 0.0) + p["quantite"]
                v0 = valeur_titre(iid, p["quantite"], d, prix_tx)
                flux_cumul += v0 or 0.0
                investi[iid] = investi.get(iid, 0.0) + (v0 or 0.0)
            while k < len(mouvements) and cle_mouvement(mouvements[k]) <= d:
                t = mouvements[k]
                k += 1
                tx = taux_transaction(t)
                frais = (t.get("frais") or 0.0) + (t.get("taxe") or 0.0)
                dans_init = t["instrument_id"] in inits and t["date"] <= inits[t["instrument_id"]]["date_reference"]
                if t["type"] in ("ACHAT", "VENTE") and t.get("prix") is not None:
                    prix_tx[t["instrument_id"]] = (t["prix"], t.get("devise") or "EUR")
                if t["type"] in ("ACHAT", "VENTE") and not dans_init:
                    signe = 1.0 if t["type"] == "ACHAT" else -1.0
                    quantites[t["instrument_id"]] = quantites.get(t["instrument_id"], 0.0) + signe * t["quantite"]
                    montant = (t["quantite"] * t["prix"] + signe * frais) * tx if t.get("prix") is not None else 0.0
                    investi[t["instrument_id"]] = investi.get(t["instrument_id"], 0.0) + signe * montant
                elif t["type"] == "DIVIDENDE" and t["instrument_id"] and not dans_init and not t.get("detachement"):
                    investi[t["instrument_id"]] = investi.get(t["instrument_id"], 0.0) - (t["montant"] - frais) * tx
                if e["especes_suivies"]:
                    especes += solde_especes([t], None) or 0.0
                    if t["type"] == "DEPOT":
                        flux_cumul += t["montant"] * tx
                    elif t["type"] == "RETRAIT":
                        flux_cumul -= t["montant"] * tx
                    elif t["type"] == "INTERETS":
                        # Interets des especes : un apport, pas de la performance (comme flux_externes)
                        flux_cumul += (t["montant"] - frais) * tx
                elif not dans_init:
                    if t["type"] == "ACHAT":
                        flux_cumul += (t["quantite"] * t["prix"] + frais) * tx
                    elif t["type"] == "VENTE":
                        flux_cumul -= (t["quantite"] * t["prix"] - frais) * tx
                    elif t["type"] == "DIVIDENDE" and not t.get("detachement"):
                        flux_cumul -= (t["montant"] - frais) * tx
                    elif t["type"] in ("FRAIS", "TAXE") and t["instrument_id"]:
                        flux_cumul += t["montant"] * tx
            while a_detacher and a_detacher[0]["du"] <= d:
                x = a_detacher.pop(0)
                investi[x["instrument_id"]] = investi.get(x["instrument_id"], 0.0) - x["montant"]
                if x["paye_le"] and not e["especes_suivies"]:
                    flux_cumul -= x["montant"]
            attendus = sum(x["montant"] for x in detaches if x["du"] <= d and not x["paye_le"])
            en_route = sum(x["montant"] for x in detaches if x["paye_le"] and x["du"] <= d < x["au"])
            v = especes
            inconnu = False
            parts = {"Liquidités": especes} if abs(especes) > 1e-9 else {}
            for iid, q in quantites.items():
                if abs(q) > 1e-12:
                    vt = valeur_titre(iid, q, d, prix_tx)
                    if vt is None:
                        # Cours ou change inconnu ce jour-la : la valeur de l'enveloppe est
                        # INCONNUE (trou dans la courbe), jamais comptee sans ce titre. Le
                        # compter pour 0 faisait chuter puis bondir la courbe et le TWR.
                        inconnu, vt = True, 0.0
                        if iid in valeur_crypto:
                            trous_crypto.add((iid, i_date))
                    elif iid in valeur_crypto:
                        valeur_crypto[iid][i_date] += vt
                    v += vt
                    parts[classes[iid]] = parts.get(classes[iid], 0.0) + vt
                    if iid in valeur_titres:
                        valeur_titres[iid][i_date] += vt
                        valeurs_t.setdefault(iid, [0.0] * len(axe))[i_date] = vt
            for iid, x in investi.items():
                if iid in investi_titres:
                    investi_titres[iid][i_date] += x
                    investis_t.setdefault(iid, [0.0] * len(axe))[i_date] = x
            valeurs.append(None if inconnu else v)
            compo.append(None if inconnu else parts)
            flux_c.append(flux_cumul)
            flux_p.append(flux_cumul - attendus - (en_route if e["especes_suivies"] else 0.0))
            apports[i_date] += flux_cumul
            apports_perf[i_date] += flux_p[-1]
            a_recevoir_compte[code][i_date] = attendus + (en_route if (tresor or e["especes_suivies"]) else 0.0)
            a_recevoir[i_date] += a_recevoir_compte[code][i_date]
            if tresor:
                versements[i_date] += tresor[0][i_date]
                especes_tot[i_date] += tresor[1][i_date]
            else:
                versements[i_date] += flux_cumul
        par_compte[code] = valeurs
        apports_compte[code] = flux_c
        apports_perf_compte[code] = flux_p
        versements_compte[code] = tresor[0] if tresor else flux_c
        especes_compte[code] = tresor[1] if tresor else None
        noms = sorted({c for p in compo if p for c in p})
        composition[code] = {c: [None if p is None else p.get(c, 0.0) for p in compo] for c in noms}

    total = []
    for j in range(len(axe)):
        # Une enveloppe deja ouverte mais de valeur inconnue ce jour-la rend le total
        # inconnu : un total partiel ferait croire a une chute puis a un bond.
        ouvertes = [c for c in par_compte if axe[j] >= departs[c]]
        vals = [par_compte[c][j] for c in ouvertes]
        total.append(sum(vals) if vals and all(v is not None for v in vals) else None)

    indice = indice_performance(total, apports_perf)
    attente = dividendes_a_recevoir(etats)
    note_dividendes = " Dividendes comptés au jour de leur détachement (Yahoo), quand le cours baisse." + (
        "" if not attente else " À recevoir (brut publié, paiement pas encore saisi) : %s." % " ; ".join(
            "%s %s € (détaché le %s)" % (x["ticker"], ("%.2f" % x["brut"]).replace(".", ","),
                                         "/".join(reversed(x["date"].split("-")))) for x in attente))
    if intrajour:
        premier = next((j for j, d in enumerate(axe) if d >= debut_fenetre), len(axe))
        garde = list(range(max(0, premier - 1), len(axe)))
        if finesse == "1J":     # la seance seule, depuis minuit : le week-end est dans « 1S »
            garde = [j for j in range(premier, len(axe)) if axe[j] < fin_fenetre]
        return {
            "disponible": bool(garde) and any(total[j] is not None for j in garde), "intrajour": True,
            "finesse": finesse,
            "dates": [axe[j] for j in garde], "total": [total[j] for j in garde],
            "apports": [apports[j] for j in garde], "indice": [indice[j] for j in garde],
            "versements": [versements[j] for j in garde], "especes": [especes_tot[j] for j in garde],
            "a_recevoir": [a_recevoir[j] for j in garde], "apports_indice": [apports_perf[j] for j in garde],
            "par_compte": {c: [v[j] for j in garde] for c, v in par_compte.items()},
            "debut": debut, "departs": departs, "debut_fenetre": debut_fenetre, "fin_fenetre": fin_fenetre,
            "instants_utc": list(instants), "lacunes": sorted(lacunes),
            "note": "%s : %s × change du même instant ; un titre sans cours intra-journalier garde sa "
                    "clôture du jour. Avant : clôtures quotidiennes." % (
                        {"1M": "Sur le dernier mois", "1S": "Sur les 7 derniers jours",
                         "1J": "Journée du %s, de minuit à minuit (heure de Paris)" % "/".join(reversed(
                             marche.jour_paris(_epoch(fin_fenetre) - 3600).split("-"))) if finesse == "1J" else ""}[finesse],
                        F["texte"] % ", ".join("%dh%s" % ((int(i[:2]) + 1) % 24, i[3:]) for i in instants)
                        if finesse == "1M" else F["texte"]) + note_dividendes,
        }
    # Sur la serie complete (quotidienne), AVANT l'echantillonnage de l'affichage
    jours, minimum = FENETRES_VOLATILITE["1A"]
    effectifs = [None] * len(axe)
    vol_an = volatilite_glissante(axe, indice, jours, minimum, effectifs)
    vol_ewma, n_ewma = volatilite_ewma(axe, indice)
    marge_an = [marge_relative(n) for n in effectifs]
    baisses, pire_baisse = baisses_depuis_sommet(axe, indice)
    variations = variations_quotidiennes(axe, total, apports_perf, par_compte, apports_perf_compte)
    baisses_reelles = {"capital": baisse_reelle(variations["dates"], variations["capital"]["pct"], variations["capital"]["eur"])}
    position = {d: j for j, d in enumerate(axe)}
    for valeurs_t, investis_t in titres_compte.values():      # recu gratuitement, ou jamais valorise
        for iid in set(valeurs_t) ^ set(investis_t):
            (valeurs_t if iid in investis_t else investis_t)[iid] = [0.0] * len(axe)
    mouvements_quotidiens(variations, [position[d] for d in variations["dates"]], titres_compte)
    controles = periodes_decouvert(axe, especes_compte)
    stress_reel = periodes_stress_reelles(variations, [position[d] for d in variations["dates"]], valeur_titres,
                                          investi_titres, instruments_suivis)
    for c, v in variations["comptes"].items():
        baisses_reelles[c] = baisse_reelle(variations["dates"], v["pct"], v["eur"])

    # Echantillonnage pour l'affichage (le dernier point est toujours garde)
    pas = max(1, len(axe) // points_max)
    garde = list(range(0, len(axe), pas))
    if garde[-1] != len(axe) - 1:
        garde.append(len(axe) - 1)
    return {
        "disponible": True,
        "dates": [axe[j] for j in garde],
        "total": [total[j] for j in garde],
        "apports": [apports[j] for j in garde],
        "indice": [indice[j] for j in garde],
        "versements": [versements[j] for j in garde],
        "especes": [especes_tot[j] for j in garde],
        "a_recevoir": [a_recevoir[j] for j in garde],
        "a_recevoir_par_compte": {c: [v[j] for j in garde] for c, v in a_recevoir_compte.items()},
        "apports_indice": [apports_perf[j] for j in garde],
        "versements_par_compte": {c: [v[j] for j in garde] for c, v in versements_compte.items()},
        "especes_par_compte": {c: None if v is None else [v[j] for j in garde] for c, v in especes_compte.items()},
        "note_versements": NOTE_VERSEMENTS,
        "volatilite": {
            "1A": [vol_an[j] for j in garde],
            "1A_bas": [vol_an[j] * (1 - marge_an[j]) if vol_an[j] is not None else None for j in garde],
            "1A_haut": [vol_an[j] * (1 + marge_an[j]) if vol_an[j] is not None else None for j in garde],
            "ewma": [vol_ewma[j] for j in garde],
            "ewma_marge": marge_relative(n_ewma) if n_ewma else None,
            "ewma_lambda": LAMBDA_EWMA,
            "mensuelle": volatilite_mensuelle(axe, indice),
        },
        "baisse_sommet": [baisses[j] for j in garde],
        "variations": variations,
        "baisses_reelles": baisses_reelles,
        "stress_reel": stress_reel,
        "top_positions": top_positions(valeur_titres, total, instruments_suivis, garde),
        "decouverts": controles,
        "pire_baisse": pire_baisse,
        "par_compte": {c: [v[j] for j in garde] for c, v in par_compte.items()},
        "composition": {c: {k: [v[j] for j in garde] for k, v in cl.items()} for c, cl in composition.items()},
        "composition_crypto": [
            {"id": iid, "ticker": instruments_suivis[iid].get("ticker"),
             "nom": instruments_suivis[iid].get("nom") or instruments_suivis[iid].get("ticker"),
             "valeurs": [None if (iid, j) in trous_crypto else v[j] for j in garde]}
            for iid, v in sorted(valeur_crypto.items(), key=lambda x: -(x[1][-1] or 0))
            if any(abs(v[j]) > 1e-9 for j in garde)],
        "debut": debut,
        "departs": departs,
        "lacunes": sorted(lacunes),
        "recalages": notes_recalage,
        "note": "Cours de clôture réels (Yahoo Finance) × change du jour ; quantités exprimées après les "
                "divisions d'actions publiées par Yahoo ; titres sans cotation au dernier prix de transaction. "
                "Une enveloppe en mode positions n'a pas d'histoire avant sa date de référence." + note_dividendes +
                ("" if not any(r["segments"] for r in notes_recalage) else " Cours recalés sur vos prix d'exécution (Yahoo les donne dans une "
                 "autre unité sur la période) : " + " ; ".join(
                     "%s du %s au %s (× %s)" % (r["ticker"], g["debut"], g["fin"], ("%.4g" % g["facteur"]).replace(".", ","))
                     for r in notes_recalage for g in r["segments"]) + ".") +
                "".join(" ⚠ %s : %s." % (r["ticker"], a_) for r in notes_recalage for a_ in r["avertissements"]),
    }


# ===========================================================================
# 9. Correlations entre tous les actifs detenus
# ===========================================================================

def correlations_actifs(tableau=None, historique=None):
    """
    Matrices de correlation (1 mois a 5 ans) entre TOUS les actifs detenus :
    actions, ETF, or, crypto. Calcul de `risque.matrices_correlation`, sans
    changement : chaque cellule n'utilise que les seances ou les deux actifs
    ont reellement cote (le Bitcoin cote 7 jours sur 7, une action 5), et une
    cellule sous 20 seances communes reste vide plutot que fausse.
    Cours AJUSTES des dividendes, en euros au change de chaque jour : rendements totaux
    tels que les vit un investisseur en euros.
    Un meme titre detenu dans deux enveloppes n'apparait qu'une fois. Les
    especes et les titres exclus des calculs n'y figurent pas.
    """
    import risque
    tableau = tableau or tableau_de_bord(avec_performance=False)
    vus, actifs = set(), []
    for l in tableau["lignes"]:
        if l.get("est_especes") or l["valeur"] is None or l["ticker"] in vus or l.get("prix_estime"):
            continue
        vus.add(l["ticker"])
        actifs.append(l)
    lire = historique or (lambda t: marche.historique(t, "5y"))

    def charger(l):
        try:
            h = serie_en_euros(lire(l["ticker"]), None if historique is None else lire)   # change de chaque jour
        except Exception:
            h = {"dates": [], "prix": []}
        garde = [(d, p) for d, p in zip(h.get("dates") or [], h.get("prix") or []) if p is not None]
        return {"ticker": l["ticker"], "nom": l["nom"], "dates": [d for d, _ in garde], "serie": [p for _, p in garde]}

    with ThreadPoolExecutor(max_workers=6) as pool:
        lignes = list(pool.map(charger, actifs))
    sans_historique = [l["ticker"] for l in lignes if len(l["serie"]) <= 5]
    matrices = risque.matrices_correlation(lignes)
    comptes = {}
    for l in tableau["lignes"]:
        comptes.setdefault(l["ticker"], [])
        if l["compte"] not in comptes[l["ticker"]]:
            comptes[l["ticker"]].append(l["compte"])
    categories = {l["ticker"]: l["categorie"] for l in actifs}
    poids = {}
    for l in tableau["lignes"]:
        if l.get("poids_global"):
            poids[l["ticker"]] = poids.get(l["ticker"], 0.0) + l["poids_global"]
    return {"matrices": matrices, "comptes": comptes, "categories": categories, "poids": poids,
            "sans_historique": sans_historique, "seuil_seances": risque.MIN_CHEVAUCHEMENT,
            "source": "Yahoo Finance, cours de clôture ajustés des dividendes (rendements journaliers)"}


FENETRES_CORRELATION = {"3M": 91, "6M": 182, "1A": 365}
PERIODES_CORRELATION_GLISSANTE = {"1A": 365, "3A": 3 * 365, "5A": 5 * 365}
MIN_OBSERVATIONS_CORRELATION = {"jour": 20, "semaine": 10}


def _rendements_communs(serie_a, serie_b, frequence):
    """
    [(date, rendement a, rendement b)] sur les seules dates ou les DEUX actifs
    ont cote (comme les matrices) : rien n'est invente pour un jour ferie d'une
    place. En hebdomadaire, derniere cloture commune de chaque semaine ISO :
    corrige le decalage d'horaires (Paris ferme avant New York).
    """
    a = dict(zip(serie_a.get("dates") or [], serie_a.get("prix") or []))
    b = dict(zip(serie_b.get("dates") or [], serie_b.get("prix") or []))
    communes = sorted(d for d in a if d in b and a[d] and b[d])
    if frequence == "semaine":
        par_semaine = {}
        for d in communes:
            par_semaine[datetime.date.fromisoformat(d[:10]).isocalendar()[:2]] = d
        communes = sorted(par_semaine.values())
    return [(communes[i], a[communes[i]] / a[communes[i - 1]] - 1.0, b[communes[i]] / b[communes[i - 1]] - 1.0)
            for i in range(1, len(communes))]


def correlation_glissante(ticker_a, ticker_b, fenetre="3M", periode="1A", frequence="jour", historique=None):
    """
    Correlation de Pearson des rendements de deux actifs, recalculee a chaque
    date sur la fenetre qui la precede (3 mois, 6 mois ou un an) : comment le
    lien entre les deux evolue dans le temps.

    Precision : un coefficient estime sur n rendements a une incertitude. Bande
    a 95 % par la transformation de Fisher : z = atanh(r), erreur 1/racine(n-3),
    bornes tanh(z -/+ 1,96 x erreur). Sous MIN_OBSERVATIONS rendements communs,
    pas de point (None) plutot qu'un chiffre sans valeur.
    Cours AJUSTES des dividendes (rendements totaux), comme les matrices.
    """
    fenetre = fenetre if fenetre in FENETRES_CORRELATION else "3M"
    periode = periode if periode in PERIODES_CORRELATION_GLISSANTE else "1A"
    frequence = "semaine" if frequence == "semaine" else "jour"
    lire = historique or (lambda t: marche.historique(t, "5y"))
    series = {}
    for t in (ticker_a, ticker_b):
        try:
            series[t] = lire(t)
        except Exception:
            series[t] = {}
    rend = _rendements_communs(series[ticker_a], series[ticker_b], frequence)
    minimum = MIN_OBSERVATIONS_CORRELATION[frequence]
    if len(rend) < minimum:
        return {"disponible": False, "raison": "Moins de %d rendements communs : historique trop court ou cotations "
                                               "sans dates communes." % minimum}
    fin = datetime.date.fromisoformat(rend[-1][0][:10])
    debut = (fin - datetime.timedelta(days=PERIODES_CORRELATION_GLISSANTE[periode])).isoformat()
    largeur = datetime.timedelta(days=FENETRES_CORRELATION[fenetre])
    dates, r, bas, haut, effectifs = [], [], [], [], []
    gauche = 0
    for i, (d, _x, _y) in enumerate(rend):
        if d[:10] < debut:
            continue
        limite = (datetime.date.fromisoformat(d[:10]) - largeur).isoformat()
        while rend[gauche][0][:10] <= limite:
            gauche += 1
        bloc = rend[gauche:i + 1]
        n = len(bloc)
        c = calculs.correlation([x for _d, x, _y in bloc], [y for _d, _x, y in bloc]) if n >= minimum else None
        dates.append(d[:10])
        effectifs.append(n)
        r.append(c)
        if c is not None and n > 3 and abs(c) < 1:
            z, e = math.atanh(c), 1.96 / math.sqrt(n - 3)
            bas.append(math.tanh(z - e))
            haut.append(math.tanh(z + e))
        else:
            bas.append(c)
            haut.append(c)
    sur_periode = [(x, y) for d, x, y in rend if d[:10] >= debut]
    globale = calculs.correlation([x for x, _y in sur_periode], [y for _x, y in sur_periode])         if len(sur_periode) >= minimum else None
    valides = [v for v in r if v is not None]
    return {
        "disponible": bool(valides), "raison": None if valides else "Pas assez de rendements communs par fenêtre.",
        "a": ticker_a, "b": ticker_b, "fenetre": fenetre, "periode": periode, "frequence": frequence,
        "dates": dates, "correlation": r, "bas": bas, "haut": haut, "effectifs": effectifs,
        "sur_la_periode": globale, "observations_periode": len(sur_periode),
        "minimum": min(valides) if valides else None, "maximum": max(valides) if valides else None,
        "source": "Yahoo Finance, cours de clôture ajustés des dividendes ; rendements %s sur les dates où "
                  "les deux actifs ont coté" % ("hebdomadaires" if frequence == "semaine" else "quotidiens"),
    }


# ===========================================================================
# 10. Courbes d'un an des positions (tableau de bord)
# ===========================================================================

def courbes_annuelles(tickers, historique=None, points=60):
    """
    Cours de cloture AJUSTES des 365 derniers jours, par titre, reduits a
    ~`points` points (mini-graphes). Lus dans l'historique 5 ans deja en cache
    pour les correlations : pas de telechargement supplementaire en general.
    Un titre sans historique est simplement absent du resultat.
    """
    lire = historique or (lambda t: marche.historique(t, "5y"))

    def une(t):
        try:
            h = lire(t)
        except Exception:
            return t, None
        dates, prix = h.get("dates") or [], h.get("prix") or []
        if len(dates) < 2:
            return t, None
        debut = (datetime.date.fromisoformat(dates[-1][:10]) - datetime.timedelta(days=365)).isoformat()
        paires = [(d, p) for d, p in zip(dates, prix) if d[:10] >= debut and p is not None]
        if len(paires) < 2:
            return t, None
        pas = max(1, len(paires) // points)
        garde = paires[::pas]
        if garde[-1] != paires[-1]:
            garde.append(paires[-1])
        return t, {"dates": [d for d, _ in garde], "prix": [p for _, p in garde],
                   "variation_pct": (paires[-1][1] / paires[0][1] - 1.0) * 100.0 if paires[0][1] else None}

    with ThreadPoolExecutor(max_workers=6) as pool:
        return {t: c for t, c in pool.map(une, list(dict.fromkeys(tickers))) if c}


# ===========================================================================
# 11. Risque du patrimoine (Patrimoine -> Risque)
# ===========================================================================

PERIODES_RISQUE = {"1A": 365, "3A": 3 * 365, "5A": 5 * 365}


def _analyse_perimetre(nom, poids, histos, periode_jours, noms):
    """
    Risque d'un perimetre (une enveloppe ou le capital) aux POIDS DU JOUR.

    `poids` : {ticker: poids en % du perimetre}, lignes cotees seulement.
    Les series sont alignees sur les seances communes (risque.aligner, comme la
    decomposition du risque de la Transparence), puis limitees a la periode,
    comptee en jours calendaires. Le portefeuille est reconstitue a poids
    constants : r_pf(t) = somme des w_i * r_i(t). C'est « le portefeuille
    d'aujourd'hui sur le passe », pas l'historique reel (qui melange les
    apports et les achats successifs).
    """
    import risque
    disponibles = {t: p for t, p in poids.items() if t in histos and len(histos[t]["prix"]) > 5}
    sans = sorted(t for t in poids if t not in disponibles)
    if not disponibles:
        return {"perimetre": nom, "disponible": False, "raison": "Aucun historique de cours.", "sans_historique": sans,
                "historique_court": [], "couverture": 0.0}
    # Une ligne cotee depuis moins longtemps que la periode est ECARTEE de cette periode
    # (et signalee) : la garder reduirait toute l'analyse a son seul historique, et lui
    # inventer un passe (indice de substitution) serait une donnee non sourcee.
    fin = max(histos[t]["dates"][-1][:10] for t in disponibles)
    debut = (datetime.date.fromisoformat(fin) - datetime.timedelta(days=periode_jours)).isoformat()
    # Si aucune ligne n'a tout l'historique demande, la periode commence a la plus ancienne cotation
    debut = max(debut, min(histos[t]["dates"][0][:10] for t in disponibles))
    tolerance = (datetime.date.fromisoformat(debut) + datetime.timedelta(days=7)).isoformat()
    court = sorted(t for t in disponibles if histos[t]["dates"][0][:10] > tolerance)
    lignes = [{"ticker": t, "nom": noms.get(t, t), "dates": histos[t]["dates"], "serie": histos[t]["prix"], "poids": p}
              for t, p in disponibles.items() if t not in court]
    couverture = sum(l["poids"] for l in lignes) / (sum(poids.values()) or 1.0) * 100.0
    if not lignes:
        return {"perimetre": nom, "disponible": False, "sans_historique": sans, "historique_court": court, "couverture": 0.0,
                "raison": "Aucune ligne n'a d'historique sur toute la période."}
    dates, series = risque.aligner(lignes)
    if dates:
        garde = [i for i, d in enumerate(dates) if d[:10] >= debut]
        if garde and garde[0] > 0:
            garde = [garde[0] - 1] + garde        # la seance precedente sert de base
        dates = [dates[i] for i in garde]
        series = {t: [s[i] for i in garde] for t, s in series.items()}
    if len(dates) < risque.SEUIL_RISQUE:
        return {"perimetre": nom, "disponible": False, "sans_historique": sans, "historique_court": court,
                "couverture": couverture,
                "raison": "Moins de %d séances communes à toutes les lignes sur la période." % risque.SEUIL_RISQUE}

    tickers = list(series)
    total = sum(poids[t] for t in tickers) or 1.0
    w = [poids[t] / total for t in tickers]
    rends = [calculs.rendements(series[t]) for t in tickers]
    r_pf = [sum(w[i] * rends[i][k] for i in range(len(tickers))) for k in range(len(rends[0]))]
    indice = [100.0]
    for r in r_pf:
        indice.append(indice[-1] * (1.0 + r))
    cov = calculs.matrice_covariance(rends)
    vol = calculs.volatilite_portefeuille(w, cov)
    parts = calculs.contribution_risque(w, cov)
    vols = [calculs.volatilite_annualisee(r) for r in rends]
    sans_diversif = sum(w[i] * (vols[i] or 0.0) for i in range(len(tickers)))
    dd = calculs.serie_drawdown(indice)
    detail = {}
    for i, t in enumerate(tickers):
        detail[t] = {"ticker": t, "nom": noms.get(t, t), "poids": w[i] * 100.0, "volatilite": vols[i],
                     "beta": calculs.beta(rends[i], r_pf), "part_risque": parts[i]["part"],
                     "mctr": parts[i]["mctr"]}
    return {
        "perimetre": nom, "disponible": True, "debut": dates[0], "fin": dates[-1], "seances": len(dates) - 1,
        "volatilite": vol, "volatilite_sans_diversification": sans_diversif,
        "gain_diversification": sans_diversif - vol if vol is not None else None,
        "perte_max": min(dd) if dd else None, "perte_actuelle": dd[-1] if dd else None,
        "baisse_dates": [d[:10] for d in dates], "baisse_serie": dd,
        "couverture": couverture, "sans_historique": sans, "historique_court": court,
        "lignes": detail, "dates": dates, "indice": indice, "series": series, "poids_normes": dict(zip(tickers, w)),
    }


def _variation_fenetre(dates, valeurs, debut, fin):
    """Variation en % entre deux dates (derniere valeur connue a chaque date)."""
    def a(d):
        v = None
        for x, y in zip(dates, valeurs):
            if x[:10] > d[:10]:
                break
            v = y
        return v
    v0, v1 = a(debut), a(fin)
    return (v1 / v0 - 1.0) * 100.0 if v0 and v1 else None


def risque_patrimoine(periode="1A", tableau=None, historique=None, nb_episodes=5):
    """
    Risque du patrimoine, enveloppe par enveloppe et pour le capital entier :
      * volatilite de chaque enveloppe et du capital, gain de diversification ;
      * par ligne : volatilite, beta (contre l'enveloppe, contre le capital, et
        beta de marche Yahoo), part du risque dans l'enveloppe ET dans le capital,
        et l'ecart « poids - part du risque » ;
      * periodes de stress : les pires baisses du capital a poids actuels, avec
        la baisse de chaque enveloppe et les lignes qui y ont le plus contribue
        sur la meme fenetre.
    Especes et titres non cotes exclus (volatilite nulle ou inconnue) ; la part
    du capital couverte est indiquee.
    """
    periode = periode if periode in PERIODES_RISQUE else "1A"
    jours = PERIODES_RISQUE[periode]
    tableau = tableau or tableau_de_bord(avec_performance=False)
    cotees = [l for l in tableau["lignes"] if not l.get("est_especes") and not l.get("prix_estime") and l["valeur"]]
    total_capital = sum(l["valeur"] for l in tableau["lignes"] if l["valeur"])
    total_cote = sum(l["valeur"] for l in cotees)
    noms = {l["ticker"]: l["nom"] for l in cotees}
    tickers = list(dict.fromkeys(l["ticker"] for l in cotees))
    lire = historique or (lambda t: marche.historique(t, "5y"))

    def charger(t):
        try:
            h = serie_en_euros(lire(t), None if historique is None else lire)   # change de chaque jour
            garde = [(d, p) for d, p in zip(h.get("dates") or [], h.get("prix") or []) if p is not None]
            return t, {"dates": [d for d, _ in garde], "prix": [p for _, p in garde]}
        except Exception:
            return t, None
    with ThreadPoolExecutor(max_workers=6) as pool:
        histos = {t: h for t, h in pool.map(charger, tickers) if h and len(h["prix"]) > 5}

    # Poids par ticker : dans le capital (un titre detenu deux fois est additionne) et par enveloppe
    poids_capital = {}
    for l in cotees:
        poids_capital[l["ticker"]] = poids_capital.get(l["ticker"], 0.0) + l["valeur"] / total_cote * 100.0
    capital = _analyse_perimetre("Capital", poids_capital, histos, jours, noms)
    enveloppes = []
    for e in tableau["enveloppes"]:
        siennes = [l for l in cotees if l["compte"] == e["code"]]
        if not siennes:
            continue
        tot = sum(l["valeur"] for l in siennes)
        p = {}
        for l in siennes:
            p[l["ticker"]] = p.get(l["ticker"], 0.0) + l["valeur"] / tot * 100.0
        a = _analyse_perimetre(e["code"], p, histos, jours, noms)
        a["valeur"] = tot
        enveloppes.append(a)

    # Tableau ligne par ligne (une ligne = un titre dans une enveloppe).
    # Parts du risque et ecarts : sur la partie COUVERTE du perimetre (lignes ayant tout
    # l'historique de la periode), ou les parts font 100 %. Un titre detenu deux fois dans
    # un perimetre voit sa contribution repartie au prorata des montants (la contribution
    # d'Euler est lineaire dans les poids : c'est exact).
    montant_titre_capital = {}
    for l in cotees:
        montant_titre_capital[l["ticker"]] = montant_titre_capital.get(l["ticker"], 0.0) + l["valeur"]
    lignes = []
    for l in cotees:
        env = next((a for a in enveloppes if a["perimetre"] == l["compte"]), None)
        de = env["lignes"].get(l["ticker"]) if env and env.get("disponible") else None
        dc = capital["lignes"].get(l["ticker"]) if capital.get("disponible") else None
        montant_titre_env = sum(x["valeur"] for x in cotees if x["compte"] == l["compte"] and x["ticker"] == l["ticker"])
        part_c = l["valeur"] / montant_titre_capital[l["ticker"]]
        part_e = l["valeur"] / montant_titre_env if montant_titre_env else 0.0

        def calcul(d, part):
            if not d or d["part_risque"] is None:
                return None, None
            return d["part_risque"] * part, d["poids"] * part - d["part_risque"] * part
        part_env, ecart_env = calcul(de, part_e)
        part_cap, ecart_cap = calcul(dc, part_c)
        lignes.append({
            "ticker": l["ticker"], "nom": l["nom"], "compte": l["compte"], "valeur": l["valeur"],
            "volatilite": (dc or de or {}).get("volatilite"),
            "beta_enveloppe": de["beta"] if de else None, "beta_capital": dc["beta"] if dc else None,
            "beta_marche": l.get("beta"),
            "poids_enveloppe": l["valeur"] / env["valeur"] * 100.0 if env else None,
            "part_risque_enveloppe": part_env, "ecart_enveloppe": ecart_env,
            "poids_capital": l["valeur"] / total_cote * 100.0,
            "part_risque_capital": part_cap, "ecart_capital": ecart_cap,
            "sans_historique": l["ticker"] not in histos,
            "historique_court": l["ticker"] in (capital.get("historique_court") or [])
                                or l["ticker"] in ((env or {}).get("historique_court") or []),
        })

    # Periodes de stress : pires baisses du capital, et comportement de chaque enveloppe
    stress = []
    if capital.get("disponible"):
        for ep in calculs.episodes_drawdown(capital["dates"], capital["indice"][:len(capital["dates"])], nb=nb_episodes):
            fin = ep["creux"]
            env = []
            for a in enveloppes:
                if not a.get("disponible"):
                    env.append({"enveloppe": a["perimetre"], "baisse": None})
                    continue
                env.append({"enveloppe": a["perimetre"], "baisse": _variation_fenetre(a["dates"], a["indice"][:len(a["dates"])], ep["debut"], fin)})
            causes = []
            for t, w in capital["poids_normes"].items():
                r = _variation_fenetre(capital["dates"], capital["series"][t], ep["debut"], fin)
                if r is not None:
                    causes.append({"ticker": t, "nom": noms.get(t, t), "variation": r, "contribution": w * r})
            causes.sort(key=lambda c: c["contribution"])
            stress.append(dict(ep, enveloppes=env, principales_baisses=causes[:3]))

    def resume(a):
        return {k: a.get(k) for k in ("perimetre", "disponible", "raison", "debut", "fin", "seances", "volatilite",
                                       "volatilite_sans_diversification", "gain_diversification", "perte_max",
                                       "perte_actuelle", "sans_historique", "historique_court", "couverture", "valeur",
                                       "baisse_dates", "baisse_serie")}
    return {
        "periode": periode,
        "capital": dict(resume(capital), valeur=total_cote),
        "enveloppes": [resume(a) for a in enveloppes],
        "lignes": lignes,
        "stress": stress,
        "part_cotee": total_cote / total_capital * 100.0 if total_capital else None,
        "source": "Yahoo Finance, clôtures ajustées des dividendes ; séances communes à toutes les lignes du périmètre",
    }


# ===========================================================================
# 12. Reconciliation du gain (Patrimoine -> Reconciliation du gain)
# ===========================================================================

TOLERANCE_CENTIME = 0.005


def reconciliation_gain(tableau=None, etats=None):
    """
    Decompose le gain de chaque enveloppe et du total, au MEME instant de prix
    que le tableau de bord (memes cotations, meme valorisation) :

        gain = valeur actuelle - apports nets
             = latent + plus-values realisees + dividendes - frais isoles

    * apports nets : flux externes du compte (flux_externes) : sans suivi des
      especes, achats (frais compris) - ventes - dividendes + frais isoles ;
      avec suivi, depots - retraits + interets (les interets ne sont jamais de
      la performance) ;
    * latent : valeur - prix de revient (frais d'achat compris) des lignes detenues ;
    * realise : produit des ventes (frais deduits) - prix de revient sorti,
      lignes soldees comprises ;
    * frais isoles : frais / taxes hors achat-vente (les frais d'achat et de
      vente sont deja dans le PRU et dans le realise).
    L'identite est verifiee au centime ; tout ecart est signale avec sa cause
    quand elle est connue (positions initiales d'un compte mixte, PRU inconnu).
    """
    tableau = tableau or tableau_de_bord()
    etats = etats or etat_comptes()
    par_code = {e["compte"]["code"]: e for e in etats}
    enveloppes, totaux = [], {}

    def ajouter(cle, v):
        if v is None:
            totaux[cle] = None
        elif totaux.get(cle, 0.0) is not None:
            totaux[cle] = totaux.get(cle, 0.0) + v

    for env in tableau["enveloppes"]:
        etat = par_code.get(env["code"])
        # Une enveloppe sans ligne ouverte mais avec des ventes passees (tout vendu) se reconcilie aussi
        if not etat or (not env["nombre_lignes"] and not env["valeur"] and not etat["transactions"]):
            continue
        perf = env.get("performance") or {}
        lignes_tab = [l for l in tableau["lignes"] if l["compte"] == env["code"]]
        detenues = [l for l in lignes_tab if not l.get("est_especes")]
        especes = sum(l["valeur"] or 0.0 for l in lignes_tab if l.get("est_especes"))
        valeur = env["valeur"]
        if valeur is None and not detenues and not especes:
            valeur = 0.0          # tout est vendu : il ne reste rien, ce n'est pas une donnee manquante
        apports = (perf["investi"] - perf["retire"]) if perf.get("disponible") else None

        sans_pru = [l["ticker"] for l in detenues if l.get("valeur") is not None and l.get("cout_total") is None]
        sans_cours = [l["ticker"] for l in detenues if l.get("valeur") is None]
        latent = sum(l["valeur"] - l["cout_total"] for l in detenues
                     if l.get("valeur") is not None and l.get("cout_total") is not None)
        realise, realise_inconnu, dividendes, frais_tx, soldees = 0.0, [], 0.0, 0.0, []
        for l in etat["lignes"]:
            if l["pv_realisee"] is None:
                realise_inconnu.append(l["instrument"]["ticker"])
            else:
                realise += l["pv_realisee"]
            dividendes += l["dividendes"] or 0.0
            frais_tx += l["frais"] or 0.0
            if l["quantite"] == 0.0 and l["nb_transactions"]:
                soldees.append({"ticker": l["instrument"]["ticker"], "nom": l["instrument"]["nom"],
                                "realise": l["pv_realisee"], "dividendes": l["dividendes"]})
        frais_isoles = 0.0
        for t in etat["transactions"]:
            if t["type"] in ("FRAIS", "TAXE") and t.get("montant"):
                frais_isoles += t["montant"] * (_taux(t, None)[0] or 1.0)
        interets = 0.0
        for t in transactions(etat["compte"]["id"]):
            if t["type"] == "INTERETS" and t.get("montant"):
                interets += (t["montant"] - (t.get("frais") or 0.0)) * (_taux(t, None)[0] or 1.0)

        gain = valeur - apports if (valeur is not None and apports is not None) else None
        somme = latent + realise + dividendes - frais_isoles
        ecart = gain - somme if gain is not None else None
        cause = None
        if ecart is not None and abs(ecart) >= TOLERANCE_CENTIME:
            if etat["mode"] == "mixte":
                cause = ("Compte mixte : les positions initiales entrent dans les apports à leur valeur de marché "
                         "du %s, alors que le latent part de leur prix de revient. L'écart est la plus-value "
                         "acquise avant cette date (comptée dans le latent, pas dans le gain depuis la date de "
                         "référence)." % perf.get("depuis"))
            elif sans_pru or realise_inconnu:
                cause = "Prix de revient inconnu pour : %s." % ", ".join(sorted(set(sans_pru + realise_inconnu)))
            else:
                cause = "Écart non expliqué : à signaler."
        enveloppes.append({
            "code": env["code"], "nom": env.get("nom"), "mode": etat["mode"], "depuis": perf.get("depuis"),
            "valeur": valeur, "dont_especes": especes if etat["especes_suivies"] else None,
            "apports_nets": apports, "investi": perf.get("investi"), "retire": perf.get("retire"),
            "gain": gain, "latent": latent, "realise": realise, "dividendes": dividendes,
            "frais_isoles": frais_isoles, "frais_transactions": frais_tx,
            "somme": somme, "ecart": ecart, "conforme": ecart is not None and abs(ecart) < TOLERANCE_CENTIME, "cause": cause,
            "especes_suivies": etat["especes_suivies"], "interets": interets,
            "interets_traitement": ("comptés comme apports (jamais comme performance)" if etat["especes_suivies"]
                                    else "ignorés (espèces non suivies)"),
            "exclus": etat["exclus"], "sans_pru": sans_pru, "sans_cours": sans_cours, "realise_inconnu": realise_inconnu,
            "soldees": soldees, "raison_indisponible": None if perf.get("disponible") else perf.get("raison"),
        })
        for cle in ("valeur", "apports_nets", "gain", "latent", "realise", "dividendes", "frais_isoles",
                    "frais_transactions", "somme", "interets"):
            ajouter(cle, enveloppes[-1][cle])

    ecart_total = (totaux["gain"] - totaux["somme"]) if totaux.get("gain") is not None else None
    return {
        "date": tableau["date"],
        "enveloppes": enveloppes,
        "total": dict(totaux, ecart=ecart_total,
                      conforme=ecart_total is not None and abs(ecart_total) < TOLERANCE_CENTIME),
        "valeur_totale_tableau": tableau["valeur_totale"],
        "perimetre": {
            "exclus": tableau.get("exclus") or [],
            "especes_non_suivies": tableau.get("especes_non_suivies") or [],
            "especes_suivies": [e["code"] for e in enveloppes if e["especes_suivies"]],
        },
    }


# ===========================================================================
# Releves quotidiens de la transparence (historique du top par titre sous-jacent)
# ===========================================================================

TITRES_PAR_RELEVE = 40


def enregistrer_releve_transparence(perimetre, sous_jacents, date=None, heure=None):
    """Garde les TITRES_PAR_RELEVE plus gros sous-jacents du jour (remplace le releve du jour)."""
    date = date or _aujourdhui()
    heure = heure or time.strftime("%H:%M")
    lignes = []
    for s in sous_jacents[:TITRES_PAR_RELEVE]:
        cle = ((s.get("ticker") or "") or (s.get("nom") or "")).upper()
        if cle and s.get("poids") is not None:
            lignes.append((date, perimetre, cle, s.get("ticker"), s.get("nom"), float(s["poids"]), heure))
    with base.ecriture() as c:
        c.execute("DELETE FROM releves_transparence WHERE date = ? AND perimetre = ?", (date, perimetre))
        c.executemany("""INSERT OR REPLACE INTO releves_transparence (date, perimetre, cle, ticker, nom, poids, heure)
                         VALUES (?,?,?,?,?,?,?)""", lignes)
    return len(lignes)


def releve_du_jour(perimetre, date=None):
    r = base.lire_un("SELECT heure FROM releves_transparence WHERE date = ? AND perimetre = ? LIMIT 1",
                     (date or _aujourdhui(), perimetre))
    return r["heure"] if r else None


def historique_transparence(perimetre="GLOBAL", nombre=10):
    """
    Part de chaque titre sous-jacent (ETF ouverts) dans le perimetre, releve apres releve.
    Les `nombre` plus gros titres du DERNIER releve ; un titre absent d'un releve plus ancien
    (sorti du top 40 ce jour-la) y est laisse vide, jamais complete.
    """
    lignes = base.lire("SELECT date, cle, ticker, nom, poids, heure FROM releves_transparence WHERE perimetre = ? "
                       "ORDER BY date", (perimetre,))
    if not lignes:
        return {"disponible": False, "dates": [], "series": [], "raison": "Aucun relevé pour l'instant."}
    dates = sorted({l["date"] for l in lignes})
    dernier = [l for l in lignes if l["date"] == dates[-1]]
    dernier.sort(key=lambda l: -l["poids"])
    choisis = dernier[:nombre]
    par = {(l["date"], l["cle"]): l["poids"] for l in lignes}
    heures = {l["date"]: l["heure"] for l in lignes}
    return {
        "disponible": True, "perimetre": perimetre, "dates": dates, "heures": [heures.get(d) for d in dates],
        "series": [{"ticker": c["ticker"], "nom": c["nom"], "poids": [par.get((d, c["cle"])) for d in dates]} for c in choisis],
        "premier": dates[0], "nombre_releves": len(dates),
    }


def classe_instrument(ticker):
    """
    Classe d'actif d'un titre avant de saisir une transaction : Actions en direct, ETF et
    fonds, Matieres premieres, Crypto. `doute` (avec sa raison) quand la classe ne peut pas
    etre etablie avec certitude : l'utilisateur verifie (affiche en rouge).
    """
    ticker = (ticker or "").strip().upper()
    if not ticker:
        return {"classe": None, "doute": True, "raison": "Aucun titre."}
    try:
        p = marche.profil(ticker)
    except Exception:
        p = {}
    genre, nom = (p.get("type") or "").upper(), p.get("nom") or ""
    if not genre or nom == ticker and not p.get("prix"):
        return {"ticker": ticker, "classe": None, "doute": True,
                "raison": "Titre introuvable chez Yahoo : vérifiez le code (ex. MC.PA, IWDA.AS)."}
    classe = categorie(genre, nom)
    doute, raison = False, None
    vehicule = indices.est_vehicule_cote(nom)
    famille = indices.famille_hors_actions(nom)
    if classe == "Matières premières" and genre == "EQUITY":
        doute, raison = True, ("Yahoo le classe comme une action, mais son nom désigne un produit coté sur une "
                               "matière première (ETC) : vérifiez que c'est bien la matière qui est détenue.")
    elif famille == "Matières premières" and classe == "Actions en direct":
        doute, raison = True, ("Le nom évoque une matière première : s'agit-il d'une société (mines, producteur) "
                               "ou d'un produit qui détient la matière ?")
    elif genre == "EQUITY" and vehicule:
        doute, raison = True, "Yahoo le classe comme une action, mais son nom désigne un fonds coté (ETF, ETC…)."
    elif classe == "Autres":
        doute, raison = True, "Type « %s » non reconnu." % (genre or "inconnu")
    return {"ticker": ticker, "nom": nom, "type": genre, "classe": classe, "doute": doute, "raison": raison}
