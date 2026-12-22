# -*- coding: utf-8 -*-
"""
portefeuille.py — Construction du portefeuille et transparence (look-through).

Deux etapes :

1. `construire()` transforme la saisie de l'utilisateur (des tickers avec
   soit un poids, soit un nombre de parts) en un portefeuille homogene :
   tout est ramene a une devise unique, les poids sont normalises a 100 %,
   et chaque ligne est enrichie (nom, type, indice suivi, historique).

2. `transparence()` fait le travail central du logiciel : elle "ouvre" chaque
   ETF pour remonter aux actions reellement detenues, puis additionne les
   expositions. Si le meme titre est present dans trois ETF differents, il
   apparait UNE fois avec son poids total — c'est tout l'interet.
"""

import datetime
from concurrent.futures import ThreadPoolExecutor

import calculs
import composition as compo
import indices
import marche
import reseau

PERIODES = [
    ("1 mois", 21), ("3 mois", 63), ("6 mois", 126),
    ("1 an", 252), ("3 ans", 756), ("5 ans", 1260),
]


# ---------------------------------------------------------------------------
# Performances
# ---------------------------------------------------------------------------

def _perf_sur(prix, jours):
    if len(prix) < jours + 1:
        return None
    debut = prix[-(jours + 1)]
    if not debut or debut <= 0:
        return None
    return (prix[-1] / debut - 1.0) * 100.0


def _perf_debut_annee(dates, prix):
    annee = datetime.date.today().year
    for i, d in enumerate(dates):
        if d[:4] == str(annee):
            if i == 0 or not prix[i - 1]:
                return None
            return (prix[-1] / prix[i - 1] - 1.0) * 100.0
    return None


def performances(dates, prix):
    sortie = {}
    for libelle, jours in PERIODES:
        sortie[libelle] = _perf_sur(prix, jours)
    sortie["Depuis 1er janvier"] = _perf_debut_annee(dates, prix)
    sortie["Annualisee (max)"] = calculs.performance_annualisee(prix, len(prix))
    return sortie


# ---------------------------------------------------------------------------
# Etape 1 : construction
# ---------------------------------------------------------------------------

def _preparer_ligne(saisie, devise_cible, avec_historique=True):
    """Recupere tout ce qu'il faut savoir sur une ligne saisie.
    `avec_historique=False` : profil et indice reconnu seulement (repartition par pays),
    sans telecharger cinq ans de cours ni le change."""
    ticker = saisie["ticker"].strip().upper()
    ligne = {
        "ticker": ticker,
        "saisie": saisie.get("valeur"),
        "erreur": None,
    }

    try:
        fiche = marche.profil(ticker)
    except Exception as e:
        fiche = {"ticker": ticker, "nom": ticker, "type": "", "est_fonds": False}
        ligne["erreur"] = "Profil indisponible (%s)" % type(e).__name__

    hist = {"dates": [], "prix": [], "devise": fiche.get("devise")}
    if avec_historique:
        try:
            hist = marche.historique(ticker, "5y")
        except Exception as e:
            ligne["erreur"] = "Historique indisponible (%s)" % type(e).__name__

    devise = fiche.get("devise") or hist.get("devise") or devise_cible
    prix = hist["prix"][-1] if hist["prix"] else fiche.get("prix")

    change = 1.0
    if avec_historique:
        try:
            change = marche.taux_change(devise, devise_cible)
        except Exception:
            change = 1.0

    ligne.update({
        "nom": fiche.get("nom") or ticker,
        "type": fiche.get("type") or "",
        "est_fonds": bool(fiche.get("est_fonds")),
        "est_indice": bool(fiche.get("est_indice")),
        "est_action": bool(fiche.get("est_action")),
        "classe_actif": fiche.get("classe_actif") or "Autre",
        "devise": devise,
        "prix": prix,
        "change": change,
        "prix_converti": (prix * change) if prix else None,
        "place": fiche.get("place"),
        "frais": fiche.get("frais"),
        "categorie_fonds": fiche.get("categorie_fonds"),
        "famille_fonds": fiche.get("famille_fonds"),
        "secteur": fiche.get("secteur"),
        "pays": fiche.get("pays"),
        "profil": fiche,
        "dates": hist["dates"],
        "serie": hist["prix"],
        "performances": performances(hist["dates"], hist["prix"]),
    })

    # Identification de l'indice suivi
    reconnaissance = indices.identifier(ligne["nom"], ticker)
    ligne["reconnaissance"] = {
        "id": reconnaissance["indice"]["id"] if reconnaissance["indice"] else None,
        "nom": reconnaissance["indice"]["nom"] if reconnaissance["indice"] else None,
        "famille": reconnaissance["indice"]["famille"] if reconnaissance["indice"] else None,
        "confiance": reconnaissance["confiance"],
        "approximation": reconnaissance.get("approximation", False),
        "origine": reconnaissance["origine"],
        "nom_nettoye": reconnaissance["nom_nettoye"],
        "attributs": reconnaissance["attributs"],
        "candidats": reconnaissance["candidats"],
        "classe_hors_actions": reconnaissance["classe"],
    }

    # Yahoo type "EQUITY" certains vehicules cotes (ETC sur l'or, ETN...).
    # Afficher « Action » pour un ETC or serait faux : on corrige la classe
    # affichee. Les ETF gardent « ETF » — c'est bien leur structure, leur
    # classe d'actif apparaissant ailleurs dans l'analyse.
    if (ligne["est_action"] and reconnaissance["classe"]
            and indices.est_vehicule_cote(ligne["nom"])):
        ligne["classe_actif"] = reconnaissance["classe"]
        ligne["est_action"] = False

    return ligne


def construire(saisies, devise_cible="EUR", mode="poids", avec_historique=True):
    """
    saisies : [{"ticker": "CW8.PA", "valeur": 40}, ...]
    mode    : "poids" (en %) ou "quantite" (nombre de parts)
    """
    if not saisies:
        raise ValueError("Aucune ligne saisie")

    with ThreadPoolExecutor(max_workers=6) as pool:
        lignes = list(pool.map(lambda s: _preparer_ligne(s, devise_cible, avec_historique), saisies))

    # Valorisation
    if mode == "quantite":
        for l in lignes:
            q = float(l["saisie"] or 0)
            l["quantite"] = q
            l["valeur"] = q * (l["prix_converti"] or 0)
    else:
        for l in lignes:
            l["quantite"] = None
            l["valeur"] = float(l["saisie"] or 0)

    total = sum(l["valeur"] for l in lignes) or 1.0
    for l in lignes:
        l["poids"] = l["valeur"] / total * 100.0

    return {
        "devise": devise_cible,
        "mode": mode,
        "valeur_totale": total if mode == "quantite" else None,
        "lignes": lignes,
        "date_analyse": datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
    }


# ---------------------------------------------------------------------------
# Etape 2 : transparence
# ---------------------------------------------------------------------------

CLE_OR = "__OR__"     # cle de cumul de l'or physique (jamais un ticker)


def est_detenu_en_direct(ligne):
    """
    Vrai si la ligne est une action detenue en direct (elle est alors son
    propre sous-jacent). Sans appel reseau : sert aussi a lancer tot les
    traitements propres aux actions (SEC), en parallele des compositions.
    """
    reco = ligne["reconnaissance"]
    faux_titre = (not ligne["est_fonds"]
                  and not ligne.get("est_indice")
                  and reco.get("classe_hors_actions")
                  and indices.est_vehicule_cote(ligne["nom"]))
    ouvrable = ligne["est_fonds"] or ligne.get("est_indice")
    return not ouvrable and not faux_titre


def preparer_compositions(lignes):
    """Telecharge (en parallele) les compositions manquantes."""
    manquantes = [l for l in lignes if not l.get("composition")]
    if manquantes:
        with ThreadPoolExecutor(max_workers=6) as pool:
            for ligne, c in zip(manquantes, pool.map(_composition_de_ligne, manquantes)):
                ligne["composition"] = c


def _composition_de_ligne(ligne):
    """
    Determine la composition a utiliser pour une ligne.
    Ordre : indice reconnu -> top 10 du fonds lui-meme -> action en direct.
    """
    reco = ligne["reconnaissance"]

    # Certains produits cotes (ETC sur l'or, ETN...) sont types "action" par
    # Yahoo alors qu'ils ne detiennent aucune action. On les rattache a leur
    # classe d'actif, mais seulement si leur nom porte un marqueur de vehicule
    # cote : sans cette precaution, une societe comme "Barrick Gold" serait
    # classee en matieres premieres a cause du mot "Gold".
    faux_titre = (not ligne["est_fonds"]
                  and not ligne.get("est_indice")
                  and reco.get("classe_hors_actions")
                  and indices.est_vehicule_cote(ligne["nom"]))

    # Un indice saisi directement (^GSPC, ^FCHI) se comporte comme un fonds :
    # on va chercher sa composition dans le registre.
    ouvrable = ligne["est_fonds"] or ligne.get("est_indice")

    # Action detenue en direct : elle est son propre sous-jacent
    if not ouvrable and not faux_titre:
        return {
            "id": None, "nom": "Detention directe", "type_source": "direct",
            "origine": "Titre detenu en direct", "complet": True,
            "couverture": 100.0, "date": None, "note": None, "secteurs": {},
            "lignes": [{
                "ticker": ligne["ticker"], "nom": ligne["nom"],
                "poids": 100.0, "devise": ligne["devise"],
            }],
        }

    # Or physique (ETC / ETF adosses a l'once) : une exposition directe a l'or, montree comme
    # une ligne « OR » de la transparence (sans logo, sans pays). Cle interne a part :
    # « OR » est aussi le ticker de L'Oreal dans les compositions d'ETF.
    if reco.get("classe_hors_actions") and indices.est_or_physique(ligne["nom"]):
        return {
            "id": None, "nom": "Or physique", "type_source": "or",
            "origine": "Exposition directe à l'or (ETC / ETF adossé à de l'or physique)",
            "complet": True, "couverture": 100.0, "date": None, "note": None,
            "secteurs": {"Or": 100.0},
            "lignes": [{"cle": CLE_OR, "ticker": None, "nom": "OR", "poids": 100.0, "devise": "XAU", "matiere": "or"}],   # XAU : code ISO 4217 de l'or
        }

    # Classe hors actions : pas de transparence possible
    if reco.get("classe_hors_actions"):
        return {
            "id": None, "nom": reco["classe_hors_actions"], "type_source": "hors_actions",
            "origine": "Classe d'actifs sans transparence action",
            "complet": False, "couverture": 0.0, "date": None,
            "note": "Cette ligne n'est pas une poche actions : elle est exclue "
                    "de la transparence par actions mais reste comptee dans le risque.",
            "lignes": [], "secteurs": {},
        }

    # Indice reconnu
    if reco.get("id"):
        try:
            return compo.composition_indice(reco["id"])
        except Exception:
            pass  # on tente le repli ci-dessous

    # Repli : top 10 publie par le fonds lui-meme
    try:
        return compo.composition_depuis_yahoo(ligne["ticker"])
    except Exception:
        return {
            "id": None, "nom": "Composition indisponible", "type_source": "aucune",
            "origine": "Aucune source de composition trouvee", "complet": False,
            "couverture": 0.0, "date": None, "lignes": [], "secteurs": {},
            "note": "Ni indice reconnu, ni top 10 publie. Utilisez la correction "
                    "manuelle pour rattacher cette ligne a un indice du registre.",
        }


def transparence(portefeuille, detail_max=80, poids=None, date_reference=None):
    """
    Ouvre chaque ETF et additionne les expositions reelles.

    ATTENTION AU CHOIX DES POIDS
    ----------------------------
    Les compositions d'ETF telechargees sont celles d'AUJOURD'HUI. Les
    combiner avec les poids SAISIS produirait un resultat faux des que le
    portefeuille a derive : une ligne achetee a 5 %% et devenue 65 %% du
    portefeuille apparaitrait encore a 5 %%, alors que c'est bien 65 %% que
    le porteur detient aujourd'hui.

    Le parametre `poids` sert donc a fournir explicitement la ponderation
    valable a la date d'observation. `rapport.py` y injecte les poids de fin
    de simulation. Sans ce parametre, on retombe sur les poids saisis, ce qui
    n'est correct que si le portefeuille n'a pas bouge.

    `poids` : {ticker: poids en %}
    """
    lignes = portefeuille["lignes"]
    if poids:
        total = sum(poids.get(l["ticker"], 0.0) for l in lignes) or 100.0
        table_poids = {l["ticker"]: poids.get(l["ticker"], 0.0) / total * 100.0
                       for l in lignes}
    else:
        table_poids = {l["ticker"]: (l.get("poids") or 0.0) for l in lignes}

    # Les compositions coutent cher (telechargements) : on ne les recupere
    # qu'une seule fois, meme si la transparence est calculee a deux dates.
    preparer_compositions(lignes)

    # --- Agregation titre par titre -------------------------------------
    cumul = {}
    poids_non_detaille = 0.0
    poids_hors_actions = 0.0
    poids_direct = 0.0
    poids_via_fonds = 0.0

    for ligne in lignes:
        c = ligne["composition"]
        poids_ligne = table_poids[ligne["ticker"]]

        if c["type_source"] == "hors_actions":
            poids_hors_actions += poids_ligne
            continue

        # On distingue ce qui est detenu en direct de ce qui transite par un
        # fonds : c'est utile pour comprendre d'ou vient l'exposition a un titre.
        if c["type_source"] == "direct":
            poids_direct += poids_ligne
        else:
            poids_via_fonds += poids_ligne

        couverture = c.get("couverture") or 0.0
        for sous in c["lignes"]:
            contribution = poids_ligne * sous["poids"] / 100.0
            cle = sous.get("cle") or (sous.get("ticker") or "").upper() or sous.get("nom", "").upper()
            if cle in cumul:
                e = cumul[cle]
                e["poids"] += contribution
                if ligne["ticker"] not in e["via"]:
                    e["via"].append(ligne["ticker"])
            else:
                e = cumul[cle] = {
                    "ticker": sous.get("ticker"),
                    "nom": sous.get("nom") or sous.get("ticker"),
                    "poids": 0.0 + contribution,
                    "devise": sous.get("devise"),
                    "via": [ligne["ticker"]],
                    "sources": {},
                }
                if sous.get("matiere"):
                    e["matiere"] = sous["matiere"]
            # Combien vient de chaque ligne detenue (ex. 3 % via un MSCI World + 2 % via un Nasdaq)
            e["sources"][ligne["ticker"]] = e["sources"].get(ligne["ticker"], 0.0) + contribution
        # Part de l'ETF non couverte par la composition connue
        if couverture < 99.5:
            poids_non_detaille += poids_ligne * (100.0 - couverture) / 100.0

    sous_jacents = sorted(cumul.values(), key=lambda x: -x["poids"])

    # --- Enrichissement des principales lignes --------------------------
    # detail_max=0 : pas d'enrichissement (cotations des sous-jacents), transparence seule
    principaux = [s["ticker"] for s in sous_jacents[:detail_max] if s.get("ticker")] if detail_max else []
    cotations = marche.lot_cotations(principaux) if principaux else {}

    for s in sous_jacents:
        q = cotations.get(s["ticker"] or "")
        if q:
            s["devise"] = s.get("devise") or q.get("devise")
            s["capitalisation"] = q.get("capitalisation")
            s["per"] = q.get("per")
            s["prix_sur_actif"] = q.get("prix_sur_actif")
            s["rendement_dividende"] = q.get("rendement_dividende")
            s["nom"] = q.get("nom") or s["nom"]
        s["pays"] = "Or" if s.get("matiere") == "or" else marche.DEVISE_VERS_PAYS.get(s.get("devise") or "", None)

    # --- Repartition sectorielle ----------------------------------------
    # Source : la ventilation publiee par le fonds (ou son ETF de reference),
    # ponderee par le poids de chaque ligne.
    secteurs = {}
    poids_secteur_connu = 0.0
    for ligne in lignes:
        c = ligne["composition"]
        vent = c.get("secteurs") or ligne["profil"].get("secteurs") or {}
        if not vent and c.get("id"):
            entree = indices.indice_par_id(c["id"])
            proxy = entree.get("proxy_yahoo") if entree else None
            if proxy:
                try:
                    vent = marche.profil(proxy).get("secteurs") or {}
                except Exception:
                    vent = {}
        if not vent and not ligne["est_fonds"] and ligne.get("secteur"):
            vent = {ligne["secteur"]: 100.0}
        if vent:
            poids_secteur_connu += table_poids[ligne["ticker"]]
            for nom_s, part in vent.items():
                secteurs[nom_s] = (secteurs.get(nom_s, 0.0)
                                   + table_poids[ligne["ticker"]] * part / 100.0)

    # --- Repartition par devise et par zone ------------------------------
    devises, zones = {}, {}
    for s in sous_jacents:
        d = s.get("devise") or "Inconnue"
        devises[d] = devises.get(d, 0.0) + s["poids"]
        z = s.get("pays") or "Non identifiee"
        zones[z] = zones.get(z, 0.0) + s["poids"]

    concentration, equivalent = calculs.indice_herfindahl([s["poids"] for s in sous_jacents])

    couverture_totale = sum(s["poids"] for s in sous_jacents)

    return {
        "sous_jacents": sous_jacents,
        "nombre_titres": len(sous_jacents),
        "couverture": couverture_totale,
        "poids_non_detaille": poids_non_detaille,
        "poids_hors_actions": poids_hors_actions,
        "secteurs": dict(sorted(secteurs.items(), key=lambda x: -x[1])),
        "part_secteurs_connue": poids_secteur_connu,
        "devises": dict(sorted(devises.items(), key=lambda x: -x[1])),
        "zones": dict(sorted(zones.items(), key=lambda x: -x[1])),
        "poids_direct": poids_direct,
        "poids_via_fonds": poids_via_fonds,
        "date_reference": date_reference,
        "poids_utilises": table_poids,
        "concentration": concentration,
        "equivalent_lignes": equivalent,
        "poids_top10": sum(s["poids"] for s in sous_jacents[:10]),
        "doublons": [s for s in sous_jacents if len(s["via"]) > 1][:40],
    }


# ---------------------------------------------------------------------------
# Serie de prix du portefeuille
# ---------------------------------------------------------------------------

def serie_portefeuille(portefeuille):
    """
    Reconstruit l'historique du portefeuille en rebasant chaque ligne a 100
    sur la periode commune a toutes les lignes, puis en appliquant les poids.
    """
    valides = [l for l in portefeuille["lignes"] if len(l["serie"]) > 30]
    if not valides:
        return [], []

    communes = set(valides[0]["dates"])
    for l in valides[1:]:
        communes &= set(l["dates"])
    dates = sorted(communes)
    if len(dates) < 30:
        return [], []

    total_poids = sum(l["poids"] for l in valides) or 1.0
    valeurs = []
    index = [{d: p for d, p in zip(l["dates"], l["serie"])} for l in valides]

    for d in dates:
        v = 0.0
        for l, carte in zip(valides, index):
            base = carte[dates[0]]
            if base:
                v += (l["poids"] / total_poids) * (carte[d] / base) * 100.0
        valeurs.append(v)

    return dates, valeurs
