# -*- coding: utf-8 -*-
"""
base.py — La memoire du logiciel : une base SQLite locale.

Tout ce que l'utilisateur saisit ou valide vit ici : comptes, instruments,
positions, transactions, notes, rattachements d'indices, reglages. Les
donnees de marche, elles, restent dans le cache (`reseau.py`) : elles se
retelechargent, une saisie ne se retrouve pas.

Choix de conception
-------------------
* `sqlite3` est dans la bibliotheque standard : aucune dependance ajoutee.
* La base est hors de OneDrive (voir `chemins.py`) : une base ouverte
  pendant une synchronisation peut etre corrompue.
* Mode WAL : les lectures ne bloquent pas l'ecriture, et une coupure en
  pleine ecriture ne laisse pas la base dans un etat incoherent.
* Une connexion par fil d'execution (le serveur est multi-fils), protegee
  par un verrou d'ecriture : SQLite n'accepte qu'un seul ecrivain a la fois,
  et on prefere attendre son tour que lever « database is locked ».
* Schema versionne par `PRAGMA user_version` : chaque migration est une
  fonction, appliquee une seule fois, dans l'ordre.
* Sauvegarde JSON horodatee a l'ouverture et a la fermeture, 10 dernieres
  conservees. Un JSON ferme ne craint pas OneDrive : le dossier de
  sauvegarde peut donc y etre place sans risque.
"""

import datetime
import json
import os
import sqlite3
import threading
import time

import chemins

NB_SAUVEGARDES = 10
DELAI_VERROU = 15.0  # secondes d'attente maximale si la base est occupee

_local = threading.local()
_verrou_ecriture = threading.RLock()
_fichier = None  # chemin de la base ouverte


class ErreurBase(Exception):
    """Erreur lisible par l'utilisateur (donnee refusee, base occupee...)."""


# ---------------------------------------------------------------------------
# Schema et migrations
# ---------------------------------------------------------------------------

def _executer_script(c, script):
    """
    Execute un script SQL instruction par instruction. `executescript()`
    validerait la transaction en cours avant de commencer, ce qui priverait
    la migration de son caractere « tout ou rien ».
    """
    tampon = ""
    for ligne in script.splitlines(True):
        tampon += ligne
        if sqlite3.complete_statement(tampon):
            c.execute(tampon)
            tampon = ""
    if tampon.strip():
        c.execute(tampon)


def _migration_1(c):
    _executer_script(c, """
    CREATE TABLE comptes (
        id          INTEGER PRIMARY KEY,
        code        TEXT NOT NULL UNIQUE,          -- CTO, PEA, CRYPTO, ...
        nom         TEXT NOT NULL,
        type        TEXT NOT NULL DEFAULT 'AUTRE', -- CTO / PEA / CRYPTO / AUTRE
        courtier    TEXT,
        devise      TEXT NOT NULL DEFAULT 'EUR',
        ordre       INTEGER NOT NULL DEFAULT 0,
        cree_le     TEXT NOT NULL
    );

    CREATE TABLE instruments (
        id                  INTEGER PRIMARY KEY,
        ticker              TEXT NOT NULL UNIQUE,  -- code Yahoo confirme
        nom                 TEXT NOT NULL,
        isin                TEXT,
        devise              TEXT,
        type                TEXT,                  -- EQUITY / ETF / CRYPTOCURRENCY ...
        place               TEXT,
        ticker_fondamentaux TEXT,                  -- ex. 005930.KS pour un GDR Samsung
        code_externe        TEXT,                  -- code d'origine (Excel/Refinitiv)
        mic                 TEXT,                  -- place d'origine (XPAR, XNAS...)
        cree_le             TEXT NOT NULL
    );

    CREATE TABLE positions_initiales (
        id              INTEGER PRIMARY KEY,
        compte_id       INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
        instrument_id   INTEGER NOT NULL REFERENCES instruments(id),
        quantite        REAL NOT NULL,
        pru             REAL,              -- prix de revient unitaire, optionnel
        devise_pru      TEXT,
        date_reference  TEXT NOT NULL,     -- AAAA-MM-JJ
        source          TEXT,
        UNIQUE (compte_id, instrument_id)
    );

    -- Quantites constatees chez le courtier a une date : elles ne servent
    -- pas au calcul, seulement a la reconciliation.
    CREATE TABLE quantites_declarees (
        id              INTEGER PRIMARY KEY,
        compte_id       INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
        instrument_id   INTEGER NOT NULL REFERENCES instruments(id),
        quantite        REAL NOT NULL,
        date            TEXT NOT NULL,
        source          TEXT,
        UNIQUE (compte_id, instrument_id, date)
    );

    CREATE TABLE transactions (
        id              INTEGER PRIMARY KEY,
        compte_id       INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
        instrument_id   INTEGER REFERENCES instruments(id),  -- NULL : mouvement d'especes
        date            TEXT NOT NULL,
        type            TEXT NOT NULL,     -- ACHAT VENTE DIVIDENDE DEPOT RETRAIT FRAIS TAXE INTERETS
        quantite        REAL,
        prix            REAL,              -- prix unitaire, devise de la transaction
        frais           REAL NOT NULL DEFAULT 0,
        taxe            REAL NOT NULL DEFAULT 0,
        montant         REAL,              -- dividende, depot, retrait, frais isoles
        devise          TEXT NOT NULL DEFAULT 'EUR',
        taux_change     REAL,              -- EUR pour 1 unite de `devise`
        id_externe      TEXT UNIQUE,       -- dedoublonnage des imports
        source          TEXT,
        note            TEXT,
        cree_le         TEXT NOT NULL
    );
    CREATE INDEX transactions_compte ON transactions (compte_id, date);

    CREATE TABLE watchlists (
        id          INTEGER PRIMARY KEY,
        nom         TEXT NOT NULL,
        ordre       INTEGER NOT NULL DEFAULT 0,
        colonnes    TEXT,                  -- JSON : colonnes affichees
        cree_le     TEXT NOT NULL
    );

    CREATE TABLE watchlist_titres (
        id              INTEGER PRIMARY KEY,
        watchlist_id    INTEGER NOT NULL REFERENCES watchlists(id) ON DELETE CASCADE,
        ticker          TEXT NOT NULL,
        ordre           INTEGER NOT NULL DEFAULT 0,
        couleur         TEXT,
        UNIQUE (watchlist_id, ticker)
    );

    CREATE TABLE notes (
        id          INTEGER PRIMARY KEY,
        ticker      TEXT NOT NULL,
        texte       TEXT NOT NULL,
        date        TEXT NOT NULL
    );
    CREATE INDEX notes_ticker ON notes (ticker, date);

    CREATE TABLE correspondances (
        ticker      TEXT PRIMARY KEY,
        indice_id   TEXT NOT NULL,
        date        TEXT NOT NULL
    );

    CREATE TABLE reglages (
        cle         TEXT PRIMARY KEY,
        valeur      TEXT NOT NULL          -- JSON
    );
    """)

    # Reprise des rattachements manuels de l'ancienne version (fichier JSON)
    try:
        with open(chemins.FICHIER_CORRESPONDANCES, "r", encoding="utf-8") as f:
            anciennes = json.load(f)
    except (OSError, ValueError):
        anciennes = {}
    for ticker, indice in (anciennes or {}).items():
        if ticker and indice:
            c.execute("INSERT OR REPLACE INTO correspondances VALUES (?,?,?)",
                      (ticker.upper(), indice, _maintenant()))

    # Enveloppes de depart : elles existent chez l'utilisateur, autant les
    # creer d'emblee. D'autres peuvent etre ajoutees librement.
    # Papers : un seul compte, celui du paper trading.
    depart = ((("PAPER", "Compte de paper trading", "CTO"),) if chemins.EDITION == "papers" else (
        ("CTO", "Compte-titres ordinaire", "CTO"),
        ("PEA", "Plan d'épargne en actions", "PEA"),
        ("CRYPTO", "Crypto-actifs", "CRYPTO")))
    for ordre, (code, nom, genre) in enumerate(depart):
        c.execute("INSERT INTO comptes (code, nom, type, ordre, cree_le) VALUES (?,?,?,?,?)",
                  (code, nom, genre, ordre, _maintenant()))


def _migration_2(c):
    """
    Phase 3 et retours de la phase 2 :
    * `instruments.exclu` : titre conserve mais exclu des calculs (valeur,
      poids, performance). Active d'office pour les titres non cotes, dont
      la seule valeur connue est le prix paye.
    * `comptes.suivre_especes` : compter ou non le solde especes reconstitue.
      Desactive par defaut : un solde rebati depuis un export peut etre
      incomplet (paiements par carte, operations non exportees).
    * `graphiques_epingles` : graphiques du constructeur, epingles sur la
      page d'une societe.
    """
    _executer_script(c, """
    ALTER TABLE instruments ADD COLUMN exclu INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE comptes ADD COLUMN suivre_especes INTEGER NOT NULL DEFAULT 0;
    UPDATE instruments SET exclu = 1 WHERE type = 'NON_COTE';
    CREATE TABLE graphiques_epingles (
        id          INTEGER PRIMARY KEY,
        ticker      TEXT NOT NULL,
        titre       TEXT NOT NULL,
        config      TEXT NOT NULL,          -- JSON : metriques, frequence, type, societes
        ordre       INTEGER NOT NULL DEFAULT 0,
        cree_le     TEXT NOT NULL
    );
    CREATE INDEX graphiques_ticker ON graphiques_epingles (ticker, ordre);
    """)


def _migration_3(c):
    """
    Watchlists modifiables depuis le telephone (fusion « derniere modification
    gagnante ») : chaque decision prise sur le PC est horodatee (secondes
    depuis 1970, UTC) pour etre comparee a celles du telephone.
    * `watchlist_titres.modifie_le` : ajout du titre ;
    * `watchlists.ordre_modifie_le` : dernier reordonnancement des titres ;
    * `watchlist_retraits` : titres retires (sinon un retrait ne laisse aucune
      trace a comparer a un ajout plus ancien fait sur le telephone).
    """
    _executer_script(c, """
    ALTER TABLE watchlist_titres ADD COLUMN modifie_le REAL;
    ALTER TABLE watchlists ADD COLUMN ordre_modifie_le REAL;
    CREATE TABLE watchlist_retraits (
        watchlist_id    INTEGER NOT NULL REFERENCES watchlists(id) ON DELETE CASCADE,
        ticker          TEXT NOT NULL,
        retire_le       REAL NOT NULL,
        PRIMARY KEY (watchlist_id, ticker)
    );
    """)


def _migration_4(c):
    """Heure d'execution facultative d'une transaction (HH:MM, heure de Paris) : place
    l'operation au bon instant dans la courbe a plusieurs points par jour."""
    _executer_script(c, "ALTER TABLE transactions ADD COLUMN heure TEXT;")


def _migration_5(c):
    """Releves quotidiens de la transparence (historique de l'exposition reelle par titre) :
    les compositions passees des ETF ne sont publiees nulle part, on les garde donc nous-memes,
    un releve par jour et par perimetre (les plus gros titres)."""
    _executer_script(c, """
    CREATE TABLE releves_transparence (
        date        TEXT NOT NULL,
        perimetre   TEXT NOT NULL,
        cle         TEXT NOT NULL,
        ticker      TEXT,
        nom         TEXT,
        poids       REAL NOT NULL,
        heure       TEXT,
        PRIMARY KEY (date, perimetre, cle)
    );
    """)


def _migration_6(c):
    """Enveloppe cloturee (plus aucun titre ni espece) : gardee pour l'historique et la
    performance passee, mais retiree des listes d'enveloppes actives. NULL = active."""
    _executer_script(c, "ALTER TABLE comptes ADD COLUMN cloture_le TEXT;")


def _migration_7(c):
    """Details optionnels d'un titre, saisis par l'utilisateur : pays de rattachement choisi
    (Airbus : siege aux Pays-Bas, rattache a la France), objectifs de cours, conviction,
    date de revue. La these reste dans `notes` (journal date)."""
    _executer_script(c, """
    CREATE TABLE details_titres (
        ticker          TEXT PRIMARY KEY,
        pays            TEXT,              -- code ISO a 2 lettres ; NULL : pays du siege (Yahoo)
        objectif_haut   REAL,              -- cours vise a la hausse, devise de cotation du titre
        objectif_bas    REAL,              -- seuil a la baisse (stop mental, reevaluation)
        conviction      INTEGER,           -- 1 a 5
        date_revue      TEXT,              -- AAAA-MM-JJ : revoir la these a cette date
        modifie_le      TEXT NOT NULL
    );
    """)


def _migration_8(c):
    """Cours d'un titre fournis par l'utilisateur (fichier date ; cours), pour un titre que
    Yahoo ne cote plus ou pas : releve du courtier, autre site. La source est gardee."""
    _executer_script(c, """
    CREATE TABLE cours_importes (
        ticker      TEXT NOT NULL,
        date        TEXT NOT NULL,
        prix        REAL NOT NULL,      -- cours tel que cote a cette date (devise du titre)
        source      TEXT NOT NULL,
        importe_le  TEXT NOT NULL,
        PRIMARY KEY (ticker, date)
    );
    """)


def _migration_9(c):
    """Journal des fichiers de transactions importes. Une transaction peut figurer dans plusieurs
    fichiers (export plus recent du meme compte) : on garde tous les liens, et supprimer un
    fichier ne retire que les transactions qu'aucun autre fichier ne contient."""
    _executer_script(c, """
    CREATE TABLE fichiers_importes (
        id          INTEGER PRIMARY KEY,
        fichier     TEXT,                  -- nom du fichier ; NULL : import anterieur au journal
        source      TEXT NOT NULL,         -- cle de import_courtiers.ADAPTATEURS
        importe_le  TEXT NOT NULL
    );
    CREATE TABLE fichiers_transactions (
        fichier_id      INTEGER NOT NULL REFERENCES fichiers_importes(id) ON DELETE CASCADE,
        transaction_id  INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
        PRIMARY KEY (fichier_id, transaction_id)
    );
    CREATE INDEX fichiers_transactions_t ON fichiers_transactions (transaction_id);
    """)


MIGRATIONS = [_migration_1, _migration_2, _migration_3, _migration_4, _migration_5, _migration_6, _migration_7,
              _migration_8, _migration_9]
VERSION_SCHEMA = len(MIGRATIONS)


def _maintenant():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _migrer(c):
    version = c.execute("PRAGMA user_version").fetchone()[0]
    if version > VERSION_SCHEMA:
        raise ErreurBase(
            "La base a ete creee par une version plus recente du logiciel "
            "(schema %d, attendu %d). Mettez le logiciel a jour." % (version, VERSION_SCHEMA))
    for numero in range(version, VERSION_SCHEMA):
        c.execute("BEGIN IMMEDIATE")  # une transaction par migration : tout ou rien
        try:
            MIGRATIONS[numero](c)
            c.execute("PRAGMA user_version = %d" % (numero + 1))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise


# ---------------------------------------------------------------------------
# Connexion
# ---------------------------------------------------------------------------

def _nouvelle_connexion(fichier):
    c = sqlite3.connect(fichier, timeout=DELAI_VERROU, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode = WAL")
    c.execute("PRAGMA foreign_keys = ON")
    c.execute("PRAGMA busy_timeout = %d" % int(DELAI_VERROU * 1000))
    return c


def ouvrir(fichier=None, sauvegarder=True):
    """
    Ouvre (ou cree) la base et applique les migrations en attente.
    A appeler une fois au demarrage. Retourne le chemin de la base.
    """
    global _fichier
    fermer(sauvegarder=False)
    _fichier = fichier or chemins.FICHIER_BASE
    os.makedirs(os.path.dirname(_fichier), exist_ok=True)
    c = connexion()
    with _verrou_ecriture:
        _migrer(c)
    if sauvegarder:
        sauvegarde_auto("ouverture")
    return _fichier


def connexion():
    """Connexion propre au fil d'execution courant."""
    if _fichier is None:
        raise ErreurBase("La base n'est pas ouverte.")
    c = getattr(_local, "connexion", None)
    if c is None or getattr(_local, "fichier", None) != _fichier:
        c = _nouvelle_connexion(_fichier)
        _local.connexion = c
        _local.fichier = _fichier
        _connexions.append(c)
    return c


_connexions = []


def fermer(sauvegarder=True):
    """Sauvegarde puis ferme toutes les connexions."""
    global _fichier
    if _fichier and sauvegarder:
        try:
            sauvegarde_auto("fermeture")
        except Exception:
            pass
    for c in _connexions:
        try:
            c.close()
        except Exception:
            pass
    _connexions.clear()
    _local.__dict__.clear()
    _fichier = None


def lire(sql, parametres=()):
    """Liste de dictionnaires."""
    return [dict(r) for r in connexion().execute(sql, parametres).fetchall()]


def lire_un(sql, parametres=()):
    r = connexion().execute(sql, parametres).fetchone()
    return dict(r) if r else None


class ecriture:
    """
    Bloc d'ecriture transactionnel :

        with base.ecriture() as c:
            c.execute(...)

    Tout est valide ensemble, ou rien en cas d'erreur. Le verrou garantit
    qu'un seul fil ecrit a la fois ; si un autre programme tient la base,
    SQLite attend jusqu'a DELAI_VERROU avant d'abandonner proprement.
    """

    def __enter__(self):
        _verrou_ecriture.acquire()
        self.c = connexion()
        try:
            self.c.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:
            _verrou_ecriture.release()
            raise ErreurBase("Base occupée par un autre programme, réessayez (%s)." % e)
        return self.c

    def __exit__(self, genre, valeur, trace):
        try:
            if genre is None:
                self.c.execute("COMMIT")
            else:
                self.c.execute("ROLLBACK")
        finally:
            _verrou_ecriture.release()
        if isinstance(valeur, sqlite3.IntegrityError):
            raise ErreurBase("Donnée refusée par la base : %s" % valeur) from valeur
        return False


# ---------------------------------------------------------------------------
# Reglages
# ---------------------------------------------------------------------------

REGLAGES_DEFAUT = {
    "watchlist_active": None,
    "devise_reference": "EUR",
    "dossier_sauvegardes": None,     # None = chemins.DOSSIER_SAUVEGARDES_DEFAUT
    "perimetre_transparence": "GLOBAL",
    # Section « Marchés » du telephone : symboles Yahoo verifies le 19/10/2026
    "indices_suivis": [
        {"ticker": "^GSPC", "nom": "S&P 500"}, {"ticker": "^IXIC", "nom": "Nasdaq"},
        {"ticker": "^FCHI", "nom": "CAC 40"}, {"ticker": "^STOXX", "nom": "STOXX 600"},
        {"ticker": "BTC-EUR", "nom": "Bitcoin"}, {"ticker": "GC=F", "nom": "Or (once, contrat à terme)"},
    ],
}


def reglage(cle, defaut=None):
    r = lire_un("SELECT valeur FROM reglages WHERE cle = ?", (cle,))
    if r is None:
        return REGLAGES_DEFAUT.get(cle, defaut)
    try:
        return json.loads(r["valeur"])
    except ValueError:
        return defaut


def reglages():
    sortie = dict(REGLAGES_DEFAUT)
    for r in lire("SELECT cle, valeur FROM reglages"):
        try:
            sortie[r["cle"]] = json.loads(r["valeur"])
        except ValueError:
            pass
    return sortie


def definir_reglage(cle, valeur):
    with ecriture() as c:
        c.execute("INSERT OR REPLACE INTO reglages VALUES (?, ?)",
                  (cle, json.dumps(valeur, ensure_ascii=False)))


# ---------------------------------------------------------------------------
# Correspondances d'indices (remplacent correspondances_manuelles.json)
# ---------------------------------------------------------------------------

def correspondances():
    return {r["ticker"]: r["indice_id"]
            for r in lire("SELECT ticker, indice_id FROM correspondances")}


def enregistrer_correspondance(ticker, indice_id):
    with ecriture() as c:
        if indice_id:
            c.execute("INSERT OR REPLACE INTO correspondances VALUES (?,?,?)",
                      (ticker.upper(), indice_id, _maintenant()))
        else:
            c.execute("DELETE FROM correspondances WHERE ticker = ?", (ticker.upper(),))
    return correspondances()


# ---------------------------------------------------------------------------
# Export, import, sauvegardes
# ---------------------------------------------------------------------------

TABLES = ("comptes", "instruments", "positions_initiales", "quantites_declarees",
          "transactions", "watchlists", "watchlist_titres", "watchlist_retraits", "notes",
          "correspondances", "reglages", "graphiques_epingles", "releves_transparence", "details_titres",
          "cours_importes", "fichiers_importes", "fichiers_transactions")


def exporter():
    """Toute la base sous forme d'un dictionnaire JSON-compatible."""
    return {
        "format": "looktrough-base",
        "version_schema": VERSION_SCHEMA,
        "date": _maintenant(),
        "tables": {t: lire("SELECT * FROM %s" % t) for t in TABLES},
    }


def importer(donnees):
    """
    Remplace tout le contenu de la base par un export. Une sauvegarde de
    l'etat courant est faite juste avant : l'operation reste reversible.
    """
    if not isinstance(donnees, dict) or donnees.get("format") != "looktrough-base":
        raise ErreurBase("Ce fichier n'est pas un export de base Looktrough.")
    if (donnees.get("version_schema") or 0) > VERSION_SCHEMA:
        raise ErreurBase("Export produit par une version plus récente du logiciel.")
    tables = donnees.get("tables") or {}
    sauvegarde_auto("avant-import")
    with ecriture() as c:
        c.execute("PRAGMA defer_foreign_keys = ON")
        for t in reversed(TABLES):
            c.execute("DELETE FROM %s" % t)
        for t in TABLES:
            colonnes_valides = {r[1] for r in c.execute("PRAGMA table_info(%s)" % t)}
            for ligne in tables.get(t) or []:
                cles = [k for k in ligne if k in colonnes_valides]
                if not cles:
                    continue
                c.execute("INSERT INTO %s (%s) VALUES (%s)" % (
                    t, ",".join(cles), ",".join("?" * len(cles))),
                    [ligne[k] for k in cles])
    return {t: len(tables.get(t) or []) for t in TABLES}


def dossier_sauvegardes():
    return reglage("dossier_sauvegardes") or chemins.DOSSIER_SAUVEGARDES_DEFAUT


def sauvegarde_auto(motif):
    """Ecrit un JSON horodate et ne garde que les NB_SAUVEGARDES derniers."""
    dossier = dossier_sauvegardes()
    os.makedirs(dossier, exist_ok=True)
    horodatage = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    nom = "looktrough-%s-%s.json" % (horodatage, motif)
    chemin = os.path.join(dossier, nom)
    temporaire = chemin + ".tmp"
    with open(temporaire, "w", encoding="utf-8") as f:
        json.dump(exporter(), f, ensure_ascii=False, indent=1)
    os.replace(temporaire, chemin)  # jamais de sauvegarde a moitie ecrite

    fichiers = sorted(n for n in os.listdir(dossier)
                      if n.startswith("looktrough-") and n.endswith(".json"))
    for ancien in fichiers[:-NB_SAUVEGARDES]:
        try:
            os.remove(os.path.join(dossier, ancien))
        except OSError:
            pass
    return chemin


def liste_sauvegardes():
    dossier = dossier_sauvegardes()
    try:
        noms = sorted((n for n in os.listdir(dossier)
                       if n.startswith("looktrough-") and n.endswith(".json")), reverse=True)
    except OSError:
        return []
    return [{"nom": n, "taille": os.path.getsize(os.path.join(dossier, n)),
             "date": time.strftime("%d/%m/%Y %H:%M:%S",
                                   time.localtime(os.path.getmtime(os.path.join(dossier, n))))}
            for n in noms]
