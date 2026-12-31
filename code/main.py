# -*- coding: utf-8 -*-
"""
main.py — Point d'entree du logiciel Looktrough.

Deux facons de le lancer :
  - le raccourci « Looktrough » du Bureau ou du menu Demarrer (cree par
    INSTALLER_LOOKTROUGH.bat) : `pythonw main.py --application`, sans
    console, dans une fenetre a lui (voir fenetre.py) ;
  - LANCER_LOOKTROUGH.bat : console + navigateur, comme avant.
Il verifie l'environnement, puis demarre le serveur local.
"""

import os
import sys

# Permet a Python de trouver les modules du dossier `code/`, que le logiciel
# soit lance depuis le raccourci, depuis un autre dossier, ou depuis l'
# executable compile par Nuitka.
DOSSIER = os.path.dirname(os.path.abspath(__file__))
if DOSSIER not in sys.path:
    sys.path.insert(0, DOSSIER)

# L'executable compile est toujours en mode logiciel (fenetre dediee, sans console),
# sauf --sans-navigateur (tests de la version compilee).
APPLICATION = "--application" in sys.argv or ("__compiled__" in globals() and "--sans-navigateur" not in sys.argv)

# Edition (Looktrough, ou Papers pour le paper trading) : fixee AVANT le premier
# import de chemins.py, qui en tire le dossier des donnees, l'icone et le port.
# Papers n'existe pas dans la version compilee, celle qu'on donne a d'autres.
for _argument in sys.argv[1:]:
    if _argument.startswith("--edition=") and "__compiled__" not in globals():
        os.environ["LOOKTROUGH_EDITION"] = _argument.split("=", 1)[1]


def signaler(texte):
    """Erreur bloquante : boite de dialogue en mode logiciel, console sinon."""
    if APPLICATION:
        import fenetre
        fenetre.message(texte)
    else:
        print(texte)
        input("\nAppuyez sur Entree pour fermer...")
    sys.exit(1)


def verifier_python():
    if sys.version_info < (3, 8):
        signaler("ERREUR : ce logiciel demande Python 3.8 ou plus recent.\n"
                 "Version detectee : %s\n"
                 "Telechargez Python sur https://www.python.org/downloads/" % sys.version.split()[0])


def verifier_donnees():
    """Verifie le registre d'indices et cree les dossiers ecrivables."""
    import chemins
    chemins.preparer()
    if not chemins.registre_lisible():
        signaler("ERREUR : fichier introuvable -> %s\n"
                 "Le dossier 'donnees' doit rester a cote du dossier 'code'." % chemins.FICHIER_REGISTRE)


def journal():
    """Sans console (pythonw), les messages vont dans un fichier, pour diagnostic."""
    import chemins
    try:
        flux = open(chemins.FICHIER_JOURNAL, "w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = flux
    except OSError:
        pass


def main():
    verifier_python()
    verifier_donnees()

    if APPLICATION:
        journal()

    sans_navigateur = "--sans-navigateur" in sys.argv
    port = None
    for argument in sys.argv[1:]:
        if argument.startswith("--port="):
            try:
                port = int(argument.split("=", 1)[1])
            except ValueError:
                pass

    # Deja ouvert (icone ou LANCER_LOOKTROUGH.bat) : une fenetre de plus, jamais
    # un second serveur sur la meme base. Un port impose (tests) passe outre.
    import fenetre
    ouvert = None if port else fenetre.instance_ouverte()
    if ouvert:
        adresse = "http://127.0.0.1:%d/" % ouvert
        if APPLICATION:
            fenetre.ouvrir_fenetre(adresse)
        else:
            import webbrowser
            print("Looktrough est deja ouvert : %s" % adresse)
            webbrowser.open(adresse)
        return

    import serveur

    import atexit
    import base
    import signal
    try:
        base.ouvrir()
    except Exception as e:
        signaler("ERREUR : impossible d'ouvrir la base de donnees : %s" % e)
    try:
        import demo                 # edition « Looktrough(1) » : portefeuille fictif au premier lancement
        demo.preparer(print)
    except Exception as e:
        signaler("Démonstration : import du portefeuille fictif impossible : %s" % e)
    # Sauvegarde de fermeture : bouton « Quitter », Ctrl+C, fermeture de la
    # fenetre de l'application, et fermeture de la console (Windows la signale
    # par SIGBREAK, avec quelques secondes de delai).
    atexit.register(base.fermer)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, lambda *a: (base.fermer(), os._exit(0)))

    try:
        serveur.demarrer(ouvrir_navigateur=not sans_navigateur, port=port, application=APPLICATION)
    except Exception as e:
        import traceback
        traceback.print_exc()
        signaler("ERREUR AU DEMARRAGE : %s" % e)

    import maj
    maj.attendre()                      # fenetre fermee pendant une mise a jour : la finir d'abord
    base.fermer()                       # sauvegarde de fermeture AVANT que la nouvelle version ouvre la base
    try:
        maj.relancer()                  # seulement apres une mise a jour
    except OSError as e:
        signaler("La mise à jour est installée. Rouvrez Looktrough depuis son icône. (%s)" % e)


if __name__ == "__main__":
    main()
