#!/usr/bin/env bash
# splat-site.sh — one-shot SPLAT! coverage map for ANY location
#   downloads terrain -> writes .qth/.lrp -> runs SPLAT! -> fixes KML transparency
# Usage:
#   ~/elmhr/prop/splat-site.sh NAME LAT LON [ANT_AGL_m] [FREQ_MHz] [ERP_W] [RANGE_km] [RX_AGL_m]
# Example (hilltop J-pole, 2 m, 50 W ERP, 60 km):
#   ~/elmhr/prop/splat-site.sh WQ6K-jpole-2m 46.709415 -122.887451 10 146.52 50 60
# LAT/LON = normal decimal degrees, West longitude NEGATIVE (straight from Google Maps).
# High-detail mode (slower, more RAM): HD=1 ~/elmhr/prop/splat-site.sh ...
set -euo pipefail
if [[ $# -lt 3 ]]; then
  sed -n '3,9p' "$0"; exit 1
fi
NAME=$1; LAT=$2; LON=$3
AGL=${4:-10}; FREQ=${5:-146.52}; ERP=${6:-50}; RANGE=${7:-60}; RX=${8:-2}
P=$HOME/elmhr/prop
if [[ ${HD:-0} == 1 ]]; then SDF=$P/sdf-hd; S2S=srtm2sdf-hd; SPLAT=splat-hd
else                         SDF=$P/sdf;    S2S=srtm2sdf;    SPLAT=splat; fi
mkdir -p "$SDF" "$P/hgt" "$P/maps" "$P/sites"

echo "### 1/4 Terrain tiles"
read -r CLAT CLON NLAT NLON < <(python3 -c "
import math
lat,lon,r=$LAT,$LON,$RANGE
print(math.floor(lat), math.floor(lon), math.ceil(r/111)+0, math.ceil(r/(111*math.cos(math.radians(lat)))))")
for ((a=-NLAT; a<=NLAT; a++)); do for ((o=-NLON; o<=NLON; o++)); do
  la=$((CLAT+a)); lo=$((CLON+o))
  if (( la >= 0 )); then ns=N; else ns=S; fi
  if (( lo >= 0 )); then ew=E; else ew=W; fi
  T=$(printf "%s%02d%s%03d" $ns ${la#-} $ew ${lo#-})
  if [[ -f $P/hgt/$T.hgt || -f $P/hgt/$T.skip ]]; then continue; fi
  echo "   fetching $T"
  wget -q -O "/tmp/$T.zip" "https://step.esa.int/auxdata/dem/SRTMGL1/$T.SRTMGL1.hgt.zip"; rc=$?
  if (( rc == 0 )); then
    unzip -o -q "/tmp/$T.zip" -d "$P/hgt"
  elif (( rc == 8 )); then
    echo "   (no tile $T - ocean, skipped)"; touch "$P/hgt/$T.skip"
  else
    echo "   WARNING: could not download terrain $T (no internet?). Map will be flat until it downloads."
  fi; rm -f "/tmp/$T.zip"
done; done
cd "$SDF"
if [[ ${HD:-0} == 1 ]]; then
  for f in "$P"/hgt/*.hgt; do
    b=$(basename "$f" .hgt)
    if [[ ! -f .$b.done ]]; then echo "   converting $b"; $S2S "$f" >/dev/null && touch ".$b.done"; fi
  done
else bash "$(dirname "$(readlink -f "$0")")/terrain-rebuild.sh"; fi

echo "### 2/4 Site files ($NAME)"
WLON=$(python3 -c "l=$LON; print(f'{(-l if l<0 else 360-l):.6f}')")   # SPLAT wants degrees WEST
printf "%s\n%s\n%s\n%sm\n" "$NAME" "$LAT" "$WLON" "$AGL" > "$P/sites/$NAME.qth"
printf "15.000\n0.005\n301.000\n%s\n5\n1\n0.50\n0.90\n%s\n" "$FREQ" "$ERP" > "$P/sites/$NAME.lrp"
echo "   $LAT N, $WLON W, ant ${AGL} m AGL, ${FREQ} MHz, ${ERP} W ERP, ${RANGE} km, rx ${RX} m"

echo "### 3/4 Running $SPLAT (can take a few minutes)"
cd "$P/maps"
$SPLAT -d "$SDF" -t "$P/sites/$NAME.qth" -L "$RX" -R "$RANGE" -metric -ngs -kml ${DBM:+-dbm} -o "$NAME.ppm"

echo "### 4/4 Transparency fix"
rm -f "$P/maps/$NAME.kml.orig"          # new run => drop the stale backup
"$P/splat-kml-fix.sh" "$P/maps"
echo
echo "DONE ->  Google Earth: File > Open > $P/maps/$NAME.kml"
