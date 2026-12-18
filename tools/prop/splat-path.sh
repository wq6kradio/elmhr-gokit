#!/usr/bin/env bash
# splat-path.sh — SPLAT! point-to-point profiles: home -> each repeater
#   Reads ~/elmhr/prop/sites/repeaters.txt   (NAME LAT LON FREQ_MHz [ANT_AGL_m])
#   Writes ~/elmhr/prop/paths/<HOME>-to-<RPT>.{txt,kml} + -profile.png + -loss.png
# Usage: ~/elmhr/prop/splat-path.sh            (all repeaters)
#        ~/elmhr/prop/splat-path.sh K7CEM      (just one)
# Home site override: HOME_NAME=WQ6K HOME_LAT=46.709415 HOME_LON=-122.887451 HOME_AGL=10 ERP=50
set -euo pipefail
P=$HOME/elmhr/prop
HOME_NAME=${HOME_NAME:-WQ6K}; HOME_LAT=${HOME_LAT:-46.709415}; HOME_LON=${HOME_LON:--122.887451}
HOME_AGL=${HOME_AGL:-10}; ERP=${ERP:-50}
LIST=${RPT_LIST:-$P/sites/repeaters.txt}
mkdir -p "$P/sites" "$P/paths" "$P/hgt" "$P/sdf"
command -v gnuplot >/dev/null || { echo "Installing gnuplot (needed for profile graphs)"; sudo apt install -y gnuplot-nox; }

if [[ ! -f $LIST ]]; then
  cat > "$LIST" <<'T'
# NAME   LAT        LON          FREQ_MHz  ANT_AGL_m (optional, default 30)
# Coordinates in decimal degrees, West longitude NEGATIVE. Lines with # are ignored.
K7CEM    46.00000   -122.00000   146.000   30
W7PSE    46.00000   -122.00000   146.000   30
NT7H     46.00000   -122.00000   440.000   30
T
  echo "Created $LIST — edit it with real coordinates, then re-run."; exit 0
fi

wlon() { python3 -c "l=$1; print(f'{(-l if l<0 else 360-l):.6f}')"; }
fetch_tiles() {   # fetch SRTM tiles covering the box between two points
  read -r A1 A2 O1 O2 < <(python3 -c "
import math; a=[$1,$3]; o=[$2,$4]
print(math.floor(min(a)),math.floor(max(a)),math.floor(min(o)),math.floor(max(o)))")
  for ((la=A1; la<=A2; la++)); do for ((lo=O1; lo<=O2; lo++)); do
    if ((la>=0)); then ns=N; else ns=S; fi; if ((lo>=0)); then ew=E; else ew=W; fi
    T=$(printf "%s%02d%s%03d" $ns ${la#-} $ew ${lo#-})
    if [[ -f $P/hgt/$T.hgt || -f $P/hgt/$T.skip ]]; then continue; fi
    echo "   fetching $T"
    if wget -q </dev/null -O "/tmp/$T.zip" "https://step.esa.int/auxdata/dem/SRTMGL1/$T.SRTMGL1.hgt.zip"; then
      unzip -o -q "/tmp/$T.zip" -d "$P/hgt"; rm -f "/tmp/$T.zip"
    elif [ $? -eq 8 ]; then touch "$P/hgt/$T.skip"; rm -f "/tmp/$T.zip"
    else echo "   WARNING: could not download terrain $T (no internet?)"; rm -f "/tmp/$T.zip"; fi
  done; done
  bash "$(dirname "$(readlink -f "$0")")/terrain-rebuild.sh"
}

printf "%s\n%s\n%s\n%sm\n" "$HOME_NAME" "$HOME_LAT" "$(wlon "$HOME_LON")" "$HOME_AGL" > "$P/sites/$HOME_NAME.qth"

ROWS=$(mktemp)
grep -vE '^\s*(#|$)' "$LIST" | while read -r NAME LAT LON FREQ AGL; do
  [[ -n ${1:-} && $NAME != "$1" ]] && continue
  AGL=${AGL:-30}
  echo "=================== $HOME_NAME -> $NAME  ($FREQ MHz)"
  fetch_tiles "$HOME_LAT" "$HOME_LON" "$LAT" "$LON"
  printf "%s\n%s\n%s\n%sm\n" "$NAME" "$LAT" "$(wlon "$LON")" "$AGL" > "$P/sites/$NAME.qth"
  # Longley-Rice params for this path's frequency, vertical pol, ERP from home
  printf "15.000\n0.005\n301.000\n%s\n5\n1\n0.50\n0.90\n%s\n" "$FREQ" "$ERP" > "$P/sites/$HOME_NAME.lrp"
  cd "$P/paths"
  B="$HOME_NAME-to-$NAME"
  splat -d "$P/sdf" -t "$P/sites/$HOME_NAME.qth" -r "$P/sites/$NAME.qth" -metric -kml \
        -f "$FREQ" -H "$B-profile.png" -l "$B-loss.png" </dev/null >/dev/null
  # SPLAT names the report/kml "<tx>-to-<rx>.txt/.kml"
  echo "--- summary ($P/paths/$B.txt)"
  grep -iE "^Distance|Azimuth to|Elevation angle to|Free space path loss|Longley-Rice path loss|Mode of propagation|Field strength|Signal power level|obstruct|clear of|Fresnel" "$B.txt" | sed 's/^/   /' || true
  echo "   graphs: $B-profile.png  $B-loss.png   |  Google Earth: $B.kml"
  python3 - "$B.txt" "$NAME" "$FREQ" >> "$ROWS" <<'PY'
import re,sys
t=open(sys.argv[1],errors='ignore').read()
def f(p):
    m=re.search(p,t,re.I|re.M); return m.group(1).strip() if m else ''
km=f(r'Distance to .*?([\d.]+)\s*(?:kilometers|km)')
dbm=f(r'Signal power level at .*?:\s*(-?[\d.]+)\s*dBm')
fs=f(r'Field strength at .*?:\s*(-?[\d.]+)')
los='clear' if re.search(r'No obstructions',t,re.I) else 'blocked'
print('\t'.join([sys.argv[2],sys.argv[3],km,dbm or '-999',fs,los]))
PY
done
echo
echo "=================== RANKING from $HOME_NAME  (ERP ${ERP} W, ant ${HOME_AGL} m)"
sort -t$'\t' -k4,4gr "$ROWS" | awk -F'\t' '
BEGIN{printf "%-3s %-10s %8s %7s %8s %8s  %-8s %s\n","#","REPEATER","MHz","km","dBm","dBuV/m","PATH","VERDICT"}
{v=($4==-999)?"no data":($4>=-95)?"Full quieting":($4>=-110)?"Good":($4>=-118)?"Scratchy":"Unlikely";
 printf "%-3d %-10s %8s %7s %8s %8s  %-8s %s\n",NR,$1,$2,$3,($4==-999)?"?":$4,$5,$6,v}' \
 | tee "$P/paths/$HOME_NAME-ranking.txt"
rm -f "$ROWS"
echo "(dBm = your signal arriving at the repeater, 0 dBi rx antenna; real repeater antennas add ~3-9 dB)"
echo "Saved: $P/paths/$HOME_NAME-ranking.txt   |   graphs: xdg-open ~/elmhr/prop/paths/*-profile.png"
