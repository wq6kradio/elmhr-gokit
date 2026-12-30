#!/usr/bin/env bash
# splat-rptmap.sh [RPT] — coverage maps showing where each repeater HEARS a handheld / mobile
#   Uses ~/elmhr/prop/sites/repeaters.txt and splat-site.sh (with DBM=1 -> received-power map)
#   Output: ~/elmhr/prop/maps/<RPT>-hears-HT.kml and <RPT>-hears-MOB.kml
# Tunables: RANGE=60 (km)  HT_W=5  MOB_W=50  MOB_AGL=1.5 (m)  RPT_GAIN=6 (repeater antenna dBi)
#   HT_W / MOB_W are ERP (watts x antenna gain over a dipole)
set -euo pipefail
P=$HOME/elmhr/prop; LIST=${RPT_LIST:-$P/sites/repeaters.txt}
RANGE=${RANGE:-60}; HT_W=${HT_W:-5}; MOB_W=${MOB_W:-50}; RPT_GAIN=${RPT_GAIN:-6}
grep -q -- '${DBM:+-dbm}' "$P/splat-site.sh" || \
  sed -i 's/-metric -ngs -kml -o/-metric -ngs -kml ${DBM:+-dbm} -o/' "$P/splat-site.sh"
grep -vE '^\s*(#|$)' "$LIST" | while read -r NAME LAT LON FREQ AGL; do
  [[ -n ${1:-} && $NAME != "$1" ]] && continue
  AGL=${AGL:-30}
  for KIND in HT MOB; do
    if [[ $KIND == HT ]]; then W=$HT_W; RX=1.5; else W=$MOB_W; RX=${MOB_AGL:-1.5}; fi
    # reciprocity: map the repeater "transmitting" at the user's power x repeater antenna gain
    PWR=$(python3 -c "print(round($W*10**($RPT_GAIN/10),1))")
    echo "=================== $NAME hears a ${W} W ${KIND} (map at ${PWR} W eff., ${RANGE} km)"
    DBM=1 "$P/splat-site.sh" "$NAME-hears-$KIND" "$LAT" "$LON" "$AGL" "$FREQ" "$PWR" "$RANGE" "$RX" </dev/null
  done
done
echo
echo "Google Earth: File > Open > ~/elmhr/prop/maps/*-hears-*.kml   (legend in dBm)"
echo "Guide: >= -95 dBm full quieting | -95..-110 good | -110..-118 scratchy | < -118 unlikely"
