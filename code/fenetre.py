# -*- coding: utf-8 -*-
"""
fenetre.py — Looktrough comme un logiciel : une fenetre a lui, une seule instance.

Le raccourci du Bureau lance `pythonw main.py --application` : aucune
console. L'interface s'ouvre dans une fenetre Microsoft Edge en mode
application (`--app`) : pas de barre d'adresse ni d'onglets, l'icone de
Looktrough dans la barre des taches. Edge est fourni avec Windows 10 et 11 :
rien a installer. A defaut, le navigateur par defaut prend le relais.

La fenetre utilise un profil Edge a part (chemins.DOSSIER_FENETRE) : son
processus ne vit que pour elle, et sa fin signale la fermeture de la
fenetre. Le serveur s'arrete alors proprement (sauvegarde de fermeture).
Filet de securite, pour le navigateur par defaut notamment : la page donne
signe de vie toutes les 15 s (/api/presence) ; sans nouvelles pendant
3 minutes, le serveur s'arrete. Les options Edge ci-dessous empechent le
ralentissement des minuteurs d'une fenetre reduite, et une mise en veille
du PC n'est pas prise pour une fermeture.

Un second double-clic ne lance pas un second serveur : il retrouve
l'instance ouverte (chemins.FICHIER_INSTANCE, verifiee par /api/identite
sur 127.0.0.1, jamais sur Internet) et lui ouvre une fenetre.
"""

import json
import os
import subprocess
import threading
import time
import urllib.request
import webbrowser

import chemins

DELAI_PRESENCE = 180     # s sans signe de vie de la page : arret
DUREE_RELAIS = 8         # s : un Edge qui rend la main plus vite a confie la fenetre a un Edge deja ouvert
# --disable-extensions : la fenetre n'affiche que la page locale de Looktrough ;
# sans cela, les extensions installees d'office par un antivirus (Norton Safe
# Web, constate le 29/10/2026) s'invitent dans le profil et demandent une
# confirmation a chaque ouverture.
OPTIONS_EDGE = ("--no-first-run", "--no-default-browser-check", "--start-maximized", "--disable-extensions",
                "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
                "--disable-backgrounding-occluded-windows",
                # Comme un logiciel, pas une page web : pas de retour arriere par un balayage du pave
                # tactile (la page glissait sur le cote), pas de zoom par pincement.
                "--overscroll-history-navigation=0", "--disable-pinch")


def edge():
    for chemin in chemins.navigateurs_fenetre():
        if os.path.isfile(chemin):
            return chemin
    return None


def ouvrir_fenetre(adresse):
    """Ouvre la fenetre de l'application ; retourne le processus Edge (None : navigateur par defaut)."""
    exe = edge()
    if not exe:
        webbrowser.open(adresse)
        return None
    return subprocess.Popen([exe, "--app=" + adresse, "--user-data-dir=" + chemins.DOSSIER_FENETRE] + list(OPTIONS_EDGE),
                            close_fds=True)


def message(texte, titre=None):
    """Boite de dialogue : le seul moyen de parler quand il n'y a pas de console."""
    titre = titre or chemins.NOM_LOGICIEL
    try:
        if chemins.MAC:
            echappe = lambda t: t.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.run(["osascript", "-e", 'display alert "%s" message "%s" as critical'
                            % (echappe(titre), echappe(texte))], timeout=600)
            return
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, texte, titre, 0x10)
    except Exception:
        pass


# --- Instance unique --------------------------------------------------------

def instance_ouverte():
    """Port d'un Looktrough deja en marche sur ce PC, ou None."""
    try:
        with open(chemins.FICHIER_INSTANCE, encoding="utf-8") as f:
            port = int(json.load(f)["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/identite" % port, timeout=2) as r:
            if json.load(r).get("logiciel") == chemins.NOM_LOGICIEL:
                return port
    except Exception:
        pass
    return None


def noter_instance(port):
    try:
        with open(chemins.FICHIER_INSTANCE, "w", encoding="utf-8") as f:
            json.dump({"port": port, "pid": os.getpid()}, f)
    except OSError:
        pass


def oublier_instance():
    try:
        with open(chemins.FICHIER_INSTANCE, encoding="utf-8") as f:
            if json.load(f).get("pid") != os.getpid():
                return                      # pas la notre
        os.remove(chemins.FICHIER_INSTANCE)
    except (OSError, ValueError):
        pass


# --- Fermeture de la fenetre -> arret du serveur --------------------------------

class Surveillance:
    def __init__(self, arreter):
        self.arreter = arreter
        self.dernier = time.time()

    def signe_de_vie(self):
        self.dernier = time.time()

    def demarrer(self, adresse):
        threading.Thread(target=self._fenetre, args=(adresse,), daemon=True).start()
        threading.Thread(target=self._presence, daemon=True).start()

    def _fenetre(self, adresse):
        processus = ouvrir_fenetre(adresse)
        if processus is None:
            return                          # navigateur par defaut : seul le filet de securite joue
        debut = time.time()
        processus.wait()
        if time.time() - debut > DUREE_RELAIS:
            self.arreter()                  # la fenetre (le dernier Edge du profil) est fermee

    def _presence(self):
        precedent = time.time()
        while True:
            time.sleep(5)
            maintenant = time.time()
            if maintenant - precedent > 30:  # le PC sort de veille : la page n'y est pour rien
                self.dernier = maintenant
            precedent = maintenant
            if maintenant - self.dernier > DELAI_PRESENCE:
                self.arreter()
                return
