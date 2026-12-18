#!/usr/bin/env bash
# splat-kml-fix.sh — make SPLAT! KML overlays transparent & Google-Earth friendly
#  - converts every .ppm referenced by a .kml into a transparent PNG32
#  - downsizes huge images (Google Earth drops oversized textures on zoom)
#  - rewrites the .kml <href> to the absolute .png path
#  - safe to re-run: always starts from the pristine <name>.kml.orig backup
# Usage: ~/elmhr/prop/splat-kml-fix.sh [mapdir]     (default ~/elmhr/prop/maps)
#        FUZZ=10% MAXPX=4096 ~/elmhr/prop/splat-kml-fix.sh
set -euo pipefail
MAPDIR="$(realpath "${1:-$HOME/elmhr/prop/maps}")"
FUZZ="${FUZZ:-8%}"
MAXPX="${MAXPX:-4096}"
cd "$MAPDIR"
shopt -s nullglob

for kml in *.kml; do
  [[ -f "$kml.orig" ]] || cp "$kml" "$kml.orig"
  cp "$kml.orig" "$kml"
  echo "== $kml"
  grep -oP '(?<=<href>)[^<]+(?=</href>)' "$kml.orig" | sort -u | while read -r href; do
    f="${href#file://}"
    [[ "$f" = /* ]] || f="$MAPDIR/$f"
    stem="${f%.*}"
    src="$stem.ppm"; [[ -f "$src" ]] || src="$f"
    if [[ ! -f "$src" ]]; then echo "   !! missing $href"; continue; fi
    png="$stem.png"
    if [[ "$stem" == *-ck ]]; then
      convert "$src" "PNG32:$png"                       # colour key legend: keep opaque
    else
      BG=$(convert "$src" -format '%[pixel:p{0,0}]' info:)
      convert "$src" -alpha set -fuzz "$FUZZ" -transparent "$BG" \
              -resize "${MAXPX}x${MAXPX}>" "PNG32:$png"
    fi
    sed -i "s|<href>${href}</href>|<href>${png}</href>|g" "$kml"
    echo "   $href -> $png  ($(identify -format '%wx%h %[channels]' "$png"))"
  done
done
echo "Done. In Google Earth: remove old overlays from Places, Tools > Options > Cache > Delete disk cache, then File > Open the .kml (never the .ppm)."
