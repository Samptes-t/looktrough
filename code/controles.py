# -*- coding: utf-8 -*-
"""
controles.py — Fiabilite des donnees de marche : controles de coherence et journal.

Pourquoi : Yahoo Finance (source gratuite) renvoie parfois, pendant quelques
minutes ou quelques heures, un chiffre faux (cours a la mauvaise echelle,
cloture de la veille perimee, taux de change aberrant, barre horaire isolee
hors marche) ou ne repond plus. Constate en decembre 2026 : un compte-titres
affiche a +25 % sur la journee pendant plusieurs heures, et la comparaison aux
indices disparue jusqu'au lendemain.

Regle du logiciel : mieux vaut « n.d. » qu'un chiffre assurement faux. Ce module :

  * detecte les valeurs invraisemblables (seuils ci-dessous) ;
  * cherche une CONFIRMATION dans une seconde lecture independante (barres
    horaires du graphique Yahoo, clotures quotidiennes) avant de les accepter ;
  * sinon les ecarte, valorise au dernier cours confirme et le dit ;
  * consigne chaque anomalie dans un journal (fichier chemins.FICHIER_CONTROLES)
    visible dans « Données et sauvegardes » : si un ecart reapparait, sa cause
    exacte (titre, source, valeurs lues) est conservee.

Seuils, choisis pour ne jamais ecarter un vrai mouvement courant :
  * cours d'une action ou d'un ETF : variation du jour au-dela de 20 % (35 %
    pour une crypto) -> a confirmer ;
  * cours hors de [0,5 x plus bas ; 1,6 x plus haut] sur 52 semaines -> a confirmer ;
  * taux de change : plus de 4 % d'ecart avec la mediane des 4 seances
    precedentes -> ecarte (aucune grande devise ne bouge ainsi en un jour) ;
  * point isole d'une serie : ecart de plus de 12 % (3 % pour un change, 25 %
    pour une crypto) avec ses DEUX voisins, qui eux s'accordent a 4 % pres ->
    pic ecarte (aller-retour en un point, typique d'une barre erronee).
"""

import json
import os
import threading
import time

import chemins
import secours

TAILLE_MAX = 400                 # entrees gardees dans le journal
SEUIL_VARIATION = 20.0           # % : variation du jour a confirmer (actions, ETF)
SEUIL_VARIATION_CRYPTO = 35.0
SEUIL_CHANGE = 4.0               # % : ecart d'un taux de change avec ses seances precedentes
SEUIL_ENVELOPPE = 10.0           # % : variation du jour d'une enveloppe hors crypto a expliquer
ACCORD_CONFIRMATION = 3.0        # % : deux lectures independantes doivent s'accorder a ce point
SEUIL_PIC = 12.0
SEUIL_PIC_CHANGE = 3.0
SEUIL_PIC_CRYPTO = 25.0
ACCORD_VOISINS = 4.0

_verrou = threading.Lock()


# ---------------------------------------------------------------------------
# Journal
# ---------------------------------------------------------------------------

def _lire():
    try:
        with open(chemins.FICHIER_CONTROLES, encoding="utf-8") as f:
            donnees = json.load(f)
        return donnees if isinstance(donnees, list) else []
    except (OSError, ValueError):
        return []


def signaler(genre, sujet, message, **details):
    """
    Consigne une anomalie. Une meme anomalie (genre, sujet, message) n'est
    ecrite qu'une fois par heure : un rafraichissement toutes les minutes ne
    remplit pas le journal, mais sa duree reste lisible (premiere et derniere vue).
    """
    maintenant = time.time()
    with _verrou:
        journal = _lire()
        for e in reversed(journal[-60:]):
            if (e.get("genre"), e.get("sujet"), e.get("message")) == (genre, sujet, message) \
                    and maintenant - e.get("derniere", e.get("t", 0)) < 3600:
                e["derniere"] = maintenant
                e["fois"] = e.get("fois", 1) + 1
                break
        else:
            journal.append({"t": maintenant, "derniere": maintenant, "fois": 1, "genre": genre,
                            "sujet": sujet, "message": message, "details": details})
        journal = journal[-TAILLE_MAX:]
        try:
            os.makedirs(os.path.dirname(chemins.FICHIER_CONTROLES), exist_ok=True)
            temporaire = chemins.FICHIER_CONTROLES + ".tmp"
            with open(temporaire, "w", encoding="utf-8") as f:
                json.dump(journal, f, ensure_ascii=False)
            os.replace(temporaire, chemins.FICHIER_CONTROLES)
        except OSError:
            pass      # un journal qui echoue ne doit jamais casser l'affichage


def journal(limite=100):
    """Les dernieres anomalies, de la plus recente a la plus ancienne, dates lisibles."""
    sortie = []
    for e in reversed(_lire()[-limite:]):
        sortie.append(dict(e, quand=time.strftime("%d/%m/%Y %H:%M", time.localtime(e.get("t", 0))),
                           jusqua=time.strftime("%d/%m/%Y %H:%M", time.localtime(e.get("derniere", e.get("t", 0))))))
    return sortie


def vider():
    with _verrou:
        try:
            os.remove(chemins.FICHIER_CONTROLES)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Series : pics isoles
# ---------------------------------------------------------------------------

def seuil_pic(ticker):
    t = (ticker or "").upper()
    if t.endswith("=X"):
        return SEUIL_PIC_CHANGE
    if t.endswith(("-EUR", "-USD")):
        return SEUIL_PIC_CRYPTO
    return SEUIL_PIC


DEVISES_CENTIEMES = ("GBp", "GBX", "GBP", "ILA", "ILS", "ZAc", "ZAR")


def unifier_unite(serie, ticker):
    """
    Serie dont l'unite change en route : Yahoo melange parfois livres et pence (rapport de 100
    d'une seance a l'autre). Limite aux devises cotees en centiemes, ou ce rapport ne peut pas
    etre un vrai mouvement. Tout est ramene a l'unite du DERNIER cours, celle de la cotation.
    """
    if serie.get("devise") not in DEVISES_CENTIEMES:
        return serie
    prix = list(serie.get("prix") or [])
    facteur, touches = 1.0, []
    for i in range(len(prix) - 2, -1, -1):
        rapport = prix[i + 1] / (prix[i] * facteur)      # prix[i + 1] est deja dans la bonne unite
        if 60 < rapport < 160:
            facteur *= 100.0
        elif 1 / 160.0 < rapport < 1 / 60.0:
            facteur /= 100.0
        if facteur != 1.0:
            prix[i] *= facteur
            touches.append(serie["dates"][i])
    if not touches:
        return serie
    signaler("unite", ticker, "Cours publiés dans deux unités (livres et pence) : %d séance(s) ramenée(s) à l'unité actuelle"
             % len(touches), du=touches[-1], au=touches[0])
    return dict(serie, prix=prix)


def retirer_pics(serie, ticker, source, dementi=None):
    """
    Retire d'une serie {"dates", "prix"} les points isoles aberrants : ecart de
    plus de `seuil_pic` % avec le point precedent ET le suivant, dans le meme
    sens, alors que ces deux voisins s'accordent (a ACCORD_VOISINS % pres).
    Un vrai mouvement dure : le point suivant le confirme et rien n'est retire.
    Le dernier point (sans voisin suivant) n'est jamais juge ici : c'est le
    controle des cotations qui s'en charge. Chaque retrait est consigne.
    `dementi(date, prix)` : seconde lecture ; le point n'est alors retire que si elle le dement.
    """
    dates, prix = list(serie.get("dates") or []), list(serie.get("prix") or [])
    if len(prix) < 3:
        return serie
    seuil = seuil_pic(ticker) / 100.0
    garder = [True] * len(prix)
    for i in range(1, len(prix) - 1):
        a, p, b = prix[i - 1], prix[i], prix[i + 1]
        if not a or not b or not p:
            continue
        haut = p / a - 1 > seuil and p / b - 1 > seuil
        bas = 1 - p / a > seuil and 1 - p / b > seuil
        if (haut or bas) and abs(b / a - 1) <= ACCORD_VOISINS / 100.0:
            if dementi and dementi(dates[i], p) is not True:
                continue
            garder[i] = False
            signaler("pic", ticker, "Point isolé écarté (%s) : %s le %s, entre %s et %s"
                     % (source, _n(p), dates[i], _n(a), _n(b)), date=dates[i], valeur=p, avant=a, apres=b)
    if all(garder):
        return serie
    return dict(serie, dates=[d for d, g in zip(dates, garder) if g], prix=[v for v, g in zip(prix, garder) if g])


def _n(x):
    return ("%.6g" % x).replace(".", ",") if isinstance(x, (int, float)) else str(x)


# ---------------------------------------------------------------------------
# Taux de change
# ---------------------------------------------------------------------------

def dernier_taux_plausible(paire, prix):
    """
    Dernier taux d'une serie quotidienne de change, s'il s'accorde avec la
    mediane des 4 seances precedentes ; sinon la derniere cloture plausible
    (consignee). (taux, ecarte) ; (None, False) si la serie est vide.
    """
    prix = [p for p in (prix or []) if isinstance(p, (int, float)) and p > 0]
    if not prix:
        return None, False
    if len(prix) < 3:
        return prix[-1], False
    precedents = sorted(prix[-5:-1])
    mediane = precedents[len(precedents) // 2]
    if abs(prix[-1] / mediane - 1) * 100.0 <= SEUIL_CHANGE:
        return prix[-1], False
    signaler("change", paire, "Taux de change invraisemblable écarté : %s (médiane des séances précédentes %s)"
             % (_n(prix[-1]), _n(mediane)), lu=prix[-1], mediane=mediane)
    for p in reversed(prix[:-1]):
        if abs(p / mediane - 1) * 100.0 <= SEUIL_CHANGE:
            return p, True
    return mediane, True


# ---------------------------------------------------------------------------
# Cotations
# ---------------------------------------------------------------------------

def est_crypto(ticker, genre=None):
    return (genre or "").upper() == "CRYPTOCURRENCY" or (ticker or "").upper().endswith(("-EUR", "-USD"))


def motif_suspect(ticker, q, genre=None):
    """Raison pour laquelle une cotation doit etre confirmee, ou None si elle est vraisemblable."""
    prix, var = q.get("prix"), q.get("variation_jour_pct")
    if not isinstance(prix, (int, float)) or prix <= 0:
        return None
    seuil = SEUIL_VARIATION_CRYPTO if est_crypto(ticker, genre) else SEUIL_VARIATION
    if isinstance(var, (int, float)) and abs(var) > seuil:
        return "variation du jour de %+.1f %% (au-delà de ±%d %%)" % (var, seuil)
    haut, bas = q.get("plus_haut_52s"), q.get("plus_bas_52s")
    if isinstance(haut, (int, float)) and haut > 0 and prix > 1.6 * haut:
        return "cours %s supérieur de plus de 60 %% au plus haut sur 52 semaines (%s)" % (_n(prix), _n(haut))
    if isinstance(bas, (int, float)) and bas > 0 and prix < 0.5 * bas:
        return "cours %s inférieur de plus de 50 %% au plus bas sur 52 semaines (%s)" % (_n(prix), _n(bas))
    return None


def _accord(a, b):
    return isinstance(a, (int, float)) and isinstance(b, (int, float)) and b and \
        abs(a / b - 1) * 100.0 <= ACCORD_CONFIRMATION


def _confronter_crypto(ticker, q, autre):
    """Cours d'une crypto confronte a une plateforme independante (secours.cours_kraken)."""
    prix, reference = q.get("prix"), autre(ticker) if autre else None
    if not reference:
        return q, None
    if isinstance(prix, (int, float)) and prix > 0 and not q.get("perime"):
        if abs(prix / reference - 1.0) * 100.0 <= secours.SEUIL_CRYPTO_PCT:
            return q, None
        reference = autre(ticker, 5) or reference        # mouvement brutal ? relu a l'instant
        if abs(prix / reference - 1.0) * 100.0 <= secours.SEUIL_CRYPTO_PCT:
            return q, None
        texte = "cours Yahoo %s écarté, valorisé au cours de Kraken %s" % (_n(prix), _n(reference))
    else:
        texte = "Yahoo ne donne pas de cours à jour, valorisé au cours de Kraken %s" % _n(reference)
    signaler("cotation", ticker, "Crypto : " + texte, yahoo=prix, kraken=reference)
    veille = q.get("cloture_veille")
    pct = (reference / veille - 1.0) * 100.0 if veille and abs(reference / veille - 1.0) < 0.35 and not q.get("perime") else None
    return dict(q, prix=reference, prix_ecarte=prix, cours_controle="Kraken", perime=False, variation_jour_pct=pct,
                variation_jour=reference - veille if pct is not None else None), "%s : %s." % (ticker, texte)


def controler_cotation(ticker, q, genre=None, intrajour=None, quotidien=None, autre=None):
    """
    Cotation verifiee : (cotation, alerte ou None).

    Une cotation vraisemblable est rendue telle quelle. Une cotation suspecte
    (motif_suspect) est confrontee a deux lectures independantes du service
    de cotation : la derniere barre horaire du graphique (`intrajour(ticker)`)
    et les clotures quotidiennes (`quotidien(ticker)`).
      * le cours est confirme par la barre horaire : mouvement reel, garde ;
      * sinon : le cours est remplace par le dernier cours confirme (barre
        horaire, sinon derniere cloture quotidienne), la variation du jour
        devient n.d. et une alerte le dit ;
      * aucune lecture independante : la ligne garde son cours, variation n.d.,
        signalee « à vérifier ».
    `autre(ticker, fraicheur)` : cours d'une crypto sur une autre plateforme, compare a chaque fois.
    """
    if est_crypto(ticker, genre):
        q, alerte = _confronter_crypto(ticker, q, autre)
        if alerte:
            return q, alerte
    motif = motif_suspect(ticker, q, genre)
    if not motif:
        return q, None
    barres = cloture = None
    try:
        h = intrajour(ticker) if intrajour else None
        if h and h.get("prix"):
            barres = h["prix"][-1]
    except Exception:
        barres = None
    try:
        h = quotidien(ticker) if quotidien else None
        if h and h.get("prix"):
            cloture = h["prix"][-1]
            veille = h["prix"][-2] if len(h["prix"]) > 1 else None
        else:
            veille = None
    except Exception:
        cloture = veille = None

    prix = q["prix"]
    if _accord(prix, barres):
        # Deux lectures independantes donnent le meme cours : le mouvement est reel.
        # La variation n'est gardee que si la cloture de la veille est elle aussi confirmee.
        veille_q = q.get("cloture_veille")
        if veille is not None and veille_q and not _accord(veille_q, veille):
            q = dict(q, variation_jour=None, variation_jour_pct=None, cours_controle="variation n.d.")
            signaler("cotation", ticker, "Clôture de la veille non confirmée (%s annoncée, %s lue dans l'historique) : "
                     "variation du jour n.d." % (_n(veille_q), _n(veille)), motif=motif)
            return q, "%s : clôture de la veille non confirmée, variation du jour n.d." % ticker
        signaler("info", ticker, "Mouvement exceptionnel confirmé par une seconde lecture : " + motif,
                 prix=prix, barre=barres)
        return dict(q, cours_controle="confirmé"), None

    remplacant = barres if barres is not None else cloture
    if remplacant is not None and not _accord(prix, remplacant):
        signaler("cotation", ticker, "Cotation écartée (%s) : %s annoncé, %s lu par ailleurs ; valorisé au cours confirmé"
                 % (motif, _n(prix), _n(remplacant)), annonce=prix, retenu=remplacant, barre=barres, cloture=cloture)
        q = dict(q, prix=remplacant, variation_jour=None, variation_jour_pct=None, cours_controle="écarté",
                 prix_ecarte=prix)
        return q, ("%s : cotation invraisemblable écartée (%s) ; valorisé au dernier cours confirmé %s, "
                   "variation du jour n.d." % (ticker, motif, _n(remplacant)))
    signaler("cotation", ticker, "Cotation non confirmable (%s) : variation du jour n.d." % motif, annonce=prix)
    q = dict(q, variation_jour=None, variation_jour_pct=None, cours_controle="à vérifier")
    return q, "%s : %s, non confirmé par une seconde lecture ; variation du jour n.d." % (ticker, motif)


def expliquer_enveloppe(code, variation, lignes, crypto=False):
    """
    Alerte si une enveloppe (hors crypto) varie de plus de SEUIL_ENVELOPPE % dans
    la journee : les lignes qui y contribuent le plus, pour que l'ecart se verifie.
    """
    pct = (variation or {}).get("pct")
    if crypto or not isinstance(pct, (int, float)) or abs(pct) <= SEUIL_ENVELOPPE:
        return None
    contrib = sorted((l for l in lignes if isinstance(l.get("variation_jour_eur"), (int, float))),
                     key=lambda l: -abs(l["variation_jour_eur"]))[:3]
    detail = ", ".join("%s %+.1f %% (%+.0f €)" % (l["ticker"], l.get("variation_jour_pct") or 0.0,
                                                   l["variation_jour_eur"]) for l in contrib)
    signaler("enveloppe", code, "Variation du jour inhabituelle : %+.1f %%" % pct, lignes=detail)
    return "%s : variation du jour inhabituelle (%+.1f %%). Principales lignes : %s." % (code, pct, detail)
