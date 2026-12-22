# -*- coding: utf-8 -*-
"""
rapport.py — Transparence d'un perimetre du patrimoine (page Transparence).

    lignes du perimetre (valeurs du jour)
        -> portefeuille.construire(avec_historique=False)   profils, indice reconnu
        -> portefeuille.preparer_compositions()            compositions des ETF
        -> portefeuille.transparence()                     exposition reelle, provenance

Le rapport complet d'autrefois (simulation, risque, fondamentaux, constats) servait
au simulateur et aux onglets Synthese, Risque et Fondamentaux, retires les 25 et
28/11/2026 ; le risque du patrimoine reel est dans patrimoine.risque_patrimoine.
"""

import portefeuille as pf


def produire_transparence(saisies, devise="EUR"):
    """
    Transparence SEULE d'un perimetre du patrimoine (25/11/2026 : les vues Synthese,
    Risque et Fondamentaux sont retirees). Poids du jour = valeurs transmises ; ni
    simulation, ni historique de cours, ni risque, ni fondamentaux, ni cotation des
    sous-jacents : seulement les compositions et leur agregation. Meme forme de reponse
    que `produire` pour ce qui est affiche (lignes, transparence).
    """
    portefeuille = pf.construire(saisies, devise, "poids", avec_historique=False)
    pf.preparer_compositions(portefeuille["lignes"])
    vue = pf.transparence(portefeuille, detail_max=0)
    cles = ("date_reference", "nombre_titres", "couverture", "poids_non_detaille", "poids_hors_actions",
            "poids_direct", "poids_via_fonds", "secteurs", "part_secteurs_connue", "devises", "zones",
            "concentration", "equivalent_lignes", "poids_top10", "doublons")
    return {
        "devise": devise, "mode": "poids", "mode_portefeuille": "final", "depuis": None,
        "date_analyse": portefeuille["date_analyse"],
        "valeur_totale": sum(l["valeur"] for l in portefeuille["lignes"]),
        "lignes": [_resume_ligne(l) for l in portefeuille["lignes"]],
        "simulation": {"disponible": False},
        "comparaison_exposition": [],
        "transparence": dict({k: vue[k] for k in cles}, sous_jacents=vue["sous_jacents"][:200]),
    }


def _resume_ligne(l):
    """Version allegee d'une ligne : on retire les series de prix (trop lourdes)."""
    compo = l.get("composition") or {}
    return {
        "ticker": l["ticker"],
        "nom": l["nom"],
        "type": l["type"],
        "classe_actif": l.get("classe_actif"),
        "est_fonds": l["est_fonds"],
        "est_indice": l.get("est_indice"),
        "est_action": l.get("est_action"),
        "poids": l.get("poids"),
        "quantite": l.get("quantite"),
        "valeur": l.get("valeur"),
        "devise": l.get("devise"),
        "prix": l.get("prix"),
        "prix_converti": l.get("prix_converti"),
        "place": l.get("place"),
        "frais": l.get("frais"),
        "secteur": l.get("secteur"),
        "categorie_fonds": l.get("categorie_fonds"),
        "famille_fonds": l.get("famille_fonds"),
        "performances": l.get("performances"),
        "erreur": l.get("erreur"),
        "jours_historique": len(l.get("serie") or []),
        "reconnaissance": l.get("reconnaissance"),
        "composition": {
            "id": compo.get("id"),
            "nom": compo.get("nom"),
            "type_source": compo.get("type_source"),
            "origine": compo.get("origine"),
            "date": compo.get("date"),
            "complet": compo.get("complet"),
            "couverture": compo.get("couverture"),
            "note": compo.get("note"),
            "nombre_lignes": len(compo.get("lignes") or []),
            "apercu": (compo.get("lignes") or [])[:10],
        },
    }
