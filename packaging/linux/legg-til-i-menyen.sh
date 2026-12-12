#!/bin/sh
# Legger CALMEPS (med ikon) inn i programmenyen for denne brukeren. Kjør fra CALMEPS-mappen.
set -e
DIR=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/256x256/apps"
cp "$DIR/_internal/calmeps/assets/calmeps.png" "$HOME/.local/share/icons/hicolor/256x256/apps/calmeps.png"
cat > "$HOME/.local/share/applications/calmeps.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=CALMEPS
Comment=MEPS til CALMET 3D.DAT og CLOUD.DAT
Exec="$DIR/CALMEPS"
Icon=calmeps
Terminal=false
Categories=Science;Education;
StartupWMClass=Tk
DESKTOP
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo "CALMEPS er lagt til i programmenyen."
