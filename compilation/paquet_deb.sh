#!/bin/sh
# Fabrique le paquet Debian/Ubuntu : compilation/paquet_deb.sh 1.0
set -eu
V="$1"
R="$(cd "$(dirname "$0")/.." && pwd)"
P="$R/build/deb"
rm -rf "$P"
mkdir -p "$P/DEBIAN" "$P/opt" "$P/usr/bin" "$P/usr/share/applications" "$P/usr/share/icons/hicolor/256x256/apps" \
         "$P/usr/share/mime/packages" "$P/usr/share/doc/phylactere" "$R/sortie"
cp -r "$R/dist/Phylactere" "$P/opt/phylactere"
ln -s /opt/phylactere/phylactere "$P/usr/bin/phylactere"
cp "$R/compilation/phylactere.png" "$P/usr/share/icons/hicolor/256x256/apps/phylactere.png"
cp "$R/LICENSE" "$P/usr/share/doc/phylactere/copyright"
cat > "$P/usr/share/applications/phylactere.desktop" <<F
[Desktop Entry]
Type=Application
Name=Phylactère
Comment=Numérotation des bulles de BD dans les PDF
Exec=phylactere %f
Icon=phylactere
Terminal=false
Categories=Office;Graphics;
MimeType=application/x-phylactere;
StartupWMClass=phylactere
F
cat > "$P/usr/share/mime/packages/phylactere.xml" <<F
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-phylactere">
    <comment>Projet Phylactère</comment>
    <glob pattern="*.phylactere"/>
  </mime-type>
</mime-info>
F
cat > "$P/DEBIAN/control" <<F
Package: phylactere
Version: $V
Section: text
Priority: optional
Architecture: amd64
Maintainer: Laurent Laget <Quickslator@users.noreply.github.com>
Homepage: https://github.com/Quickslator/phylactere
Installed-Size: $(du -sk "$P/opt" | cut -f1)
Depends: libc6 (>= 2.35), libegl1, libgl1, libfontconfig1, libdbus-1-3, libxkbcommon-x11-0, libxcb-cursor0, libxcb-icccm4, libxcb-keysyms1, libxcb-shape0, libxcb-xkb1, libxcb-render-util0, libxcb-image0
Description: Numérotation des bulles de BD dans les PDF
 Phylactère aide les traductrices et traducteurs de BD à numéroter les bulles
 d'un PDF, puis à préparer et à vérifier le document Word de la traduction.
F
find "$P" -type d -exec chmod 755 {} +
dpkg-deb --root-owner-group -Zxz --build "$P" "$R/sortie/Phylactere-$V-Linux-amd64.deb"
