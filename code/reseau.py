# -*- coding: utf-8 -*-
"""
reseau.py — Couche reseau : telechargements, cache disque, session Yahoo.

Tout passe par ici. Aucun autre module n'appelle Internet directement.
Interet : un seul endroit pour gerer les erreurs, les delais, le cache
et le "crumb" de Yahoo Finance.
"""

import gzip
import hashlib
import http.cookiejar
import io
import json
import re
import os
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import chemins

DOSSIER_CACHE = chemins.DOSSIER_CACHE

NAVIGATEUR = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

ENTETES = {
    "User-Agent": NAVIGATEUR,
    "Accept": "*/*",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate",
}

# Durees de vie du cache, en secondes
TTL_COURT = 60 * 30          # cotations : 30 min
TTL_MOYEN = 60 * 60 * 12     # compositions d'indices : 12 h
TTL_LONG = 60 * 60 * 24 * 3  # macro, profils : 3 jours

_verrou = threading.Lock()
_session = {"opener": None, "crumb": None, "horodatage": 0}


class ErreurReseau(Exception):
    """Levee quand une source est injoignable apres toutes les tentatives."""


TAILLE_MAX_REPONSE = 300 * 1024 * 1024      # recue ou decompressee


def _verifier_adresse(url):
    """HTTPS seulement : ni connexion en clair, ni fichier du PC (file:) qu'une source designerait."""
    if not str(url).lower().startswith("https://"):
        raise ErreurReseau("Adresse refusée (HTTPS seulement) : %s" % str(url).split("?")[0])


class _Redirections(urllib.request.HTTPRedirectHandler):
    """Redirections suivies en HTTPS seulement, et jamais vers un autre site avec un jeton d'acces."""

    def redirect_request(self, requete, fp, code, msg, entetes, nouvelle):
        _verifier_adresse(nouvelle)
        if requete.has_header("Authorization") and \
                urllib.parse.urlparse(nouvelle).netloc != urllib.parse.urlparse(requete.full_url).netloc:
            raise ErreurReseau("Redirection vers un autre site refusée (jeton d'accès).")
        return super().redirect_request(requete, fp, code, msg, entetes, nouvelle)


# ---------------------------------------------------------------------------
# Cache disque
# ---------------------------------------------------------------------------

# Donnees longues a reunir et qui ne se perimment pas : pays des societes, places de
# cotation (OpenFIGI), dernier tableau macro, controle des cours. Rangees a part :
# « vider le cache » (cours, profils...) ne les efface pas.
PREFIXES_DURABLES = ("pays:", "figi:", "macro:", "controle:", "archive:")


def _chemin_cache(cle):
    empreinte = hashlib.sha256(cle.encode("utf-8")).hexdigest()[:32]
    if cle.startswith(PREFIXES_DURABLES):
        return os.path.join(DOSSIER_CACHE, "durable", empreinte + ".json")
    return os.path.join(DOSSIER_CACHE, empreinte + ".json")


def _lire_entree(cle):
    """
    Lit une entree de cache : {"t": horodatage d'ecriture, "v": valeur}.

    L'heure d'ecriture est stockee DANS le fichier, et non lue sur sa date de
    modification : une copie de dossier ou une synchronisation OneDrive
    rajeunit cette date, et des donnees vieilles de plusieurs semaines
    passaient alors pour fraiches. Les fichiers de l'ancien format (sans
    horodatage) sont consideres comme perimes.
    """
    try:
        with open(_chemin_cache(cle), "r", encoding="utf-8") as f:
            entree = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(entree, dict) or "t" not in entree or "v" not in entree:
        return None
    return entree


def lire_cache(cle, ttl):
    """Retourne la valeur en cache si elle existe et n'est pas perimee."""
    entree = _lire_entree(cle)
    if entree is None or time.time() - entree["t"] > ttl:
        return None
    return entree["v"]


def lire_cache_perime(cle):
    """
    Derniere valeur connue, meme perimee, avec son heure d'ecriture.
    Sert au fonctionnement hors ligne : mieux vaut afficher un cours d'hier,
    date d'hier, que rien du tout. Retourne (valeur, horodatage) ou (None, None).
    """
    entree = _lire_entree(cle)
    if entree is None:
        return None, None
    return entree["v"], entree["t"]


def ecrire_cache(cle, valeur):
    try:
        chemin = _chemin_cache(cle)
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        with open(chemin, "w", encoding="utf-8") as f:
            json.dump({"t": time.time(), "v": valeur}, f)
    except (OSError, TypeError, ValueError):
        pass  # un cache qui echoue ne doit jamais casser l'analyse


def vider_cache(tout=False):
    """Supprime le cache disque (bouton « Vider le cache »). Les donnees durables
    (PREFIXES_DURABLES) restent, sauf `tout=True`."""
    n = 0
    for dossier in [DOSSIER_CACHE] + ([os.path.join(DOSSIER_CACHE, "durable")] if tout else []):
        try:
            noms = os.listdir(dossier)
        except OSError:
            continue
        for nom in noms:
            if nom.endswith(".json"):
                try:
                    os.remove(os.path.join(dossier, nom))
                    n += 1
                except OSError:
                    pass
    with _verrou:
        _session["crumb"] = None
        _session["horodatage"] = 0
        _session["echec"] = 0
    return n


# ---------------------------------------------------------------------------
# Telechargement
# ---------------------------------------------------------------------------

def _certificats_mac():
    """
    Certificats racines du Mac, lus dans son trousseau systeme par l'outil
    `security` (fourni avec macOS). Un Python embarque dans une application
    Mac ne voit pas ce trousseau : son OpenSSL cherche les certificats a un
    emplacement de la machine de fabrication, absent chez l'utilisateur, et
    toute connexion HTTPS echouerait (« certificate verify failed »).
    """
    try:
        import subprocess
        pem = subprocess.run(["/usr/bin/security", "find-certificate", "-a", "-p",
                              "/System/Library/Keychains/SystemRootCertificates.keychain"],
                             capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return []
    return re.findall(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", pem, re.S)


def _contexte_ssl():
    try:
        contexte = ssl.create_default_context()
    except Exception:
        return None
    if sys.platform == "darwin":
        for certificat in _certificats_mac():
            try:
                contexte.load_verify_locations(cadata=certificat)
            except (ssl.SSLError, ValueError):
                pass                       # un certificat illisible n'empeche pas les autres
    return contexte


def _opener():
    with _verrou:
        if _session["opener"] is None:
            pot = http.cookiejar.CookieJar()
            _session["opener"] = urllib.request.build_opener(
                urllib.request.HTTPCookieProcessor(pot),
                urllib.request.HTTPSHandler(context=_contexte_ssl()),
                _Redirections(),
            )
        return _session["opener"]


def _contenu(reponse):
    """Corps d'une reponse, decompresse ; refuse au-dela de TAILLE_MAX_REPONSE (memoire du PC)."""
    brut = reponse.read(TAILLE_MAX_REPONSE + 1)
    if reponse.headers.get("Content-Encoding") == "gzip":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(brut)) as f:
                brut = f.read(TAILLE_MAX_REPONSE + 1)
        except (OSError, EOFError):
            pass
    if len(brut) > TAILLE_MAX_REPONSE:
        raise ErreurReseau("Réponse trop volumineuse.")
    return brut


HOTES_YAHOO = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")


def _autre_hote(url):
    """Meme demande a l'autre serveur de Yahoo (query1 / query2 servent les memes donnees)."""
    for a, b in (HOTES_YAHOO, HOTES_YAHOO[::-1]):
        if url.startswith("https://" + a + "/"):
            return "https://" + b + url[len("https://" + a):]
    return url


def _attente(erreur, essai):
    """Secondes avant un nouvel essai : 429 (trop de demandes) attend ce que la source demande, 5 s au plus."""
    if getattr(erreur, "code", None) == 429:
        try:
            return min(5.0, max(1.0, float(erreur.headers.get("Retry-After"))))
        except (TypeError, ValueError, AttributeError):
            return 1.5 * (essai + 1)
    return 0.6 * (essai + 1)


def telecharger(url, entetes=None, delai=30, tentatives=3, brut=False):
    """
    Telecharge une URL. Reessaie en cas d'erreur passagere.
    brut=True -> retourne des octets, sinon du texte decode.
    """
    _verifier_adresse(url)
    h = dict(ENTETES)
    if entetes:
        h.update(entetes)

    derniere = None
    for essai in range(tentatives):
        try:
            requete = urllib.request.Request(url, headers=h)
            with _opener().open(requete, timeout=delai) as reponse:
                contenu = _contenu(reponse)
            return contenu if brut else contenu.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            derniere = e
            # 404 / 401 / 403 : inutile d'insister
            if e.code in (400, 401, 403, 404, 410):
                break
        except ErreurReseau:
            raise
        except Exception as e:
            derniere = e
        if essai < tentatives - 1:
            time.sleep(_attente(derniere, essai))
            url = _autre_hote(url)

    raise ErreurReseau("%s -> %s" % (url.split("?")[0], derniere))


def envoyer(url, corps, methode="POST", entetes=None, delai=60, tentatives=2):
    """
    Envoie des donnees (PUT/POST) et retourne (code HTTP, texte de la reponse).
    Sert a l'acces mobile : publication du Worker et depot de l'instantane
    CHIFFRE. Les erreurs HTTP sont rendues telles quelles (l'appelant les
    explique) ; seules les erreurs de connexion sont reessayees.
    """
    _verifier_adresse(url)
    if isinstance(corps, str):
        corps = corps.encode("utf-8")
    h = {"User-Agent": "Looktrough (logiciel personnel)", "Accept": "application/json"}
    if entetes:
        h.update(entetes)
    derniere = None
    for essai in range(tentatives):
        try:
            requete = urllib.request.Request(url, data=None if methode in ("GET", "HEAD") else corps,
                                             headers=h, method=methode)
            with _opener().open(requete, timeout=delai) as reponse:
                return reponse.status, _contenu(reponse).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            try:
                texte = e.read().decode("utf-8", errors="replace")
            except Exception:
                texte = ""
            return e.code, texte
        except ErreurReseau:
            raise
        except Exception as e:
            derniere = e
            time.sleep(0.8 * (essai + 1))
    raise ErreurReseau("%s -> %s" % (url.split("?")[0], derniere))


def telecharger_json(url, entetes=None, delai=30, tentatives=3):
    texte = telecharger(url, entetes, delai, tentatives)
    try:
        return json.loads(texte)
    except ValueError as e:
        raise ErreurReseau("Reponse illisible depuis %s : %s" % (url.split("?")[0], e))


def json_cache(cle, url, ttl=TTL_MOYEN, entetes=None, delai=30):
    """Telechargement JSON avec cache. Le coeur du fonctionnement hors-ligne."""
    valeur = lire_cache(cle, ttl)
    if valeur is not None:
        return valeur
    valeur = telecharger_json(url, entetes=entetes, delai=delai)
    ecrire_cache(cle, valeur)
    return valeur


# ---------------------------------------------------------------------------
# Session Yahoo Finance (cookie + crumb)
# ---------------------------------------------------------------------------

_verrou_crumb = threading.Lock()
DELAI_APRES_ECHEC = 300  # apres un echec, on ne renegocie pas avant 5 min


def _crumb_valide(jeton):
    return bool(jeton) and len(jeton) < 40 and "<" not in jeton


def crumb_yahoo():
    """
    Yahoo exige un jeton "crumb" pour ses donnees detaillees.
    On l'obtient en visitant d'abord une page qui pose le cookie,
    puis en demandant le jeton. Il est garde 1 h en memoire.

    Une seule negociation a la fois : sans ce verrou, les six fils qui
    telechargent les profils en parallele negociaient chacun leur jeton
    (trois amorces chacun) — mesure : ~25 s perdues sur une analyse.
    On s'arrete aussi a la premiere amorce qui suffit, et un echec est
    memorise quelques minutes au lieu d'etre retente a chaque requete.
    """
    with _verrou:
        if _session["crumb"] and time.time() - _session["horodatage"] < 3600:
            return _session["crumb"]
        if not _session["crumb"] and time.time() - _session.get("echec", 0) < DELAI_APRES_ECHEC:
            return ""

    with _verrou_crumb:
        with _verrou:  # un autre fil l'a peut-etre obtenu pendant l'attente
            if _session["crumb"] and time.time() - _session["horodatage"] < 3600:
                return _session["crumb"]

        jeton = ""
        for amorce in ("https://fc.yahoo.com",
                       "https://finance.yahoo.com",
                       "https://login.yahoo.com"):
            try:
                telecharger(amorce, delai=12, tentatives=1)
            except Exception:
                pass  # cette requete echoue souvent (403) mais pose quand meme le cookie
            try:
                jeton = telecharger("https://query2.finance.yahoo.com/v1/test/getcrumb",
                                    delai=15, tentatives=2).strip()
            except ErreurReseau:
                jeton = ""
            if _crumb_valide(jeton):
                break

        with _verrou:
            if _crumb_valide(jeton):
                _session["crumb"] = jeton
                _session["horodatage"] = time.time()
                return jeton
            _session["echec"] = time.time()
        return ""


_verrous_cles = {}


def verrou_cle(cle):
    """
    Verrou propre a une ressource : deux fils qui veulent le meme fichier
    au meme moment attendent l'un l'autre au lieu de le telecharger deux
    fois (ex. MSCI Europe demande a la fois pour EABE et pour le STOXX 600).
    """
    with _verrou:
        return _verrous_cles.setdefault(cle, threading.Lock())


def oublier_crumb():
    """Jeton refuse par Yahoo (401 « Invalid Crumb », souvent apres une mise en veille du PC) :
    on l'oublie pour en negocier un neuf a la requete suivante, sans attendre son heure de vie."""
    with _verrou:
        _session["crumb"] = None
        _session["echec"] = 0


def refus_crumb(erreur):
    """L'erreur est-elle un refus d'acces Yahoo (jeton perime) plutot qu'une absence de donnees ?"""
    texte = str(erreur)
    return " 401" in texte or "Unauthorized" in texte or "Invalid Crumb" in texte


def url_yahoo(chemin, parametres):
    """Construit une URL Yahoo en y ajoutant le crumb si disponible."""
    p = dict(parametres)
    jeton = crumb_yahoo()
    if jeton:
        p["crumb"] = jeton
    return chemin + "?" + urllib.parse.urlencode(p)
