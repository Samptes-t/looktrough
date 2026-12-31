# -*- coding: utf-8 -*-
"""
maj.py — Mises a jour du logiciel, depuis les versions publiees sur GitHub.

Rien n'est installe sans un clic. Le deroulement :
  1. verifier() demande a GitHub la derniere version publiee (toutes les 6 h au plus).
     La demande ne contient aucune donnee de l'utilisateur ;
  2. installer() telecharge le paquet, compare son empreinte SHA-256 a celle que GitHub
     publie, puis ESSAIE la nouvelle version a part, sur une base vide et jetable ;
  3. si elle repond avec le bon numero : sauvegarde de la base, l'ancien programme est
     renomme, le nouveau prend sa place, le logiciel redemarre.
Au moindre echec, la version en place reste en place.

Seul le PROGRAMME est remplace. Les donnees (base, reglages, cles) sont ailleurs
(chemins.DOSSIER_LOCAL) : ce module n'y ecrit que la sauvegarde d'avant mise a jour.

Windows : un .exe ouvert ne peut pas etre remplace, mais il peut etre renomme.
Mac : l'application (.app) est un dossier, echange de la meme facon.
"""

import glob
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile

import base
import chemins
import reseau
import securite
from version import DEPOT, VERSION

ADRESSE = "https://api.github.com/repos/%s/releases/latest" % DEPOT
PAGE = "https://github.com/%s/releases/latest" % DEPOT
PREFIXE_PAQUET = "https://github.com/%s/releases/download/" % DEPOT
PAQUET = "Looktrough-Mac.zip" if chemins.MAC else "Looktrough-Windows.zip"
CLE_CACHE = "maj:derniere"
FRAICHEUR = 6 * 3600
DELAI_ESSAI = 180                     # s : premier deballage, relu par l'antivirus

_verrou = threading.Lock()
_etat = {"etape": "repos", "erreur": None}
_relance = {"commande": None}
_travail = {"fil": None}


class ErreurMaj(Exception):
    pass


# --- Que propose GitHub ? ---------------------------------------------------------

def numero(texte):
    """« v2.1.0 » -> (2, 1, 0) ; None si ce n'est pas un numero de version."""
    m = re.match(r"^v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})$", str(texte or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def lire_version(publication):
    """Ce qui nous interesse dans la reponse de GitHub ; None si aucune version n'y figure."""
    if not isinstance(publication, dict) or publication.get("draft") or publication.get("prerelease"):
        return None
    n = numero(publication.get("tag_name"))
    if not n:
        return None
    sortie = {"version": "%d.%d.%d" % n, "notes": str(publication.get("body") or "")[:4000],
              "date": str(publication.get("published_at") or "")[:10], "paquet": None}
    for f in publication.get("assets") or []:
        empreinte = re.match(r"^sha256:([0-9a-f]{64})$", str(f.get("digest") or ""))
        adresse = str(f.get("browser_download_url") or "")
        if f.get("name") == PAQUET and empreinte and adresse.startswith(PREFIXE_PAQUET):
            sortie["paquet"] = {"adresse": adresse, "taille": int(f.get("size") or 0), "sha256": empreinte.group(1)}
    return sortie


def derniere(forcer=False):
    """Derniere version publiee (6 h en memoire). Hors ligne : la derniere reponse connue, sinon None."""
    connue = None if forcer else reseau.lire_cache(CLE_CACHE, FRAICHEUR)
    if connue is not None:
        return connue.get("version")
    try:
        publication = json.loads(reseau.telecharger(
            ADRESSE, entetes={"User-Agent": "Looktrough", "Accept": "application/vnd.github+json"},
            delai=15, tentatives=1))
        lue = lire_version(publication)
    except (reseau.ErreurReseau, ValueError) as e:
        if forcer:
            raise ErreurMaj("GitHub ne répond pas : réessayez plus tard. (%s)" % e)
        return (reseau.lire_cache_perime(CLE_CACHE)[0] or {}).get("version")
    reseau.ecrire_cache(CLE_CACHE, {"version": lue})
    return lue


def programme():
    """Fichier (Windows) ou application (Mac) a remplacer ; None pour la version en sources."""
    if not chemins.EMBARQUE:
        return None
    exe = os.path.abspath(sys.argv[0])
    if not chemins.MAC:
        return exe if os.path.isfile(exe) else (exe + ".exe" if os.path.isfile(exe + ".exe") else None)
    m = re.match(r"^(.*?\.app)/Contents/MacOS/", exe)
    return m.group(1) if m else None


def empechement():
    """Pourquoi la mise a jour ne peut pas se faire toute seule (None : elle peut)."""
    cible = programme()
    if not cible:
        return "Cette copie n'est pas la version installée : téléchargez la nouvelle version sur GitHub."
    if "/AppTranslocation/" in cible:
        return "Glissez d'abord Looktrough dans le dossier Applications, puis rouvrez-le."
    if not os.access(os.path.dirname(cible), os.W_OK):
        return "Le dossier du programme n'est pas modifiable : téléchargez la nouvelle version sur GitHub."
    return None


def etat(forcer=False):
    """Pour l'interface : version en place, version proposee, avancement."""
    d = derniere(forcer)
    plus_recente = bool(d and numero(d["version"]) > numero(VERSION))
    raison = None
    if plus_recente:
        raison = empechement() or (None if d["paquet"] else
                                   "La version %s n'est pas encore prête pour ce système." % d["version"])
    return {"version": VERSION, "disponible": plus_recente, "nouvelle": d["version"] if plus_recente else None,
            "notes": d["notes"] if plus_recente else "", "date": d["date"] if plus_recente else None,
            "installable": plus_recente and raison is None, "raison": raison, "page": PAGE,
            "etape": _etat["etape"], "erreur": _etat["erreur"]}


# --- Installation -------------------------------------------------------------------

def installer(arreter):
    """Lance la mise a jour en arriere-plan ; `arreter` ferme le serveur quand tout est en place."""
    with _verrou:
        if _etat["etape"] not in ("repos", "echec"):
            return
        _etat.update(etape="telechargement", erreur=None)
    _travail["fil"] = threading.Thread(target=_derouler, args=(arreter,), daemon=True)
    _travail["fil"].start()


def attendre():
    """
    Fenetre fermee pendant une mise a jour : on la laisse finir avant de quitter. S'arreter entre
    les deux renommages laisserait la personne sans programme.
    """
    if _travail["fil"]:
        _travail["fil"].join(DELAI_ESSAI + 120)


def _derouler(arreter):
    nouveau = None
    try:
        d = derniere(forcer=True)
        if not d or numero(d["version"]) <= numero(VERSION):
            raise ErreurMaj("Vous avez déjà la dernière version.")
        raison = empechement() or (None if d["paquet"] else "Cette version n'est pas encore prête pour ce système.")
        if raison:
            raise ErreurMaj(raison)
        cible = programme()
        octets = telecharger_paquet(d["paquet"])
        _etat["etape"] = "verification"
        nouveau = extraire(octets, cible)
        essayer(nouveau, d["version"])
        _etat["etape"] = "installation"
        base.sauvegarde_auto("avant-maj")
        remplacer(cible, nouveau)
        nouveau = None
        _relance["commande"] = (["open", "-n", cible] if chemins.MAC else [cible] + sys.argv[1:])
        _etat["etape"] = "redemarrage"
        time.sleep(1.5)                  # le temps que la page l'apprenne et se ferme
        arreter()
    except Exception as e:
        print("Mise a jour impossible : %s" % e)
        _etat.update(etape="echec", erreur=str(e) if isinstance(e, (ErreurMaj, reseau.ErreurReseau))
                     else "Mise à jour impossible (%s). La version actuelle est inchangée." % e)
        if nouveau:
            _effacer(nouveau)


def telecharger_paquet(paquet):
    octets = reseau.telecharger(paquet["adresse"], entetes={"User-Agent": "Looktrough", "Accept-Encoding": "identity"},
                                delai=60, tentatives=2, brut=True)
    if len(octets) != paquet["taille"] or hashlib.sha256(octets).hexdigest() != paquet["sha256"]:
        raise ErreurMaj("Le fichier reçu ne correspond pas à celui publié : rien n'a été installé.")
    return octets


def extraire(octets, cible):
    """Pose la nouvelle version A COTE de l'ancienne (meme disque) et rend son chemin."""
    dossier = os.path.dirname(cible)
    if not chemins.MAC:
        with securite.ouvrir_zip(octets) as z:
            exe = z.read("Looktrough/Looktrough.exe")
        if exe[:2] != b"MZ":
            raise ErreurMaj("Le paquet publié ne contient pas de programme Windows.")
        nouveau = os.path.join(dossier, "Looktrough.nouveau.exe")
        with open(nouveau, "wb") as f:
            f.write(exe)
        return nouveau
    # `ditto`, l'outil d'Apple : garde les droits, les liens et la signature
    nouveau = os.path.join(dossier, ".Looktrough-nouveau")
    _effacer(nouveau)
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as f:
        f.write(octets)
    try:
        subprocess.run(["ditto", "-x", "-k", f.name, nouveau], check=True, timeout=300)
    finally:
        os.remove(f.name)
    app = os.path.join(nouveau, "Looktrough", "Looktrough.app")
    if not os.path.isdir(app):
        raise ErreurMaj("Le paquet publié ne contient pas d'application Mac.")
    return app


def _executable(nouveau):
    if not nouveau.endswith(".app"):
        return nouveau
    macos = os.path.join(nouveau, "Contents", "MacOS")
    noms = [n for n in os.listdir(macos) if os.access(os.path.join(macos, n), os.X_OK)
            and not n.endswith((".so", ".dylib")) and os.path.isfile(os.path.join(macos, n))]
    return os.path.join(macos, "main" if "main" in noms else sorted(noms)[0])


def _environnement(**ajouts):
    """Sans les variables que Nuitka laisse au processus : elles designent l'ANCIENNE version."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("NUITKA_")}
    env.update(ajouts)
    return env


def essayer(nouveau, version):
    """Lance la nouvelle version sur une base vide et jetable : elle doit annoncer le bon numero."""
    jetable = tempfile.mkdtemp(prefix="looktrough-maj-")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    racine = "http://127.0.0.1:%d" % port
    processus = subprocess.Popen([_executable(nouveau), "--sans-navigateur", "--port=%d" % port],
                                 env=_environnement(LOOKTROUGH_DOSSIER=jetable), cwd=jetable,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        fin, lue = time.time() + DELAI_ESSAI, None
        while time.time() < fin and processus.poll() is None:
            try:
                with urllib.request.urlopen(racine + "/api/identite", timeout=2) as r:
                    lue = json.load(r).get("version")
                break
            except (OSError, ValueError):
                time.sleep(0.5)
        if lue is None:
            raise ErreurMaj("La nouvelle version n'a pas démarré pendant l'essai (antivirus ?) : "
                            "la version actuelle est gardée.")
        if lue != version:
            raise ErreurMaj("Le paquet annonce la version %s au lieu de %s : rien n'a été installé." % (lue, version))
        try:
            urllib.request.urlopen(urllib.request.Request(
                racine + "/api/quitter", data=b"{}", headers={"Content-Type": "application/json"}), timeout=10).read()
            processus.wait(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            pass
    finally:
        if processus.poll() is None:
            if chemins.MAC:
                processus.kill()
            else:                        # le programme et son enfant (deballage de Nuitka)
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(processus.pid)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1)
        shutil.rmtree(jetable, ignore_errors=True)


def _ancien(cible):
    dossier, horodatage = os.path.dirname(cible), time.strftime("%Y%m%d-%H%M%S")
    return os.path.join(dossier, (".Looktrough-ancien-%s.app" if chemins.MAC else "Looktrough.ancien-%s.exe") % horodatage)


def remplacer(cible, nouveau):
    """Echange par renommage ; si le second echoue, l'ancien programme reprend sa place."""
    ancien = _ancien(cible)
    os.rename(cible, ancien)
    for essai in range(10):              # l'antivirus peut tenir le nouveau fichier quelques secondes
        try:
            os.rename(nouveau, cible)
            return ancien
        except OSError:
            if essai == 9:
                os.rename(ancien, cible)
                raise
            time.sleep(0.5)


def relancer():
    """A appeler quand le serveur est arrete et la base fermee : ouvre la version installee."""
    commande = _relance["commande"]
    if not commande:
        return False
    options = {} if chemins.MAC else {"creationflags": 0x00000008 | 0x00000200}     # detache, groupe a part
    subprocess.Popen(commande, env=_environnement(), cwd=os.path.dirname(commande[-1] if chemins.MAC else commande[0]),
                     close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     **options)
    return True


# --- Menage ---------------------------------------------------------------------------

def _effacer(chemin):
    try:
        shutil.rmtree(chemin) if os.path.isdir(chemin) else os.remove(chemin)
    except OSError:
        pass                             # encore ouvert : la prochaine fois


def nettoyer(cible=None, ressources=None):
    """
    Efface les restes des versions precedentes : programmes renommes par remplacer(), et sous
    Windows les dossiers ou Nuitka deballe chaque version (32 Mo l'une). Un dossier dont le
    programme tourne encore (copie d'essai) ne se laisse pas effacer : il est saute en entier.
    """
    cible = cible or programme()
    if not cible:
        return []
    dossier = os.path.dirname(cible)
    faits = []
    if chemins.MAC:
        restes = glob.glob(os.path.join(dossier, ".Looktrough-ancien-*.app")) + [os.path.join(dossier, ".Looktrough-nouveau")]
    else:
        restes = glob.glob(os.path.join(dossier, "Looktrough.ancien-*.exe")) + [os.path.join(dossier, "Looktrough.nouveau.exe")]
    for reste in restes:
        if os.path.exists(reste):
            _effacer(reste)
            if not os.path.exists(reste):
                faits.append(reste)
    if chemins.MAC:
        return faits
    # realpath : Nuitka donne le chemin court de Windows (« 207A37~1 »)
    ici = os.path.realpath(ressources or chemins.RESSOURCES)
    motif = re.compile(r"^\d{8}-\d{6}$")
    if not motif.match(os.path.basename(ici)):
        return faits
    parent = os.path.dirname(ici)
    for nom in os.listdir(parent):
        chemin = os.path.join(parent, nom)
        if not motif.match(nom) or nom >= os.path.basename(ici) or not os.path.isfile(os.path.join(chemin, "Looktrough.exe")):
            continue                     # jamais autre chose qu'un ancien deballage du programme
        try:
            os.remove(os.path.join(chemin, "Looktrough.exe"))    # refuse par Windows s'il tourne
        except OSError:
            continue
        shutil.rmtree(chemin, ignore_errors=True)
        faits.append(chemin)
    return faits


def au_demarrage():
    """Menage 30 s apres l'ouverture : l'ancienne version a eu le temps de se fermer."""
    def tache():
        time.sleep(30)
        try:
            nettoyer()
        except OSError as e:
            print("Menage impossible : %s" % e)
    if chemins.EMBARQUE:
        threading.Thread(target=tache, daemon=True).start()
