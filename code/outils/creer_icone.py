# -*- coding: utf-8 -*-
"""
creer_icone.py — Dessine les icones Windows : code/web/looktrough.ico et papers.ico.

Looktrough : meme dessin que l'icone de l'application mobile
(mobile/public/icone.svg), carre arrondi sombre, anneau et point bleus.
Papers (paper trading) : meme fond, trois barres orange montantes. Python standard uniquement :
chaque taille est calculee pixel par pixel (4 x 4 echantillons par pixel
pour lisser les bords), encodee en PNG (zlib), puis rangee dans un .ico
(format accepte par Windows depuis Vista).

    python code/outils/creer_icone.py
"""

import os
import struct
import zlib

ICI = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(os.path.dirname(ICI), "web")
SORTIE = os.path.join(WEB, "looktrough.ico")

TAILLES = (16, 24, 32, 48, 64, 128, 256)
FOND = (0x1c, 0x20, 0x27)
BLEU = (0x5a, 0xa9, 0xdd)
ORANGE = (0xf0, 0xa6, 0x4a)
BARRES = ((128, 188, 300), (226, 286, 222), (324, 384, 140))   # x debut, x fin, haut (bas : 384)
# Geometrie de l'icone mobile, sur une grille de 512
ARRONDI, ANNEAU, EPAISSEUR, POINT = 96, 150, 36, 58


def _couleur(x, y, motif="looktrough"):
    """(couleur, opacite) du point (x, y) de la grille 512, ou None hors du carre."""
    # Carre arrondi
    cx = min(max(x, ARRONDI), 512 - ARRONDI)
    cy = min(max(y, ARRONDI), 512 - ARRONDI)
    if (x - cx) ** 2 + (y - cy) ** 2 > ARRONDI ** 2:
        return None
    if motif == "papers":
        return ORANGE if any(a <= x <= b and haut <= y <= 384 for a, b, haut in BARRES) else FOND
    d = ((x - 256) ** 2 + (y - 256) ** 2) ** 0.5
    if d <= POINT or abs(d - ANNEAU) <= EPAISSEUR / 2.0:
        return BLEU
    return FOND


def _image(taille, motif="looktrough", echantillons=4):
    lignes = []
    pas = 512.0 / taille
    for py in range(taille):
        ligne = bytearray([0])                       # filtre PNG « aucun »
        for px in range(taille):
            r = g = b = n = 0
            for sy in range(echantillons):
                for sx in range(echantillons):
                    c = _couleur((px + (sx + .5) / echantillons) * pas, (py + (sy + .5) / echantillons) * pas, motif)
                    if c:
                        r += c[0]; g += c[1]; b += c[2]; n += 1
            if n:
                ligne += bytes((r // n, g // n, b // n, 255 * n // echantillons ** 2))
            else:
                ligne += b"\0\0\0\0"
        lignes.append(bytes(ligne))
    return _png(taille, b"".join(lignes))


def _png(taille, brut):
    def bloc(genre, donnees):
        return struct.pack(">I", len(donnees)) + genre + donnees + struct.pack(">I", zlib.crc32(genre + donnees) & 0xffffffff)
    entete = struct.pack(">IIBBBBB", taille, taille, 8, 6, 0, 0, 0)   # 8 bits, RGBA
    return b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", entete) + bloc(b"IDAT", zlib.compress(brut, 9)) + bloc(b"IEND", b"")


def creer(chemin=SORTIE, motif=None):
    motif = motif or ("papers" if os.path.basename(chemin).startswith("papers") else "looktrough")
    images = [(t, _image(t, motif)) for t in TAILLES]
    sortie = struct.pack("<HHH", 0, 1, len(images))
    decalage = 6 + 16 * len(images)
    for t, png in images:
        cote = 0 if t >= 256 else t                  # 0 signifie 256 dans un .ico
        sortie += struct.pack("<BBBBHHII", cote, cote, 0, 0, 1, 32, len(png), decalage)
        decalage += len(png)
    sortie += b"".join(png for _, png in images)
    with open(chemin, "wb") as f:
        f.write(sortie)
    return chemin


# Icone Mac (.icns) : en-tete « icns » + taille totale, puis des blocs (type sur
# 4 lettres, taille du bloc, PNG). ic07 = 128 px, ic08 = 256 px, ic09 = 512 px.
TYPES_ICNS = ((b"ic07", 128), (b"ic08", 256), (b"ic09", 512))


def creer_icns(chemin, motif="looktrough"):
    blocs = b"".join(genre + struct.pack(">I", 8 + len(png)) + png
                     for genre, png in ((g, _image(t, motif, echantillons=2)) for g, t in TYPES_ICNS))
    with open(chemin, "wb") as f:
        f.write(b"icns" + struct.pack(">I", 8 + len(blocs)) + blocs)
    return chemin


if __name__ == "__main__":
    print("Icone ecrite : %s" % creer())
    print("Icone ecrite : %s" % creer(os.path.join(WEB, "papers.ico")))
