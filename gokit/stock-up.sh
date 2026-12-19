#!/usr/bin/env bash
# stock-up.sh -- run ON THE PI while it is on a WiFi with internet (in the shack), before a deployment.
# The Pi stocks itself for the internet-free field: clock, Winlink gateway list, terrain around home and
# the saved spots, and this month's sunspot number. No home computer needed (Windows, Mac or Linux).
# Started from the go-kit menu ("Stock up for the field") or by hand: bash ~/elmhr/stock-up.sh
# Copyright 2026 Don Chase, WQ6K -- PolyForm Noncommercial 1.0.0
P=$HOME/elmhr/prop
RANGE_KM=${RANGE_KM:-80}
say(){ printf "\n[stock-up] %s\n" "$*"; }
OK=""; NO=""; ok(){ OK="$OK${OK:+,}$1"; }; no(){ NO="$NO${NO:+,}$1"; }
mkdir -p "$P/hgt" "$P/sdf" "$P/hf" "$P/sites"

say "Checking the internet"
if ! curl -fsS -m 15 -o /dev/null https://services.swpc.noaa.gov/json/solar-cycle/predicted-solar-cycle.json; then
  echo "  NO INTERNET: connect the Pi to a WiFi with internet (e.g. at home), then try again."
  exit 1
fi
echo "  internet OK"

say "1/4 Pi clock (from internet time)"
for i in $(seq 1 30); do
  [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ] && break; sleep 1
done
if [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ]; then
  cat /proc/sys/kernel/random/boot_id > "$HOME/elmhr/.clock-ok"
  command -v fake-hwclock >/dev/null && sudo -n fake-hwclock save 2>/dev/null
  echo "  clock set from internet time: $(date '+%b %d %H:%M')"; ok clock
else
  echo "  WARNING: the clock is not internet-synced yet. Check the time on the menu (Check the Pi clock)."; no clock
fi

say "2/4 Winlink gateway list"
if curl -fs -m 90 -o /dev/null "http://localhost:8080/api/rmslist?mode=packet&force-download=true"; then
  rm -f "$HOME/elmhr/gateways-packet.json"; echo "  new gateway list saved"; ok gateways
else
  echo "  WARNING: could not download the gateway list (is Pat running? the old list is kept)"; no gateways
fi

say "3/4 terrain around home and your saved spots (${RANGE_KM} km)"
TILES=$(python3 - "$RANGE_KM" <<'EOF'
import json, math, os, re, sys
r = float(sys.argv[1]); pts = []
def grid(g):
    g = g.strip().upper()
    if not re.fullmatch(r"[A-R]{2}\d{2}([A-X]{2})?", g): return None
    lon = (ord(g[0]) - 65) * 20 - 180 + int(g[2]) * 2; lat = (ord(g[1]) - 65) * 10 - 90 + int(g[3])
    if len(g) == 6: lon += (ord(g[4]) - 65) / 12 + 1 / 24; lat += (ord(g[5]) - 65) / 24 + 1 / 48
    else: lon, lat = lon + 1, lat + 0.5
    return lat, lon
try:
    p = grid(json.load(open(os.path.expanduser("~/.config/pat/config.json"))).get("locator", ""))
    if p: pts.append(p)
except (OSError, ValueError): pass
try:
    for s in json.load(open(os.path.expanduser("~/elmhr/prop/sites/spots.json"))):
        a, b = (float(x) for x in s["where"].split(",")); pts.append((a, b))
except (OSError, ValueError, KeyError): pass
t = set()
for lat, lon in pts:
    dl, do = r / 111, r / (111 * math.cos(math.radians(lat)))
    for la in range(math.floor(lat - dl), math.floor(lat + dl) + 1):
        for lo in range(math.floor(lon - do), math.floor(lon + do) + 1):
            t.add("%s%02d%s%03d" % ("N" if la >= 0 else "S", abs(la), "E" if lo >= 0 else "W", abs(lo)))
print(" ".join(sorted(t)))
EOF
)
if [ -z "$TILES" ]; then
  echo "  WARNING: no home grid square in Pat and no saved spots, so no terrain area is known."; no terrain
else
  got=0; fail=0
  for T in $TILES; do
    [ -f "$P/hgt/$T.hgt" ] || [ -f "$P/hgt/$T.skip" ] && continue
    echo "  fetching $T"
    wget -q -O "/tmp/$T.zip" "https://step.esa.int/auxdata/dem/SRTMGL1/$T.SRTMGL1.hgt.zip"; rc=$?
    if [ $rc -eq 0 ]; then unzip -o -q "/tmp/$T.zip" -d "$P/hgt" && got=$((got+1))
    elif [ $rc -eq 8 ]; then touch "$P/hgt/$T.skip"          # ocean: no tile exists
    else fail=$((fail+1)); fi
    rm -f "/tmp/$T.zip"
  done
  [ -x "$P/terrain-rebuild.sh" ] || [ -f "$P/terrain-rebuild.sh" ] && bash "$P/terrain-rebuild.sh"
  echo "  $(echo $TILES | wc -w) tiles needed, $got downloaded now, $(ls "$P"/sdf/*.sdf 2>/dev/null | wc -l) ready"
  if [ $fail -gt 0 ]; then echo "  WARNING: $fail tile(s) did not download; try again"; no terrain
  elif ! command -v srtm2sdf >/dev/null; then
    echo "  Terrain saved for later. Field tools (repeater reach, coverage maps) are not installed, so it is not needed yet."
    echo "  To add them: bash ~/elmhr-gokit/tools/prop-install.sh   then Stock up for the field again."
  elif [ "$(ls "$P"/sdf/*.sdf 2>/dev/null | wc -l)" -eq 0 ]; then echo "  WARNING: terrain downloaded but not converted; run Stock up for the field again"; no terrain
  else ok terrain; fi
fi

say "4/4 sunspot number (for HF predictions)"
if python3 - "$P/hf/.ssn" <<'EOF'
import json, sys, time, urllib.request
tag = time.strftime("%Y-%m")
d = json.load(urllib.request.urlopen("https://services.swpc.noaa.gov/json/solar-cycle/predicted-solar-cycle.json", timeout=15))
v = next(float(r["predicted_ssn"]) for r in d if r.get("time-tag") == tag)
open(sys.argv[1], "w").write("%.0f\n" % v)
EOF
then echo "  sunspot number $(cat "$P/hf/.ssn") for $(date +%B)"; ok sunspots
else echo "  WARNING: could not get the sunspot number"; no sunspots; fi

printf '{"t": %s, "ok": "%s", "missing": "%s", "src": "pi"}\n' "$(date +%s)" "$OK" "$NO" > "$HOME/elmhr/.last-sync.json"
if [ -z "$NO" ]; then say "Done ($(date '+%b %d %H:%M')). The Pi is stocked for the field."
else say "Finished ($(date '+%b %d %H:%M')), but not done: $NO. See the warnings above."; fi
exit 0
