# -*- coding: utf-8 -*-
"""
securite.py — Protections du serveur local et des fichiers recus.

Le serveur n'ecoute que sur 127.0.0.1 : aucun autre appareil ne le joint. Mais le
NAVIGATEUR de l'utilisateur, lui, le peut, au nom de n'importe quel site ouvert dans un
autre onglet. Deux attaques connues, fermees ici depuis le 22/12/2026 :

  * requete forgee (CSRF) : un site envoie un ordre a http://127.0.0.1:8731/api/...
    (supprimer une enveloppe, remplacer la base). Il ne lit pas la reponse, mais l'ordre
    s'executait. Parade : l'origine annoncee par le navigateur (Origin, Sec-Fetch-Site)
    doit etre le logiciel lui-meme ;
  * rebond DNS (« DNS rebinding ») : un site fait pointer son propre nom vers 127.0.0.1
    et devient « meme origine » : il pouvait LIRE tout le patrimoine. Parade : l'en-tete
    Host doit etre 127.0.0.1 ou localhost, jamais un nom de domaine.

Ces en-tetes sont poses par le navigateur : une page web ne peut pas les falsifier. Un
programme installe sur le PC n'est pas concerne (il lirait la base directement).
"""

import base64
import hashlib
import io
import os
import re
import zipfile

NOMS_LOCAUX = ("127.0.0.1", "localhost", "[::1]")
TAILLE_MAX_ZIP = 300 * 1024 * 1024        # contenu decompresse d'un classeur


def requete_permise(methode, chemin, entetes, port):
    """La requete vient-elle du logiciel (ou d'une adresse tapee par l'utilisateur) ?"""
    hotes = {"%s:%d" % (nom, port) for nom in NOMS_LOCAUX}
    if (entetes.get("Host") or "").strip().lower() not in hotes:
        return False
    origine = entetes.get("Origin")
    if origine is not None and origine.strip().lower() not in {"http://" + h for h in hotes}:
        return False
    # Page ouverte par un lien (GET d'un fichier) : permise. Donnees et ordres : jamais d'ailleurs.
    # « same-site » : autre port de localhost, donc un autre logiciel.
    sensible = methode not in ("GET", "HEAD") or "/api/" in chemin
    return not (sensible and (entetes.get("Sec-Fetch-Site") or "").lower() in ("cross-site", "same-site"))


def politique_contenu(page_html):
    """
    Content-Security-Policy : seuls les scripts du logiciel s'executent. Un texte recu d'une
    source (nom de societe, libelle d'un releve) qui contiendrait du code resterait du texte.
    Les scripts ecrits dans index.html sont autorises par leur empreinte, calculee ici.
    """
    empreintes = ["'sha256-%s'" % base64.b64encode(hashlib.sha256(s.encode("utf-8")).digest()).decode("ascii")
                  for s in re.findall(r"<script>(.*?)</script>", page_html.replace("\r\n", "\n"), re.S)]
    return ("default-src 'self'; script-src %s; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
            % " ".join(["'self'"] + empreintes))


def fichier_sous(dossier, relatif):
    """Chemin d'un fichier de `dossier`, ou None s'il en sort (« .. », « \\ », lecteur C:...)."""
    if any(c in relatif for c in "\\:\0"):
        return None
    racine = os.path.realpath(dossier)
    chemin = os.path.realpath(os.path.join(racine, relatif.replace("/", os.sep)))
    return chemin if chemin.startswith(racine + os.sep) else None


def ouvrir_zip(octets):
    """Classeur .xlsx, refuse s'il se decompresse au-dela de TAILLE_MAX_ZIP (« bombe » zip)."""
    archive = zipfile.ZipFile(io.BytesIO(octets))
    if sum(i.file_size for i in archive.infolist()) > TAILLE_MAX_ZIP:
        raise zipfile.BadZipFile("Contenu décompressé trop volumineux.")
    return archive
