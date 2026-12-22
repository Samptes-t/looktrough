# -*- coding: utf-8 -*-
"""
pays.py — Repartition du patrimoine par PAYS des societes, ETF ouverts (transparence).

Le pays retenu est celui de la societe, pas celui de la cotation : Samsung cotee a
Londres en dollars reste coreenne, TSMC cotee a New York reste taiwanaise. Chaque
titre est rattache par la methode la plus sure disponible, et la methode est dite :

  1. « indice »  : indice dont les regles n'admettent que des societes americaines
                   (S&P 500, Dow Jones, S&P 400, S&P Total Market, secteur tech US).
  2. « profil »  : pays du siege publie par Yahoo (summaryProfile.country), pour les
                   titres detenus en direct et les compositions donnees en tickers Yahoo
                   (top 10, listes Wikipedia). Ticker des fondamentaux d'abord s'il est
                   renseigne (GDR, ADR).
  3. « devise »  : fichiers SPDR sans pays : devise de cotation LOCALE, quand elle
                   n'appartient qu'a un pays (JPY, GBP, CHF, KRW, TWD, INR...). Dollar de
                   Hong Kong : Chine dans un indice emergent (regle des indices : Hong Kong
                   y est classe developpe), Hong Kong dans un indice developpe.
  4. « place »   : actions en euros des fichiers SPDR : place de cotation principale
                   (code composite Bloomberg) obtenue d'OpenFIGI a partir du SEDOL
                   (gratuit, sans compte). Une societe de la zone euro est cotee chez elle.
  Sinon : « Non identifie », jamais devine (dont la part des ETF dont la composition
  n'est connue qu'en partie).

Crypto, or et autres actifs sans pays : « Autre ».
"""

import json
import time

import chemins
import marche
import patrimoine
import pays_noms
import portefeuille as pf
import reseau

URL_OPENFIGI = "https://api.openfigi.com/v3/mapping"
JOBS_PAR_REQUETE = 10            # sans cle : 10 identifiants par requete, 25 requetes par minute
PAUSE_OPENFIGI = 2.6

US_SEULEMENT = {"SP500", "SP500_EW", "DOW30", "SP_MIDCAP400", "US_TOTAL_MARKET", "SECTEUR_TECH_US"}
EMERGENTS = {"MSCI_EM"}

DEVISE_PAYS = {"JPY": "JP", "GBP": "GB", "GBp": "GB", "GBX": "GB", "CHF": "CH", "SEK": "SE", "DKK": "DK",
               "NOK": "NO", "AUD": "AU", "CAD": "CA", "KRW": "KR", "TWD": "TW", "INR": "IN", "CNY": "CN",
               "ZAR": "ZA", "SAR": "SA", "MXN": "MX", "AED": "AE", "BRL": "BR", "MYR": "MY", "THB": "TH",
               "PLN": "PL", "IDR": "ID", "ILS": "IL", "SGD": "SG", "NZD": "NZ", "QAR": "QA", "KWD": "KW",
               "TRY": "TR", "CLP": "CL", "PHP": "PH", "COP": "CO", "PEN": "PE", "HUF": "HU", "CZK": "CZ",
               "EGP": "EG", "GRD": "GR"}

# Codes composites Bloomberg (OpenFIGI, champ exchCode de la ligne composite) -> pays
PLACE_PAYS = {"US": "US", "GR": "DE", "GY": "DE", "FP": "FR", "NA": "NL", "IM": "IT", "SM": "ES", "BB": "BE",
              "FH": "FI", "ID": "IE", "AV": "AT", "PL": "PT", "LX": "LU", "GA": "GR", "LN": "GB", "SW": "CH",
              "SS": "SE", "DC": "DK", "NO": "NO", "JP": "JP", "KS": "KR", "TT": "TW", "HK": "HK", "CH": "CN",
              "CN": "CA", "AU": "AU", "IN": "IN", "SP": "SG", "IT": "IL", "NZ": "NZ", "PW": "PL", "BZ": "BR",
              "MM": "MX", "SJ": "ZA", "AB": "SA", "UH": "AE", "MK": "MY", "TB": "TH", "IJ": "ID", "TI": "TR",
              "QD": "QA", "KK": "KW", "CI": "CL", "PM": "PH", "CB": "CO", "PE": "PE", "HB": "HU", "CP": "CZ",
              "EY": "EG", "SL": "SI", "ET": "EE", "LR": "LV", "LH": "LT", "CY": "CY", "MV": "MT", "RO": "RO"}

METHODES = {"indice": "règle de l'indice (sociétés américaines)", "profil": "pays du siège (profil Yahoo)",
            "devise": "devise de cotation locale", "place": "place de cotation principale (OpenFIGI)",
            "choix": "votre choix (détails du titre)"}


def nom_pays(iso):
    return pays_noms.NOMS_FR.get(iso, iso)


def iso_depuis_anglais(nom):
    return pays_noms.ANGLAIS_VERS_ISO.get((nom or "").strip().lower())


# -----------------------------------------------------------------------------
# Bases de pays
#
# 1. Base INTEGREE au logiciel (donnees/pays_societes.json), fabriquee par
#    outils/construire_base_pays.py a partir des compositions de tous les indices du
#    registre : SEDOL -> pays (actions en euros, certificats en dollars) et ticker Yahoo
#    -> pays (top 10, listes Wikipedia). Lue une fois, gardee en memoire.
# 2. Base APPRISE sur ce PC (cache durable « pays:appris », un seul fichier) : ce qui
#    manquait a la base integree, resolu en ligne une fois pour toutes. Un « inconnu »
#    est retente apres 30 jours.
# Rien n'est jamais devine : une societe absente des deux bases et introuvable en ligne
# reste « Non identifie ».
# -----------------------------------------------------------------------------

CLE_APPRISE = "pays:appris"
RETENTE_INCONNU = 30 * 86400
_base = None
_appris = None
_appris_modifie = False


def base_integree():
    global _base
    if _base is None:
        try:
            with open(chemins.FICHIER_PAYS_SOCIETES, encoding="utf-8") as f:
                d = json.load(f)
            _base = {"sedol": d.get("sedol") or {}, "ticker": d.get("ticker") or {}, "date": d.get("date")}
        except (OSError, ValueError):
            _base = {"sedol": {}, "ticker": {}, "date": None}
    return _base


def _base_apprise():
    global _appris
    if _appris is None:
        valeur, _ = reseau.lire_cache_perime(CLE_APPRISE)
        _appris = valeur if isinstance(valeur, dict) else {}
        _appris.setdefault("sedol", {})
        _appris.setdefault("ticker", {})
    return _appris


def oublier_bases():
    """Pour les tests : relire les bases au prochain appel."""
    global _base, _appris, _appris_modifie
    _base, _appris, _appris_modifie = None, None, False


def enregistrer_apprise():
    """Ecrit la base apprise (une fois par calcul, pas a chaque titre)."""
    global _appris_modifie
    if _appris_modifie and _appris is not None:
        reseau.ecrire_cache(CLE_APPRISE, _appris)
        _appris_modifie = False


def _connu(genre, cle):
    """Pays connu (iso), "" si connu comme introuvable (moins de 30 jours), None si jamais cherche."""
    if not cle:
        return None
    iso = base_integree()[genre].get(cle)
    if iso is not None:
        return iso
    e = _base_apprise()[genre].get(cle)
    if not e:
        return None
    if e[0] or time.time() - e[1] < RETENTE_INCONNU:
        return e[0]
    return None


def _apprendre(genre, cle, iso):
    global _appris_modifie
    _base_apprise()[genre][cle] = [iso or "", time.time()]
    _appris_modifie = True


def _premier_mot(nom):
    mots = [m for m in (nom or "").upper().replace(".", " ").split() if len(m) >= 3]
    return mots[0] if mots else ""


def pays_profil(ticker, nom_attendu=None, reseau_autorise=True):
    """Pays du siege (Yahoo) ; avec `nom_attendu`, le ticker doit designer la meme societe."""
    if not ticker:
        return None
    cle = ticker if not nom_attendu else ticker + "|" + _premier_mot(nom_attendu)
    connu = _connu("ticker", cle)
    if connu is not None or not reseau_autorise:
        return connu or None
    try:
        p = marche.profil(ticker)
    except Exception:
        p = {}
    iso = iso_depuis_anglais(p.get("pays"))
    if iso and nom_attendu and _premier_mot(nom_attendu) not in (p.get("nom") or "").upper():
        iso = None
    _apprendre("ticker", cle, iso)
    return iso


# Place de cotation (code Bloomberg) -> suffixe Yahoo, pour lire le profil du siege
SUFFIXE_YAHOO = {"NA": ".AS", "FP": ".PA", "GY": ".DE", "GR": ".DE", "GF": ".F", "IM": ".MI", "SM": ".MC",
                 "BB": ".BR", "FH": ".HE", "ID": ".IR", "AV": ".VI", "PL": ".LS", "GA": ".AT", "LN": ".L",
                 "SW": ".SW", "SS": ".ST", "DC": ".CO", "NO": ".OL"}


def _pays_depuis_figi(donnees, ligne, reseau_autorise=True):
    """
    Pays d'une action a partir de la reponse OpenFIGI :
      1. places de cotation de la reponse (pays de chaque place connue) ;
      2. profil Yahoo du ticker local sur la place principale (ex. TTE.PA, ASML.AS), si le nom
         concorde : pays du SIEGE (Shell, cotee en euros a Amsterdam, reste britannique) ;
      3. a defaut, la place si elle n'appartient qu'a un pays ; sinon inconnu.
    """
    places = [x.get("exchCode") or "" for x in donnees]
    composite = [x.get("exchCode") for x in donnees if x.get("figi") and x.get("figi") == x.get("compositeFIGI")]
    principales = composite or [p for p in places if p in PLACE_PAYS]
    pays_places = {PLACE_PAYS[p] for p in principales if p in PLACE_PAYS}
    if ligne and ligne.get("ticker") and principales and principales[0] in SUFFIXE_YAHOO:
        iso = pays_profil(ligne["ticker"].replace(" ", "-") + SUFFIXE_YAHOO[principales[0]], ligne.get("nom"),
                          reseau_autorise)
        if iso:
            return iso
    return pays_places.pop() if len(pays_places) == 1 else None


def resoudre_sedols(sedols, max_requetes=20, envoyer=None, lignes=None):
    """
    Pays des SEDOL absents des deux bases (OpenFIGI puis profil Yahoo, voir _pays_depuis_figi) ;
    le resultat entre dans la base apprise. `lignes` : {sedol: ligne de composition} (ticker,
    nom). Retourne le nombre de SEDOL restant a resoudre.
    """
    envoyer = envoyer or (lambda corps: reseau.envoyer(URL_OPENFIGI, corps, entetes={"Content-Type": "application/json"}))
    lignes = lignes or {}
    a_faire = [s for s in dict.fromkeys(sedols) if s and _connu("sedol", s) is None]
    faites = 0
    while a_faire and faites < max_requetes:
        lot, a_faire = a_faire[:JOBS_PAR_REQUETE], a_faire[JOBS_PAR_REQUETE:]
        if faites:
            time.sleep(PAUSE_OPENFIGI)
        faites += 1
        try:
            code, texte = envoyer(json.dumps([{"idType": "ID_SEDOL", "idValue": s} for s in lot]))
            reponses = json.loads(texte) if code == 200 else None
        except (reseau.ErreurReseau, ValueError):
            reponses = None
        if not reponses:
            enregistrer_apprise()
            return len(a_faire) + len(lot)
        for s, r in zip(lot, reponses):
            _apprendre("sedol", s, _pays_depuis_figi(r.get("data") or [], lignes.get(s)))
    enregistrer_apprise()
    return len(a_faire)


# --- Un sous-jacent ---------------------------------------------------------------

def pays_sous_jacent(l, reseau_autorise=True):
    """(iso, methode) d'une ligne de composition ; (None, raison) si non identifiable."""
    source = l.get("source_indice")
    genre = l.get("type_source")
    if source in US_SEULEMENT:
        return "US", "indice"
    if genre != "ssga":
        iso = pays_profil(l.get("ticker"), reseau_autorise=reseau_autorise)
        return (iso, "profil") if iso else (None, "profil introuvable")
    devise = l.get("devise") or ""
    if devise == "HKD":
        if source in EMERGENTS:
            return "CN", "devise"
        if source in ("WORLD_EX_US", "MSCI_EUROPE"):
            return "HK", "devise"
        return None, "Chine ou Hong Kong"
    if devise in DEVISE_PAYS:
        return DEVISE_PAYS[devise], "devise"
    if devise == "EUR":
        iso = _connu("sedol", l.get("sedol"))
        if iso is None:
            return None, "à compléter"
        return (iso, "place") if iso else (None, "place inconnue")
    if devise == "USD":
        # Certificats (ADR, GDR) d'un indice non americain : base, sinon profil dont le nom concorde
        iso = _connu("sedol", l.get("sedol"))
        if iso is None:
            iso = pays_profil(l.get("ticker"), l.get("nom"), reseau_autorise)
            if not iso and "GDR" in (l.get("nom") or "").upper():
                iso = pays_profil((l.get("ticker") or "") + ".IL", l.get("nom"), reseau_autorise)
        return (iso, "profil") if iso else (None, "certificat en dollars non identifié")
    return None, "devise %s" % (devise or "inconnue")


# --- Repartition --------------------------------------------------------------

def _preparer(ticker, valeur):
    # Profil et indice reconnu suffisent : ni historique de cours, ni change
    ligne = pf._preparer_ligne({"ticker": ticker, "valeur": valeur}, "EUR", avec_historique=False)
    ligne["composition"] = pf._composition_de_ligne(ligne)
    return ligne


def repartition(perimetre="GLOBAL", tableau=None, max_requetes_figi=20, preparer=None):
    """
    Poids de chaque pays dans le perimetre (GLOBAL ou COMPTE:<code>), en % de sa valeur.
    """
    tableau = tableau or patrimoine.tableau_de_bord(avec_performance=False)
    lignes = patrimoine.lignes_perimetre(perimetre, tableau)
    total = sum(l["valeur"] for l in lignes)
    if not lignes or total <= 0:
        return {"disponible": False, "raison": "Aucune ligne valorisée dans ce périmètre."}
    fondamentaux = {i["ticker"]: i.get("ticker_fondamentaux") for i in patrimoine.instruments()}
    preparer = preparer or _preparer
    preparees = [(l, preparer(l["ticker"], l["valeur"])) for l in lignes]

    # Actions en euros des fichiers SPDR : places de cotation a obtenir d'OpenFIGI
    euros = {s["sedol"]: s for _, p in preparees for s in p["composition"].get("lignes") or []
             if s.get("type_source") == "ssga" and s.get("source_indice") not in US_SEULEMENT
             and s.get("devise") == "EUR" and s.get("sedol")}
    restants = resoudre_sedols(list(euros), max_requetes_figi, lignes=euros) if euros else 0

    pays, autres, non_id, detail = {}, {}, {}, []

    # Pays choisi par l'utilisateur (details optionnels d'un titre) : prioritaire sur le siege
    # publie, en direct comme a l'interieur des fonds (meme societe reconnue par son nom).
    import decouvrir
    noms_instruments = {i["ticker"]: i.get("nom") for i in patrimoine.instruments()}
    choix = {t: d["pays"] for t, d in patrimoine.details_titres().items() if d.get("pays")}
    choix_societes = {k: v for k, v in {decouvrir.cle_societe(noms_instruments.get(t)): iso
                                        for t, iso in choix.items()}.items() if k}

    def ajouter(iso, valeur, methode):
        e = pays.setdefault(iso, {"iso": iso, "nom": nom_pays(iso), "valeur": 0.0, "methodes": {}})
        e["valeur"] += valeur
        e["methodes"][methode] = e["methodes"].get(methode, 0.0) + valeur

    for l, p in preparees:
        v, c = l["valeur"], p["composition"]
        ligne_detail = {"ticker": l["ticker"], "nom": p.get("nom"), "valeur": v, "comptes": l.get("comptes")}
        if (p.get("type") or "").upper() == "CRYPTOCURRENCY":
            autres["Crypto-actifs"] = autres.get("Crypto-actifs", 0.0) + v
            ligne_detail["traitement"] = "Autre : crypto-actif"
        elif c.get("type_source") in ("hors_actions", "or"):
            nom = c.get("nom") or "Hors actions"       # or physique : « Autre : Or physique » (pas de pays)
            autres[nom] = autres.get(nom, 0.0) + v
            ligne_detail["traitement"] = "Autre : %s" % nom
        elif c.get("type_source") == "direct" and l["ticker"] in choix:
            iso = choix[l["ticker"]]
            ajouter(iso, v, "choix")
            siege = pays_profil(fondamentaux.get(l["ticker"]) or l["ticker"], reseau_autorise=False)
            ligne_detail["traitement"] = "Action : %s (votre choix%s)" % (
                nom_pays(iso), " ; siège publié : %s" % nom_pays(siege) if siege and siege != iso else "")
        elif c.get("type_source") == "direct":
            iso = pays_profil(fondamentaux.get(l["ticker"])) if fondamentaux.get(l["ticker"]) else None
            iso = iso or pays_profil(l["ticker"])
            if iso:
                ajouter(iso, v, "profil")
                ligne_detail["traitement"] = "Action : %s (pays du siège)" % nom_pays(iso)
            else:
                non_id["Action sans pays publié"] = non_id.get("Action sans pays publié", 0.0) + v
                ligne_detail["traitement"] = "Non identifié : pas de pays publié"
        else:
            identifie, total_compo = 0.0, 0.0
            for s in c.get("lignes") or []:
                part = v * s["poids"] / 100.0
                total_compo += part
                cle = decouvrir.cle_societe(s.get("nom")) if choix_societes else ""
                iso, methode = (choix_societes[cle], "choix") if cle in choix_societes else pays_sous_jacent(s)
                if iso:
                    ajouter(iso, part, methode)
                    identifie += part
                else:
                    non_id[methode] = non_id.get(methode, 0.0) + part
            reste = v - total_compo
            if reste > 1e-9:
                non_id["composition non détaillée"] = non_id.get("composition non détaillée", 0.0) + reste
            ligne_detail["traitement"] = "Fonds ouvert : %s · %.0f %% rattaché à un pays" % (
                c.get("origine") or c.get("nom") or "composition", identifie / v * 100.0 if v else 0.0)
            ligne_detail["identifie_pct"] = identifie / v * 100.0 if v else None
        detail.append(ligne_detail)

    enregistrer_apprise()
    liste = sorted(pays.values(), key=lambda e: -e["valeur"])
    for e in liste:
        e["poids"] = e["valeur"] / total * 100.0
        e["methodes"] = {METHODES[m]: x / total * 100.0 for m, x in e["methodes"].items()}
    return {
        "disponible": True, "perimetre": perimetre, "valeur": total,
        "pays": liste,
        "autre": {k: {"valeur": x, "poids": x / total * 100.0} for k, x in autres.items()},
        "non_identifie": {k: {"valeur": x, "poids": x / total * 100.0} for k, x in non_id.items()},
        "poids_identifie": sum(e["poids"] for e in liste),
        "lignes": sorted(detail, key=lambda d: -d["valeur"]),
        "a_completer": restants,
        "calcule_le": time.strftime("%d/%m/%Y %H:%M"),
        "sources": "Compositions : fichiers SPDR, listes Wikipedia, top 10 Yahoo (comme la Transparence). Pays : "
                   "règle de l'indice, profil Yahoo (siège), devise locale, place principale OpenFIGI.",
    }
