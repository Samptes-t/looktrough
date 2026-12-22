# -*- coding: utf-8 -*-
"""
export_excel.py — Ecriture de classeurs .xlsx, sans dependance.

Un .xlsx est une archive ZIP de fichiers XML (format Office Open XML) :
`zipfile` suffit. Le module ecrit des feuilles simples : texte, nombres,
une ligne d'en-tete en gras, des largeurs de colonnes lisibles. Les nombres
restent des nombres (pas du texte) : on peut calculer dessus dans Excel.

`classeur_societe()` assemble l'export des fondamentaux d'une societe :
etats financiers annuels et trimestriels, ratios, segments, sources.
"""

import datetime
import io
import zipfile
from xml.sax.saxutils import escape

STYLE_NORMAL, STYLE_GRAS, STYLE_NOMBRE, STYLE_POURCENT, STYLE_DECIMAL = 0, 1, 2, 3, 4


def _colonne(i):
    lettres = ""
    i += 1
    while i:
        i, reste = divmod(i - 1, 26)
        lettres = chr(65 + reste) + lettres
    return lettres


def _nom_feuille(nom, deja):
    propre = "".join(c for c in nom if c not in '[]:*?/\\')[:31] or "Feuille"
    base, n = propre, 2
    while propre in deja:
        propre = (base[:28] + " %d" % n)
        n += 1
    return propre


def _cellule(ref, valeur, style):
    if valeur is None or valeur == "":
        return ""
    if isinstance(valeur, bool):
        valeur = "oui" if valeur else "non"
    if isinstance(valeur, (int, float)):
        return '<c r="%s" s="%d"><v>%r</v></c>' % (ref, style or STYLE_NOMBRE, float(valeur))
    return '<c r="%s" t="inlineStr" s="%d"><is><t xml:space="preserve">%s</t></is></c>' % (
        ref, style, escape(str(valeur)))


def _feuille(lignes, largeurs=None):
    """lignes : [[valeur, ...]] ; une valeur peut etre (valeur, style)."""
    rangs = []
    for i, ligne in enumerate(lignes, start=1):
        cellules = []
        for j, v in enumerate(ligne):
            style = STYLE_NORMAL
            if isinstance(v, tuple):
                v, style = v
            cellules.append(_cellule("%s%d" % (_colonne(j), i), v, style))
        rangs.append('<row r="%d">%s</row>' % (i, "".join(cellules)))
    cols = ""
    if largeurs:
        cols = "<cols>%s</cols>" % "".join('<col min="%d" max="%d" width="%d" customWidth="1"/>' % (k + 1, k + 1, w)
                                          for k, w in enumerate(largeurs))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
            'state="frozen"/></sheetView></sheetViews>%s<sheetData>%s</sheetData></worksheet>' % (cols, "".join(rangs)))


STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
          '<numFmts count="2"><numFmt numFmtId="164" formatCode="#,##0"/><numFmt numFmtId="165" formatCode="0.0&quot; %&quot;"/></numFmts>'
          '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
          '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
          '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
          '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
          '<cellXfs count="5">'
          '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
          '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
          '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
          '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
          '<xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
          '</cellXfs></styleSheet>')


def classeur(feuilles):
    """feuilles : [(nom, lignes, largeurs)] -> octets d'un .xlsx."""
    noms = []
    for nom, _l, _w in feuilles:
        noms.append(_nom_feuille(nom, noms))
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % (i + 1)
                             for i in range(len(feuilles))) + '</Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   '</Relationships>')
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (escape(n, {'"': "&quot;"}), i + 1, i + 1)
                             for i, n in enumerate(noms)) + '</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet%d.xml"/>' % (i + 1, i + 1)
                             for i in range(len(feuilles)))
                   + '<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>' % (len(feuilles) + 1)
                   + '</Relationships>')
        z.writestr("xl/styles.xml", STYLES)
        for i, (_n, lignes, largeurs) in enumerate(feuilles):
            z.writestr("xl/worksheets/sheet%d.xml" % (i + 1), _feuille(lignes, largeurs))
    return tampon.getvalue()


# ---------------------------------------------------------------------------
# Export des fondamentaux d'une societe
# ---------------------------------------------------------------------------

ETATS = (
    ("Compte de résultat", ["chiffre_affaires", "cout_ventes", "resultat_brut", "resultat_operationnel",
                            "amortissements", "ebitda", "resultat_net", "bpa", "actions",
                            "marge_brute", "marge_operationnelle", "marge_nette", "croissance_ca"]),
    ("Bilan", ["tresorerie", "dette", "dette_nette", "capitaux_propres", "actif_total", "passif_total", "roe"]),
    ("Flux de trésorerie", ["flux_exploitation", "capex", "fcf", "marge_fcf", "dividendes_verses", "dpa",
                            "dette_nette_ebitda", "dette_fcf"]),
)


def _style(nature):
    return {"pct": STYLE_POURCENT, "par_action": STYLE_DECIMAL, "multiple": STYLE_DECIMAL}.get(nature, STYLE_NOMBRE)


def _feuille_etat(titre, cles, bloc, etats):
    periodes = bloc["periodes"]
    lignes = [[(titre + " (" + (etats.get("devise_comptes") or "") + ")", STYLE_GRAS)] +
              [(p["libelle"] + (" (calculé)" if p.get("calcule") else ""), STYLE_GRAS) for p in periodes] +
              [("Notes", STYLE_GRAS)]]
    lignes.append(["Date de clôture"] + [p["fin"] for p in periodes])
    for cle in cles:
        info = etats["metriques"].get(cle) or {"libelle": cle, "nature": "montant"}
        valeurs = bloc["series"].get(cle) or [None] * len(periodes)
        derives = bloc["derives"].get(cle) or [False] * len(periodes)
        note = etats["definitions"].get(cle, "")
        calcules = [p["libelle"] for p, d in zip(periodes, derives) if d and info["nature"] not in ("pct", "multiple")]
        if calcules:
            note = (note + " " if note else "") + "Valeurs calculées : " + ", ".join(calcules) + "."
        unite = {"pct": " (%)", "par_action": " (par action)", "multiple": " (x)", "actions": " (nombre)"}.get(info["nature"], "")
        lignes.append([info["libelle"] + unite] + [(v, _style(info["nature"])) for v in valeurs] + [note])
    return lignes, [42] + [16] * len(periodes) + [60]


def classeur_societe(fiche, etats, ratios, segments):
    feuilles = []
    maintenant = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
    synthese = [[("Fondamentaux exportés par Looktrough", STYLE_GRAS), ""],
                ["Société", fiche.get("nom")], ["Ticker", fiche.get("ticker")],
                ["Fondamentaux lus sur", fiche.get("ticker_fondamentaux") or fiche.get("ticker")],
                ["Devise de cotation", fiche.get("devise")], ["Devise des comptes", etats.get("devise_comptes")],
                ["Source des états financiers", etats.get("source")],
                ["Profondeur", "%s exercice(s), %s trimestre(s)" % (etats["profondeur"]["annuel"], etats["profondeur"]["trimestriel"])],
                ["Exporté le", maintenant], [""], [("Définitions", STYLE_GRAS)]]
    for cle, texte in (etats.get("definitions") or {}).items():
        synthese.append([(etats["metriques"].get(cle) or {"libelle": cle})["libelle"], texte])
    if etats.get("ruptures"):
        synthese += [[""], [("Changements d'étiquette XBRL (à vérifier)", STYLE_GRAS)]]
        for r in etats["ruptures"]:
            synthese.append([r["libelle"], "%s, %s : %s -> %s" % (r["frequence"], r["periode"], r["de"], r["vers"])])
    feuilles.append(("Synthèse", synthese, [36, 110]))

    for frequence, suffixe in (("annuel", "annuel"), ("trimestriel", "trim.")):
        bloc = etats.get(frequence)
        if not bloc or not bloc.get("periodes"):
            continue
        for titre, cles in ETATS:
            if not any(v is not None for c in cles for v in (bloc["series"].get(c) or [])):
                continue   # feuille vide (ex. Yahoo : pas de compte de resultat trimestriel)
            lignes, largeurs = _feuille_etat(titre, cles, bloc, etats)
            feuilles.append(("%s %s" % (titre, suffixe), lignes, largeurs))

    if ratios:
        lignes = [[("Ratio", STYLE_GRAS), ("Valeur", STYLE_GRAS), ("Statut", STYLE_GRAS), ("Période", STYLE_GRAS),
                   ("Formule", STYLE_GRAS), ("Source", STYLE_GRAS), ("Change", STYLE_GRAS)]]
        for r in ratios.get("ratios") or []:
            lignes.append([r["libelle"], (r.get("valeur"), STYLE_DECIMAL), r.get("statut") or ("" if r.get("valeur") is not None else "n.d."),
                           r.get("periode"), r.get("formule"), r.get("source"), r.get("change")])
        feuilles.append(("Ratios", lignes, [30, 12, 8, 20, 70, 50, 50]))

    if segments and segments.get("disponible"):
        lignes = [[("Chiffre d'affaires ventilé (%s)" % (segments.get("devise") or ""), STYLE_GRAS)], [segments["source"]]]
        for axe in segments["axes"].values():
            lignes.append([""])
            lignes.append([(axe["libelle"], STYLE_GRAS)] + [(p["libelle"], STYLE_GRAS) for p in axe["periodes"]])
            for m in axe["membres"]:
                lignes.append([m["libelle"]] + [(v, STYLE_NOMBRE) for v in m["valeurs"]])
            lignes.append([("Total publié", STYLE_GRAS)] + [(v, STYLE_NOMBRE) for v in axe["total"]])
            lignes.append(["Les postes s'additionnent au total ?"] + ["oui" if ok else "non" for ok in axe["partition"]])
            if axe["sous_totaux_retires"]:
                lignes.append(["Sous-totaux retirés", ", ".join(axe["sous_totaux_retires"])])
        feuilles.append(("Segments", lignes, [44] + [16] * 5))
    return classeur(feuilles)
