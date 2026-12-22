# -*- coding: utf-8 -*-
"""
controle_cours.py — Secondes sources de cours, pour verifier Yahoo et le remplacer s'il se tait.

  * actions et ETF : Alpha Vantage (alphavantage.co) et EODHD (eodhd.com), gratuits avec une
    cle personnelle ; chacun double l'autre et leurs quotas s'ajoutent ;
  * crypto-actifs : Kraken ; changes : BCE. Sans cle (secours.py).

Chaque utilisateur cree SES cles (inscription par e-mail, 1 minute) et les colle dans
Patrimoine → Contrôles et sauvegardes → Données et sauvegardes. Elles sont gardees dans
chemins.FICHIER_CLES, hors de la base : jamais dans une sauvegarde, un export,
l'instantane mobile ni un zip partage. Quand le logiciel est donne a quelqu'un,
il cree ses propres cles : rien a configurer d'autre.

Offres gratuites (verifiees le 22/12/2026) : Alpha Vantage 25 appels par jour, un par seconde,
100 dernieres clotures ; EODHD 20 appels par jour, un an de clotures. Un appel = un titre. Le
controle porte donc sur les plus grosses lignes d'abord, et chaque resultat est garde 20 h.
Il est lance tout seul une fois par jour (automatique), ou par le bouton.

Comparaison : la derniere cloture commune aux deux sources (meme date), en devise de
cotation. Ecart > seuil : signale. Un rapport proche de 100 (pence contre livres) est
reconnu et corrige, et dit.

Une seconde source se trompe aussi : le 18/12/2026, Alpha Vantage donnait a l'ETF CW8 le cours
de la veille recopie (ouverture = haut = bas = cloture), quand Yahoo avait la bonne cloture.
Ces seances recopiees sont ignorees (clotures_alpha).
"""

import datetime
import json
import os
import re
import threading
import time
import urllib.parse

import chemins
import controles
import marche
import reseau
import secours

URL = "https://eodhd.com/api/eod/%s?%s"
URL_ALPHA = "https://www.alphavantage.co/query?"
PLAFOND_APPELS = 20
PLAFOND_ALPHA = 25
SEUIL_ECART_PCT = 0.3
SEUIL_CRYPTO_PCT = 1.0          # deux plateformes d'echange, pas une cloture officielle
SEUIL_CHANGE_PCT = 1.5          # la BCE fixe son taux a 14 h 15, Yahoo suit le marche
TTL_RESULTAT = 20 * 3600
AGE_SECOURS = 5 * 86400         # clotures gardees pour remplacer Yahoo
PAUSE_ALPHA = 1.3               # secondes entre deux appels (offre gratuite : un par seconde)
DELAI_PANNE = 600

# Suffixe Yahoo -> code de place EODHD
PLACES = {"PA": "PA", "AS": "AS", "BR": "BR", "LS": "LS", "MI": "MI", "MC": "MC", "DE": "XETRA",
          "F": "F", "L": "LSE", "IL": "IL", "SW": "SW", "VI": "VI", "ST": "ST", "CO": "CO",
          "HE": "HE", "OL": "OL", "TO": "TO", "IR": "IR"}
# Suffixe Yahoo -> Alpha Vantage : les seules places trouvees dans sa recherche (ni Milan, ni Zurich)
PLACES_ALPHA = {"PA": "PAR", "AS": "AMS", "DE": "DEX", "F": "FRK", "L": "LON", "TO": "TRT"}

NOMS = {"alphavantage": "Alpha Vantage", "eodhd": "EODHD", "kraken": "Kraken", "bce": "BCE"}
PLAFONDS = {"alphavantage": PLAFOND_ALPHA, "eodhd": PLAFOND_APPELS}
SITES = {"alphavantage": "alphavantage.co/support", "eodhd": "eodhd.com"}

_verrou_alpha = threading.Lock()
_dernier_alpha = [0.0]
_pannes = {}


# --- Cles ------------------------------------------------------------------

def lire_cles():
    try:
        with open(chemins.FICHIER_CLES, encoding="utf-8") as f:
            return {k: v for k, v in (json.load(f) or {}).items() if k in PLAFONDS and v}
    except (OSError, ValueError, AttributeError):
        return {}


def lire_cle(source="eodhd"):
    return lire_cles().get(source)


def enregistrer_cle(cle, source="eodhd"):
    if source not in PLAFONDS:
        raise ValueError("Source inconnue.")
    cle = (cle or "").strip()
    if cle and not re.fullmatch(r"[A-Za-z0-9.]{6,80}", cle):
        raise ValueError("Clé %s invalide : lettres, chiffres et points seulement." % NOMS[source])
    cles = lire_cles()
    if cle:
        cles[source] = cle
    else:
        cles.pop(source, None)
    os.makedirs(os.path.dirname(chemins.FICHIER_CLES), exist_ok=True)
    with open(chemins.FICHIER_CLES, "w", encoding="utf-8") as f:
        json.dump(cles, f)
    try:
        os.chmod(chemins.FICHIER_CLES, 0o600)       # Mac : lisible par ce compte seulement
    except OSError:
        pass
    _pannes.pop(source, None)
    return bool(cle)


def etat():
    cles = lire_cles()
    return {"sources": [{"id": s, "nom": NOMS[s], "site": SITES[s], "plafond": PLAFONDS[s],
                         "cle_enregistree": s in cles, "appels_aujourdhui": _appels_du_jour(s),
                         "cle_masquee": (cles[s][:3] + "…" + cles[s][-2:]) if len(cles.get(s) or "") > 6 else None}
                        for s in PLAFONDS],
            "dernier": reseau.lire_cache("controle:dernier", 7 * 86400)}


# --- Symboles --------------------------------------------------------------

def _crypto(t, genre=None):
    return (genre or "").upper() == "CRYPTOCURRENCY" or bool(re.fullmatch(r"[A-Z0-9]+-(EUR|USD)", t))


def symbole_eodhd(ticker, genre=None):
    """Ticker Yahoo -> symbole EODHD ; None si la place n'est pas connue."""
    t = (ticker or "").strip().upper()
    if not t:
        return None
    if _crypto(t, genre):
        return t + ".CC"
    if "." in t:
        racine, place = t.rsplit(".", 1)
        return racine + "." + PLACES[place] if place in PLACES else None
    if re.fullmatch(r"[A-Z][A-Z0-9-]{0,9}", t):
        return t.replace("-", ".") + ".US"     # BRK-B (Yahoo) -> BRK.B.US
    return None


def symbole_alpha(ticker, genre=None):
    """Ticker Yahoo -> symbole Alpha Vantage ; None si la place n'est pas couverte."""
    t = (ticker or "").strip().upper()
    if not t or _crypto(t, genre):
        return None
    if "." in t:
        racine, place = t.rsplit(".", 1)
        return racine + "." + PLACES_ALPHA[place] if place in PLACES_ALPHA else None
    return t if re.fullmatch(r"[A-Z][A-Z0-9-]{0,9}", t) else None


# --- Appels ----------------------------------------------------------------

def _aujourdhui():
    return datetime.date.today().isoformat()


def _cle_appels(source):
    return "controle:appels:%s:%s" % (source, _aujourdhui())


def _appels_du_jour(source="eodhd"):
    return reseau.lire_cache(_cle_appels(source), 86400) or 0


def _compter_appel(source="eodhd"):
    reseau.ecrire_cache(_cle_appels(source), _appels_du_jour(source) + 1)


def clotures_eodhd(symbole, cle, depuis):
    """{date: cloture} ; leve reseau.ErreurReseau (le message ne contient jamais la cle)."""
    url = URL % (urllib.parse.quote(symbole), urllib.parse.urlencode({"api_token": cle, "fmt": "json", "from": depuis}))
    donnees = reseau.telecharger_json(url, tentatives=1, delai=15)
    if not isinstance(donnees, list):
        raise reseau.ErreurReseau("Réponse inattendue d'EODHD pour %s" % symbole)
    return {r["date"]: r["close"] for r in donnees if r.get("date") and r.get("close") is not None}


def lire_alpha(donnees, depuis):
    """Reponse d'Alpha Vantage -> {date: cloture}, sans les seances recopiees de la veille."""
    serie = donnees.get("Time Series (Daily)") if isinstance(donnees, dict) else None
    if not serie:
        texte = " ".join(str(v) for v in donnees.values()) if isinstance(donnees, dict) else ""
        if "Error Message" in (donnees or {}):
            raise reseau.ErreurReseau("Alpha Vantage : 404 titre inconnu")
        if "rate limit" in texte.lower() or "requests per day" in texte.lower() or "spreading out" in texte.lower():
            raise reseau.ErreurReseau("Alpha Vantage : 429 quota atteint")
        raise reseau.ErreurReseau("Réponse inattendue d'Alpha Vantage")
    sortie, veille = {}, None
    for jour in sorted(serie):
        o, h, b, c = (float(serie[jour][k]) for k in ("1. open", "2. high", "3. low", "4. close"))
        recopiee = o == h == b == c and c == veille
        veille = c
        if jour >= depuis and c > 0 and not recopiee:
            sortie[jour] = c
    return sortie


def clotures_alpha(symbole, cle, depuis):
    """{date: cloture} des 100 dernieres seances ; un appel par seconde au plus."""
    with _verrou_alpha:
        time.sleep(max(0.0, _dernier_alpha[0] + PAUSE_ALPHA - time.time()))
        try:
            donnees = reseau.telecharger_json(URL_ALPHA + urllib.parse.urlencode(
                {"function": "TIME_SERIES_DAILY", "symbol": symbole, "outputsize": "compact", "apikey": cle}),
                tentatives=1, delai=15)
        finally:
            _dernier_alpha[0] = time.time()
    return lire_alpha(donnees, depuis)


def _clotures_yahoo(ticker):
    h = marche.historique(ticker, "1y", ajuste=False)
    return dict(zip(h.get("dates") or [], h.get("prix") or []))


def comparer(yahoo, autre, nom="EODHD"):
    """Derniere date commune : (date, cours Yahoo, cours de l'autre source corrige, ecart %, note)."""
    communes = sorted(set(yahoo) & set(autre))
    if not communes:
        return None
    d = communes[-1]
    y, e = yahoo[d], autre[d]
    if not y or not e:
        return None
    note, rapport = None, y / e
    if 80 < rapport < 125:                  # Yahoo en pence, l'autre en livres
        e, note = e * 100.0, "%s en livres, ramené en pence" % nom
    elif 0.008 < rapport < 0.0125:          # Yahoo en livres, l'autre en pence
        e, note = e / 100.0, "%s en pence, ramené en livres" % nom
    return d, y, e, (y - e) / e * 100.0, note


class _Refus(Exception):
    def __init__(self, statut, message):
        Exception.__init__(self, message)
        self.statut = statut


class _Sources:
    """Les sources a cle disponibles, leurs quotas et leur cache."""

    def __init__(self, cles, lecteurs=None, plafonds=None, delai_cache=TTL_RESULTAT):
        self.lecteurs = dict({"alphavantage": clotures_alpha, "eodhd": clotures_eodhd}, **(lecteurs or {}))
        self.cles, self.plafonds = cles, dict(PLAFONDS, **(plafonds or {}))
        self.epuisees, self.appels, self.delai_cache = set(), 0, delai_cache
        self.depuis = (datetime.date.today() - datetime.timedelta(days=12)).isoformat()

    def clotures(self, ticker, genre=None):
        """(source, symbole, {date: cloture}) de la premiere source qui repond ; leve _Refus."""
        refus = None
        candidates = [(s, symbole) for s, symbole in (("alphavantage", symbole_alpha(ticker, genre)),
                                                      ("eodhd", symbole_eodhd(ticker, genre))) if s in self.cles and symbole]
        if not candidates:
            raise _Refus("inconnu", "Place de cotation non couverte par vos sources.")
        for source, symbole in candidates:           # deja lu aujourd'hui : aucun appel
            connu = reseau.lire_cache("controle:%s:%s" % (source, symbole), self.delai_cache)
            if connu:
                return source, symbole, connu
        for source, symbole in candidates:
            nom = NOMS[source]
            if source in self.epuisees or _appels_du_jour(source) >= self.plafonds[source]:
                refus = refus or _Refus("quota", "Quota du jour atteint : contrôlé demain.")
                continue
            if time.time() - _pannes.get(source, 0) < DELAI_PANNE:
                refus = refus or _Refus("erreur", "%s ne répond pas." % nom)
                continue
            try:
                self.appels += 1
                _compter_appel(source)
                lu = self.lecteurs[source](symbole, self.cles[source], self.depuis)
                if lu:
                    reseau.ecrire_cache("controle:%s:%s" % (source, symbole), lu)
                    return source, symbole, lu
                refus = _Refus("inconnu", "Aucun cours %s sur les 12 derniers jours." % nom)
            except reseau.ErreurReseau as e:
                texte = str(e)
                if "402" in texte or "429" in texte:
                    self.epuisees.add(source)
                    refus = _Refus("quota", "Quota %s atteint (offre gratuite : %d appels par jour)." % (nom, self.plafonds[source]))
                elif "404" in texte:
                    refus = _Refus("inconnu", "%s ne connaît pas %s." % (nom, symbole))
                elif "401" in texte or "403" in texte:
                    refus = _Refus("erreur", "Clé refusée par %s (ou titre hors de l'offre gratuite)." % nom)
                else:
                    _pannes[source] = time.time()
                    refus = _Refus("erreur", texte)
        raise refus


def controler(lignes, cle=None, plafond=None, lire_eodhd=None, lire_yahoo=None, lire_alpha=None, lire_kraken=None):
    """
    Controle les lignes detenues (tableau de bord), les plus grosses d'abord, puis leurs devises.
    Retourne {"lignes": [...], "appels": n, "date": ...}. Statuts : ok, ecart,
    inconnu (titre absent ou place non couverte), quota, erreur, cle (aucune cle enregistree).
    """
    cles = {"eodhd": cle} if cle else lire_cles()
    lecteurs = {k: (lambda s, _c, depuis, f=f: f(s, depuis)) for k, f in
                (("eodhd", lire_eodhd), ("alphavantage", lire_alpha)) if f}
    sources = _Sources(cles, lecteurs, {} if plafond is None else {"eodhd": plafond})
    lire_yahoo = lire_yahoo or _clotures_yahoo
    lire_kraken = lire_kraken or secours.clotures_kraken
    vues, sortie, devises = set(), [], set()
    for l in sorted((l for l in lignes if not l.get("est_especes") and l.get("ticker")),
                    key=lambda l: -(l.get("valeur") or 0.0)):
        if l["ticker"] in vues:
            continue
        vues.add(l["ticker"])
        if l.get("devise"):
            devises.add("GBP" if l["devise"] == "GBp" else l["devise"])
        crypto = _crypto(l["ticker"].upper(), l.get("type"))
        r = {"ticker": l["ticker"], "nom": l.get("nom"), "valeur": l.get("valeur")}
        sortie.append(r)
        try:
            if crypto and (secours.ACTIF or lire_kraken is not secours.clotures_kraken):
                source, symbole = "kraken", secours.paire_kraken(l["ticker"])
                autre = lire_kraken(l["ticker"], sources.depuis)
                if not autre:
                    raise _Refus("inconnu", "Kraken ne cote pas cette crypto.")
            elif not cles:
                raise _Refus("cle", "Ajoutez une clé gratuite pour contrôler ce titre.")
            else:
                source, symbole, autre = sources.clotures(l["ticker"], l.get("type"))
        except _Refus as e:
            r.update(statut=e.statut, message=str(e))
            continue
        except Exception as e:
            r.update(statut="erreur", message="Kraken : %s" % e)
            continue
        r.update(source=NOMS[source], symbole=symbole)
        try:
            c = comparer(lire_yahoo(l["ticker"]), autre, NOMS[source])
        except Exception as e:
            r.update(statut="erreur", message="Yahoo : %s" % e)
            continue
        if not c:
            r.update(statut="inconnu", message="Aucune séance commune aux deux sources.")
            continue
        d, y, e, ecart, note = c
        seuil = SEUIL_CRYPTO_PCT if crypto else SEUIL_ECART_PCT
        r.update(date=d, yahoo=y, autre=e, ecart_pct=ecart, note=note, seuil_pct=seuil,
                 statut="ok" if abs(ecart) <= seuil else "ecart")
        if r["statut"] == "ecart":
            controles.signaler("controle", l["ticker"], "Clôture du %s : %s chez Yahoo, %s chez %s"
                               % (d, controles._n(y), controles._n(e), NOMS[source]), ecart_pct=ecart)
    sortie += [x for x in (_controler_change(d) for d in sorted(devises - {"EUR"})) if x]
    resultat = {"lignes": sortie, "appels": sources.appels, "date": datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
                "seuil_pct": SEUIL_ECART_PCT}
    reseau.ecrire_cache("controle:dernier", resultat)
    return resultat


def _controler_change(devise):
    b = secours.taux_bce(devise)
    if not b:
        return None
    r = {"ticker": "%sEUR=X" % devise, "nom": "Change %s → EUR" % devise, "valeur": 0.0, "source": NOMS["bce"],
         "symbole": devise, "date": b["date"], "autre": b["taux"], "seuil_pct": SEUIL_CHANGE_PCT,
         "note": "taux officiel de 14 h 15, comparé au cours du moment"}
    y = marche.taux_change_detail(devise, "EUR")
    if not y.get("taux") or y.get("source") == "BCE":
        return dict(r, statut="erreur", message="Yahoo : taux absent ou écarté.")
    ecart = (y["taux"] / b["taux"] - 1.0) * 100.0
    return dict(r, yahoo=y["taux"], ecart_pct=ecart, statut="ok" if abs(ecart) <= SEUIL_CHANGE_PCT else "ecart")


def automatique(lire_lignes):
    """Controle quotidien, sans rien demander : une fois toutes les 20 h, logiciel ouvert."""
    if secours.ACTIF and reseau.lire_cache("controle:dernier", TTL_RESULTAT) is None:
        return controler(lire_lignes())
    return None


def ecarts_recents():
    """{ticker: resultat} des titres en ecart au dernier controle (3 jours au plus)."""
    dernier = reseau.lire_cache("controle:dernier", 3 * 86400) or {}
    return {r["ticker"]: r for r in dernier.get("lignes") or [] if r.get("statut") == "ecart"}


# --- Secours : Yahoo ne donne plus le cours d'une action ou d'un ETF ----------

_demande = {"t": 0.0}


def cours_secours(ticker, genre, reference, date_reference):
    """
    Derniere cloture d'une seconde source, plus recente que le dernier cours connu de Yahoo :
    {"prix" (dans l'unite de `reference`), "date", "source"} ou None. Lit le cache seulement.
    `reference` : dernier cours connu ; un prix sans rapport avec lui (autre titre, autre
    unite) est refuse : mieux vaut un cours ancien et date qu'un cours d'un autre titre.
    """
    for source, symbole in (("alphavantage", symbole_alpha(ticker, genre)), ("eodhd", symbole_eodhd(ticker, genre))):
        lu = reseau.lire_cache("controle:%s:%s" % (source, symbole), AGE_SECOURS) if symbole else None
        if not lu or not reference:
            continue
        jour = max(lu)
        c = comparer({jour: reference}, {jour: lu[jour]}, NOMS[source])
        if jour > date_reference and c and abs(c[3]) < 40.0:
            return {"prix": c[2], "date": jour, "source": NOMS[source]}
    return None


def demander_secours(titres):
    """Lit en arriere-plan les clotures de `titres` [(ticker, genre)] : pretes au prochain affichage."""
    cles = lire_cles()
    if not secours.ACTIF or not cles or not titres or time.time() - _demande["t"] < DELAI_PANNE:
        return False
    _demande["t"] = time.time()

    def lire():
        sources = _Sources(cles)
        for ticker, genre in titres:
            try:
                sources.clotures(ticker, genre)
            except Exception:
                continue
    threading.Thread(target=lire, daemon=True).start()
    return True
