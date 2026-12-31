# -*- coding: utf-8 -*-
"""
import_courtiers.py — Imports de transactions : un adaptateur par source.

Chaque adaptateur transforme un fichier en TRANSACTIONS NORMALISEES :

    {"compte", "date", "type", "ticker", "isin", "nom", "quantite", "prix",
     "frais", "taxe", "montant", "devise", "taux_change", "id_externe", "note"}

Une ligne peut aussi etre marquee `_ignoree` (avec sa raison) : elle est
montree dans la previsualisation mais jamais ecrite. Le reste est commun :
rattachement des titres, previsualisation, dedoublonnage par `id_externe`,
rapport d'import.

Formats verifies sur de vrais fichiers (18/10/2026)
---------------------------------------------------
* Trade Republic, « transactions_AAAA-MM-JJ_AAAA-MM-JJ.csv » : virgules,
  guillemets, decimales a point, une ligne par mouvement. `symbol` porte
  l'ISIN (ou « BTC »). Pour un achat, `amount` = -(parts x prix), les
  frais (`fee`) et la taxe (`tax`, ex. taxe sur les transactions
  financieres) sont a part et negatifs. Pour un dividende, `amount` est le
  brut converti en euros et `tax` la retenue. Lignes a ne pas compter :
  `DELIVERY/MIGRATION` (paires -q/+q a la meme seconde, sans effet) et
  `PRIVATE_MARKET_BUY` (prepaiement d'un fonds non cote, deja represente
  par l'achat execute plus tard).
* BoursoBank, « export-operations-JJ-MM-AAAA_HH-MM-SS.csv » : UTF-8 avec
  BOM, `;`, dates JJ/MM/AAAA, montant signe a point, cours « 5,1940 € ».
  Seul le type « ACHAT COMPTANT » a ete vu ; les autres types sont
  montres comme non reconnus plutot que devines.
* `looktrough_csv` : format documente, pour la saisie en masse.
"""

import csv
import datetime
import hashlib
import html
import io
import re
from concurrent.futures import ThreadPoolExecutor

import base
import logos
import chemins
import lecture_pdf
import marche
import patrimoine


class ErreurImport(Exception):
    pass


NON_COTE = "NON_COTE"   # choix de rattachement : titre sans cotation publique


def _decoder(octets):
    for codage in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return octets.decode(codage)
        except UnicodeDecodeError:
            continue
    raise ErreurImport("Encodage du fichier illisible.")


def _nombre(texte):
    """'1 234,56 €' -> 1234.56 ; '-0.74' -> -0.74 ; '' -> None."""
    if texte is None:
        return None
    t = str(texte).replace("€", "").replace(" ", "").replace(" ", "").replace(" ", "").strip()
    if not t:
        return None
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def _date_iso(texte):
    texte = (texte or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", texte)
    if m:
        return "%s-%s-%s" % m.groups()
    m = re.match(r"^(\d{2})[/.](\d{2})[/.](\d{4})", texte)
    if m:
        return "%s-%s-%s" % (m.group(3), m.group(2), m.group(1))
    return texte  # la validation signalera la date invalide


def _lignes_csv(texte, separateur=None):
    premiere = texte.splitlines()[0] if texte else ""
    if separateur is None:
        separateur = ";" if premiere.count(";") >= premiere.count(",") else ","
    return csv.DictReader(io.StringIO(texte), delimiter=separateur)


def _empreinte(prefixe, *champs):
    return prefixe + hashlib.sha256("|".join(str(c) for c in champs).encode("utf-8")).hexdigest()[:24]


def _ignoree(ligne, raison, **brut):
    d = {"_ligne": ligne, "_ignoree": raison, "type": brut.get("type", ""), "date": brut.get("date", ""),
         "compte": brut.get("compte", ""), "nom": brut.get("nom", ""), "isin": brut.get("isin", ""),
         "quantite": brut.get("quantite"), "montant": brut.get("montant")}
    return d


# ---------------------------------------------------------------------------
# Adaptateur : format Looktrough
# ---------------------------------------------------------------------------

ALIAS_COLONNES = {
    "date": "date", "compte": "compte", "enveloppe": "compte", "type": "type",
    "ticker": "ticker", "symbole": "ticker", "isin": "isin", "nom": "nom",
    "quantite": "quantite", "quantité": "quantite", "parts": "quantite",
    "prix": "prix", "cours": "prix", "frais": "frais", "taxe": "taxe", "taxes": "taxe",
    "montant": "montant", "devise": "devise", "taux_change": "taux_change",
    "taux": "taux_change", "id_externe": "id_externe", "id": "id_externe",
}


def adaptateur_looktrough_csv(octets, comptes):
    lecteur = _lignes_csv(_decoder(octets))
    if not lecteur.fieldnames:
        raise ErreurImport("Fichier vide.")
    correspondance = {}
    for nom in lecteur.fieldnames:
        cle = ALIAS_COLONNES.get((nom or "").strip().lower())
        if cle:
            correspondance[nom] = cle
    manquantes = {"date", "type"} - set(correspondance.values())
    if manquantes:
        raise ErreurImport("Colonnes obligatoires absentes : %s. Ce fichier n'est pas au format "
                           "CSV Looktrough : choisissez la bonne source." % ", ".join(sorted(manquantes)))
    sortie = []
    for numero, brut in enumerate(lecteur, start=2):
        t = {cle: (brut.get(nom) or "").strip() for nom, cle in correspondance.items()}
        if not any(t.values()):
            continue
        t["date"] = _date_iso(t.get("date"))
        t["compte"] = (t.get("compte") or comptes["defaut"] or "").upper()
        t["ticker"] = (t.get("ticker") or "").upper()
        t["isin"] = (t.get("isin") or "").upper()
        t["type"] = (t.get("type") or "").upper()
        for cle in ("quantite", "prix", "frais", "taxe", "montant", "taux_change"):
            if t.get(cle):
                t[cle] = _nombre(t[cle])
        t["_ligne"] = numero
        sortie.append(t)
    return sortie


# ---------------------------------------------------------------------------
# Adaptateur : Trade Republic
# ---------------------------------------------------------------------------

COLONNES_TR = {"datetime", "date", "category", "type", "asset_class", "name", "symbol",
               "shares", "price", "amount", "fee", "tax", "currency", "transaction_id"}

TR_ENTREES = ("CUSTOMER_INBOUND", "TRANSFER_INSTANT_INBOUND", "TRANSFER_INBOUND",
              "CUSTOMER_INPAYMENT", "TRANSFER_IN")
TR_SORTIES = ("CUSTOMER_OUTBOUND_REQUEST", "TRANSFER_INSTANT_OUTBOUND", "TRANSFER_OUTBOUND", "TRANSFER_OUT")
# Primes en especes : bonus, « Stockperk » (remboursement d'un achat offert), activation du PEA
TR_PRIMES = {"BONUS": "Bonus", "STOCKPERK": "Prime Stockperk (achat remboursé)", "PEA_MARKETING": "Prime d'activation du PEA"}


def _compte_tr(b):
    """Sous-compte Trade Republic d'une ligne : « pea » (account_type PEA), « crypto »
    (asset_class CRYPTO), sinon « defaut » (compte-titres, account_type DEFAULT)."""
    if (b.get("account_type") or "").strip().upper() == "PEA":
        return "pea"
    if (b.get("asset_class") or "").strip().upper() == "CRYPTO":
        return "crypto"
    return "defaut"


def comptes_trade_republic(octets):
    """Enveloppes presentes dans un export Trade Republic : {cle: nombre de lignes}."""
    lecteur = _lignes_csv(_decoder(octets), ",")
    n = {}
    for b in lecteur:
        k = _compte_tr(b)
        n[k] = n.get(k, 0) + 1
    return n


def adaptateur_trade_republic(octets, comptes):
    """
    `comptes["defaut"]` recoit titres et especes (le compte-titres) ;
    les crypto-actifs vont dans `comptes["crypto"]` s'il existe. Comme ils
    sont payes depuis le compte especes Trade Republic, chaque achat ou
    vente de crypto genere aussi un transfert interne entre les deux
    enveloppes : les soldes et les performances de chacune restent justes.
    """
    lecteur = _lignes_csv(_decoder(octets), ",")
    if not lecteur.fieldnames or not COLONNES_TR.issubset({(c or "").strip() for c in lecteur.fieldnames}):
        raise ErreurImport("Ce fichier n'a pas les colonnes de l'export Trade Republic "
                           "(datetime, category, type, symbol, shares, amount, transaction_id...).")
    lignes = list(enumerate(lecteur, start=2))

    # Migrations : on verifie que chaque paire s'annule bien avant de l'ignorer
    migrations = {}
    for _, b in lignes:
        if b.get("category") == "DELIVERY" and b.get("type") == "MIGRATION":
            cle = (b.get("symbol"), b.get("datetime", "")[:19])
            migrations[cle] = migrations.get(cle, 0.0) + (_nombre(b.get("shares")) or 0.0)

    # Echanges de titres (changement d'ISIN) : paires -q ancien / +q nouveau a la meme seconde.
    # Le cout est transmis au prix moyen d'achat de l'ancien titre lu dans ce fichier.
    echanges = {}
    for _, b in lignes:
        if (b.get("category") or "").upper() == "CORPORATE_ACTION" and (b.get("type") or "").upper() == "EXCHANGE":
            echanges.setdefault(b.get("datetime", "")[:19], []).append(b)

    def prix_moyen(isin, avant):
        q = cout = 0.0
        for _, x in lignes:
            if (x.get("symbol") or "").upper() != isin or x.get("datetime", "") >= avant:
                continue
            if (x.get("category") or "").upper() != "TRADING":
                continue
            parts, prix = abs(_nombre(x.get("shares")) or 0.0), _nombre(x.get("price"))
            if (x.get("type") or "").upper() == "BUY" and prix:
                q += parts; cout += parts * prix
            elif (x.get("type") or "").upper() == "SELL" and q > 0:
                cout -= cout / q * min(parts, q); q = max(0.0, q - parts)
        return cout / q if q > 1e-12 else None

    cto = comptes["defaut"]
    crypto = comptes.get("crypto") or cto
    pea = comptes.get("pea") or cto
    cibles = {"defaut": cto, "crypto": crypto, "pea": pea}
    sortie = []
    for numero, b in lignes:
        cat, genre = (b.get("category") or "").upper(), (b.get("type") or "").upper()
        classe = (b.get("asset_class") or "").upper()
        date = _date_iso(b.get("date"))
        ident = "tr:" + (b.get("transaction_id") or _empreinte("", *b.values()))
        montant = _nombre(b.get("amount"))
        frais = -(_nombre(b.get("fee")) or 0.0)
        taxe = -(_nombre(b.get("tax")) or 0.0)
        devise = (b.get("currency") or "EUR").upper()
        isin = (b.get("symbol") or "").upper()
        nom = b.get("name") or ""
        sous_compte = _compte_tr(b)
        compte = cibles["pea"] if sous_compte == "pea" else cto     # crypto : voir l'achat ci-dessous
        base_ligne = {"_ligne": numero, "date": date, "devise": devise, "id_externe": ident,
                      "frais": frais, "taxe": taxe, "compte": compte, "nom": nom}

        if cat == "DELIVERY" and genre == "MIGRATION":
            net = migrations.get((b.get("symbol"), b.get("datetime", "")[:19]), 0.0)
            if abs(net) < 1e-9:
                sortie.append(_ignoree(numero, "Migration interne de Trade Republic (paire -q/+q sans effet)",
                                       type=genre, date=date, compte=cto, nom=nom, isin=isin,
                                       quantite=_nombre(b.get("shares"))))
                continue
            sortie.append(_ignoree(numero, "Migration qui ne s'annule pas (%g titres) : à vérifier" % net,
                                   type=genre, date=date, compte=cto, nom=nom, isin=isin))
            continue

        if cat == "TRADING" and genre in ("BUY", "SELL"):
            parts = abs(_nombre(b.get("shares")) or 0.0)
            prix = _nombre(b.get("price"))
            est_crypto = classe == "CRYPTO"
            t = dict(base_ligne, type="ACHAT" if genre == "BUY" else "VENTE", quantite=parts, prix=prix,
                     compte=crypto if est_crypto else compte)
            if est_crypto:
                t["ticker"] = "%s-%s" % (isin, devise)   # BTC -> BTC-EUR
                t["isin"] = ""
            else:
                t["isin"] = isin
            if montant is None and classe == "PRIVATE_FUND":
                t["note"] = "Achat de fonds non coté réglé par prépaiement (PRIVATE_MARKET_BUY)"
            sortie.append(t)
            if est_crypto and crypto != cto:
                # Transfert interne : la crypto est payee par le compte especes du CTO
                flux = parts * (prix or 0.0) + (frais + taxe) * (1 if genre == "BUY" else -1)
                sens = (cto, crypto) if genre == "BUY" else (crypto, cto)
                note = "Transfert interne : %s de crypto réglé(e) par le compte espèces %s" % (
                    "achat" if genre == "BUY" else "vente", cto)
                sortie.append(dict(base_ligne, type="RETRAIT", montant=round(flux, 2), frais=0.0, taxe=0.0,
                                   compte=sens[0], id_externe=ident + ":sortie", note=note, nom=""))
                sortie.append(dict(base_ligne, type="DEPOT", montant=round(flux, 2), frais=0.0, taxe=0.0,
                                   compte=sens[1], id_externe=ident + ":entree", note=note, nom=""))
            continue

        if cat == "CASH" and genre == "DIVIDEND":
            note = None
            if b.get("original_amount"):
                note = "Brut %s %s, change %s" % (b.get("original_amount"), b.get("original_currency"),
                                                  b.get("fx_rate"))
            sortie.append(dict(base_ligne, type="DIVIDENDE", isin=isin, montant=montant, note=note))
            continue

        if cat == "CASH" and genre in TR_ENTREES:
            sortie.append(dict(base_ligne, type="DEPOT", montant=abs(montant or 0.0), nom=""))
            continue
        if cat == "CASH" and genre in TR_SORTIES:
            sortie.append(dict(base_ligne, type="RETRAIT", montant=abs(montant or 0.0), nom=""))
            continue
        if cat == "CASH" and genre == "INTEREST_PAYMENT":
            sortie.append(dict(base_ligne, type="INTERETS", montant=montant, nom="", note="Intérêts"))
            continue
        if cat == "CASH" and genre in TR_PRIMES:
            sortie.append(dict(base_ligne, type="INTERETS", montant=montant, nom="", note=TR_PRIMES[genre]))
            continue
        if cat == "CORPORATE_ACTION" and genre == "STOCK_SPLIT":
            parts = _nombre(b.get("shares")) or 0.0
            if parts > 0:
                # Division : titres supplementaires sans paiement, cout total inchange
                # Gardee telle quelle (titres recus sans paiement) ; a la lecture, elle est neutralisee
                # si Yahoo connait cette division (patrimoine._ajuster_divisions), sinon elle compte.
                sortie.append(dict(base_ligne, type="ACHAT", isin=isin, quantite=parts, prix=0.0, frais=0.0, taxe=0.0,
                                   note=patrimoine.NOTE_DIVISION + " (split) : %g titre(s) reçu(s) sans paiement, "
                                        "coût total inchangé" % parts))
                continue
        if cat == "CORPORATE_ACTION" and genre == "EXCHANGE":
            paire = echanges.get(b.get("datetime", "")[:19]) or []
            ancien = [x for x in paire if (_nombre(x.get("shares")) or 0) < 0]
            nouveau = [x for x in paire if (_nombre(x.get("shares")) or 0) > 0]
            parts = abs(_nombre(b.get("shares")) or 0.0)
            if len(ancien) == 1 and len(nouveau) == 1:
                isin_ancien = (ancien[0].get("symbol") or "").upper()
                pm = prix_moyen(isin_ancien, b.get("datetime", ""))
                if pm is not None:
                    # Vente de l'ancien titre et achat du nouveau au meme prix (son prix moyen d'achat) :
                    # ni plus-value, ni mouvement d'especes ; le prix de revient passe au nouveau titre.
                    vend = (_nombre(b.get("shares")) or 0) < 0
                    sortie.append(dict(base_ligne, type="VENTE" if vend else "ACHAT", isin=isin, quantite=parts,
                                       prix=round(pm, 6), frais=0.0, taxe=0.0,
                                       note=patrimoine.NOTE_ECHANGE + " (changement d'ISIN %s → %s) au prix moyen d'achat"
                                            % (isin_ancien, (nouveau[0].get("symbol") or "").upper())))
                    continue
            sortie.append(_ignoree(numero, "Échange de titres sans prix d'achat connu dans ce fichier : "
                                           "à saisir à la main (vente de l'ancien titre, achat du nouveau)",
                                   type=genre, date=date, compte=compte, nom=nom, isin=isin, quantite=parts))
            continue
        if cat == "CASH" and genre == "PRIVATE_MARKET_BUY":
            sortie.append(_ignoree(numero, "Prépaiement d'un fonds non coté : compté à l'exécution de l'achat",
                                   type=genre, date=date, compte=cto, nom=nom, isin=isin, montant=montant))
            continue

        sortie.append(_ignoree(numero, "Type Trade Republic non reconnu (%s / %s) : non importé, "
                                       "à saisir à la main si nécessaire" % (cat, genre),
                               type=genre, date=date, compte=cto, nom=nom, isin=isin, montant=montant))
    # Colonne `account_type` : « DEFAULT » (compte-titres) et « PEA » sont connus. Un autre code
    # n'a jamais ete observe : on previent plutot que de le ranger sans le dire.
    autres = {}
    for _, b in lignes:
        t = (b.get("account_type") or "").strip().upper()
        if t and t not in ("DEFAULT", "PEA"):
            autres[t] = autres.get(t, 0) + 1
    if autres:
        sortie.append({"_avertissement": "ATTENTION : ce fichier Trade Republic contient des opérations d'un compte "
                       "inconnu (colonne account_type : %s). Elles ont été rangées dans %s : vérifiez avant d'importer."
                       % (", ".join("%s × %d" % (t, n) for t, n in sorted(autres.items())), cto)})
    if any(_compte_tr(b) == "pea" for _, b in lignes) and pea == cto:
        sortie.append({"_avertissement": "Ce fichier contient un PEA, mais aucune enveloppe n'a été choisie pour lui : "
                       "ses opérations sont rangées dans %s." % cto})
    return sortie


# ---------------------------------------------------------------------------
# Adaptateur : BoursoBank
# ---------------------------------------------------------------------------

COLONNES_BOURSO = {"Date opération", "Opération", "Valeur", "Code ISIN", "Montant", "Quantité", "Cours"}


def adaptateur_boursobank(octets, comptes):
    lecteur = _lignes_csv(_decoder(octets), ";")
    if not lecteur.fieldnames or not COLONNES_BOURSO.issubset({(c or "").strip() for c in lecteur.fieldnames}):
        raise ErreurImport("Ce fichier n'a pas les colonnes de l'export d'opérations BoursoBank "
                           "(Date opération, Opération, Valeur, Code ISIN, Montant, Quantité, Cours).")
    vues = {}
    sortie = []
    for numero, b in enumerate(lecteur, start=2):
        operation = (b.get("Opération") or "").strip().upper()
        date = _date_iso(b.get("Date opération"))
        isin = (b.get("Code ISIN") or "").strip().upper()
        montant = _nombre(b.get("Montant"))
        quantite = _nombre(b.get("Quantité"))
        cours = _nombre(b.get("Cours"))
        nom = (b.get("Valeur") or "").strip()
        # Deux operations identiques le meme jour restent distinctes
        cle = (date, operation, isin, montant, quantite)
        vues[cle] = vues.get(cle, 0) + 1
        ident = _empreinte("bourso:", comptes["defaut"], *cle) + ":%d" % vues[cle]
        if operation.startswith("ACHAT") or operation.startswith("VENTE"):
            achat = operation.startswith("ACHAT")
            frais = None
            if montant is not None and quantite and cours is not None:
                # Le montant debite inclut les frais : on les retrouve par difference
                ecart = abs(montant) - quantite * cours if achat else quantite * cours - abs(montant)
                frais = round(ecart, 2) if ecart > 0.004 else 0.0
            sortie.append({"_ligne": numero, "date": date, "type": "ACHAT" if achat else "VENTE",
                           "isin": isin, "nom": nom, "quantite": abs(quantite or 0.0), "prix": cours,
                           "frais": frais or 0.0, "taxe": 0.0, "devise": "EUR",
                           "compte": comptes["defaut"], "id_externe": ident,
                           "note": "Montant débité %s €" % montant if montant is not None else None})
            continue
        sortie.append(_ignoree(numero, "Opération BoursoBank non reconnue (« %s ») : non importée. "
                                       "Envoyez un exemple pour qu'elle soit prise en charge." % operation,
                               type=operation, date=date, compte=comptes["defaut"], nom=nom, isin=isin,
                               quantite=quantite, montant=montant))
    return sortie


# ---------------------------------------------------------------------------
# Adaptateur : journal d'un compte de paper trading (logiciel Papers)
# ---------------------------------------------------------------------------

COLONNES_PAPER = {"Date", "Opération", "Valeur", "Prix", "Quantité", "Frais"}
OPERATIONS_PAPER = {"ACHAT": "ACHAT", "VENTE": "VENTE", "DIVIDENDE": "DIVIDENDE"}


def adaptateur_journal_paper(octets, comptes):
    """
    Journal d'un compte de paper trading, « historique-portefeuille.csv »
    (format vu le 02/11/2026) : `;`, dates JJ/MM/AAAA, decimales a virgule,
    lignes du plus recent au plus ancien. `Valeur` ne porte que le NOM du
    titre (ni ISIN ni ticker) : le rattachement se fait par le nom, verifie
    par le prix (proposer_rattachements). `Prix` et `Frais` sont en euros, y
    compris pour les titres etrangers. Dividende : `Prix` = montant par
    titre, `Quantité` = titres detenus.

    Ordre dans une journee : celui du fichier, retourne (du plus ancien au plus
    recent) ; une vente qui depasserait la quantite alors detenue passe apres
    les achats du meme jour (le fichier ne donne pas l'heure des ordres).
    """
    lecteur = _lignes_csv(_decoder(octets), ";")
    if not lecteur.fieldnames or not COLONNES_PAPER.issubset({(c or "").strip() for c in lecteur.fieldnames}):
        raise ErreurImport("Ce fichier n'a pas les colonnes du journal de paper trading "
                           "(Date, Opération, Valeur, Prix, Quantité, Frais).")
    brutes = list(enumerate(lecteur, start=2))[::-1]
    vues, lues = {}, []
    for numero, b in brutes:
        operation = (b.get("Opération") or "").strip().upper()
        date = _date_iso(b.get("Date"))
        nom = (b.get("Valeur") or "").strip()
        prix, quantite, frais = _nombre(b.get("Prix")), _nombre(b.get("Quantité")), _nombre(b.get("Frais"))
        genre = OPERATIONS_PAPER.get(operation)
        if not genre:
            lues.append(_ignoree(numero, "Opération non reconnue (« %s ») : non importée." % operation,
                                 type=operation, date=date, compte=comptes["defaut"], nom=nom, quantite=quantite))
            continue
        # Deux operations identiques le meme jour restent distinctes
        cle = (date, genre, nom, prix, quantite)
        vues[cle] = vues.get(cle, 0) + 1
        t = {"_ligne": numero, "date": date, "type": genre, "nom": nom, "isin": "", "ticker": "",
             "devise": "EUR", "compte": comptes["defaut"], "frais": frais or 0.0, "taxe": 0.0,
             "id_externe": _empreinte("paper:", comptes["defaut"], *cle) + ":%d" % vues[cle]}
        if genre == "DIVIDENDE":
            t["montant"] = round((prix or 0.0) * (quantite or 0.0), 2)
            t["note"] = "%s € x %s titres" % (_fmt(prix or 0.0), _fmt(quantite or 0.0))
        else:
            t["quantite"], t["prix"] = abs(quantite or 0.0), prix
        lues.append(t)

    # Ventes « avant » l'achat du meme jour : apres les achats du jour
    sortie, tenu, jour, reportees = [], {}, None, []

    def appliquer(t):
        if t.get("type") in ("ACHAT", "VENTE"):
            signe = 1.0 if t["type"] == "ACHAT" else -1.0
            tenu[t["nom"]] = tenu.get(t["nom"], 0.0) + signe * t["quantite"]
        sortie.append(t)
    for t in lues + [None]:
        if t is None or t.get("date") != jour:
            for r in reportees:
                appliquer(r)
            reportees = []
            if t is None:
                break
            jour = t.get("date")
        if t.get("type") == "VENTE" and t["quantite"] > tenu.get(t["nom"], 0.0) + 1e-9:
            reportees.append(t)
        else:
            appliquer(t)
    return sortie


# ---------------------------------------------------------------------------
# Adaptateur : Revolut, releve de plus-values (« Profit and Loss Statement »)
# ---------------------------------------------------------------------------
#
# Formats vus sur un vrai releve le 11/11/2026 (PDF et CSV de la meme periode) :
# * Ce releve ne liste QUE les lots VENDUS (methode FIFO : un achat vendu en
#   deux fois donne deux lignes) et les revenus (dividendes, coupons). Les
#   titres encore detenus n'y figurent pas : on le dit a l'import.
# * CSV : deux sections, « Income from Sells » puis « Other income & fees »,
#   chacune avec sa ligne d'en-tete ; virgules, decimales a point ; noms avec
#   entites HTML (« S&amp;P ») ; montants des ventes dans la devise du titre
#   (colonne Currency), dividendes convertis en EUR (« €0.09 », « $0 »).
#   Pas de frais ni de taux de change.
# * PDF : un releve par devise (« USD Profit and Loss Statement », « EUR... »).
#   Chaque montant porte la valeur d'origine (« US$30.00 »), sa contre-valeur
#   en euros et le taux applique (« Rate: 0.85 », euros pour 1 dollar, la
#   convention de Looktrough). Colonne Fees : frais d'achat ET de vente du lot,
#   cumules par Revolut. C'est la source la plus complete.
# * Codes « Symbol » heterogenes (KO, DAU0, 853292...) : le rattachement se fait
#   par l'ISIN, toujours present.
# Identifiants : les memes pour le CSV et le PDF (dates, ISIN, quantite) ; importer
# l'un puis l'autre ne double rien. Importez de preference le PDF (frais, taux).

COLONNES_REVOLUT_VENTES = ("Date acquired", "Date sold", "ISIN", "Quantity", "Cost basis", "Gross proceeds")
COLONNES_REVOLUT_REVENUS = ("Date", "ISIN", "Gross Amount", "Withholding Tax")
SYMBOLES_DEVISES = (("US$", "USD"), ("€", "EUR"), ("$", "USD"), ("£", "GBP"), ("CHF", "CHF"))


def _montant_revolut(texte):
    """« -US$1,234.56 » -> (-1234.56, 'USD') ; « - » ou vide -> (None, None)."""
    t = html.unescape(texte or "").strip()
    devise = None
    for symbole, code in SYMBOLES_DEVISES:
        if symbole in t:
            devise = code
            t = t.replace(symbole, "")
            break
    t = t.replace(",", "").replace(" ", "").strip()
    try:
        return float(t), devise
    except ValueError:
        return None, devise


def _taux_revolut(cellule):
    """
    Taux EUR d'une cellule du PDF (« US$30.00 », « €25.50 », « Rate: 0.85 »).
    Le taux imprime est arrondi a 3 decimales : 25.50 / 30.00 est plus exact et
    redonne au centime les euros du releve. Le taux imprime ne sert qu'a defaut.
    """
    cellule = cellule or []
    imprime = None
    for t in cellule:
        m = re.match(r"Rate:\s*([\d.]+)", t)
        if m:
            imprime = float(m.group(1))
    if imprime == 1.0:
        return 1.0
    if len(cellule) >= 2:
        origine, devise = _montant_revolut(cellule[0])
        euros, devise_eur = _montant_revolut(cellule[1])
        if origine and euros is not None and devise != "EUR" and devise_eur == "EUR":
            return euros / origine
    return imprime


def _lots_revolut_csv(texte):
    """(ventes, revenus) du CSV : chaque element est un dict normalise (voir _transactions_revolut)."""
    lignes = texte.splitlines()
    ventes, revenus, section = [], [], None
    i = 0
    while i < len(lignes):
        l = lignes[i].strip()
        if l.startswith("Date acquired,"):
            section, entete = "ventes", next(csv.reader([l]))
        elif l.startswith("Date,") and "Withholding tax" in l:
            section, entete = "revenus", next(csv.reader([l]))
        elif not l or "," not in l:
            section = None if not l else section
        elif section:
            b = dict(zip(entete, next(csv.reader([lignes[i]]))))
            if section == "ventes":
                devise = (b.get("Currency") or "").strip().upper()
                ventes.append({"_ligne": i + 1, "date_achat": b.get("Date acquired"), "date_vente": b.get("Date sold"),
                               "isin": (b.get("ISIN") or "").strip().upper(), "symbole": b.get("Symbol"),
                               "nom": html.unescape(b.get("Security name") or "").strip(),
                               "quantite": _montant_revolut(b.get("Quantity"))[0],
                               "cout": _montant_revolut(b.get("Cost basis"))[0],
                               "produit": _montant_revolut(b.get("Gross proceeds"))[0],
                               "devise": devise, "frais": None, "taux_achat": None, "taux_vente": None})
            else:
                brut, d1 = _montant_revolut(b.get("Gross amount"))
                retenue, _d2 = _montant_revolut(b.get("Withholding tax"))
                revenus.append({"_ligne": i + 1, "date": b.get("Date"), "isin": (b.get("ISIN") or "").strip().upper(),
                                "nom": html.unescape(b.get("Security name") or "").strip(),
                                "brut": brut, "retenue": retenue or 0.0,
                                "devise": (b.get("Currency") or d1 or "").strip().upper(), "taux": None})
        i += 1
    return ventes, revenus


def _lots_revolut_pdf(octets):
    try:
        P = lecture_pdf.pages(octets)
    except lecture_pdf.ErreurPdf as e:
        raise ErreurImport(str(e))
    texte = " ".join(t for p in P for _x, _y, t in p)
    if "Profit and Loss Statement" not in texte or "Revolut" not in texte:
        raise ErreurImport("Ce PDF n'est pas un relevé de plus-values Revolut (« Profit and Loss Statement »).")
    ventes, revenus = [], []
    for page, c in lecture_pdf.tableaux(P, COLONNES_REVOLUT_VENTES):
        cout, devise = _montant_revolut((c.get("Cost basis") or [""])[0])
        produit, devise2 = _montant_revolut((c.get("Gross proceeds") or [""])[0])
        frais, _d = _montant_revolut((c.get("Fees") or [""])[0])
        frais_eur = _montant_revolut((c.get("Fees") or ["", ""])[1])[0] if len(c.get("Fees") or []) > 1 else None
        ventes.append({"_ligne": "p.%d" % page, "date_achat": c["Date acquired"][0], "date_vente": (c.get("Date sold") or [""])[0],
                       "isin": " ".join(c.get("ISIN") or []).strip().upper(), "symbole": " ".join(c.get("Symbol") or []),
                       "nom": " ".join(c.get("Security name") or []).strip(),
                       "quantite": _montant_revolut(" ".join(c.get("Quantity") or []))[0],
                       "cout": cout, "produit": produit, "devise": devise or devise2, "frais": frais, "frais_eur": frais_eur,
                       "taux_achat": _taux_revolut(c.get("Cost basis")), "taux_vente": _taux_revolut(c.get("Gross proceeds"))})
    for page, c in lecture_pdf.tableaux(P, COLONNES_REVOLUT_REVENUS):
        brut, devise = _montant_revolut((c.get("Gross Amount") or [""])[0])
        retenue, _d = _montant_revolut((c.get("Withholding Tax") or [""])[0])
        retenue_eur = _montant_revolut(c["Withholding Tax"][1])[0] if len(c.get("Withholding Tax") or []) > 1 else None
        revenus.append({"_ligne": "p.%d" % page, "date": c["Date"][0], "isin": " ".join(c.get("ISIN") or []).strip().upper(),
                        "nom": " ".join(c.get("Security name") or []).strip(), "brut": brut, "retenue": retenue or 0.0,
                        "devise": devise, "taux": _taux_revolut(c.get("Gross Amount")), "retenue_eur": retenue_eur})
    if not ventes and not revenus:
        raise ErreurImport("Aucune vente ni aucun revenu lisible dans ce PDF Revolut.")
    return ventes, revenus


# ---------------------------------------------------------------------------
# Revolut, releve de compte (« Account Statement »), en PDF : TOUT l'historique
# ---------------------------------------------------------------------------
#
# Vu sur un vrai releve le 11/11/2026 : un bloc par devise (USD, EUR), chacun avec
#   * « Account summary » : valeur des positions et des especes au debut et a la
#     fin de la periode (debut a 0 : le releve couvre tout l'historique) ;
#   * « Portfolio breakdown » : titres DETENUS en fin de periode (Symbol, Company,
#     ISIN, Quantity, Price, Value) ;
#   * « Transactions » : Date (« 01 Dec 2025 14:58:14 GMT »), Symbol, Type, Quantity,
#     Price, Side, Value, Fees, Commission. Types vus : « Trade - Market » et
#     « Trade - Limit » (Side Buy / Sell), « Dividend » et « Bond coupon » (montant
#     NET de retenue a la source), « Cash top-up », « Cash withdrawal ».
#     Value = quantite x prix + frais + commission a l'achat (- a la vente).
# Les titres vendus n'y ont pas d'ISIN : seulement le symbole Revolut (AMZN, SOH1,
# 853292...). Ils sont rattaches par une recherche Yahoo prouvee par le prix
# (dans la devise du titre), les titres detenus par l'ISIN du « Portfolio breakdown ».
# Les quantites reconstituees sont comparees a ce dernier : c'est le controle de l'import.

MOIS_ANGLAIS = {m: i + 1 for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
                                                "Oct", "Nov", "Dec"))}
ANCRE_DATE_REVOLUT = r"^\d{1,2} [A-Z][a-z]{2} \d{4}"
RE_ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}\d$")


def _date_revolut(texte):
    """« 01 Dec 2025 14:58:14 GMT » -> ('2025-12-01', '2025-12-01 14:58:14')."""
    m = re.match(r"^(\d{1,2}) ([A-Z][a-z]{2}) (\d{4})\s*([\d:]*)", texte or "")
    if not m or m.group(2) not in MOIS_ANGLAIS:
        return texte, texte
    jour = "%s-%02d-%02d" % (m.group(3), MOIS_ANGLAIS[m.group(2)], int(m.group(1)))
    return jour, (jour + " " + m.group(4)).strip()


def _releve_compte_revolut(P, compte):
    detenus = {}
    for _page, c in lecture_pdf.tableaux(P, ["Symbol", "Company", "ISIN", "Quantity"], ancre=r"^[A-Z0-9.]{1,12}$"):
        symbole = " ".join(c.get("Symbol") or [])
        detenus[symbole] = {"isin": " ".join(c.get("ISIN") or []).strip().upper(),
                            "nom": " ".join(c.get("Company") or []).strip(),
                            "quantite": _montant_revolut(" ".join(c.get("Quantity") or []))[0]}
    lignes = []
    for page, c in lecture_pdf.tableaux(P, ["Date", "Symbol", "Type", "Side", "Commission"], ancre=ANCRE_DATE_REVOLUT):
        jour, instant = _date_revolut(c["Date"][0])
        valeur, devise = _montant_revolut((c.get("Value") or [""])[0])
        prix, devise_prix = _montant_revolut((c.get("Price") or [""])[0])
        frais = (_montant_revolut((c.get("Fees") or [""])[0])[0] or 0.0) + \
                (_montant_revolut((c.get("Commission") or [""])[0])[0] or 0.0)
        lignes.append({"page": page, "jour": jour, "instant": instant, "symbole": " ".join(c.get("Symbol") or []),
                       "genre": " ".join(c.get("Type") or []), "sens": " ".join(c.get("Side") or []),
                       "quantite": _montant_revolut(" ".join(c.get("Quantity") or []))[0], "prix": prix,
                       "valeur": valeur, "devise": devise or devise_prix, "frais": frais})
    if not lignes:
        raise ErreurImport("Aucune opération lisible dans ce relevé de compte Revolut.")
    lignes.sort(key=lambda l: l["instant"])            # ordre chronologique, toutes devises confondues

    sortie, vues, nettes = [], {}, {}
    for l in lignes:
        cle = (l["instant"], l["symbole"], l["genre"], l["sens"], l["quantite"], l["valeur"])
        vues[cle] = vues.get(cle, 0) + 1
        ident = _empreinte("revolut-compte:", compte, *cle) + ":%d" % vues[cle]
        base_l = {"_ligne": "p.%d" % l["page"], "compte": compte, "date": l["jour"], "devise": l["devise"],
                  "id_externe": ident, "taxe": 0.0}
        info = detenus.get(l["symbole"]) or {}
        if RE_ISIN.match(l["symbole"] or ""):
            titre = {"isin": l["symbole"], "nom": info.get("nom") or l["symbole"], "ticker": ""}
        elif info.get("isin"):
            titre = {"isin": info["isin"], "nom": info["nom"], "ticker": ""}
        else:
            # Vendu : pas d'ISIN, le symbole Revolut est cherche chez Yahoo et prouve par le prix
            titre = {"isin": "", "ticker": "", "nom": l["symbole"], "code_courtier": l["symbole"]}
        g = l["genre"].lower()
        if g.startswith("trade") and l["sens"] in ("Buy", "Sell"):
            if not l["quantite"] or l["prix"] is None or not l["devise"]:
                sortie.append(_ignoree(base_l["_ligne"], "Ordre Revolut illisible (quantité, prix ou devise manquant)",
                                       type=l["genre"], date=l["jour"], compte=compte, nom=l["symbole"]))
                continue
            achat = l["sens"] == "Buy"
            sortie.append(dict(base_l, **titre, type="ACHAT" if achat else "VENTE", quantite=l["quantite"],
                               prix=l["prix"], frais=l["frais"],
                               note="Revolut, %s le %s GMT" % ("ordre à cours limité" if "limit" in g else "ordre au marché",
                                                             l["instant"])))
            nettes[l["symbole"]] = nettes.get(l["symbole"], 0.0) + (l["quantite"] if achat else -l["quantite"])
        elif g in ("dividend", "bond coupon"):
            sortie.append(dict(base_l, **titre, type="DIVIDENDE", montant=l["valeur"], frais=0.0,
                               note="Revolut : %s, montant NET de retenue à la source (le relevé de compte "
                                    "ne donne pas le brut)" % ("coupon d'obligation" if g == "bond coupon" else "dividende")))
        elif g == "cash top-up":
            sortie.append(dict(base_l, type="DEPOT", montant=abs(l["valeur"] or 0.0), frais=0.0, nom="",
                               note="Revolut : versement sur le compte titres"))
        elif g == "cash withdrawal":
            sortie.append(dict(base_l, type="RETRAIT", montant=abs(l["valeur"] or 0.0), frais=0.0, nom="",
                               note="Revolut : retrait du compte titres"))
        else:
            sortie.append(_ignoree(base_l["_ligne"], "Opération Revolut non reconnue (« %s ») : non importée. Envoyez un "
                                                     "exemple pour qu'elle soit prise en charge." % l["genre"],
                                   type=l["genre"], date=l["jour"], compte=compte, nom=l["symbole"], montant=l["valeur"]))

    # Controle : quantites reconstituees contre titres detenus en fin de releve
    ecarts = []
    for symbole in sorted(set(nettes) | set(detenus)):
        attendu = (detenus.get(symbole) or {}).get("quantite") or 0.0
        if abs(nettes.get(symbole, 0.0) - attendu) > 1e-6:
            ecarts.append("%s : %s reconstitué(s), %s au relevé" % (symbole, _fmt(nettes.get(symbole, 0.0)), _fmt(attendu)))
    if ecarts:
        sortie.append({"_avertissement": "Quantités reconstituées différentes des positions du relevé : " + " ; ".join(ecarts) +
                       ". Le relevé ne commence peut-être pas à l'ouverture du compte : complétez dans Positions et transactions."})
    else:
        sortie.append({"_avertissement": "Contrôle réussi : les quantités reconstituées à partir des %d opérations sont "
                       "exactement celles des %d titres détenus en fin de relevé." % (len(lignes), len(detenus))})
    sortie.append({"_avertissement": "Relevé de compte Revolut : les dividendes y sont NETS de retenue à la source (le "
                   "brut et la retenue ne sont que dans le relevé de plus-values). N'importez pas aussi le relevé de "
                   "plus-values de ce compte : ses ventes s'ajouteraient une seconde fois."})
    deja = base.lire("SELECT COUNT(*) AS n FROM transactions t JOIN comptes c ON c.id = t.compte_id "
                     "WHERE c.code = ? AND (t.id_externe LIKE 'revolut:a:%' OR t.id_externe LIKE 'revolut:v:%')", (compte,))
    if deja and deja[0]["n"]:
        sortie.append({"_avertissement": "ATTENTION : l'enveloppe %s contient déjà %d ventes importées depuis un relevé de "
                       "plus-values Revolut. Importer ce relevé de compte les doublerait : choisissez une autre enveloppe, "
                       "ou supprimez d'abord ces lignes." % (compte, deja[0]["n"])})
    return sortie


def adaptateur_revolut(octets, comptes):
    """Releve Revolut : releve de compte (PDF, complet) ou releve de plus-values (PDF ou CSV)."""
    pdf = octets.startswith(b"%PDF")
    if pdf:
        try:
            P = lecture_pdf.pages(octets)
        except lecture_pdf.ErreurPdf as e:
            raise ErreurImport(str(e))
        if any(t == "Account Statement" for p in P for _x, _y, t in p):
            return _releve_compte_revolut(P, comptes["defaut"])
        ventes, revenus = _lots_revolut_pdf(octets)
    else:
        texte = _decoder(octets)
        if "Date acquired" not in texte or "Gross proceeds" not in texte:
            raise ErreurImport("Ce fichier n'a pas les colonnes du relevé de plus-values Revolut "
                               "(Date acquired, Date sold, ISIN, Quantity, Cost basis, Gross proceeds).")
        ventes, revenus = _lots_revolut_csv(texte)
    compte = comptes["defaut"]
    achats, cessions, sortie, vues = [], [], [], {}

    def ident(prefixe, *cle):
        vues[(prefixe,) + cle] = vues.get((prefixe,) + cle, 0) + 1
        return _empreinte("revolut:" + prefixe + ":", compte, *cle) + ":%d" % vues[(prefixe,) + cle]

    for v in ventes:
        q = v["quantite"]
        if not q or v["cout"] is None or v["produit"] is None or not v["devise"]:
            sortie.append(_ignoree(v["_ligne"], "Vente Revolut illisible (quantité, coût, produit ou devise manquant)",
                                   type="VENTE", date=v["date_vente"], compte=compte, nom=v["nom"], isin=v["isin"],
                                   quantite=q))
            continue
        cle = (v["date_achat"], v["date_vente"], v["isin"], "%.8f" % q)
        lot = "lot FIFO acheté le %s, vendu le %s" % (v["date_achat"], v["date_vente"])
        commun = {"compte": compte, "isin": v["isin"], "nom": v["nom"], "devise": v["devise"], "quantite": q, "taxe": 0.0}
        achats.append(dict(commun, _ligne=v["_ligne"], date=v["date_achat"], type="ACHAT", prix=v["cout"] / q, frais=0.0,
                           taux_change=v["taux_achat"], id_externe=ident("a", *cle),
                           note="Revolut, %s (coût FIFO %s %s)" % (lot, _fmt(v["cout"]), v["devise"])))
        note = "Revolut, %s" % lot
        if v["frais"] is not None:
            note += " ; frais d'achat et de vente du lot, cumulés par Revolut"
        else:
            note += " ; frais absents du CSV (le PDF les donne)"
        frais = v["frais"] or 0.0
        if v.get("frais_eur") is not None and v["taux_vente"]:
            # Revolut convertit les frais a leur propre taux : on garde ses euros, au centime
            frais = v["frais_eur"] / v["taux_vente"]
        cessions.append(dict(commun, _ligne=v["_ligne"], date=v["date_vente"], type="VENTE", prix=v["produit"] / q,
                             frais=frais, taux_change=v["taux_vente"], id_externe=ident("v", *cle), note=note))
    dividendes = []
    for r in revenus:
        if r["brut"] is None or not r["devise"]:
            sortie.append(_ignoree(r["_ligne"], "Revenu Revolut illisible (montant ou devise manquant)",
                                   type="DIVIDENDE", date=r["date"], compte=compte, nom=r["nom"], isin=r["isin"]))
            continue
        nom = re.sub(r"\s+dividend$", "", r["nom"], flags=re.I)
        retenue = r["retenue"]
        if r.get("retenue_eur") is not None and r["taux"]:
            retenue = r["retenue_eur"] / r["taux"]          # retenue en euros du releve, au centime
        dividendes.append({"_ligne": r["_ligne"], "compte": compte, "date": r["date"], "type": "DIVIDENDE",
                           "isin": r["isin"], "nom": nom, "montant": r["brut"], "taxe": retenue, "frais": 0.0,
                           "devise": r["devise"], "taux_change": r["taux"],
                           "id_externe": ident("d", r["date"], r["isin"]),
                           "note": "Revolut : brut %s %s, retenue à la source %s" % (_fmt(r["brut"]), r["devise"], _fmt(r["retenue"]))})
    # Achats d'abord (par date), puis ventes : une vente ne precede jamais son lot
    sortie += sorted(achats, key=lambda t: t["date"]) + sorted(cessions, key=lambda t: t["date"]) + dividendes

    # Ce que le releve ne dit pas : les titres encore detenus
    vendus = {v["isin"] for v in ventes}
    sans_vente = sorted({d["nom"] for d in dividendes if d["isin"] not in vendus})
    avert = ("Relevé de plus-values Revolut : il ne contient que les titres VENDUS (lots FIFO) et les "
             "dividendes. Les titres que vous détenez encore n'y figurent pas : ajoutez-les dans Patrimoine → "
             "Positions et transactions (quantité et prix de revient affichés dans l'application Revolut).")
    if sans_vente:
        avert += " Titres qui ont versé un dividende sans jamais être vendus, donc sans doute encore détenus : %s." % \
                 ", ".join(sans_vente)
    sortie.append({"_avertissement": avert})
    if not pdf:
        sortie.append({"_avertissement": "Le CSV Revolut ne donne ni les frais ni les taux de change appliqués : "
                                         "le PDF du même relevé les contient. Importé ensuite, il ne doublera rien, "
                                         "mais ne complétera pas les lignes déjà importées : préférez le PDF."})
    return sortie


ADAPTATEURS = {
    "trade_republic": {"nom": "Trade Republic (export CSV des transactions)", "lire": adaptateur_trade_republic,
                       "disponible": True},
    "revolut": {"nom": "Revolut (relevé de plus-values, PDF ou CSV)", "lire": adaptateur_revolut,
                "disponible": True},
    "boursobank": {"nom": "BoursoBank (export CSV des opérations)", "lire": adaptateur_boursobank,
                   "disponible": True},
    "journal_paper": {"nom": "Journal de paper trading (Date;Opération;Valeur;Prix;Quantité;Frais)",
                      "lire": adaptateur_journal_paper, "disponible": True},
    "looktrough_csv": {"nom": "CSV Looktrough (format documenté)", "lire": adaptateur_looktrough_csv,
                       "disponible": True},
}


# Le journal de paper trading sert a Papers, absent de la version compilee
if chemins.EMBARQUE:
    del ADAPTATEURS["journal_paper"]


def detecter(octets):
    """Reconnait la source a ses en-tetes ; None si inconnue."""
    if octets.startswith(b"%PDF"):
        return "revolut" if b"Revolut" in octets or _pdf_revolut(octets) else None
    debut = _decoder(octets[:4000])
    if debut.lstrip().startswith("Income from Sells") or ("Date acquired" in debut and "Gross proceeds" in debut):
        return "revolut"
    entete = _decoder(octets[:4000]).splitlines()[0] if octets else ""
    colonnes = {c.strip().strip('"') for c in re.split(r"[;,]", entete)}
    if COLONNES_TR.issubset(colonnes):
        return "trade_republic"
    if COLONNES_BOURSO.issubset(colonnes):
        return "boursobank"
    if COLONNES_PAPER.issubset(colonnes) and "journal_paper" in ADAPTATEURS:
        return "journal_paper"
    if {"date", "type"}.issubset({c.lower() for c in colonnes}):
        return "looktrough_csv"
    return None


def _pdf_revolut(octets):
    try:
        return any("Revolut" in t for p in lecture_pdf.pages(octets) for _x, _y, t in p)
    except lecture_pdf.ErreurPdf:
        return False


def liste_adaptateurs():
    return [{"id": "auto", "nom": "Détection automatique", "disponible": True}] + [
        {"id": k, "nom": v["nom"], "disponible": v["disponible"]} for k, v in ADAPTATEURS.items()]


# ---------------------------------------------------------------------------
# Rattachement des titres (ISIN -> ticker Yahoo)
# ---------------------------------------------------------------------------

def _racine(ticker):
    return re.split(r"[.\-]", (ticker or "").upper())[0]


def _normaliser_nom(nom):
    import unicodedata
    t = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", t).strip().upper()


# Un nom seul ne prouve rien (« Amundi » : la societe ou un de ses 200 ETF ?).
# Un rattachement par le nom n'est propose que si le cours de cloture Yahoo du
# jour de l'operation, converti en euros au change du jour, est a moins de
# TOLERANCE_PRIX du prix paye, pour chaque operation verifiee.
TOLERANCE_PRIX = 0.10
MOTS_GENERIQUES = re.compile(r"\b(UCITS|ETF|ACC|DIST|EUR|USD|HEDGED|SWAP|II|DAILY|1C|INC|CORP|CORPORATION|"
                             r"AG|SA|SE|PLC|A/S|CO|LTD|GROUP|HOLDINGS?)\b\.?", re.I)


def _valeur_au(dates, valeurs, jour, ecart_max=6):
    """Derniere valeur connue au jour donne (cloture du jour ou d'une seance precedente proche)."""
    import bisect
    i = bisect.bisect_right(dates, jour) - 1
    if i < 0:
        return None
    import datetime as dt
    if (dt.date.fromisoformat(jour) - dt.date.fromisoformat(dates[i])).days > ecart_max:
        return None                       # titre qui ne cotait plus (ou pas encore) ce jour-la
    return valeurs[i]


def _controler_prix(ticker, releves, historique=None):
    """(verdict, detail, ecart maximal) : voir verifier_prix."""
    lire = historique or (lambda t: marche.historique(t, "5y", ajuste=False))
    try:
        h = lire(ticker)
    except Exception:
        return None, "historique indisponible", None
    dates, prix = h.get("dates") or [], h.get("prix") or []
    devise, facteur = h.get("devise") or "EUR", 1.0
    if devise == "GBp":
        devise, facteur = "GBP", 0.01
    change = None
    if devise != "EUR":
        try:
            change = lire("%sEUR=X" % devise)
        except Exception:
            return None, "change %s indisponible" % devise, None
    # Cours de Yahoo corriges des divisions d'actions : un prix paye avant une division est
    # ramene dans la meme unite (NVIDIA paye 1 150 $ le 03/06/2024 = 115 $ apres le 10:1)
    divisions = patrimoine.divisions_titres([ticker]).get(ticker) or []
    controles = []
    for releve in releves:
        # (jour, prix paye en euros) ; ou (jour, prix, devise) : un prix paye dans la devise
        # de la cotation se compare tel quel, sans change (releve Revolut en dollars)
        jour, paye = releve[0], releve[1]
        if paye and divisions:
            paye = paye / patrimoine.facteur_division(divisions, jour)
        devise_paye = (releve[2] if len(releve) > 2 else None) or "EUR"
        cloture = _valeur_au(dates, prix, jour)
        if devise_paye == devise:
            taux = 1.0
        elif devise_paye == "EUR":
            taux = 1.0 if change is None else _valeur_au(change.get("dates") or [], change.get("prix") or [], jour)
        else:
            continue
        if cloture is None or not taux or not paye:
            continue
        cours = cloture * facteur * taux
        controles.append((jour, paye, cours, abs(paye / cours - 1.0), devise_paye))
    if not controles:
        return None, "aucun cours comparable à ces dates", None
    jour, paye, cours, ecart, unite = max(controles, key=lambda c: c[3])
    unite = "€" if unite == "EUR" else unite
    detail = "payé %s %s le %s, clôture %s %s" % (_fmt(round(paye, 2)), unite, jour, _fmt(round(cours, 2)), unite)
    return ecart <= TOLERANCE_PRIX, detail, ecart


def verifier_prix(ticker, releves, historique=None):
    """
    (verdict, detail). verdict : True si chaque prix paye (en euros) est a
    moins de TOLERANCE_PRIX de la cloture Yahoo du jour convertie en euros ;
    False si l'un s'en ecarte ; None si rien n'est verifiable.
    """
    return _controler_prix(ticker, releves, historique)[:2]


# Places secondaires (bourses regionales allemandes, Vienne, gre a gre) : retenues
# seulement a defaut d'une autre cotation concordante.
SUFFIXES_SECONDAIRES = (".SG", ".MU", ".DU", ".BE", ".HM", ".HA", ".F", ".VI", ".IL")


def _secondaire(r):
    return (r["ticker"].upper().endswith(SUFFIXES_SECONDAIRES) or "OTC" in (r.get("place") or "").upper())


def _requetes_par_nom(nom):
    """Le nom, puis sans mots generiques, puis ses deux premiers mots, puis le premier."""
    simple = re.sub(r"\s+", " ", MOTS_GENERIQUES.sub(" ", nom)).strip(" .,-")
    mots = simple.split()
    sortie = []
    for q in (nom, simple, " ".join(mots[:2]), mots[0] if mots and len(mots[0]) >= 4 else ""):
        if q and q.upper() not in {s.upper() for s in sortie}:
            sortie.append(q)
    return sortie


def _proposer_par_nom(t, recherche, historique=None, max_candidats=5):
    """
    Rattachement d'un titre connu par son seul nom : recherche Yahoo, puis
    preuve par le prix. Parmi les cotations qui concordent (premiere requete
    qui en donne), on retient celle dont la cloture est la plus proche du
    prix paye, une place secondaire seulement a defaut.
    """
    vus, ecartes = set(), []
    if t.get("code"):
        # Symbole d'un courtier (Revolut) : c'est souvent directement un ticker (AMZN),
        # ou celui de la Bourse de Francfort (SOH1 -> SOH1.DE). Essayes d'abord, prouves par le prix.
        for ticker in (t["code"], t["code"] + ".DE", t["code"] + ".F"):
            vus.add(ticker)
            verdict, detail, _e = _controler_prix(ticker, t["releves"], historique)
            if verdict:
                t["candidats"].append({"ticker": ticker, "nom": None, "place": None})
                t["proposition"], t["verifie"] = ticker, True
                t["raison"] = "Symbole %s du courtier = cotation Yahoo %s — prix concordant : %s" % (t["code"], ticker, detail)
                return
    for requete in _requetes_par_nom(t["nom"]):
        concordantes = []
        for r in (recherche(requete) or [])[:max_candidats]:
            if r["ticker"] in vus or r.get("type") not in ("EQUITY", "ETF", "CRYPTOCURRENCY", "MUTUALFUND"):
                continue
            vus.add(r["ticker"])
            t["candidats"].append({"ticker": r["ticker"], "nom": r.get("nom"), "place": r.get("place")})
            verdict, detail, ecart = _controler_prix(r["ticker"], t["releves"], historique)
            if verdict:
                concordantes.append((_secondaire(r), ecart, r, detail))
            else:
                ecartes.append("%s (%s)" % (r["ticker"], detail))
        if concordantes:
            _, e, r, detail = min(concordantes, key=lambda c: (c[0], c[1]))
            voisines = [c[2]["ticker"] for c in concordantes if c[2] is not r and not c[0] and c[1] - e < 0.01]
            t["proposition"] = r["ticker"]
            t["raison"] = "Nom trouvé chez Yahoo : %s (%s) — prix concordant : %s" % (
                r.get("nom") or r["ticker"], r.get("place") or "?", detail)
            if voisines:              # deux classes d'une meme action : le prix ne les departage pas
                t["raison"] += " — à confirmer, cotation voisine : " + ", ".join(voisines)
            t["verifie"] = True
            return
    t["raison"] = ("Aucune cotation au prix payé" + (" parmi : " + " ; ".join(ecartes[:4]) if ecartes else
                   " : aucun résultat Yahoo pour ce nom") + ". Choisissez un titre ou « non coté ».")


# ISIN que la recherche Yahoo ne trouve pas, verifies sur de vrais fichiers
# (02/11/2026, Trade Republic : « ALPHABET INC.CL.A »). Deux classes d'actions
# ont presque le meme cours : le prix seul ne permet pas de les distinguer.
# 11/11/2026, Revolut : le certificat americain (ADR) de TSMC, US8740391003, cote TSM au NYSE.
ISIN_ABSENTS_DE_YAHOO = {"US02079K3059": "GOOGL", "US8740391003": "TSM"}


def proposer_rattachements(titres, compte_par_code, recherche=None, cotations=None, historique=None):
    """
    Pour chaque titre du fichier (identifie par ISIN, ou par ticker pour les
    cryptos et le format Looktrough), propose un instrument. Ordre de preuve :

      1. instrument existant de meme ISIN (rattachement deja confirme) ;
      2. instrument existant de meme ticker ;
      3. recherche Yahoo par ISIN, puis instrument existant de meme racine
         (IWDA.L trouve par ISIN = IWDA.AS deja detenu, autre place) ;
      4. instrument existant de la meme enveloppe dont la quantite declaree
         egale la quantite reconstituee (aux arrondis de l'Excel pres) ;
      5. sinon, la cotation trouvee par ISIN (nouvel instrument) ;
      6. ISIN inconnu de Yahoo : table des ISIN verifies, puis recherche par
         le nom prouvee par le prix ;
      7. sinon rien : titre a rattacher a la main, ou a declarer non cote.

    Titre connu par son seul nom (journal de paper trading) : nom deja
    rattache, sinon recherche Yahoo par le nom, retenue seulement si le prix
    paye concorde avec le cours du jour (verifier_prix).

    Aucune proposition n'est appliquee sans confirmation a l'ecran.
    """
    recherche = recherche or marche.rechercher
    instruments = patrimoine.instruments()
    par_isin = {(i.get("isin") or "").upper(): i for i in instruments if i.get("isin")}
    par_ticker = {i["ticker"]: i for i in instruments}
    par_racine = {}
    for i in instruments:
        par_racine.setdefault(_racine(i["ticker"]), []).append(i)
    declarees = base.lire("""SELECT d.compte_id, d.instrument_id, d.quantite, i.ticker
                             FROM quantites_declarees d JOIN instruments i ON i.id = d.instrument_id""")

    # Recherches par ISIN en parallele (Yahoo tolere quelques requetes simultanees)
    a_chercher = sorted({t["isin"] for t in titres.values() if t["isin"] and t["isin"] not in par_isin
                         and not (t["ticker"] and t["ticker"] in par_ticker)})
    with ThreadPoolExecutor(max_workers=6) as pool:
        recherches = dict(zip(a_chercher, pool.map(lambda i: recherche(i) or [], a_chercher)))

    # Titres connus par leur seul NOM (journal de paper trading) : nom deja
    # rattache lors d'un import precedent (garde dans code_externe), sinon
    # recherche Yahoo prouvee par le prix, en parallele.
    par_nom = {_normaliser_nom(i.get("code_externe")): i for i in instruments if i.get("code_externe")}
    par_noms = [t for t in titres.values() if not t["isin"] and not t["ticker"] and t["nom"]]
    a_prouver = []
    for t in par_noms:
        t["proposition"], t["raison"], t["candidats"], t["verifie"] = None, None, [], False
        connu = par_nom.get(_normaliser_nom(t["nom"]))
        if connu:
            t["proposition"], t["raison"], t["verifie"] = connu["ticker"], "Nom déjà rattaché lors d'un import précédent", True
        else:
            a_prouver.append(t)
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda t: _proposer_par_nom(t, recherche, historique), a_prouver))

    for cle, t in titres.items():
        if t in par_noms:
            continue
        t["proposition"], t["raison"], t["candidats"] = None, None, []
        if t["isin"] and t["isin"] in par_isin:
            t["proposition"], t["raison"] = par_isin[t["isin"]]["ticker"], "ISIN déjà rattaché"
            continue
        if t["ticker"] and t["ticker"] in par_ticker:
            t["proposition"], t["raison"] = t["ticker"], "Instrument déjà connu"
            continue
        trouves = recherches.get(t["isin"], []) if t["isin"] else []
        t["candidats"] = [{"ticker": r["ticker"], "nom": r.get("nom"), "place": r.get("place")}
                          for r in trouves if not r["ticker"].endswith(".SG") or len(trouves) == 1]
        existant, trouve = None, None
        for r in t["candidats"]:
            memes = par_racine.get(_racine(r["ticker"])) or []
            if memes:
                existant, trouve = memes[0], r["ticker"]
                break
        if existant:
            t["proposition"] = existant["ticker"]
            t["raison"] = ("ISIN trouvé chez Yahoo : %s, déjà détenu" % trouve if trouve == existant["ticker"] else
                           "ISIN trouvé chez Yahoo sous %s : même titre que %s déjà détenu (autre place)"
                           % (trouve, existant["ticker"]))
            continue
        compte = compte_par_code.get(t["compte"])
        q = t["quantite_nette"]
        if compte and q > 1e-9:
            egaux = [d for d in declarees if d["compte_id"] == compte["id"]
                     and patrimoine.ecart_d_arrondi(d["quantite"], q)]
            if len(egaux) == 1:
                t["proposition"] = egaux[0]["ticker"]
                t["raison"] = ("Quantité reconstituée (%s) identique à la position déclarée de %s : "
                               "à confirmer" % (_fmt(q), egaux[0]["ticker"]))
                continue
        if t["candidats"]:
            t["proposition"] = t["candidats"][0]["ticker"]
            t["raison"] = "Cotation trouvée par l'ISIN (nouvel instrument)"
        elif t["ticker"]:
            t["proposition"], t["raison"] = t["ticker"], "Ticker fourni par le fichier"
        elif t["isin"] in ISIN_ABSENTS_DE_YAHOO:
            t["proposition"] = ISIN_ABSENTS_DE_YAHOO[t["isin"]]
            t["raison"] = "ISIN absent de la recherche Yahoo, cotation connue : à confirmer"
        else:
            t["raison"] = "Aucune cotation trouvée pour cet ISIN : choisissez un titre ou « non coté »"
            if t.get("nom") and t.get("releves"):
                # Plan B : la recherche par ISIN a echoue, le nom prouve par le prix peut suffire
                _proposer_par_nom(t, recherche, historique)
                if not t["proposition"]:
                    t["raison"] = "Aucune cotation trouvée pour cet ISIN ni pour ce nom : choisissez un titre ou « non coté »"
    return titres


def _fmt(q):
    return ("%.6f" % q).rstrip("0").rstrip(".")


# ---------------------------------------------------------------------------
# Previsualisation et validation
# ---------------------------------------------------------------------------

def _cle_titre(t):
    """ISIN, sinon ticker, sinon le nom (journal de paper trading : le nom seul)."""
    return ((t.get("isin") or "").upper() or (t.get("ticker") or "").upper()
            or ("NOM:" + _normaliser_nom(t.get("nom")) if t.get("nom") else ""))


# Enveloppes d'un fichier : cle de l'adaptateur -> (libelle, type d'enveloppe attendu)
SOUS_COMPTES = {"defaut": ("Compte-titres", "CTO"), "pea": ("PEA", "PEA"), "crypto": ("Crypto", "CRYPTO")}
TYPE_PAR_SOURCE = {"trade_republic": "CTO", "revolut": "CTO", "boursobank": None, "looktrough_csv": None,
                   "journal_paper": None}
LIBELLES_TYPES = {"CTO": "Compte-titres", "PEA": "PEA", "CRYPTO": "Crypto", "AUTRE": "Enveloppe"}
SIGLES_COURTIERS = {"trade_republic": "TR", "boursobank": "BOURSO", "revolut": "REVOLUT"}


def enveloppes_du_fichier(octets, adaptateur):
    """
    Enveloppes que contient le fichier, chacune avec l'enveloppe proposee pour la recevoir :
    une enveloppe existante du meme type chez le meme courtier, sinon une enveloppe a creer
    (rien n'est cree avant la confirmation de l'import).
    """
    if adaptateur == "trade_republic":
        presentes = comptes_trade_republic(octets)
    else:
        presentes = {"defaut": None}
    existants = [c for c in patrimoine.comptes() if not c.get("cloture_le")]
    sources = patrimoine.sources_principales()
    nom_courtier = logos.COURTIERS.get(adaptateur, (None,))[0]

    def chez_ce_courtier(c):
        return (logos.cle_courtier(c.get("courtier")) == adaptateur) or sources.get(c["id"]) == adaptateur

    sortie, pris = [], set()
    for cle in ("defaut", "pea", "crypto"):
        if cle not in presentes:
            continue
        genre = SOUS_COMPTES[cle][1] if cle != "defaut" else TYPE_PAR_SOURCE.get(adaptateur)
        candidats = [c for c in existants if c["code"] not in pris and (not genre or c["type"] == genre)]
        choix = ([c for c in candidats if chez_ce_courtier(c)] or
                 [c for c in candidats if not c.get("courtier") and not sources.get(c["id"])] or
                 # CSV Looktrough : chaque ligne nomme son enveloppe, rien a creer pour l'ensemble
                 (candidats if len(candidats) == 1 or adaptateur == "looktrough_csv" else []))
        e = {"cle": cle, "libelle": SOUS_COMPTES[cle][0] if adaptateur == "trade_republic" else "Enveloppe du fichier",
             "lignes": presentes[cle], "type": genre, "courtier": nom_courtier or ""}
        if choix:
            e["proposition"] = choix[0]["code"]
            pris.add(choix[0]["code"])
        else:
            code = genre or "CTO"
            if code in {c["code"] for c in patrimoine.comptes()} or code in pris:
                code = "%s-%s" % (code, SIGLES_COURTIERS.get(adaptateur, "2"))
            e["proposition"] = None
            e["a_creer"] = {"code": code, "type": genre or "CTO",
                            "nom": ("%s %s" % (LIBELLES_TYPES.get(genre or "CTO"), nom_courtier or "")).strip(),
                            "courtier": nom_courtier or ""}
            pris.add(code)
        sortie.append(e)
    return sortie


def analyser(octets, adaptateur, compte_defaut=None, rattachements=None, recherche=None, historique=None,
             cibles=None, nouvelles=None):
    """
    Lit le fichier et classe chaque ligne, sans rien ecrire :
    nouvelle / doublon / a_rattacher / ignoree / erreur.
    `rattachements` : {isin ou ticker: ticker choisi, ou NON_COTE}.
    `cibles` : enveloppe de chaque partie du fichier, {"defaut": "CTO", "pea": "PEA", "crypto": ...}.
    `nouvelles` : codes d'enveloppes qui seront creees a la confirmation (comptees comme connues).
    """
    if adaptateur in (None, "", "auto"):
        adaptateur = detecter(octets)
        if not adaptateur:
            raise ErreurImport("Format de fichier non reconnu : choisissez la source à la main.")
    if adaptateur not in ADAPTATEURS:
        raise ErreurImport("Source d'import inconnue : %s" % adaptateur)
    comptes = {c["code"]: c for c in patrimoine.comptes()}
    for code in nouvelles or ():
        code = (code or "").strip().upper()
        if code and code not in comptes:
            comptes[code] = {"code": code, "id": None, "type": "AUTRE"}
    cibles = {k: (v or "").strip().upper() for k, v in (cibles or {}).items() if v}
    defaut = cibles.get("defaut") or (compte_defaut or "").upper() or next(iter(comptes), None)
    if not defaut:
        raise ErreurImport("Aucune enveloppe : créez-en une pour recevoir ce fichier.")
    crypto = cibles.get("crypto") or ("CRYPTO" if "CRYPTO" in comptes and "crypto" not in cibles else None)
    lignes = ADAPTATEURS[adaptateur]["lire"](octets, {"defaut": defaut, "crypto": crypto, "pea": cibles.get("pea")})
    avertissements = [t["_avertissement"] for t in lignes if t.get("_avertissement")]
    lignes = [t for t in lignes if not t.get("_avertissement")]
    rattachements = {k.upper(): v for k, v in (rattachements or {}).items()}
    existants = {r["id_externe"] for r in base.lire(
        "SELECT id_externe FROM transactions WHERE id_externe IS NOT NULL")}

    # Titres du fichier, avec la quantite nette qu'ils representent
    titres = {}
    for t in lignes:
        if t.get("_ignoree") or (t.get("type") or "").upper() not in patrimoine.TYPES_AVEC_TITRE:
            continue
        cle = _cle_titre(t)
        if not cle:
            continue
        e = titres.setdefault(cle, {"cle": cle, "isin": (t.get("isin") or "").upper(),
                                    "ticker": (t.get("ticker") or "").upper(), "nom": t.get("nom") or "",
                                    "compte": t.get("compte"), "quantite_nette": 0.0, "operations": 0,
                                    "code": t.get("code_courtier") or "",
                                    "dernier_prix": None, "achats_ventes": []})
        e["operations"] += 1
        q = patrimoine._nombre(t.get("quantite")) or 0.0
        if t["type"] == "ACHAT":
            e["quantite_nette"] += q
        elif t["type"] == "VENTE":
            e["quantite_nette"] -= q
        if t.get("prix") is not None:
            e["dernier_prix"] = t["prix"]
            e["achats_ventes"].append((t.get("date"), patrimoine._nombre(t["prix"]), (t.get("devise") or "EUR").upper()))
    for e in titres.values():
        # Operations verifiees par le prix : la plus ancienne, une du milieu, la plus recente
        av = sorted(x for x in e.pop("achats_ventes") if x[0] and x[1])
        e["releves"] = [av[i] for i in sorted({0, len(av) // 2, len(av) - 1})] if av else []
    proposer_rattachements(titres, comptes, recherche=recherche, historique=historique)
    for cle, e in titres.items():
        # Le choix fait a l'ecran l'emporte ; a defaut, la proposition (affichee pour confirmation)
        e["choix"] = (rattachements[cle] or None) if cle in rattachements else e["proposition"]
        if e["choix"] and e["choix"] != NON_COTE:
            e["choix"] = e["choix"].strip().upper()

    vus = set()
    sortie = []
    for t in lignes:
        r = {"ligne": t.get("_ligne"), "brut": {k: v for k, v in t.items() if not k.startswith("_")}}
        if t.get("_ignoree"):
            r.update(statut="ignoree", raison=t["_ignoree"])
            sortie.append(r)
            continue
        try:
            v = patrimoine.valider_transaction(t)
        except base.ErreurBase as e:
            r.update(statut="erreur", raison=str(e))
            sortie.append(r)
            continue
        r["transaction"] = v
        if t.get("compte") not in comptes:
            r.update(statut="erreur", raison="Enveloppe inconnue : %s" % (t.get("compte") or "vide"))
            sortie.append(r)
            continue
        id_ext = t.get("id_externe") or patrimoine.empreinte_transaction(t)
        r["id_externe"] = id_ext
        cle = _cle_titre(t) if v["type"] in patrimoine.TYPES_AVEC_TITRE else None
        r["titre"] = cle
        if id_ext in existants or id_ext in vus:
            r.update(statut="doublon", raison="Déjà importée (même identifiant)")
        elif v["type"] in patrimoine.TYPES_AVEC_TITRE and not (cle and titres.get(cle, {}).get("choix")):
            r.update(statut="a_rattacher", raison="Titre à rattacher (voir la liste des titres)")
        else:
            r.update(statut="nouvelle", raison=None)
        vus.add(id_ext)
        sortie.append(r)

    rapport = {s: sum(1 for r in sortie if r["statut"] == s)
               for s in ("nouvelle", "doublon", "a_rattacher", "ignoree", "erreur")}
    return {"adaptateur": adaptateur, "compte_defaut": defaut, "cibles": dict(cibles, defaut=defaut),
            "lignes": sortie, "avertissements": avertissements,
            "titres": sorted(titres.values(), key=lambda e: (e["choix"] is not None, e["nom"])),
            "rapport": rapport}


def _instrument(titre, choix):
    """Instrument correspondant au choix confirme ; le cree si besoin. Retourne son id."""
    par_nom = not titre["isin"] and not titre["ticker"]          # journal de paper trading
    if choix == NON_COTE:
        ticker = titre["isin"] or titre["ticker"] or titre["cle"]
        existant = patrimoine.instrument_par_ticker(ticker)
        if existant:
            return existant["id"]
        iid = patrimoine.enregistrer_instrument(ticker, titre["nom"] or ticker, devise="EUR",
                                                genre="NON_COTE", isin=titre["isin"] or None,
                                                place="Non coté", code_externe=titre["nom"] if par_nom else None)
        if chemins.EDITION == "papers":
            # Papers : une ancienne ligne de trading sans cotation reste dans les
            # calculs (son realise compte) ; l'exclusion par defaut vise le
            # Private Equity du patrimoine reel.
            patrimoine.modifier_instrument(iid, exclu=False)
        return iid
    existant = patrimoine.instrument_par_ticker(choix)
    if existant:
        if titre["isin"] and not existant.get("isin"):
            patrimoine.modifier_instrument(existant["id"], isin=titre["isin"])
        return existant["id"]
    q = marche.lot_cotations([choix]).get(choix) or {}
    if not q:
        raise base.ErreurBase("Ticker %s introuvable chez Yahoo Finance." % choix)
    # Symbole d'un courtier (Revolut : « SOH1 ») : le nom vient de Yahoo, le symbole reste en code externe
    nom_fichier = titre["nom"] if par_nom and not titre.get("code") else None
    return patrimoine.enregistrer_instrument(choix, nom_fichier or q.get("nom") or titre["nom"] or choix,
                                             devise=q.get("devise"), genre=q.get("type"),
                                             place=q.get("place"), isin=titre["isin"] or None,
                                             code_externe=titre["nom"] if par_nom else None)


# ---------------------------------------------------------------------------
# Journal des fichiers importes (Imports > Fichiers importes)
# ---------------------------------------------------------------------------

SOURCES_HORS_FICHIER = ("saisie", "excel", "reconciliation")
ECART_MEME_IMPORT = 60          # secondes entre deux lignes d'un meme import


def _retrouver_anciens_imports():
    """
    Transactions importees avant l'existence du journal (ou reprises d'une ancienne sauvegarde) :
    on sait d'ou elles viennent et quand, pas le nom du fichier. Elles sont regroupees par source
    et par moment d'import ; le nom reste vide, il n'est jamais devine.
    """
    lignes = base.lire("""SELECT id, source, cree_le FROM transactions
                          WHERE source IS NOT NULL AND source NOT IN (%s)
                            AND id NOT IN (SELECT transaction_id FROM fichiers_transactions)
                          ORDER BY cree_le, id""" % ",".join("?" * len(SOURCES_HORS_FICHIER)), SOURCES_HORS_FICHIER)
    if not lignes:
        return
    en_cours = {}                # source -> (fichier_id, instant de la derniere ligne)
    with base.ecriture() as c:
        for l in lignes:
            instant = datetime.datetime.fromisoformat(l["cree_le"])
            fid, dernier = en_cours.get(l["source"], (None, None))
            if fid is None or (instant - dernier).total_seconds() > ECART_MEME_IMPORT:
                fid = c.execute("INSERT INTO fichiers_importes (fichier, source, importe_le) VALUES (NULL,?,?)",
                                (l["source"], l["cree_le"])).lastrowid
            en_cours[l["source"]] = (fid, instant)
            c.execute("INSERT INTO fichiers_transactions VALUES (?,?)", (fid, l["id"]))


def _journaliser(fichier, source, ids_externes):
    """Relie au fichier toutes ses transactions presentes en base, deja connues comprises."""
    nom = re.split(r"[\\/]", (fichier or "").strip())[-1][:200] or None
    with base.ecriture() as c:
        fid = c.execute("INSERT INTO fichiers_importes (fichier, source, importe_le) VALUES (?,?,?)",
                        (nom, source, base._maintenant())).lastrowid
        for i in ids_externes:
            c.execute("INSERT OR IGNORE INTO fichiers_transactions SELECT ?, id FROM transactions WHERE id_externe = ?", (fid, i))


def fichiers_importes():
    """
    Ce qui alimente les enveloppes. `fichiers` : un par import, du plus recent au plus ancien, avec
    les enveloppes servies ; `propres` = transactions qu'aucun autre fichier ne contient (celles
    qu'une suppression retire). `excel` et `saisies` : le reste, qui ne vient pas d'un fichier de courtier.
    """
    _retrouver_anciens_imports()
    fichiers = {f["id"]: dict(f, source_nom=((ADAPTATEURS.get(f["source"]) or {}).get("nom") or f["source"]).split(" (")[0],
                              enveloppes=[], nombre=0, propres=0, debut=None, fin=None)
                for f in base.lire("SELECT * FROM fichiers_importes")}
    for l in base.lire("""SELECT ft.fichier_id, c.code, c.nom, COUNT(*) AS nombre, MIN(t.date) AS debut, MAX(t.date) AS fin,
                                 SUM(NOT EXISTS (SELECT 1 FROM fichiers_transactions a
                                                 WHERE a.transaction_id = t.id AND a.fichier_id <> ft.fichier_id)) AS propres
                          FROM fichiers_transactions ft JOIN transactions t ON t.id = ft.transaction_id
                          JOIN comptes c ON c.id = t.compte_id
                          GROUP BY ft.fichier_id, c.id ORDER BY c.ordre, c.id"""):
        f = fichiers[l["fichier_id"]]
        f["enveloppes"].append({"code": l["code"], "nom": l["nom"], "nombre": l["nombre"]})
        f["nombre"] += l["nombre"]
        f["propres"] += l["propres"]
        f["debut"] = min(filter(None, (f["debut"], l["debut"])))
        f["fin"] = max(filter(None, (f["fin"], l["fin"])))
    vides = [(f["id"],) for f in fichiers.values() if not f["nombre"]]      # enveloppe supprimee entre-temps
    if vides:
        with base.ecriture() as c:
            c.executemany("DELETE FROM fichiers_importes WHERE id = ?", vides)
    return {
        "fichiers": sorted((f for f in fichiers.values() if f["nombre"]), key=lambda f: (f["importe_le"], f["id"]), reverse=True),
        "excel": base.lire("""SELECT c.code, p.date_reference AS date, COUNT(*) AS nombre FROM positions_initiales p
                              JOIN comptes c ON c.id = p.compte_id WHERE p.source = 'excel'
                              GROUP BY c.id, p.date_reference ORDER BY c.ordre, c.id"""),
        "saisies": base.lire("""SELECT c.code, COUNT(*) AS nombre FROM transactions t JOIN comptes c ON c.id = t.compte_id
                                WHERE t.source = 'saisie' GROUP BY c.id ORDER BY c.ordre, c.id"""),
    }


def supprimer_fichier(fichier_id):
    """
    Retire un fichier et les transactions que lui seul a apportees ; celles qui figurent aussi
    dans un autre fichier importe restent. Sauvegarde de la base juste avant.
    """
    fichier_id = int(fichier_id)
    if not base.lire_un("SELECT id FROM fichiers_importes WHERE id = ?", (fichier_id,)):
        raise ErreurImport("Ce fichier n'est plus dans la liste.")
    base.sauvegarde_auto("avant-suppression")
    with base.ecriture() as c:
        retirees = c.execute("""DELETE FROM transactions WHERE id IN
                                (SELECT transaction_id FROM fichiers_transactions WHERE fichier_id = ?)
                                AND id NOT IN (SELECT transaction_id FROM fichiers_transactions WHERE fichier_id <> ?)""",
                             (fichier_id, fichier_id)).rowcount
        gardees = c.execute("SELECT COUNT(*) FROM fichiers_transactions WHERE fichier_id = ?", (fichier_id,)).fetchone()[0]
        c.execute("DELETE FROM fichiers_importes WHERE id = ?", (fichier_id,))
    return {"retirees": retirees, "gardees": gardees}


def valider(analyse, source, fichier=None):
    """
    Ecrit les lignes « nouvelle ». Doublons, lignes ignorees, titres non
    rattaches et erreurs sont comptes, jamais ecrits. L'INSERT OR IGNORE
    sur id_externe garantit qu'un double clic ou un reimport ne duplique rien.
    """
    _retrouver_anciens_imports()         # avant d'ecrire : ne pas attribuer d'anciennes lignes a ce fichier
    comptes = {c["code"]: c for c in patrimoine.comptes()}
    titres = {e["cle"]: e for e in analyse["titres"]}
    ids = {}
    ajoutees, deja = 0, 0
    for r in analyse["lignes"]:
        if r["statut"] != "nouvelle":
            continue
        iid = None
        if r.get("titre"):
            e = titres[r["titre"]]
            if r["titre"] not in ids:
                ids[r["titre"]] = _instrument(e, e["choix"])
            iid = ids[r["titre"]]
        if patrimoine.ajouter_transaction(comptes[r["brut"]["compte"]]["id"], iid, r["brut"],
                                          source=source, id_externe=r["id_externe"]):
            ajoutees += 1
        else:
            deja += 1
    _journaliser(fichier, source, [r["id_externe"] for r in analyse["lignes"] if r["statut"] in ("nouvelle", "doublon")])
    rapport = dict(analyse["rapport"])
    rapport.update({"ajoutees": ajoutees, "deja_presentes": deja})
    return rapport
