# -*- coding: utf-8 -*-
"""
mobile.py — Acces mobile (phase 4), cote PC.

Principe (voir PLAN.md, option A retenue) :
  1. Le PC reste la source de verite et fait tout le calcul lourd.
  2. Il produit un INSTANTANE (JSON) : patrimoine, courbe du capital,
     transparence deja calculee, watchlists, fiches des societes suivies.
  3. Le NAVIGATEUR du PC le compresse puis le chiffre (AES-GCM, cle derivee
     de la phrase secrete par PBKDF2) : Python ne voit jamais la phrase.
  4. Python depose ce blob chiffre sur un Worker Cloudflare (gratuit), via
     `reseau.envoyer` : l'hebergeur ne voit que du chiffre.
  5. Le telephone le telecharge, le dechiffre avec la meme phrase, et
     recalcule les valeurs avec des cours frais (proxy du Worker).

La publication du Worker se fait par l'API officielle de Cloudflare (pas
d'outil Node a installer) : un seul module JavaScript, qui embarque les
fichiers de l'application mobile, et un espace de stockage KV.

Secrets
-------
* Jeton d'API Cloudflare : demande a chaque publication, jamais enregistre.
* Jeton d'ecriture (PC -> Worker) et jeton de lecture (telephone -> Worker) :
  tires au hasard, gardes dans la base locale et dans les secrets du Worker.
* Phrase secrete : jamais transmise, ni au serveur local ni a Cloudflare.
Aucun de ces secrets n'est ecrit dans le depot ni dans les journaux.
"""

import base64
import json
import os
import re
import secrets
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import base
import chemins
import entreprises
import logos
import marche
import patrimoine
import reseau
import watchlists

API = "https://api.cloudflare.com/client/v4"
NOM_WORKER = "looktrough"
TITRE_KV = "looktrough-instantane"
DATE_COMPATIBILITE = "2025-09-01"
DOSSIER_MOBILE = os.path.join(chemins.RESSOURCES, "code", "mobile") if not chemins.EMBARQUE \
    else os.path.join(chemins.RESSOURCES, "mobile")
FICHIERS_PWA = ("index.html", "mobile.js", "mobile.css", "chiffrement.js", "theme.js", "sw.js",
                "manifest.webmanifest", "icone.svg", "icone-180.png", "icone-192.png", "icone-512.png",
                "icone-512-masquable.png")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".webmanifest": "application/manifest+json",
         ".svg": "image/svg+xml", ".png": "image/png"}
MAX_SOCIETES = 30


class ErreurMobile(Exception):
    pass


# ---------------------------------------------------------------------------
# 1. Instantane
# ---------------------------------------------------------------------------

def _resume_transparence(rapport):
    """Ce que le telephone affiche de la transparence : expositions, doublons, repartitions."""
    if not rapport:
        return None
    T = rapport.get("transparence") or {}
    garder = ("ticker", "nom", "poids", "via", "sources", "devise", "pays")
    return {
        "perimetre": rapport.get("perimetre"), "calcule_le": rapport.get("calcule_le") or rapport.get("date_analyse"),
        "nombre_titres": T.get("nombre_titres"), "couverture": T.get("couverture"),
        "poids_top10": T.get("poids_top10"), "equivalent_lignes": T.get("equivalent_lignes"),
        "poids_hors_actions": T.get("poids_hors_actions"), "poids_non_detaille": T.get("poids_non_detaille"),
        "sous_jacents": [{k: s.get(k) for k in garder} for s in (T.get("sous_jacents") or [])[:150]],
        "doublons": [{k: s.get(k) for k in garder} for s in (T.get("doublons") or [])[:40]],
        "secteurs": T.get("secteurs"), "zones": T.get("zones"), "devises": T.get("devises"),
        "lignes": [{"ticker": l["ticker"], "nom": l["nom"], "poids": l.get("poids"),
                    "source": (l.get("composition") or {}).get("type_source"),
                    "indice": (l.get("reconnaissance") or {}).get("nom"),
                    "confiance": (l.get("reconnaissance") or {}).get("confiance")} for l in rapport.get("lignes") or []],
        "comptes_par_ticker": rapport.get("comptes_par_ticker"),
    }


def _societe(ticker):
    """Fiche compacte d'une societe : cotation, chiffres cles, ratios, series annuelles clefs."""
    try:
        f = entreprises.fiche(ticker)
    except Exception:
        return None
    sortie = {k: f.get(k) for k in ("ticker", "nom", "place", "devise", "devise_comptes", "capitalisation",
                                    "devise_capitalisation", "secteur", "industrie", "chiffres_cles",
                                    "ticker_fondamentaux")}
    try:
        sortie["ratios"] = entreprises.ratios(ticker).get("ratios")
    except Exception:
        sortie["ratios"] = None
    try:
        e = entreprises.etats_financiers(ticker)
        if e.get("disponible"):
            A = e["annuel"]
            sortie["etats"] = {
                "source": e["source"], "devise": e["devise_comptes"],
                "periodes": [p["libelle"] for p in A["periodes"]][-8:],
                "series": {c: (A["series"].get(c) or [])[-8:] for c in
                           ("chiffre_affaires", "resultat_net", "fcf", "marge_nette", "marge_fcf", "dette_nette")},
            }
    except Exception:
        pass
    return sortie


TAILLE_MAX_LOGOS = 600 * 1024       # logos embarques (data:) : plafond du total, avant chiffrement


def _logos(tickers, courtiers=()):
    """Logos (logos.py, deja en cache le plus souvent) en data: URI : le telephone ne contacte
    aucun site de logos (la CSP du Worker l'interdit d'ailleurs). Sans logo : monogramme.
    Banques et courtiers des enveloppes d'abord, sous la cle « courtier:<cle> »."""
    sortie, total = {}, 0
    for t in ["courtier:" + c for c in dict.fromkeys(c for c in courtiers if c)] + list(tickers):
        if not t or t.startswith("^") or "=" in t:
            continue
        try:
            if t.startswith("courtier:"):
                octets = logos.logo_courtier(t.split(":", 1)[1])
            else:
                octets = logos.logo(t, isin=(patrimoine.instrument_par_ticker(t) or {}).get("isin"))
        except Exception:
            octets = None
        if not octets:
            continue
        uri = "data:%s;base64,%s" % (logos.type_mime(octets), base64.b64encode(octets).decode("ascii"))
        if total + len(uri) > TAILLE_MAX_LOGOS:
            break
        sortie[t] = uri
        total += len(uri)
    return sortie


def _tickers_surs(transparences, n=25):
    """Tickers des premieres expositions reelles dont le logo ne peut pas se tromper de societe :
    ticker Yahoo complet (ASML.AS) ou societe americaine (META). « MC » seul (LVMH dans un ETF
    europeen) designerait une autre societe a New York : monogramme dans ce cas."""
    sortie = []
    for r in (transparences or {}).values():
        for s in ((r or {}).get("transparence") or {}).get("sous_jacents") or []:
            t = s.get("ticker") or ""
            if len(sortie) >= n:
                return sortie
            if t and ("." in t or s.get("pays") in ("Etats-Unis", "États-Unis")):
                sortie.append(t)
        break       # le premier perimetre (celui que montre le telephone)
    return sortie


def _resume_pays(R):
    if not R or not R.get("disponible"):
        return None
    return {"pays": [{"iso": p.get("iso"), "nom": p.get("nom"), "poids": p.get("poids"), "valeur": p.get("valeur")}
                     for p in R.get("pays") or []],
            "autre": R.get("autre"), "non_identifie": R.get("non_identifie"),
            "poids_identifie": R.get("poids_identifie"), "calcule_le": R.get("calcule_le")}


def _references(dates_historique):
    """Clotures ajustees des ETF de reference (patrimoine.REFERENCES), coupees au debut de l'historique."""
    if not dates_historique:
        return []
    debut = str(dates_historique[0])[:10]

    def une(ref):
        try:
            r = patrimoine.serie_reference(ref[0])
        except Exception:
            return None      # source muette : cette reference manque, les autres restent
        couples = [(d, p) for d, p in zip(r["dates"], r["prix"]) if p is not None]
        # On garde la cloture de la veille du debut (base de la fenetre « MAX »)
        k = max(0, next((i for i, (d, _) in enumerate(couples) if d >= debut), len(couples)) - 1)
        couples = couples[k:]
        if len(couples) < 2:
            return None
        return {"ticker": r["ticker"], "libelle": r["libelle"], "source": r["source"],
                "dates": [d for d, _ in couples], "prix": [round(p, 4) for _, p in couples]}
    with ThreadPoolExecutor(max_workers=3) as pool:
        return [x for x in pool.map(une, patrimoine.REFERENCES) if x]


def construire_instantane(transparences=None, historique=None, historique_intrajour=None, pays=None, fins=None):
    """
    Assemble l'instantane. `transparences` : resultats deja calcules par le
    serveur (on n'en relance pas : c'est le calcul le plus long).
    """
    debut = time.time()
    tableau = patrimoine.tableau_de_bord()
    lignes = [{k: l.get(k) for k in (
        "compte", "ticker", "nom", "quantite", "prix", "devise", "taux", "prix_eur", "valeur", "poids_compte",
        "poids_global", "categorie", "variation_jour_pct", "per", "per_statut", "volatilite_30j", "marge_nette",
        "marge_fcf", "rendement_dividende", "pru", "pv_latente", "heure_cotation", "decalage_place", "variation_derniere_seance_pct",
        "variation_jour_eur", "base_jour", "est_especes", "prix_estime",
        "ticker_fondamentaux")} for l in tableau["lignes"]]
    listes = []
    for l in watchlists.listes():
        try:
            d = watchlists.donnees(l["id"])
            titres = d["titres"]
        except Exception:
            titres = [{"ticker": t["ticker"], "couleur": t["couleur"]} for t in watchlists.titres(l["id"])]
        listes.append({"id": l["id"], "nom": l["nom"], "colonnes": l["colonnes"], "titres": titres})

    suivis_marches = indices_suivis()
    try:
        cot = marche.lot_cotations([i["ticker"] for i in suivis_marches], fraicheur=300)
    except Exception:
        cot = {}
    marches = []
    for i in suivis_marches:
        c = cot.get(i["ticker"]) or {}
        marches.append({"ticker": i["ticker"], "nom": i["nom"], "prix": c.get("prix"), "devise": c.get("devise"),
                        "variation_pct": c.get("variation_jour_pct"), "heure": c.get("heure_cotation")})

    suivis = [l["ticker"] for l in lignes if l.get("categorie") == "Actions en direct"]
    for l in listes:
        suivis += [t["ticker"] for t in l["titres"]]
    suivis = list(dict.fromkeys(suivis))[:MAX_SOCIETES]
    with ThreadPoolExecutor(max_workers=4) as pool:
        societes = {t: s for t, s in zip(suivis, pool.map(_societe, suivis)) if s}

    return {
        "format": "looktrough-instantane", "version": 1,
        "genere_le": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "patrimoine": {k: tableau.get(k) for k in (
            "date", "valeur_totale", "variation_jour", "enveloppes", "repartition_enveloppes",
            "repartition_classes", "repartition_devises", "stock_picking", "beta", "concentration",
            "dividendes_annuels_estimes", "exclus", "especes_non_suivies")},
        "lignes": lignes,
        # Minuit, changes de minuit et operations du jour : le telephone refait le meme calcul
        "jour": tableau.get("jour"),
        "historique": historique,
        # Dernier mois a plusieurs points par jour (periode « 1M » du telephone)
        "historique_intrajour": historique_intrajour,
        # 7 derniers jours toutes les 2 h (« 1S ») ; « 1J » est calcule en direct par le telephone
        "historiques_fins": {k: v for k, v in (fins or {}).items() if v},
        "transparence": {cle: _resume_transparence(r) for cle, r in (transparences or {}).items() if r},
        "watchlists": listes,
        "marches": marches,
        # Operations du telephone deja fusionnees : il les retire de son journal
        "operations_integrees": operations_traitees(),
        "societes": societes,
        # Repartition par pays (meme calcul que le tableau de bord) et logos embarques
        "pays": _resume_pays(pays),
        # Indices de reference de la base 100 (memes ETF que le PC), depuis le debut de l'historique
        "references": _references((historique or {}).get("dates") or []),
        "logos": _logos([l["ticker"] for l in lignes if not l.get("est_especes")] +
                        [t["ticker"] for l in listes for t in l["titres"]] +
                        _tickers_surs(transparences),
                        [e.get("courtier_cle") for e in tableau.get("enveloppes") or []]),
        "duree_calcul": round(time.time() - debut, 1),
    }


MAX_INDICES = 12


def indices_suivis():
    liste = base.reglage("indices_suivis")
    return liste if isinstance(liste, list) else []


def definir_indices(texte, existants):
    """
    Liste des indices de la section « Marchés » du telephone, saisie sur le PC :
    une ligne par indice, « SYMBOLE ; Nom affiche » (le nom est facultatif).
    `existants(tickers)` renvoie ceux que Yahoo connait : les autres sont refuses.
    """
    import watchlists
    demandes = []
    for ligne in (texte or "").splitlines():
        if not ligne.strip():
            continue
        symbole, _, nom = ligne.partition(";")
        try:
            t = watchlists._ticker(symbole)
        except base.ErreurBase:
            raise ErreurMobile("Symbole invalide : %s" % symbole.strip())
        if t not in [d["ticker"] for d in demandes]:
            demandes.append({"ticker": t, "nom": nom.strip() or t})
    if len(demandes) > MAX_INDICES:
        raise ErreurMobile("%d indices au maximum." % MAX_INDICES)
    inconnus = [d["ticker"] for d in demandes if d["ticker"] not in existants([d["ticker"] for d in demandes])]
    if inconnus:
        raise ErreurMobile("Inconnu(s) chez Yahoo Finance : %s" % ", ".join(inconnus))
    base.definir_reglage("indices_suivis", demandes)
    return demandes


# ---------------------------------------------------------------------------
# 2. Worker : assemblage du module
# ---------------------------------------------------------------------------

def _lire(nom):
    with open(os.path.join(DOSSIER_MOBILE, nom), "r", encoding="utf-8") as f:
        return f.read()


def module_worker():
    """worker.js avec les fichiers de l'application mobile embarques (une seule partie a publier)."""
    fichiers = {}
    for n in FICHIERS_PWA:
        if n.endswith(".png"):     # binaire : base64, decode par le Worker
            with open(os.path.join(DOSSIER_MOBILE, "public", n), "rb") as f:
                fichiers["/" + n] = {"type": TYPES[".png"], "contenu": base64.b64encode(f.read()).decode("ascii"), "base64": True}
        else:
            fichiers["/" + n] = {"type": TYPES[os.path.splitext(n)[1]], "contenu": _lire("public/" + n)}
    fichiers["/"] = fichiers["/index.html"]
    source = _lire("worker.js")
    if "/*__FICHIERS__*/" not in source:
        raise ErreurMobile("worker.js : emplacement des fichiers introuvable.")
    return source.replace("/*__FICHIERS__*/null", json.dumps(fichiers, ensure_ascii=False))


def _multipart(parties):
    """parties : [(nom, nom de fichier, type, octets)] -> (corps, type de contenu)."""
    frontiere = "----looktrough" + uuid.uuid4().hex
    corps = b""
    for nom, fichier, type_, octets in parties:
        corps += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"%s\r\nContent-Type: %s\r\n\r\n"
                  % (frontiere, nom, '; filename="%s"' % fichier if fichier else "", type_)).encode("utf-8")
        corps += octets + b"\r\n"
    corps += ("--%s--\r\n" % frontiere).encode("utf-8")
    return corps, "multipart/form-data; boundary=" + frontiere


# ---------------------------------------------------------------------------
# 3. Publication sur Cloudflare (API officielle)
# ---------------------------------------------------------------------------

def _api(methode, chemin, jeton, corps=None, type_contenu="application/json"):
    entetes = {"Authorization": "Bearer " + jeton}
    if corps is not None:
        entetes["Content-Type"] = type_contenu
        if isinstance(corps, (dict, list)):
            corps = json.dumps(corps)
    code, texte = reseau.envoyer(API + chemin, corps if corps is not None else b"", methode=methode, entetes=entetes)
    try:
        reponse = json.loads(texte)
    except ValueError:
        reponse = {"success": False, "errors": [{"message": texte[:200]}]}
    if code >= 400 or not reponse.get("success", False):
        messages = "; ".join("%s%s" % (("[%s] " % e["code"]) if e.get("code") else "", e.get("message", ""))
                             for e in reponse.get("errors") or []) or "HTTP %d" % code
        raise ErreurMobile("Cloudflare a refusé « %s %s » : %s" % (methode, chemin.split("?")[0], messages))
    return reponse.get("result")


def etat():
    r = base.reglages()
    return {
        "deploye": bool(r.get("mobile_url")), "url": r.get("mobile_url"), "compte": r.get("mobile_compte"),
        "derniere_publication": r.get("mobile_derniere_publication"),
        "derniere_taille": r.get("mobile_derniere_taille"),
        "sel": r.get("mobile_sel"),
        "lien_telephone": ("%s/#lecture=%s%s" % (r["mobile_url"], r["mobile_jeton_lecture"],
                                                  "&modifs=" + r["mobile_jeton_modifs"] if r.get("mobile_jeton_modifs") else ""))
                          if r.get("mobile_url") and r.get("mobile_jeton_lecture") else None,
        "derniere_fusion": r.get("mobile_derniere_fusion"),
        "synchro_auto": r.get("mobile_synchro_auto", True),
    }


def sel():
    """Sel PBKDF2 (non secret), tire une fois et garde : le telephone le relit dans l'instantane."""
    s = base.reglage("mobile_sel")
    if not s:
        s = secrets.token_hex(16)
        base.definir_reglage("mobile_sel", s)
    return s


def deployer(compte_id, jeton_api):
    """
    Publie (ou republie) le Worker. Etapes, toutes par l'API officielle :
      1. espace KV « looktrough-instantane » (cree une fois, identifiant garde) ;
      2. jetons d'ecriture et de lecture (tires une fois, gardes) ;
      3. module JavaScript + liaisons (KV, deux secrets) ;
      4. activation sur le sous-domaine workers.dev du compte.
    Le jeton d'API n'est jamais enregistre.
    """
    compte_id = (compte_id or "").strip()
    jeton_api = (jeton_api or "").strip()
    if not compte_id or not jeton_api:
        raise ErreurMobile("Identifiant de compte et jeton d'API requis.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", compte_id):
        raise ErreurMobile("Identifiant de compte invalide : copiez-le tel quel depuis Cloudflare.")
    kv = base.reglage("mobile_kv")
    if not kv:
        existants = _api("GET", "/accounts/%s/storage/kv/namespaces?per_page=100" % compte_id, jeton_api) or []
        kv = next((n["id"] for n in existants if n.get("title") == TITRE_KV), None)
        if not kv:
            kv = _api("POST", "/accounts/%s/storage/kv/namespaces" % compte_id, jeton_api, {"title": TITRE_KV})["id"]
        base.definir_reglage("mobile_kv", kv)
    ecriture = base.reglage("mobile_jeton_ecriture") or secrets.token_urlsafe(32)
    lecture = base.reglage("mobile_jeton_lecture") or secrets.token_urlsafe(32)
    # Jeton d'ecriture du TELEPHONE : distinct de celui du PC, il ne permet
    # d'ecrire que le bloc des modifications de watchlists.
    modifs = base.reglage("mobile_jeton_modifs") or secrets.token_urlsafe(32)
    base.definir_reglage("mobile_jeton_ecriture", ecriture)
    base.definir_reglage("mobile_jeton_lecture", lecture)
    base.definir_reglage("mobile_jeton_modifs", modifs)

    metadata = {"main_module": "worker.js", "compatibility_date": DATE_COMPATIBILITE, "bindings": [
        {"type": "kv_namespace", "name": "INSTANTANES", "namespace_id": kv},
        {"type": "secret_text", "name": "JETON_ECRITURE", "text": ecriture},
        {"type": "secret_text", "name": "JETON_LECTURE", "text": lecture},
        {"type": "secret_text", "name": "JETON_MODIFS", "text": modifs}]}
    corps, type_contenu = _multipart([
        ("metadata", None, "application/json", json.dumps(metadata).encode("utf-8")),
        ("worker.js", "worker.js", "application/javascript+module", module_worker().encode("utf-8"))])
    _api("PUT", "/accounts/%s/workers/scripts/%s" % (compte_id, NOM_WORKER), jeton_api, corps, type_contenu)
    _api("POST", "/accounts/%s/workers/scripts/%s/subdomain" % (compte_id, NOM_WORKER), jeton_api, {"enabled": True})
    sous_domaine = (_api("GET", "/accounts/%s/workers/subdomain" % compte_id, jeton_api) or {}).get("subdomain")
    if not sous_domaine:
        raise ErreurMobile("Votre compte n'a pas encore de sous-domaine workers.dev : ouvrez une fois la page "
                           "« Workers & Pages » du tableau de bord Cloudflare pour le choisir, puis recommencez.")
    url = "https://%s.%s.workers.dev" % (NOM_WORKER, sous_domaine)
    base.definir_reglage("mobile_url", url)
    base.definir_reglage("mobile_compte", compte_id)
    return etat()


def revoquer_lecture():
    """
    Telephone perdu : le jeton de lecture est oublie. La prochaine publication
    en tire un nouveau ; l'ancien lien cesse alors de fonctionner.
    """
    with base.ecriture() as c:
        c.execute("DELETE FROM reglages WHERE cle IN ('mobile_jeton_lecture', 'mobile_jeton_modifs')")
    return etat()


def publier(paquet):
    """Depose l'instantane CHIFFRE (produit par le navigateur) sur le Worker."""
    r = base.reglages()
    if not r.get("mobile_url") or not r.get("mobile_jeton_ecriture"):
        raise ErreurMobile("Accès mobile non publié : publiez d'abord le Worker.")
    _verifier_paquet(paquet)
    # Ordre des champs fixe : le Worker controle l'en-tete sans analyser tout le JSON
    corps = json.dumps({"format": "looktrough-chiffre", "version": paquet.get("version", 1),
                        "sel": paquet["sel"], "iv": paquet["iv"], "genere_le": paquet.get("genere_le"),
                        "donnees": paquet["donnees"]})
    code, texte = reseau.envoyer(r["mobile_url"] + "/api/instantane", corps, methode="PUT",
                                 entetes={"Authorization": "Bearer " + r["mobile_jeton_ecriture"],
                                          "Content-Type": "application/json"})
    if code != 200:
        raise ErreurMobile("Le Worker a refusé l'instantané (HTTP %d) : %s" % (code, texte[:200]))
    base.definir_reglage("mobile_derniere_publication", time.strftime("%d/%m/%Y %H:%M:%S"))
    base.definir_reglage("mobile_derniere_taille", len(corps))
    return etat()


def _verifier_paquet(paquet):
    """Garde-fou : on ne laisse partir qu'un paquet chiffre, jamais du JSON en clair."""
    if not isinstance(paquet, dict) or paquet.get("format") != "looktrough-chiffre":
        raise ErreurMobile("Paquet refusé : il doit être chiffré par le navigateur.")
    for champ in ("sel", "iv", "donnees"):
        if not isinstance(paquet.get(champ), str) or not paquet[champ]:
            raise ErreurMobile("Paquet chiffré incomplet (%s)." % champ)
    if "patrimoine" in paquet or "lignes" in paquet:
        raise ErreurMobile("Paquet refusé : contenu en clair détecté.")


# ---------------------------------------------------------------------------
# 4. Modifications faites sur le telephone (watchlists)
# ---------------------------------------------------------------------------

MAX_TRAITEES = 3000


def operations_traitees():
    ids = base.reglage("mobile_operations_traitees")
    return ids if isinstance(ids, list) else []


def lire_modifications():
    """
    Bloc CHIFFRE des modifications du telephone, lu sur le Worker avec le jeton
    d'ecriture du PC. Le navigateur du PC le dechiffre puis appelle fusionner().
    None s'il n'y en a pas.
    """
    r = base.reglages()
    if not r.get("mobile_url") or not r.get("mobile_jeton_ecriture"):
        raise ErreurMobile("Accès mobile non publié.")
    code, texte = reseau.envoyer(r["mobile_url"] + "/api/modifications", b"", methode="GET",
                                 entetes={"Authorization": "Bearer " + r["mobile_jeton_ecriture"]})
    if code == 404:
        return None
    if code != 200:
        raise ErreurMobile("Lecture des modifications du téléphone impossible (HTTP %d) : %s" % (code, texte[:200]))
    paquet = json.loads(texte)
    _verifier_paquet(paquet)
    return paquet


def fusionner(journal):
    """
    Applique le journal DECHIFFRE (par le navigateur du PC) aux watchlists,
    derniere modification gagnante (voir watchlists.appliquer_operations).
    Les identifiants traites sont gardes : renvoyes au telephone dans
    l'instantane, et jamais appliques deux fois.
    """
    if not isinstance(journal, dict) or journal.get("format") != "looktrough-modifications":
        raise ErreurMobile("Journal de modifications illisible.")
    deja = operations_traitees()
    rapport = watchlists.appliquer_operations(journal.get("operations") or [], deja)
    if rapport["traitees"]:
        tout = (deja + rapport["traitees"])[-MAX_TRAITEES:]
        base.definir_reglage("mobile_operations_traitees", tout)
        base.definir_reglage("mobile_derniere_fusion", time.strftime("%d/%m/%Y %H:%M:%S"))
    return rapport


def tester_cotations():
    """Le Worker obtient-il des cotations Yahoo depuis les serveurs de Cloudflare ?"""
    r = base.reglages()
    if not r.get("mobile_url"):
        raise ErreurMobile("Accès mobile non publié.")
    code, texte = reseau.envoyer(r["mobile_url"] + "/api/diagnostic", b"", methode="GET",
                                 entetes={"X-Lecture": r["mobile_jeton_lecture"]})
    try:
        return json.loads(texte)
    except ValueError:
        return {"erreur": "HTTP %d : %s" % (code, texte[:200])}
