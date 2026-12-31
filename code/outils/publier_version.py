# -*- coding: utf-8 -*-
"""
publier_version.py — Publie une nouvelle version : tous les Looktrough installes la proposent.

    1. decrire la version dans NOUVEAUTES.md, sous un titre « ## 2.2.0 » ;
    2. py -3 -X utf8 code/outils/publier_version.py 2.2.0 --message="Ce qui a change" --envoyer

Le script ecrit le numero dans code/version.py, prepare le depot public (preparer_depot_mac.py :
liste blanche, aucune donnee personnelle), pose l'etiquette « v2.2.0 » et l'envoie. GitHub lance
alors les tests, fabrique les versions Windows et Mac puis les publie (.github/workflows/version.yml).
Sans --envoyer : tout est prepare, rien ne part.

    --sans-mac   Windows seulement : les Mac installes gardent leur version, sans message d'erreur
    --notes      affiche seulement les nouveautes de la version en cours (utilise par GitHub)
"""

import os
import re
import subprocess
import sys

ICI = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(ICI)
RACINE = os.path.dirname(CODE)
FICHIER = os.path.join(CODE, "version.py")
sys.path.insert(0, CODE)
sys.path.insert(0, ICI)


def notes(version):
    """Texte de la section « ## version » de NOUVEAUTES.md, ou None."""
    with open(os.path.join(RACINE, "NOUVEAUTES.md"), encoding="utf-8") as f:
        sections = re.split(r"(?m)^## +", f.read())
    for s in sections[1:]:
        titre, _, texte = s.partition("\n")
        if titre.strip() == version:
            return texte.strip() or None
    return None


def publier(version, message, envoyer):
    import preparer_depot_mac as D
    if not re.match(r"^\d+\.\d+\.\d+$", version):
        print("ARRET : numero attendu du type 2.2.0")
        return 1
    if not notes(version):
        print("ARRET : decrivez d'abord la version dans NOUVEAUTES.md, sous « ## %s »." % version)
        return 1

    def git(*args):
        return subprocess.run(["git"] + list(args), cwd=D.DEPOT, capture_output=True, text=True, encoding="utf-8")
    etiquettes = [tuple(int(x) for x in t[1:].split(".")) for t in git("tag").stdout.split()
                  if re.match(r"^v\d+\.\d+\.\d+$", t)]
    if etiquettes and tuple(int(x) for x in version.split(".")) <= max(etiquettes):
        print("ARRET : la version %s est deja parue ; il faut un numero plus grand." % ".".join(map(str, max(etiquettes))))
        return 1
    with open(FICHIER, encoding="utf-8", newline="") as f:
        texte = f.read()
    with open(FICHIER, "w", encoding="utf-8", newline="") as f:
        f.write(re.sub(r'(?m)^VERSION = "[^"]*"', 'VERSION = "%s"' % version, texte))
    code = D.preparer(message or "Version " + version)
    if code:
        return code
    if not envoyer:
        print("Version %s prete, rien n'est parti. Relancez avec --envoyer pour publier." % version)
        return 0
    for args in (("push", "origin", "main"), ("tag", "v" + version), ("push", "origin", "v" + version)):
        r = git(*args)
        if r.returncode:
            print("ARRET a « git %s » : %s" % (" ".join(args), r.stderr.strip()))
            return 1
    print("Version %s envoyee. Suivi : https://github.com/%s/actions" % (version, __import__("version").DEPOT))
    return 0


if __name__ == "__main__":
    if "--notes" in sys.argv:
        from version import VERSION
        sys.stdout.reconfigure(encoding="utf-8")
        texte = notes(VERSION)
        if not texte:
            raise SystemExit("NOUVEAUTES.md ne decrit pas la version %s" % VERSION)
        print(texte)
        sys.exit(0)
    libres = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(libres) != 1:
        raise SystemExit(__doc__)
    messages = [a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--message=")] or ["Version " + libres[0]]
    if "--sans-mac" in sys.argv:         # lu par .github/workflows/version.yml, sur la 1re ligne du message
        titre, saut, suite = messages[0].partition("\n")
        messages[0] = titre + " [sans mac]" + saut + suite
    sys.exit(publier(libres[0], messages[0], "--envoyer" in sys.argv))
