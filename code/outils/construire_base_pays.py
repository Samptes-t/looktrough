# -*- coding: utf-8 -*-
"""
construire_base_pays.py — Fabrique donnees/pays_societes.json, la base des pays des
societes livree avec le logiciel (outil de fabrication, a relancer de temps en temps).

Ouvre la composition de chaque indice du registre (fichiers SPDR, listes Wikipedia,
top 10 Yahoo) et rattache chaque societe a son pays avec les memes regles que
pays.py (profil Yahoo, place de cotation OpenFIGI pour les actions en euros, nom
verifie pour les certificats en dollars). Seuls les rattachements qui demandent une
recherche en ligne sont enregistres : la regle de l'indice et la devise locale n'ont
pas besoin de base.

    python code/outils/construire_base_pays.py      (environ 5 a 10 minutes)

Le resultat : {"date", "source", "sedol": {SEDOL: pays}, "ticker": {cle: pays}}.
Pays "" : cherche, introuvable (le logiciel ne le recherchera pas).
"""

import json
import os
import sys
import time

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(ICI))

import chemins      # noqa: E402
import composition  # noqa: E402
import indices      # noqa: E402
import pays         # noqa: E402


def construire():
    sedols_euro, lignes, par_sedol = [], [], {}
    for entree in indices.liste_indices():
        try:
            c = composition.composition_indice(entree["id"])
        except Exception as e:
            print("  %-20s composition indisponible : %s" % (entree["id"], e))
            continue
        print("  %-20s %5d lignes (%s)" % (entree["id"], len(c["lignes"]), c.get("origine")))
        for l in c["lignes"]:
            lignes.append(l)
            if l.get("type_source") == "ssga" and l.get("devise") == "EUR" and l.get("sedol"):
                sedols_euro.append(l["sedol"])
                par_sedol[l["sedol"]] = l
    pays.oublier_bases()
    pays._base = {"sedol": {}, "ticker": {}, "date": None}      # on part de zero...
    pays._appris = {"sedol": {}, "ticker": {}}                   # ...y compris la base apprise de ce dossier
    print("Places de cotation (OpenFIGI) : %d SEDOL en euros..." % len(set(sedols_euro)))
    restants = pays.resoudre_sedols(sedols_euro, max_requetes=10 ** 6, lignes=par_sedol)
    if restants:
        print("ATTENTION : %d SEDOL non resolus (debit OpenFIGI) : relancez plus tard." % restants)

    base = {"sedol": {}, "ticker": {}}
    for l in lignes:
        if l.get("source_indice") in pays.US_SEULEMENT:
            continue
        if l.get("type_source") != "ssga":
            iso = pays.pays_profil(l.get("ticker"))
            if l.get("ticker"):
                base["ticker"][l["ticker"]] = iso or ""
            continue
        if l.get("devise") in ("EUR", "USD") and l.get("sedol"):
            iso, _ = pays.pays_sous_jacent(l)
            if iso is not None or l.get("devise") == "USD":
                base["sedol"][l["sedol"]] = iso or ""
            else:
                connu = pays._connu("sedol", l["sedol"])
                if connu is not None:
                    base["sedol"][l["sedol"]] = connu
    pays.enregistrer_apprise()
    sortie = {
        "date": time.strftime("%Y-%m-%d"),
        "source": "Compositions du registre (SPDR, Wikipedia, Yahoo) ; pays : profil Yahoo (siege), "
                  "place de cotation principale OpenFIGI",
        "sedol": dict(sorted(base["sedol"].items())),
        "ticker": dict(sorted(base["ticker"].items())),
    }
    with open(chemins.FICHIER_PAYS_SOCIETES, "w", encoding="utf-8") as f:
        json.dump(sortie, f, ensure_ascii=False, separators=(",", ":"))
    connus = sum(1 for v in list(sortie["sedol"].values()) + list(sortie["ticker"].values()) if v)
    print("Ecrit : %s (%d SEDOL, %d tickers, %d avec un pays, %.0f Ko)" % (
        chemins.FICHIER_PAYS_SOCIETES, len(sortie["sedol"]), len(sortie["ticker"]), connus,
        os.path.getsize(chemins.FICHIER_PAYS_SOCIETES) / 1024.0))
    return 0


if __name__ == "__main__":
    sys.exit(construire())
