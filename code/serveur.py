# -*- coding: utf-8 -*-
"""
serveur.py — Petit serveur web local.

Le logiciel s'affiche dans le navigateur, mais TOUT tourne sur la machine :
le serveur n'ecoute que sur 127.0.0.1 (il est donc invisible depuis le
reseau local et depuis Internet). Les donnees saisies sont conservees dans
la base locale (`base.py`), hors du dossier synchronise.

Pourquoi un navigateur plutot qu'une fenetre classique ? Parce que c'est le
seul moyen d'avoir une interface correcte sans imposer d'installation :
Python suffit, et le navigateur est deja la.
"""

import base64
import json
import mimetypes
import os
import posixpath
import re
import socket
import threading
import time
import traceback
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import base
import chemins
import controle_cours
import controles
import decouvrir
import logos
import maj
import entreprises
import fenetre
import fondamentaux_lignes
import import_courtiers
import import_excel
import indices
import marche
import mobile
import patrimoine
import pays
import rapport
import reseau
import securite
import watchlists
from version import VERSION

DOSSIER_WEB = chemins.DOSSIER_WEB
TAILLE_MAX = 2 * 1024 * 1024  # 2 Mo de corps de requete au maximum...
TAILLE_MAX_IMPORT = 30 * 1024 * 1024  # ...sauf pour les fichiers importes et la restauration

# Reglages modifiables depuis l'interface (liste fermee)
REGLAGES_MODIFIABLES = ("dossier_sauvegardes", "perimetre_transparence",
                        "colonnes_patrimoine", "watchlist_active", "mobile_synchro_auto",
                        "soldes_courtier")

# Apercu local de l'application mobile : dernier paquet CHIFFRE et dernier bloc
# CHIFFRE de modifications du telephone, en memoire seulement
_apercu = {"paquet": None, "modifications": None}


def _instantane_mobile():
    """Instantane en clair, pour le navigateur du PC qui va le chiffrer (jamais envoye tel quel)."""
    transparences = {cle.split("|")[0]: v["resultat"] for cle, v in _transparences.items()}
    if not transparences:
        try:
            r = _transparence({"perimetre": base.reglage("perimetre_transparence") or "GLOBAL", "depuis": "1A"})
            transparences = {r["perimetre"]: r}
        except Exception:
            transparences = {}
    try:
        historique = historique_capital()
    except Exception:
        historique = None
    try:
        intrajour = historique_intrajour()
    except Exception:
        intrajour = None
    fins = {}
    for finesse in ("1S",):              # « 1 semaine » (« 1J » : calcule en direct par le telephone)
        try:
            fins[finesse] = _alleger_courbe_fine(historique_intrajour(False, finesse))
        except Exception:
            pass
    try:
        pays_global = repartition_pays("GLOBAL")
    except Exception:
        pays_global = None
    return mobile.construire_instantane(transparences, historique, intrajour, pays_global, fins)


def _hors_seance_apercu(h):
    return {"prix": h["prix"], "variation_pct": h["variation_pct"], "heure": h["heure"]} if h else None


def _cotations_apercu(symboles):
    """Meme reponse que /api/cotations du Worker, servie par le PC (apercu local)."""
    q = marche.lot_cotations([s for s in symboles if s][:40], fraicheur=60)
    sortie = {}
    for s in symboles:
        c = q.get(s)
        sortie[s] = ({"prix": c.get("prix"), "veille": c.get("cloture_veille"), "devise": c.get("devise"),
                      "heure": c.get("heure_cotation"), "decalage": c.get("decalage_place"),
                      "nom": c.get("nom"), "place": c.get("place"), "etat": c.get("etat_marche"),
                      "pre": _hors_seance_apercu(c.get("pre_marche")), "post": _hors_seance_apercu(c.get("apres_marche")),
                      "source": "quote"}
                     if c and c.get("prix") is not None else {"erreur": "introuvable"})
    return {"source": "Yahoo Finance via le PC (aperçu local)", "horodatage": int(time.time() * 1000), "cotations": sortie}


def _jour_apercu(symboles):
    """Meme reponse que /api/jour du Worker (barres de 15 minutes), pour l'apercu local."""
    def une(s):
        try:
            nuit = s.endswith("=X") or re.search(r"-[A-Z]{3}$", s)
            b = marche.barres_du_jour(s, "2d" if nuit else "1d")
        except Exception as e:
            return s, {"erreur": str(e)}
        return s, b
    with ThreadPoolExecutor(max_workers=6) as pool:
        return {"source": "Yahoo Finance via le PC (aperçu local)", "jour": dict(pool.map(une, symboles[:20]))}


PERIODES_GRAPHIQUE_MOBILE = {"1M": "1M", "6M": "6M", "1A": "1A", "5A": "5A"}


def _graphique_apercu(symbole, periode):
    c = entreprises.cours(symbole, PERIODES_GRAPHIQUE_MOBILE.get(periode, "6M"))
    return {"symbole": symbole, "periode": periode, "devise": c.get("devise"), "temps": c["temps"], "prix": c["prix"]}


_serveur = {"instance": None}
# Le premier tableau de bord passe avant les precalculs (transparence...) : ils
# ne se disputent plus la connexion pendant que l'utilisateur attend.
_premier_tableau = threading.Event()


def _fichier_envoye(corps):
    """Le navigateur envoie les fichiers en base64 (champ `contenu`)."""
    contenu = corps.get("contenu") or ""
    if contenu.startswith("data:") and "," in contenu[:200]:
        contenu = contenu.split(",", 1)[1]
    try:
        return base64.b64decode(contenu, validate=False)
    except (ValueError, TypeError):
        raise ValueError("Fichier envoyé illisible.")


def _instrument_depuis_ticker(ticker):
    """Retrouve ou cree un instrument a partir d'un ticker Yahoo verifie."""
    ticker = (ticker or "").strip().upper()
    existant = patrimoine.instrument_par_ticker(ticker)
    if existant:
        return existant["id"]
    q = marche.lot_cotations([ticker]).get(ticker)
    if not q:
        raise base.ErreurBase("Ticker %s introuvable chez Yahoo Finance : vérifiez-le "
                              "avec la recherche." % ticker)
    return patrimoine.enregistrer_instrument(ticker, q.get("nom") or ticker,
                                             devise=q.get("devise"), genre=q.get("type"),
                                             place=q.get("place"))


# Derniere transparence calculee par perimetre. Elle est rendue telle quelle
# (avec son heure de calcul) tant que les quantites detenues n'ont pas change
# et qu'elle a moins d'une heure : les compositions d'ETF sont quotidiennes,
# et seuls les cours bougent entre-temps.
DUREE_TRANSPARENCE = 3600
_transparences = {}
DUREE_HISTORIQUE = 900
_historique = {}


def _signature_patrimoine():
    """Change des qu'une position ou une transaction change."""
    r = base.lire_un("""SELECT (SELECT COUNT(*) || ':' || COALESCE(MAX(id), 0) || ':' || COALESCE(MAX(cree_le), '') FROM transactions) AS t,
                               (SELECT group_concat(id || '=' || quantite || '@' || date_reference)
                                  FROM positions_initiales) AS p""")
    return "%s|%s" % (r["t"], r["p"])


_correlations = {}


def correlations_actifs(forcer=False):
    """Matrices de correlation de tous les actifs : 30 min en memoire tant que rien ne change."""
    with reseau.verrou_cle("correlations-actifs"):
        signature = _signature_patrimoine()
        if (not forcer and _correlations.get("signature") == signature
                and time.time() - _correlations.get("horodatage", 0) < 1800):
            return _correlations["resultat"]
        resultat = patrimoine.correlations_actifs()
        resultat["calcule_le"] = time.strftime("%d/%m/%Y %H:%M")
        _correlations.update(signature=signature, horodatage=time.time(), resultat=resultat)
        return resultat


_risques = {}


def risque_patrimoine(periode="1A", forcer=False):
    """Risque par enveloppe et du capital : 30 min en memoire tant que le patrimoine ne change pas."""
    with reseau.verrou_cle("risque-patrimoine:" + periode):
        signature = _signature_patrimoine()
        connu = _risques.get(periode)
        if connu and not forcer and connu["signature"] == signature and time.time() - connu["horodatage"] < 1800:
            return connu["resultat"]
        resultat = patrimoine.risque_patrimoine(periode)
        resultat["calcule_le"] = time.strftime("%d/%m/%Y %H:%M")
        _risques[periode] = {"signature": signature, "horodatage": time.time(), "resultat": resultat}
        return resultat


def historique_capital(forcer=False):
    """Courbe du capital : calcul long (historiques), garde 15 min tant que rien ne change."""
    with reseau.verrou_cle("historique-capital"):
        signature = _signature_patrimoine()
        if (not forcer and _historique.get("signature") == signature
                and time.time() - _historique.get("horodatage", 0) < DUREE_HISTORIQUE):
            return _historique["resultat"]
        resultat = patrimoine.historique_capital()
        resultat["calcule_le"] = time.strftime("%d/%m/%Y %H:%M")
        # Calcul incomplet (cours ou change manquants : source muette un moment) : il est
        # garde 2 min au lieu de 15, pour que le prochain affichage retente aussitot.
        incomplet = bool(resultat.get("lacunes"))
        _historique.update(signature=signature, horodatage=time.time() - (DUREE_HISTORIQUE - 120 if incomplet else 0),
                           resultat=resultat)
        return resultat


_pays = {}
DUREE_PAYS = 12 * 3600


def repartition_pays(perimetre, forcer=False):
    """Repartition par pays (transparence) : gardee 12 h, sur disque (cache durable), tant que
    le patrimoine ne change pas : un redemarrage du logiciel la reaffiche aussitot. Un
    resultat incomplet (actions en euros encore a identifier) n'est jamais garde."""
    if perimetre != "GLOBAL" and not perimetre.startswith(("COMPTE:", "LIGNE:")):
        perimetre = "COMPTE:" + perimetre
    cle = "pays:resultat:" + perimetre
    with reseau.verrou_cle(cle):
        # Pays choisis par l'utilisateur (details d'un titre) : en changer recalcule la repartition
        choix = base.lire_un("SELECT group_concat(ticker || '=' || pays) AS c FROM details_titres WHERE pays IS NOT NULL")
        signature = _signature_patrimoine() + "|" + ((choix or {}).get("c") or "")
        connu = _pays.get(perimetre) or reseau.lire_cache(cle, DUREE_PAYS)
        if (not forcer and connu and connu.get("signature") == signature
                and time.time() - connu["horodatage"] < DUREE_PAYS):
            return dict(connu["resultat"], depuis_cache=True)
        resultat = pays.repartition(perimetre)
        if resultat.get("disponible") and not resultat.get("a_completer"):
            _pays[perimetre] = {"signature": signature, "horodatage": time.time(), "resultat": resultat}
            reseau.ecrire_cache(cle, _pays[perimetre])
        return resultat


def details_pour_modale(ticker):
    """Details optionnels d'un titre, sa devise de cotation et le pays de son siege (deja connu,
    sans requete) ; signaux calcules sur le dernier cours en cache."""
    ticker = (ticker or "").upper()
    instr = patrimoine.instrument_par_ticker(ticker) or {}
    d = patrimoine.details_titre(ticker)
    siege = pays.pays_profil(instr.get("ticker_fondamentaux") or ticker, reseau_autorise=False) if ticker else None
    cours = (reseau.lire_cache_perime("cotation:%s" % ticker)[0] or {}).get("regularMarketPrice") if ticker else None
    return {"details": d, "devise": instr.get("devise"), "siege": siege,
            "siege_nom": pays.nom_pays(siege) if siege else None,
            "alertes_details": patrimoine.alertes_details(d, cours)}


_intrajour = {}
DUREE_INTRAJOUR = 10 * 60


def _alleger_courbe_fine(H):
    """Ce que le telephone trace d'une courbe fine (le reste alourdirait l'instantane)."""
    if not H or not H.get("disponible"):
        return None
    return {k: H.get(k) for k in ("disponible", "intrajour", "finesse", "dates", "total", "apports", "indice",
                                  "versements", "especes", "a_recevoir", "debut_fenetre", "note", "calcule_le")}


def historique_intrajour(forcer=False, finesse="1M"):
    """Courbe a plusieurs points par jour : « 1M » (3 instants par jour sur un mois), « 1S » (toutes
    les 2 h sur 7 jours), « 1J » (toutes les 10 min sur la derniere seance). 10 min en memoire."""
    finesse = finesse if finesse in patrimoine.FINESSES else "1M"
    with reseau.verrou_cle("historique-intrajour:" + finesse):
        signature = _signature_patrimoine()
        memoire = _intrajour.setdefault(finesse, {})
        if (not forcer and memoire.get("signature") == signature
                and time.time() - memoire.get("horodatage", 0) < DUREE_INTRAJOUR):
            return memoire["resultat"]
        debut = time.time()
        resultat = patrimoine.historique_capital(intrajour=finesse)
        resultat["calcule_le"] = time.strftime("%d/%m/%Y %H:%M")
        resultat["duree_calcul_s"] = round(time.time() - debut, 2)
        incomplet = bool(resultat.get("lacunes"))
        memoire.update(signature=signature, horodatage=time.time() - (DUREE_INTRAJOUR - 120 if incomplet else 0),
                       resultat=resultat)
        return resultat


def oublier_transparences():
    _transparences.clear()


def _transparence(corps):
    """
    Transparence d'un perimetre du patrimoine.

    Les poids transmis sont les valeurs du jour (quantites x cours), et le
    mode de simulation est « poids d'arrivee » : la transparence porte donc
    sur les poids d'aujourd'hui, conformement a la regle des poids dates.
    """
    perimetre = corps.get("perimetre") or "GLOBAL"
    depuis = corps.get("depuis") or "1A"
    # Valorisation seule : la performance (historiques complets) est inutile ici
    tableau = patrimoine.tableau_de_bord(avec_performance=False)
    lignes = patrimoine.lignes_perimetre(perimetre, tableau)
    if not lignes:
        raise base.ErreurBase("Aucune ligne valorisée dans ce périmètre.")
    if len(lignes) > 40:
        raise base.ErreurBase("40 lignes au maximum par analyse.")
    signature = tuple(sorted((l["ticker"], round(l["quantite"], 9)) for l in lignes))
    cle = "%s|%s" % (perimetre, depuis)
    with reseau.verrou_cle("transparence:" + cle):
        connu = _transparences.get(cle)
        if (connu and not corps.get("forcer") and connu["signature"] == signature
                and time.time() - connu["horodatage"] < DUREE_TRANSPARENCE):
            return dict(connu["resultat"], depuis_cache=True)
        resultat = _calculer_transparence(perimetre, depuis, lignes)
        resultat["calcule_le"] = time.strftime("%d/%m/%Y %H:%M")
        _transparences[cle] = {"horodatage": time.time(), "signature": signature, "resultat": resultat}
        return dict(resultat, depuis_cache=False)


def _calculer_transparence(perimetre, depuis, lignes):
    resultat = rapport.produire_transparence([{"ticker": l["ticker"], "valeur": l["valeur"]} for l in lignes])
    resultat["perimetre"] = perimetre
    # Pays des societes (pays.py, base integree) : la repartition geographique juste
    try:
        resultat["pays"] = repartition_pays(perimetre)
    except Exception as e:
        resultat["pays"] = {"disponible": False, "raison": str(e)}
    resultat["comptes_par_ticker"] = {l["ticker"]: l["comptes"] for l in lignes}
    resultat["valeur_perimetre"] = sum(l["valeur"] for l in lignes)
    try:
        base.definir_reglage("perimetre_transparence", perimetre)
    except base.ErreurBase:
        pass
    return resultat


_csp = {}


def _politique_contenu():
    if "csp" not in _csp:
        with open(os.path.join(DOSSIER_WEB, "index.html"), encoding="utf-8") as f:
            _csp["csp"] = securite.politique_contenu(f.read())
    return _csp["csp"]


def _reglages_affichables():
    """Reglages pour l'interface, sans les jetons d'acces au Worker (elle n'en a pas l'usage)."""
    return {k: v for k, v in base.reglages().items() if not k.startswith("mobile_jeton")}


class Gestionnaire(BaseHTTPRequestHandler):
    server_version = "Looktrough"
    protocol_version = "HTTP/1.1"

    # --- securite (voir securite.py) ---------------------------------------

    def version_string(self):
        return self.server_version          # sans la version de Python

    def parse_request(self):
        """Refuse toute requete qui ne vient pas du logiciel, avant toute route."""
        if not super().parse_request():
            return False
        if securite.requete_permise(self.command, urllib.parse.urlparse(self.path).path, self.headers,
                                    self.server.server_address[1]):
            return True
        self.close_connection = True
        # Corps jete sans etre interprete (64 Ko et 2 s au plus) : fermer sans le lire coupait
        # parfois la connexion avant que le refus soit recu
        try:
            self.connection.settimeout(2)
            self.rfile.read(max(0, min(int(self.headers.get("Content-Length") or 0), 65536)))
        except (OSError, ValueError):
            pass
        self._erreur("Requête refusée : elle ne vient pas de Looktrough.", 403)
        return False

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", _politique_contenu())
        super().end_headers()

    # --- utilitaires ------------------------------------------------------

    def _repondre(self, code, contenu, type_mime="application/json; charset=utf-8"):
        if isinstance(contenu, str):
            contenu = contenu.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", type_mime)
        self.send_header("Content-Length", str(len(contenu)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(contenu)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, donnees, code=200):
        self._repondre(code, json.dumps(donnees, ensure_ascii=False, default=str))

    def _erreur(self, message, code=400, trace=None):
        self._json({"erreur": message, "detail": trace}, code)

    def _corps(self, limite=TAILLE_MAX):
        taille = int(self.headers.get("Content-Length") or 0)
        if taille <= 0:
            return {}
        if taille > limite:
            raise ValueError("Requete trop volumineuse")
        return json.loads(self.rfile.read(taille).decode("utf-8"))

    def log_message(self, format, *args):
        pass  # on garde la console propre

    # --- fichiers statiques ----------------------------------------------

    def _servir_fichier(self, chemin_relatif):
        if not chemin_relatif or chemin_relatif == "/":
            chemin_relatif = "index.html"
        # Normalisation stricte : interdit de sortir du dossier web
        propre = posixpath.normpath("/" + chemin_relatif).lstrip("/")
        chemin = securite.fichier_sous(DOSSIER_WEB, propre)
        if not chemin:
            return self._erreur("Chemin refuse", 403)
        if not os.path.isfile(chemin):
            return self._erreur("Fichier introuvable : %s" % propre, 404)

        type_mime = mimetypes.guess_type(chemin)[0] or "application/octet-stream"
        if type_mime.startswith("text/") or type_mime in ("application/javascript",):
            type_mime += "; charset=utf-8"
        with open(chemin, "rb") as f:
            contenu = f.read()
        if propre == "index.html" and chemins.EDITION == "papers":
            contenu = _page_papers(contenu.decode("utf-8")).encode("utf-8")
        self._repondre(200, contenu, type_mime)

    # --- routes -----------------------------------------------------------

    def do_GET(self):
        analyse = urllib.parse.urlparse(self.path)
        chemin = analyse.path
        parametres = urllib.parse.parse_qs(analyse.query)

        try:
            if chemin == "/api/logo":
                c_logo = (parametres.get("courtier") or [""])[0]
                if c_logo:      # banque ou courtier d'une enveloppe (icone de son application)
                    octets = logos.logo_courtier(c_logo)
                else:
                    t_logo = (parametres.get("t") or [""])[0]
                    try:
                        isin_logo = (patrimoine.instrument_par_ticker(t_logo) or {}).get("isin")
                    except Exception:
                        isin_logo = None
                    octets = logos.logo(t_logo, isin=isin_logo)
                if not octets:
                    return self._repondre(404, b"", "image/png")
                self.send_response(200)
                self.send_header("Content-Type", logos.type_mime(octets))
                self.send_header("Content-Length", str(len(octets)))
                self.send_header("Cache-Control", "private, max-age=86400")   # le navigateur ne redemande pas
                self.end_headers()
                try:
                    self.wfile.write(octets)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return

            if chemin == "/api/decouvrir/indirectes":
                return self._json(decouvrir.indirectes(_transparence({"perimetre": "GLOBAL"})))

            if chemin == "/api/decouvrir":
                if parametres.get("dernier"):        # affichage immediat du dernier classement connu
                    return self._json(decouvrir.dernier() or {"indices": [], "aucun": True})
                return self._json(decouvrir.tout())

            if chemin == "/api/indices":
                return self._json({"indices": indices.liste_indices(),
                                   "manuelles": indices.correspondances_manuelles()})

            if chemin == "/api/recherche":
                q = (parametres.get("q") or [""])[0].strip()
                if len(q) < 2:
                    return self._json({"resultats": []})
                return self._json({"resultats": marche.rechercher(q)})

            if chemin.startswith("/mobile/"):
                return self._mobile_local(chemin, parametres)

            if chemin == "/api/mobile/etat":
                return self._json(dict(mobile.etat(), sel=mobile.sel(), indices=mobile.indices_suivis()))

            if chemin == "/api/mobile/instantane":
                return self._json(_instantane_mobile())

            if chemin == "/api/mobile/diagnostic":
                return self._json(mobile.tester_cotations())

            if chemin == "/api/mobile/modifications":
                # Bloc chiffre du telephone : sur le Worker une fois publie, sinon celui de l'apercu local
                if mobile.etat()["deploye"]:
                    return self._json({"paquet": mobile.lire_modifications()})
                return self._json({"paquet": _apercu["modifications"], "apercu": True})

            if chemin == "/api/etat":
                return self._json({"etat": "pret", "version": VERSION,
                                   "base": chemins.FICHIER_BASE,
                                   "sauvegardes": base.dossier_sauvegardes()})

            if chemin == "/api/patrimoine":
                # ?frais=1 : actualisation automatique, cotations de moins de 12 s
                frais = patrimoine.FRAICHEUR_DIRECT if parametres.get("frais") else None
                try:
                    return self._json(patrimoine.tableau_de_bord(fraicheur_cours=frais))
                finally:
                    _premier_tableau.set()

            if chemin == "/api/presence":
                # Signe de vie de la fenetre (mode logiciel) : voir fenetre.py
                if _serveur.get("surveillance"):
                    _serveur["surveillance"].signe_de_vie()
                return self._json({"ok": True})

            if chemin == "/api/identite":
                # Permet au lanceur de reconnaitre une instance deja ouverte
                return self._json({"logiciel": chemins.NOM_LOGICIEL, "version": VERSION})

            if chemin == "/api/maj":
                return self._json(maj.etat(forcer=bool(parametres.get("forcer"))))

            if chemin.startswith("/api/entreprises/"):
                ticker = (parametres.get("ticker") or [""])[0].strip().upper()
                action = chemin.rsplit("/", 1)[1]
                if action == "fiche":
                    return self._json(entreprises.fiche(ticker))
                if action == "etats":
                    return self._json(entreprises.etats_financiers(ticker, bool(parametres.get("forcer"))))
                if action == "cours":
                    return self._json(entreprises.cours(ticker, (parametres.get("periode") or ["1A"])[0]))
                if action == "series":
                    return self._json(entreprises.series(
                        (parametres.get("tickers") or [""])[0].split(","),
                        (parametres.get("metriques") or [""])[0].split(","),
                        (parametres.get("frequence") or ["annuel"])[0]))
                if action == "graphiques":
                    return self._json({"graphiques": entreprises.graphiques(ticker)})
                if action == "ratios":
                    return self._json(entreprises.ratios(ticker))
                if action == "segments":
                    return self._json(entreprises.segments(ticker))
                if action == "excel":
                    import export_excel
                    fiche = entreprises.fiche(ticker)
                    etats = entreprises.etats_financiers(ticker)
                    if not etats.get("disponible"):
                        return self._erreur(etats.get("raison") or "Aucun état financier.", 404)
                    try:
                        ratios = entreprises.ratios(ticker)
                    except Exception:
                        ratios = None
                    try:
                        segs = entreprises.segments(ticker)
                    except Exception:
                        segs = None
                    donnees = export_excel.classeur_societe(fiche, etats, ratios, segs)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                    self.send_header("Content-Disposition", 'attachment; filename="%s-fondamentaux.xlsx"'
                                     % "".join(c for c in ticker if c.isalnum() or c in ".-"))
                    self.send_header("Content-Length", str(len(donnees)))
                    self.end_headers()
                    self.wfile.write(donnees)
                    return
                if action == "risques":
                    import risques_sec
                    return self._json(risques_sec.facteurs_risque(entreprises.ticker_fondamentaux(ticker)))
                return self._erreur("Route inconnue : %s" % chemin, 404)

            if chemin == "/api/watchlists":
                return self._json({"listes": watchlists.listes(),
                                   "colonnes": [{"cle": c, "titre": t} for c, t in watchlists.COLONNES],
                                   "couleurs": list(watchlists.COULEURS)})

            if chemin == "/api/watchlists/donnees":
                liste = int((parametres.get("id") or ["0"])[0])
                return self._json(watchlists.donnees(liste))

            if chemin == "/api/watchlists/exporter":
                liste = int((parametres.get("id") or ["0"])[0])
                donnees = watchlists.exporter_csv(liste).encode("utf-8-sig")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="watchlist-%d.csv"' % liste)
                self.send_header("Content-Length", str(len(donnees)))
                self.end_headers()
                self.wfile.write(donnees)
                return

            if chemin == "/api/patrimoine/reconciliation-gain":
                return self._json(patrimoine.reconciliation_gain())

            if chemin == "/api/patrimoine/risque":
                return self._json(risque_patrimoine((parametres.get("periode") or ["1A"])[0],
                                                    bool(parametres.get("forcer"))))

            if chemin == "/api/patrimoine/transparence-historique":
                lire = lambda nom, defaut: (parametres.get(nom) or [defaut])[0]
                return self._json(patrimoine.historique_transparence(lire("perimetre", "GLOBAL").upper()))

            if chemin == "/api/classe":
                return self._json(patrimoine.classe_instrument((parametres.get("ticker") or [""])[0]))

            if chemin == "/api/patrimoine/preuve-gain":
                return self._json(patrimoine.preuve_gain())

            if chemin == "/api/patrimoine/pays":
                lire = lambda nom, defaut: (parametres.get(nom) or [defaut])[0]
                return self._json(repartition_pays(lire("perimetre", "GLOBAL").upper(), lire("forcer", "") == "1"))

            if chemin == "/api/patrimoine/correlation-glissante":
                lire = lambda nom, defaut: (parametres.get(nom) or [defaut])[0]
                return self._json(patrimoine.correlation_glissante(
                    lire("a", "").strip().upper(), lire("b", "").strip().upper(),
                    lire("fenetre", "3M"), lire("periode", "1A"), lire("frequence", "jour")))

            if chemin == "/api/patrimoine/correlations":
                return self._json(correlations_actifs(bool(parametres.get("forcer"))))

            if chemin == "/api/patrimoine/courbes":
                tickers = [t for t in (parametres.get("tickers") or [""])[0].split(",") if t][:80]
                return self._json({"courbes": patrimoine.courbes_annuelles(tickers),
                                   "source": "Yahoo Finance, clôtures ajustées des dividendes, 365 derniers jours"})

            if chemin == "/api/marches":
                suivis = mobile.indices_suivis()    # (pas « indices » : c'est le module)
                cot = marche.lot_cotations([i["ticker"] for i in suivis], fraicheur=patrimoine.FRAICHEUR_DIRECT)
                return self._json({"source": "Yahoo Finance (cours différés)", "indices": [dict(i, **{
                    k: (cot.get(i["ticker"]) or {}).get(k) for k in ("prix", "devise", "variation_jour_pct", "heure_cotation", "perime")})
                    for i in suivis]})

            if chemin == "/api/patrimoine/lignes":
                # Indicateurs du tableau des lignes : variations de cours pour toutes,
                # fondamentaux (SEC, Yahoo, controle croise) pour les actions en direct
                lire = lambda nom: [t for t in (parametres.get(nom) or [""])[0].split(",") if t][:80]
                return self._json(fondamentaux_lignes.lignes(lire("tickers"), lire("actions")))

            if chemin == "/api/patrimoine/tresorerie":
                return self._json(patrimoine.tresorerie_enveloppes())

            if chemin == "/api/patrimoine/reference":
                ticker = (parametres.get("ticker") or [""])[0].strip().upper()
                if not ticker:
                    return self._json({"references": [{"ticker": t, "libelle": l} for t, l in patrimoine.REFERENCES]})
                return self._json(patrimoine.serie_reference(ticker))

            if chemin == "/api/patrimoine/historique-intrajour":
                return self._json(historique_intrajour(bool(parametres.get("forcer")), (parametres.get("finesse") or ["1M"])[0]))

            if chemin == "/api/patrimoine/historique":
                return self._json(historique_capital(bool(parametres.get("forcer"))))

            if chemin == "/api/comptes":
                return self._json({"comptes": patrimoine.comptes(),
                                   "positions": patrimoine.pour_affichage(patrimoine.positions_initiales()),
                                   "statuts": patrimoine.etat_enveloppes(),
                                   "courtiers": [{"nom": n, "cle": logos.cle_courtier(n)} for n in logos.noms_courtiers()]})

            if chemin == "/api/instruments":
                return self._json({"instruments": patrimoine.instruments()})

            if chemin == "/api/transactions":
                cid = (parametres.get("compte_id") or [None])[0]
                return self._json({"transactions": patrimoine.pour_affichage(
                    patrimoine.transactions(int(cid) if cid else None))})

            if chemin == "/api/reconciliation":
                return self._json({"lignes": patrimoine.reconciliation()})

            if chemin == "/api/notes":
                ticker = (parametres.get("ticker") or [""])[0]
                return self._json(dict({"notes": patrimoine.notes(ticker)}, **details_pour_modale(ticker)))

            if chemin == "/api/import/adaptateurs":
                return self._json({"adaptateurs": import_courtiers.liste_adaptateurs()})

            if chemin == "/api/import/fichiers":
                return self._json(import_courtiers.fichiers_importes())

            if chemin == "/api/controle-cours":
                return self._json(controle_cours.etat())

            if chemin == "/api/controles":
                return self._json({"journal": controles.journal(150), "seuils": {
                    "variation": controles.SEUIL_VARIATION, "variation_crypto": controles.SEUIL_VARIATION_CRYPTO,
                    "change": controles.SEUIL_CHANGE, "enveloppe": controles.SEUIL_ENVELOPPE}})

            if chemin == "/api/reglages":
                return self._json({"reglages": _reglages_affichables()})

            if chemin == "/api/base/exporter":
                donnees = json.dumps(base.exporter(), ensure_ascii=False, indent=1).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition",
                                 'attachment; filename="looktrough-export.json"')
                self.send_header("Content-Length", str(len(donnees)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(donnees)
                return

            if chemin == "/api/base/sauvegardes":
                return self._json({"dossier": base.dossier_sauvegardes(),
                                   "sauvegardes": base.liste_sauvegardes()})

            return self._servir_fichier(chemin.lstrip("/"))

        except Exception as e:
            return self._erreur(str(e), 500, traceback.format_exc())

    def do_PUT(self):
        """Seule ecriture en PUT : le bloc chiffre des modifications, dans l'apercu local (imite le Worker)."""
        chemin = urllib.parse.urlparse(self.path).path
        try:
            if chemin != "/mobile/api/modifications":
                return self._erreur("Méthode non permise", 405)
            paquet = self._corps(512 * 1024)
            mobile._verifier_paquet(paquet)
            _apercu["modifications"] = paquet
            return self._json({"ok": True})
        except (ValueError, mobile.ErreurMobile) as e:
            return self._erreur(str(e), 400)

    def do_POST(self):
        chemin = urllib.parse.urlparse(self.path).path
        try:
            gros = chemin.startswith(("/api/import", "/api/mobile/")) or chemin == "/api/base/importer"
            corps = self._corps(TAILLE_MAX_IMPORT if gros else TAILLE_MAX)
            reponse = self._post_patrimoine(chemin, corps)
            if reponse is not None:
                return self._json(reponse)

            if chemin == "/api/correspondance":
                oublier_transparences()
                ticker = (corps.get("ticker") or "").strip()
                if not ticker:
                    return self._erreur("Ticker manquant.")
                return self._json({"manuelles": indices.enregistrer_correspondance(
                    ticker, corps.get("indice"))})

            if chemin == "/api/cache/vider":
                oublier_transparences()
                return self._json({"fichiers_supprimes": reseau.vider_cache()})

            return self._erreur("Route inconnue : %s" % chemin, 404)

        except json.JSONDecodeError:
            return self._erreur("Donnees envoyees illisibles.", 400)
        except (base.ErreurBase, import_excel.ErreurImport, mobile.ErreurMobile,
                import_courtiers.ErreurImport, ValueError, KeyError) as e:
            return self._erreur(str(e), 400)
        except Exception as e:
            return self._erreur(str(e), 500, traceback.format_exc())

    def _mobile_local(self, chemin, parametres):
        """
        Apercu local de l'application mobile (/mobile/...) : memes fichiers que
        ceux publies sur le Worker, et une API locale qui imite celle du Worker.
        """
        nom = chemin[len("/mobile/"):] or "index.html"
        if nom == "api/instantane":
            if not _apercu["paquet"]:
                return self._json({"erreur": "aucun instantané : lancez l'aperçu depuis le PC"}, 404)
            return self._json(_apercu["paquet"])
        if nom == "api/cotations":
            symboles = [s.strip().upper() for s in (parametres.get("symboles") or [""])[0].split(",") if s.strip()]
            return self._json(_cotations_apercu(symboles))
        if nom == "api/jour":
            return self._json(_jour_apercu([s for s in (parametres.get("symboles") or [""])[0].split(",") if s]))
        if nom == "api/modifications":
            if not _apercu["modifications"]:
                return self._json({"erreur": "aucune modification"}, 404)
            return self._json(_apercu["modifications"])
        if nom == "api/recherche":
            texte = (parametres.get("q") or [""])[0].strip()
            return self._json({"source": "Yahoo Finance via le PC (aperçu local)",
                               "resultats": marche.rechercher(texte, 10) if len(texte) >= 2 else []})
        if nom == "api/graphique":
            try:
                return self._json(_graphique_apercu((parametres.get("symbole") or [""])[0].strip().upper(),
                                                    (parametres.get("periode") or ["6M"])[0]))
            except Exception as e:
                return self._json({"erreur": "Yahoo Finance injoignable : %s" % e, "yahoo_injoignable": True}, 502)
        if nom == "worker.js":     # pour les tests du Worker dans le navigateur
            fichier = os.path.join(mobile.DOSSIER_MOBILE, "worker.js")
        elif nom in mobile.FICHIERS_PWA:
            fichier = os.path.join(mobile.DOSSIER_MOBILE, "public", nom)
        else:
            return self._erreur("Fichier introuvable : %s" % nom, 404)
        with open(fichier, "rb") as f:
            self._repondre(200, f.read(), mobile.TYPES[os.path.splitext(fichier)[1]])

    def _post_patrimoine(self, chemin, corps):
        """Routes d'ecriture du patrimoine. Retourne None si la route n'en est pas une."""
        action = corps.get("action")

        if chemin == "/api/mobile/publier":
            return mobile.publier(corps.get("paquet"))
        if chemin == "/api/mobile/apercu":
            mobile._verifier_paquet(corps.get("paquet"))
            _apercu["paquet"] = corps.get("paquet")
            return {"ok": True}
        if chemin == "/api/mobile/revoquer":
            return mobile.revoquer_lecture()
        if chemin == "/api/mobile/fusionner":
            return mobile.fusionner(corps.get("journal"))
        if chemin == "/api/mobile/indices":
            return {"indices": mobile.definir_indices(corps.get("texte"), _existants)}
        if chemin == "/api/mobile/deployer":
            return mobile.deployer(corps.get("compte"), corps.get("jeton"))

        if chemin == "/api/comptes":
            if action == "creer":
                patrimoine.creer_compte(corps.get("code"), corps.get("nom"),
                                        corps.get("type") or "AUTRE", corps.get("courtier"))
            elif action == "modifier":
                patrimoine.modifier_compte(int(corps["id"]), corps.get("nom"), corps.get("courtier"),
                                           corps.get("suivre_especes"))
            elif action == "supprimer":
                patrimoine.supprimer_compte(int(corps["id"]))
            elif action == "cloturer":
                patrimoine.cloturer_compte(int(corps["id"]))
            elif action == "rouvrir":
                patrimoine.rouvrir_compte(int(corps["id"]))
            else:
                raise ValueError("Action inconnue.")
            return {"comptes": patrimoine.comptes()}

        if chemin == "/api/positions":
            if action == "definir":
                iid = corps.get("instrument_id") or _instrument_depuis_ticker(corps.get("ticker"))
                date = corps.get("date") or patrimoine._aujourdhui()
                patrimoine.definir_position_initiale(int(corps["compte_id"]), int(iid),
                                                     corps.get("quantite"), date, pru=corps.get("pru"))
                patrimoine.declarer_quantite(int(corps["compte_id"]), int(iid),
                                             patrimoine._nombre(corps.get("quantite")), date)
            elif action == "supprimer":
                patrimoine.supprimer_position_initiale(int(corps["id"]))
            else:
                raise ValueError("Action inconnue.")
            return {"positions": patrimoine.pour_affichage(patrimoine.positions_initiales())}

        if chemin == "/api/transactions":
            if action == "ajouter":
                t = corps.get("transaction") or {}
                iid = None
                if (t.get("type") or "").upper() in patrimoine.TYPES_AVEC_TITRE:
                    iid = _instrument_depuis_ticker(t.get("ticker"))
                return {"ajoutee": patrimoine.ajouter_transaction(int(corps["compte_id"]), iid, t,
                                                                  source="saisie")}
            if action == "supprimer":
                patrimoine.supprimer_transaction(int(corps["id"]))
                return {"supprimee": True}
            raise ValueError("Action inconnue.")

        if chemin == "/api/instruments":
            patrimoine.modifier_instrument(int(corps["id"]), **(corps.get("champs") or {}))
            return {"instruments": patrimoine.instruments()}

        if chemin == "/api/cours-importes":
            if action == "supprimer":
                patrimoine.supprimer_cours_importes(corps.get("ticker"))
                resultat = {"supprime": True}
            else:
                resultat = patrimoine.importer_cours(corps.get("ticker"), corps.get("texte"), corps.get("source"))
            _historique.clear()          # la courbe du capital est recalculee avec ces cours
            return dict(resultat, instruments=patrimoine.instruments())

        if chemin == "/api/details":
            if action == "supprimer":
                patrimoine.supprimer_details(corps.get("ticker"))
            else:
                patrimoine.enregistrer_details(corps.get("ticker"), corps.get("details") or {})
            return details_pour_modale(corps.get("ticker"))

        if chemin == "/api/notes":
            if action == "supprimer":
                patrimoine.supprimer_note(int(corps["id"]))
                return {"notes": patrimoine.notes(corps.get("ticker"))}
            return {"notes": patrimoine.ajouter_note(corps.get("ticker"), corps.get("texte"))}

        if chemin == "/api/import/excel":
            if corps.get("etape") == "enregistrer":
                resume = import_excel.enregistrer(corps.get("choix") or [],
                                                  corps.get("date") or patrimoine._aujourdhui())
                base.sauvegarde_auto("apres-import")
                return resume
            positions = import_excel.lire_classeur(_fichier_envoye(corps))
            return {"positions": import_excel.proposer(positions)}

        if chemin == "/api/import/courtier":
            octets = _fichier_envoye(corps)
            adaptateur = corps.get("adaptateur")
            if adaptateur in (None, "", "auto"):
                adaptateur = import_courtiers.detecter(octets)
                if not adaptateur:
                    raise import_courtiers.ErreurImport("Format de fichier non reconnu : choisissez la source à la main.")
            # Enveloppes du fichier et destination de chacune : choix de l'ecran, sinon proposition
            enveloppes = import_courtiers.enveloppes_du_fichier(octets, adaptateur)
            choix = corps.get("cibles") or {}
            cibles, a_creer = {}, []
            for e in enveloppes:
                c = choix.get(e["cle"]) or {}
                if c.get("creer") or (not c and not e.get("proposition")):
                    n = dict(e.get("a_creer") or {}, **{k: v for k, v in (c.get("creer") or {}).items() if v})
                    n["code"] = (n.get("code") or "").strip().upper()
                    if not n["code"]:
                        raise import_courtiers.ErreurImport("Donnez un code à la nouvelle enveloppe (%s)." % e["libelle"])
                    a_creer.append(n)
                    cibles[e["cle"]] = n["code"]
                else:
                    cibles[e["cle"]] = c.get("code") or e.get("proposition") or corps.get("compte")
            if corps.get("valider"):
                existants = {c["code"] for c in patrimoine.comptes()}
                for n in a_creer:
                    if n["code"] not in existants:
                        patrimoine.creer_compte(n["code"], n.get("nom"), n.get("type") or "AUTRE", n.get("courtier") or None)
                        existants.add(n["code"])
            analyse = import_courtiers.analyser(octets, adaptateur, corps.get("compte"),
                                                rattachements=corps.get("rattachements"), cibles=cibles,
                                                nouvelles=[n["code"] for n in a_creer])
            analyse["enveloppes_fichier"] = enveloppes
            analyse["a_creer"] = a_creer
            if corps.get("valider"):
                rapport_import = import_courtiers.valider(analyse, analyse["adaptateur"], corps.get("nom"))
                rapport_import["comptes_crees"] = [n["code"] for n in a_creer]
                base.sauvegarde_auto("apres-import")
                return {"rapport": rapport_import}
            return analyse

        if chemin == "/api/import/fichiers":
            if action != "supprimer":
                raise ValueError("Action inconnue.")
            return dict(import_courtiers.supprimer_fichier(corps["id"]), **import_courtiers.fichiers_importes())

        if chemin == "/api/reconciliation/reconstruire":
            resume = patrimoine.reconstruire_compte(int(corps["compte_id"]))
            return {"resume": resume, "lignes": patrimoine.reconciliation()}

        if chemin == "/api/reconciliation/appliquer":
            patrimoine.appliquer_correction(int(corps["compte_id"]), int(corps["instrument_id"]),
                                            corps["quantite"], corps["date_reference"])
            return {"lignes": patrimoine.reconciliation()}

        if chemin == "/api/transparence":
            return _transparence(corps)

        if chemin == "/api/watchlists":
            return _post_watchlists(action, corps)

        if chemin == "/api/entreprises/graphiques":
            if action == "supprimer":
                entreprises.desepingler(int(corps["id"]))
                return {"graphiques": entreprises.graphiques(corps.get("ticker"))}
            return {"graphiques": entreprises.epingler(corps.get("ticker"), corps.get("titre"),
                                                       corps.get("config") or {})}

        if chemin == "/api/controles" and action == "vider":
            controles.vider()
            return {"journal": []}

        if chemin == "/api/controle-cours":
            if action == "cle":
                controle_cours.enregistrer_cle(corps.get("cle"), corps.get("source") or "eodhd")
                return controle_cours.etat()
            return controle_cours.controler(patrimoine.tableau_de_bord(avec_performance=False)["lignes"])

        if chemin == "/api/reglages":
            cle = corps.get("cle")
            if cle not in REGLAGES_MODIFIABLES:
                raise ValueError("Réglage non modifiable : %s" % cle)
            base.definir_reglage(cle, corps.get("valeur"))
            return {"reglages": _reglages_affichables()}

        if chemin == "/api/base/importer":
            return {"importe": base.importer(corps.get("donnees"))}

        if chemin == "/api/base/sauvegarder":
            return {"fichier": base.sauvegarde_auto("manuelle")}

        if chemin == "/api/maj/installer":
            maj.installer(arreter)
            return {"ok": True}

        if chemin == "/api/quitter":
            threading.Timer(0.3, arreter).start()
            return {"arret": True}

        return None


def port_libre(prefere=None):
    """Cherche un port disponible, en commencant par le port habituel de l'edition
    (8731 Looktrough, 8761 Papers : chacune garde ses preferences d'affichage)."""
    prefere = prefere or chemins.PORT_PREFERE
    for port in [prefere] + list(range(prefere + 1, prefere + 29)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return 0  # le systeme en choisira un


def _existants(tickers):
    """Tickers reconnus par Yahoo (une cotation suffit)."""
    return set(marche.lot_cotations(tickers).keys()) if tickers else set()


def _post_watchlists(action, corps):
    liste = int(corps.get("id") or 0)
    if action == "creer":
        return {"id": watchlists.creer(corps.get("nom")), "listes": watchlists.listes()}
    if action == "renommer":
        watchlists.renommer(liste, corps.get("nom"))
    elif action == "dupliquer":
        return {"id": watchlists.dupliquer(liste), "listes": watchlists.listes()}
    elif action == "supprimer":
        watchlists.supprimer(liste)
    elif action == "ordre_listes":
        watchlists.ordonner_listes(corps.get("ids") or [])
    elif action == "colonnes":
        watchlists.definir_colonnes(liste, corps.get("colonnes"))
    elif action == "ajouter":
        ticker = watchlists._ticker(corps.get("ticker"))
        if ticker not in _existants([ticker]):
            raise base.ErreurBase("%s est introuvable chez Yahoo Finance : vérifiez le ticker." % ticker)
        if not watchlists.ajouter(liste, ticker):
            raise base.ErreurBase("%s est déjà dans cette liste." % ticker)
    elif action == "retirer":
        watchlists.retirer(liste, corps.get("ticker"))
    elif action == "ordre_titres":
        watchlists.ordonner_titres(liste, corps.get("tickers") or [])
    elif action == "couleur":
        watchlists.colorer(liste, corps.get("ticker"), corps.get("couleur") or "")
    elif action == "importer":
        return {"rapport": watchlists.importer_csv(liste, _fichier_envoye(corps), verifier=_existants),
                "listes": watchlists.listes()}
    else:
        raise ValueError("Action inconnue.")
    return {"listes": watchlists.listes()}


def _prechauffer():
    """
    Calcule en arriere-plan, des le demarrage, la transparence du perimetre
    habituel : quand l'utilisateur ouvre l'onglet, elle est deja prete.
    Un echec (hors ligne...) est silencieux : l'analyse sera faite a la demande.
    On attend que le premier tableau de bord soit servi (30 s au plus).
    """
    _premier_tableau.wait(30)
    try:
        historique_capital()
    except Exception:
        pass
    try:
        correlations_actifs()
    except Exception:
        pass
    if chemins.EDITION == "papers":
        return                    # pas de Transparence dans Papers
    try:
        _transparence({"perimetre": base.reglage("perimetre_transparence") or "GLOBAL", "depuis": "1A"})
    except Exception:
        pass
    threading.Thread(target=_boucle_releves, daemon=True).start()


HEURE_RELEVE_SOIR = "22:15"       # apres la cloture americaine (heure de Paris)


def releves_quotidiens(maintenant=None):
    """
    Releve de la transparence du jour (capital et chaque enveloppe) : les compositions
    passees des ETF n'etant publiees nulle part, l'historique de l'exposition reelle se
    construit releve apres releve. Un releve par jour : pris au demarrage s'il manque,
    puis REMPLACE par celui du soir (apres HEURE_RELEVE_SOIR) si le logiciel est ouvert.
    """
    maintenant = maintenant or time.localtime()
    heure = time.strftime("%H:%M", maintenant)
    tableau = patrimoine.tableau_de_bord(avec_performance=False)
    perimetres = ["GLOBAL"] + ["COMPTE:" + e["code"] for e in tableau["enveloppes"] if e.get("nombre_lignes")]
    faits = 0
    for perimetre in perimetres:
        deja = patrimoine.releve_du_jour(perimetre)
        if deja and (deja >= HEURE_RELEVE_SOIR or heure < HEURE_RELEVE_SOIR):
            continue                 # deja le releve du soir, ou rien de mieux a faire avant le soir
        if not patrimoine.lignes_perimetre(perimetre, tableau):
            continue
        r = _transparence({"perimetre": perimetre, "forcer": bool(deja)})
        patrimoine.enregistrer_releve_transparence(perimetre, r["transparence"]["sous_jacents"], heure=heure)
        faits += 1
    return faits


def _boucle_releves():
    """Toutes les 20 minutes : releve du jour s'il manque, releve du soir apres HEURE_RELEVE_SOIR."""
    while True:
        try:
            releves_quotidiens()
        except Exception as e:
            print("Releve de transparence impossible : %s" % e)
        try:                          # seconde source : une fois par jour (controle_cours.py)
            controle_cours.automatique(lambda: patrimoine.tableau_de_bord(avec_performance=False)["lignes"])
        except Exception as e:
            print("Controle des cours impossible : %s" % e)
        time.sleep(20 * 60)


def _page_papers(html):
    """
    Edition Papers (compte de paper trading) : meme interface, reduite au
    tableau de bord, au patrimoine et aux imports. L'attribut data-edition
    masque le reste (style.css : .hors-papers) ; nom, titre et icone changent.
    """
    for avant, apres in (('<html lang="fr">', '<html lang="fr" data-edition="papers">'),
                         ('<title>Looktrough — Patrimoine et transparence</title>', '<title>Papers — Paper trading</title>'),
                         ('<h1>Looktrough</h1>', '<h1>Papers</h1>'),
                         ('href="looktrough.ico"', 'href="papers.ico"'),
                         # logo : trois barres (comme l'icone papers.ico) au lieu de l'oeil
                         ('<path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
                          '<path d="M6 19v-5M12 19V10M18 19V5" stroke-linecap="round"/>')):
        if avant not in html:
            raise RuntimeError("index.html a change : « %s » introuvable (edition Papers)" % avant)
        html = html.replace(avant, apres)
    return html


def arreter():
    """Arret propre (bouton « Quitter ») : la sauvegarde de fermeture suit."""
    if _serveur["instance"]:
        _serveur["instance"].shutdown()


def demarrer(ouvrir_navigateur=True, port=None, application=False):
    """
    `application` : mode logiciel (raccourci du Bureau) — fenetre dediee, arret
    a sa fermeture, instance unique (voir fenetre.py).
    """
    port = port or port_libre()
    serveur = ThreadingHTTPServer(("127.0.0.1", port), Gestionnaire)
    _serveur["instance"] = serveur
    port = serveur.server_address[1]
    adresse = "http://127.0.0.1:%d/" % port

    print("=" * 62)
    print("  LOOKTROUGH  —  analyse de portefeuille par transparence")
    print("=" * 62)
    print("  Adresse   : %s" % adresse)
    print("  Statut    : le logiciel tourne sur votre ordinateur uniquement.")
    print("  Donnees   : %s" % chemins.FICHIER_BASE)
    print("  Pour quitter : bouton « Quitter » de l'interface (sauvegarde")
    print("                 garantie), ou fermez cette fenetre noire.")
    print("=" * 62)

    fenetre.noter_instance(port)        # un second lancement retrouvera ce serveur
    if application:
        _serveur["surveillance"] = fenetre.Surveillance(arreter)
        _serveur["surveillance"].demarrer(adresse)
    elif ouvrir_navigateur:
        threading.Timer(1.0, lambda: webbrowser.open(adresse)).start()
    threading.Thread(target=_prechauffer, daemon=True).start()
    if application:
        maj.au_demarrage()              # efface les restes des versions precedentes

    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        print("\nArret du logiciel.")
    finally:
        serveur.server_close()
        fenetre.oublier_instance()
