#!/bin/bash
# ---------------------------------------------------------------------------
# Installer Looktrough sur ce Mac (double-clic).
#   1. cherche Python 3.9 ou plus recent (sinon : page de telechargement officielle) ;
#   2. cree l'application « Looktrough » dans le dossier Applications de l'utilisateur
#      (Launchpad, Dock, Spotlight) avec le programme dedans ;
#   3. la lance.
# Relancer ce fichier met a jour le programme ; vos donnees ne sont jamais touchees
# (elles sont dans ~/Library/Application Support/Looktrough).
# ---------------------------------------------------------------------------

cd "$(dirname "$0")" || exit 1
ICI="$(pwd)"
APP="$HOME/Applications/Looktrough.app"

echo ""
echo "  =================================================="
echo "    INSTALLATION DE LOOKTROUGH"
echo "  =================================================="
echo ""

if [ ! -f "$ICI/programme/code/main.py" ]; then
    echo "  ERREUR : le dossier « programme » est introuvable a cote de ce fichier."
    echo "  Decompressez tout le zip, puis relancez ce fichier depuis le dossier obtenu."
    read -r -p "  Appuyez sur Entree pour fermer..." _
    exit 1
fi

version_ok() {
    "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1
}

trouver_python() {
    for p in /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
             /opt/homebrew/bin/python3 /usr/local/bin/python3; do
        if [ -x "$p" ] && version_ok "$p"; then echo "$p"; return 0; fi
    done
    # Python fourni par Apple : seulement si les outils de developpement sont deja la
    # (sinon, l'appeler ouvre une fenetre d'installation de plusieurs Go)
    if xcode-select -p >/dev/null 2>&1 && [ -x /usr/bin/python3 ] && version_ok /usr/bin/python3; then
        echo /usr/bin/python3; return 0
    fi
    return 1
}

PY="$(trouver_python)"
if [ -z "$PY" ]; then
    echo "  Python 3 n'est pas installe sur ce Mac (il est gratuit)."
    echo ""
    echo "  1. La page officielle va s'ouvrir : python.org > Downloads > macOS."
    echo "  2. Telechargez « macOS 64-bit universal2 installer » (le plus recent)"
    echo "     et installez-le comme une application ordinaire."
    echo "  3. Relancez ensuite ce fichier « Installer Looktrough »."
    echo ""
    open "https://www.python.org/downloads/macos/"
    read -r -p "  Appuyez sur Entree pour fermer..." _
    exit 1
fi
echo "  Python trouve : $PY ($("$PY" -c 'import sys; print(sys.version.split()[0])'))"

# Un Looktrough deja ouvert serait remplace sous ses pieds : on le ferme proprement
if [ -f "$HOME/Library/Application Support/Looktrough/instance.json" ]; then
    PORT="$("$PY" -c 'import json,os; print(json.load(open(os.path.expanduser("~/Library/Application Support/Looktrough/instance.json")))["port"])' 2>/dev/null)"
    if [ -n "$PORT" ]; then
        curl -s -m 10 -X POST -H "Content-Type: application/json" -d "{}" "http://127.0.0.1:$PORT/api/quitter" >/dev/null 2>&1
        sleep 2
    fi
fi

echo "  Creation de l'application : $APP"
mkdir -p "$HOME/Applications"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp -R "$ICI/programme/code" "$ICI/programme/donnees" "$APP/Contents/Resources/"
cp "$ICI/programme/looktrough.icns" "$APP/Contents/Resources/looktrough.icns"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key><string>Looktrough</string>
    <key>CFBundleDisplayName</key><string>Looktrough</string>
    <key>CFBundleIdentifier</key><string>fr.looktrough.application</string>
    <key>CFBundleVersion</key><string>2.0.0</string>
    <key>CFBundleShortVersionString</key><string>2.0.0</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleExecutable</key><string>Looktrough</string>
    <key>CFBundleIconFile</key><string>looktrough</string>
    <key>LSMinimumSystemVersion</key><string>10.13</string>
    <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST

# Lanceur : le Python trouve a l'installation (chemin complet : une application
# lancee depuis le Dock n'a pas le PATH du Terminal)
cat > "$APP/Contents/MacOS/Looktrough" <<LANCEUR
#!/bin/bash
RES="\$(cd "\$(dirname "\$0")/../Resources" && pwd)"
exec "$PY" "\$RES/code/main.py" --application
LANCEUR
chmod +x "$APP/Contents/MacOS/Looktrough"

# Fichiers copies depuis un zip telecharge : macOS les marque « venus d'Internet ».
# Ce sont vos fichiers, installes par vous : la marque est retiree.
xattr -dr com.apple.quarantine "$APP" 2>/dev/null
touch "$APP"

echo ""
echo "  Installe. Looktrough est dans Applications (et dans Launchpad)."
echo "  Pour l'avoir dans le Dock : une fois ouvert, clic droit sur son icone >"
echo "  Options > Garder dans le Dock."
echo ""
echo "  Ouverture de Looktrough..."
open "$APP"
sleep 2
echo "  Vous pouvez fermer cette fenetre."
