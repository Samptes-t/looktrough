# -*- coding: utf-8 -*-
"""
generer_monde.py — Fabrique code/web/monde.js (formes des pays, projection Equal Earth) et
code/pays_noms.py, a partir de Natural Earth 1:110m (domaine public). Outil de fabrication :
le logiciel n'en a pas besoin pour fonctionner.

    curl -L -o ne110.geojson https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_0_countries.geojson
    python code/outils/generer_monde.py code ne110.geojson
"""
import json
import math
import os
import sys

ICI = os.path.dirname(os.path.abspath(__file__))
CODE = sys.argv[1]
d = json.load(open(sys.argv[2], encoding="utf-8"))

A1, A2, A3, A4 = 1.340264, -0.081106, 0.000893, 0.003796
M = math.sqrt(3) / 2


def equal_earth(lon, lat):
    p = math.asin(M * math.sin(math.radians(lat)))
    p2 = p * p
    p6 = p2 * p2 * p2
    x = math.radians(lon) * math.cos(p) / (M * (A1 + 3 * A2 * p2 + p6 * (7 * A3 + 9 * A4 * p2)))
    y = p * (A1 + A2 * p2 + p6 * (A3 + A4 * p2))
    return x, y


XMAX, _ = equal_earth(180, 0)
_, YMAX = equal_earth(0, 90)
L = 1000.0
ECHELLE = L / (2 * XMAX)
LAT_MIN = -58.0                       # Antarctique exclue
_, Y_BAS = equal_earth(0, LAT_MIN)
H = (YMAX * 0.92 - Y_BAS) * ECHELLE
Y_HAUT = YMAX * 0.92                  # coupe le grand Nord vide


def proj(lon, lat):
    x, y = equal_earth(lon, max(lat, LAT_MIN))
    return round((x + XMAX) * ECHELLE, 1), round((Y_HAUT - y) * ECHELLE, 1)


def anneau(coords):
    pts, prec = [], None
    for lon, lat in coords:
        p = proj(lon, lat)
        if p != prec:
            pts.append(p)
            prec = p
    if len(pts) < 3:
        return ""
    return "M" + "L".join("%g,%g" % p for p in pts) + "Z"


NOMS_COURTS = {"CN": "Chine"}
pays, noms_en = {}, {}
for f in d["features"]:
    pr = f["properties"]
    iso = pr["ISO_A2_EH"]
    if not iso or iso == "-99" or pr["ADMIN"] == "Antarctica":
        continue
    g = f["geometry"]
    polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
    chemin = "".join(anneau(r) for poly in polys for r in poly)
    if not chemin:
        continue
    if iso in pays:
        pays[iso]["d"] += chemin
    else:
        pays[iso] = {"nom": NOMS_COURTS.get(iso) or pr["NAME_FR"] or pr["ADMIN"], "d": chemin}
    for k in ("ADMIN", "NAME", "NAME_LONG", "NAME_EN", "FORMAL_EN", "NAME_SORT", "GEOUNIT", "SUBUNIT", "BRK_NAME"):
        if pr.get(k):
            noms_en[pr[k].strip().lower()] = iso

# Petits pays absents de l'echelle 1:110m : un point
POINTS = {"SG": ("Singapour", 103.82, 1.35), "HK": ("Hong Kong", 114.17, 22.32), "MT": ("Malte", 14.4, 35.9),
          "BH": ("Bahreïn", 50.55, 26.07), "MO": ("Macao", 113.55, 22.19), "BM": ("Bermudes", -64.78, 32.3),
          "KY": ("Îles Caïmans", -81.25, 19.31), "JE": ("Jersey", -2.13, 49.21), "GG": ("Guernesey", -2.58, 49.45),
          "IM": ("Île de Man", -4.55, 54.23), "GI": ("Gibraltar", -5.35, 36.14), "MC": ("Monaco", 7.42, 43.74),
          "LI": ("Liechtenstein", 9.55, 47.16), "MU": ("Maurice", 57.55, -20.25), "BS": ("Bahamas", -77.4, 25.03),
          "CW": ("Curaçao", -68.99, 12.17), "BB": ("Barbade", -59.54, 13.19)}
points = {}
for iso, (nom, lon, lat) in POINTS.items():
    if iso not in pays:
        x, y = proj(lon, lat)
        points[iso] = {"nom": nom, "x": x, "y": y}
        noms_en.setdefault(nom.lower(), iso)

ALIAS = {"united states": "US", "usa": "US", "united states of america": "US", "south korea": "KR", "korea": "KR",
         "republic of korea": "KR", "taiwan": "TW", "hong kong": "HK", "singapore": "SG", "macau": "MO", "macao": "MO",
         "malta": "MT", "bahrain": "BH", "bermuda": "BM", "cayman islands": "KY", "jersey": "JE", "guernsey": "GG",
         "isle of man": "IM", "gibraltar": "GI", "monaco": "MC", "liechtenstein": "LI", "mauritius": "MU",
         "bahamas": "BS", "curacao": "CW", "curaçao": "CW", "barbados": "BB", "czech republic": "CZ", "czechia": "CZ",
         "russia": "RU", "turkey": "TR", "türkiye": "TR", "uk": "GB", "united kingdom": "GB", "great britain": "GB",
         "netherlands": "NL", "the netherlands": "NL", "uae": "AE", "united arab emirates": "AE", "vietnam": "VN",
         "british virgin islands": "VG", "virgin islands, british": "VG", "puerto rico": "PR", "panama": "PA",
         "uruguay": "UY", "luxembourg": "LU", "ireland": "IE", "china": "CN", "macedonia": "MK", "ivory coast": "CI"}
noms_en.update(ALIAS)

noms_fr = {iso: v["nom"] for iso, v in pays.items()}
noms_fr.update({iso: v["nom"] for iso, v in points.items()})
noms_fr.update({"VG": "Îles Vierges britanniques", "PR": "Porto Rico"})

js = ("/* Carte du monde : Natural Earth 1:110m (domaine public), projection Equal Earth, Antarctique exclue.\n"
      "   Généré par un script de fabrication ; ne pas modifier à la main. Petits pays : un point. */\n"
      "'use strict';\nvar MONDE = " + json.dumps({"largeur": L, "hauteur": round(H, 1), "pays": pays, "points": points},
                                                 ensure_ascii=False, separators=(",", ":")) + ";\n")
open(os.path.join(CODE, "web", "monde.js"), "w", encoding="utf-8").write(js)

py = ('# -*- coding: utf-8 -*-\n"""\npays_noms.py — Noms des pays (Natural Earth, domaine public) : nom anglais '
      '(profils Yahoo) -> code ISO, et code ISO -> nom francais. Genere ; ne pas modifier a la main.\n"""\n\n'
      "ANGLAIS_VERS_ISO = " + json.dumps(dict(sorted(noms_en.items())), ensure_ascii=False, indent=0) + "\n\n"
      "NOMS_FR = " + json.dumps(dict(sorted(noms_fr.items())), ensure_ascii=False, indent=0) + "\n")
open(os.path.join(CODE, "pays_noms.py"), "w", encoding="utf-8").write(py)
print("monde.js %.0f Ko, %d pays, %d points, %d noms" % (len(js) / 1024, len(pays), len(points), len(noms_en)))
