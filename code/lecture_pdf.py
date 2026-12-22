# -*- coding: utf-8 -*-
"""
lecture_pdf.py — Texte positionne d'un PDF, avec la bibliotheque standard seule.

Ce n'est pas un lecteur PDF general : il couvre ce que produisent les
generateurs de releves bancaires (verifie sur un releve Revolut le
11/11/2026) :
  * objets « N 0 obj ... endobj » en clair (pas de flux d'objets) ;
  * contenus compresses en FlateDecode (zlib) ;
  * polices Type0 « Identity-H » : le texte est une suite de numeros de
    glyphes sur 2 octets, traduits en caracteres par la table ToUnicode
    (bfchar / bfrange) de chaque police ;
  * polices simples sans table : codage WinAnsi (cp1252) ;
  * position de chaque morceau de texte par Tm (et Td).

Sortie : pour chaque page, la liste des (x, y, texte) dans l'ordre du flux.
L'origine est en bas a gauche : un y plus grand est plus haut sur la page.
Un PDF hors de ce cadre (chiffre, objets compresses, polices sans table)
donne des pages vides ou incompletes : l'appelant doit le verifier et le dire.
"""

import re
import zlib


class ErreurPdf(Exception):
    pass


def _objets(octets):
    return {int(n): o for n, o in re.findall(rb"(\d+)\s+0\s+obj(.*?)endobj", octets, re.S)}


def _flux(objet):
    m = re.search(rb"stream\r?\n(.*?)\r?\nendstream", objet, re.S)
    if not m:
        return b""
    brut = m.group(1)
    if b"/FlateDecode" in objet[:m.start()]:
        try:
            return zlib.decompress(brut)
        except zlib.error:
            try:
                return zlib.decompressobj().decompress(brut)
            except zlib.error:
                return b""
    return brut


def _table_unicode(cmap):
    table = {}
    for bloc in re.findall(rb"beginbfchar(.*?)endbfchar", cmap, re.S):
        for a, b in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", bloc):
            table[int(a, 16)] = bytes.fromhex(b.decode()).decode("utf-16-be", "replace")
    for bloc in re.findall(rb"beginbfrange(.*?)endbfrange", cmap, re.S):
        for a, b, c in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", bloc):
            debut, fin, u = int(a, 16), int(b, 16), int(c, 16)
            for k in range(debut, fin + 1):
                table[k] = chr(u + k - debut)
    return table


def _entree(objet, cle, objets):
    """Valeur d'une entree de dictionnaire : objet reference, ou dictionnaire ecrit en ligne."""
    m = re.search(rb"/" + cle + rb"\s+(\d+)\s+0\s+R", objet)
    if m:
        return objets.get(int(m.group(1)), b"")
    m = re.search(rb"/" + cle + rb"\s*<<(.*?)>>", objet, re.S)
    return m.group(1) if m else b""


def _litteral(s):
    sortie, i = bytearray(), 0
    while i < len(s):
        c = s[i]
        if c == 0x5C and i + 1 < len(s):
            n = s[i + 1]
            if 0x30 <= n <= 0x37:
                m = re.match(rb"[0-7]{1,3}", s[i + 1:i + 4])
                sortie.append(int(m.group(0), 8) & 255)
                i += 1 + len(m.group(0))
                continue
            sortie.append({0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}.get(n, n))
            i += 2
            continue
        sortie.append(c)
        i += 1
    return bytes(sortie)


_JETONS = re.compile(rb"\((?:\\.|[^\\)])*\)|<[0-9A-Fa-f\s]*>|\[|\]|/[^\s/\[\]()<>]+|[-+]?\d*\.?\d+|[A-Za-z'\"*]+",
                     re.S)
_OPERATEURS_TEXTE = {b"Tj", b"TJ", b"'", b'"'}


def pages(octets):
    """[[(x, y, texte), ...] par page]."""
    if not octets.startswith(b"%PDF"):
        raise ErreurPdf("Ce fichier n'est pas un PDF.")
    if b"/Encrypt" in octets:
        raise ErreurPdf("PDF chiffré : illisible sans son mot de passe.")
    objets = _objets(octets)
    sortie = []
    for numero in sorted(objets):
        objet = objets[numero]
        if not re.search(rb"/Type\s*/Page(?![s\w])", objet):
            continue
        ressources = _entree(objet, b"Resources", objets)
        polices = {}
        for nom, ref in re.findall(rb"/([\w.+-]+)\s+(\d+)\s+0\s+R", _entree(ressources, b"Font", objets)):
            police = objets.get(int(ref), b"")
            m = re.search(rb"/ToUnicode\s+(\d+)\s+0\s+R", police)
            table = _table_unicode(_flux(objets.get(int(m.group(1)), b""))) if m else {}
            polices[nom] = (table, b"Identity-H" in police)
        m = re.search(rb"/Contents\s*(\[.*?\]|\d+\s+0\s+R)", objet, re.S)
        refs = [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", m.group(1))] if m else []
        contenu = b"\n".join(_flux(objets.get(r, b"")) for r in refs)

        elements, police, x, y, pile = [], None, 0.0, 0.0, []
        for jeton in _JETONS.findall(contenu):
            if jeton == b"Tf" and len(pile) >= 2:
                police = pile[-2][1:]
            elif jeton == b"Tm" and len(pile) >= 6:
                x, y = float(pile[-2]), float(pile[-1])
            elif jeton in (b"Td", b"TD") and len(pile) >= 2:
                x, y = x + float(pile[-2]), y + float(pile[-1])
            elif jeton in _OPERATEURS_TEXTE:
                table, double = polices.get(police, ({}, False))
                texte = ""
                for s in pile:
                    if s[:1] == b"(":
                        brut = _litteral(s[1:-1])
                    elif s[:1] == b"<":
                        brut = bytes.fromhex(re.sub(rb"\s", b"", s[1:-1]).decode() or "")
                    else:
                        continue
                    codes = [brut[k] << 8 | brut[k + 1] for k in range(0, len(brut) - 1, 2)] if double else list(brut)
                    # Police simple sans table : codage WinAnsi (cp1252), le plus courant (0x80 = €)
                    texte += "".join(table.get(c, "" if double else bytes([c & 255]).decode("cp1252", "replace"))
                                     for c in codes)
                if texte.strip():
                    elements.append((round(x, 2), round(y, 2), texte.strip()))
            if jeton in (b"Tf", b"Tm", b"Td", b"TD", b"BT", b"ET") or jeton in _OPERATEURS_TEXTE:
                pile = []
            else:
                pile.append(jeton)
        sortie.append(elements)
    return sortie


def tableaux(pages_texte, entetes_obligatoires, ancre=r"^\d{4}-\d{2}-\d{2}$", tolerance=14.0):
    """
    Lignes des tableaux dont la ligne d'en-tete contient `entetes_obligatoires`.
    Chaque ligne commence par un texte de la premiere colonne qui correspond a
    `ancre` (une date) ; elle s'etend vers le bas jusqu'a la ligne suivante (les
    cellules peuvent porter plusieurs lignes : montant, contre-valeur, taux).
    Une cellule est rangee sous l'en-tete le plus a droite qui commence avant
    elle (`tolerance` : colonnes alignees a droite, comme les frais).
    Retour : [(numero de page, {en-tete: [textes de haut en bas]}), ...].
    """
    lignes = []
    for numero, elements in enumerate(pages_texte, start=1):
        par_y = {}
        for x, y, t in elements:
            par_y.setdefault(y, []).append((x, t))
        entetes = []
        for y, cellules in par_y.items():
            textes = {t for _x, t in cellules}
            if set(entetes_obligatoires).issubset(textes):
                entetes.append((y, sorted(cellules)))
        for y_entete, colonnes in entetes:
            y_suivant = max([y for y, _c in entetes if y < y_entete] + [-1e9])
            x_premiere = colonnes[0][0]
            # Tout texte de la premiere colonne borne une ligne (« Total », bas de page...),
            # mais seules les lignes qui commencent par l'ancre (une date) sont rendues
            premiere = sorted({(y, t) for x, y, t in elements
                               if y_suivant < y < y_entete and abs(x - x_premiere) < 1}, reverse=True)
            bornes = sorted({y for y, _t in premiere}, reverse=True)
            ancres = []
            for y, t in premiere:
                if not re.match(ancre, t):
                    break           # « Total » ou en-tete d'un autre tableau : fin de celui-ci
                ancres.append(y)
            for y0 in ancres:
                plus_bas = [y for y in bornes if y < y0]
                bas = plus_bas[0] if plus_bas else y_suivant
                ligne = {nom: [] for _x, nom in colonnes}
                for x, y, t in sorted(elements, key=lambda e: (-e[1], e[0])):
                    if not (bas < y <= y0 + 0.5):
                        continue
                    candidates = [nom for xc, nom in colonnes if xc <= x + tolerance]
                    if candidates:
                        ligne[candidates[-1]].append(t)
                lignes.append((numero, ligne))
    return lignes
