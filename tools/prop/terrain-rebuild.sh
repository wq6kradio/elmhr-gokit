#!/usr/bin/env bash
# ELMHR -- turn the downloaded terrain (~/elmhr/prop/hgt/*.hgt) into SPLAT! tiles (~/elmhr/prop/sdf).
# The downloads are 1-arc-second SRTM (3601 x 3601). Plain srtm2sdf reads only 3-arc-second
# (1201 x 1201) tiles, so feeding it the big ones gave comb-shaped, wrong terrain. Each tile is
# first thinned to every 3rd point (3-arc-second, about 90 m) and then converted.
# Marker .NAME.ok3 = converted the right way. Safe to run again; only new tiles are done.
P=$HOME/elmhr/prop
mkdir -p "$P/sdf"; T=$(mktemp -d); n=0
for f in "$P"/hgt/*.hgt; do
  [ -f "$f" ] || continue
  b=$(basename "$f" .hgt)
  [ -f "$P/sdf/.$b.ok3" ] && continue
  python3 - "$f" "$T/$b.hgt" <<'EOF' || { echo "   could not read $b"; continue; }
import sys
src, dst = sys.argv[1], sys.argv[2]
d = open(src, "rb").read()
if len(d) == 3601 * 3601 * 2:          # 1 arc-second -> every 3rd row and column
    out = bytearray()
    for r in range(0, 3601, 3):
        row = d[r * 7202:(r + 1) * 7202]
        for c in range(0, 3601, 3):
            out += row[c * 2:c * 2 + 2]
    d = bytes(out)
elif len(d) != 1201 * 1201 * 2:
    sys.exit(1)
open(dst, "wb").write(d)
EOF
  ( cd "$P/sdf" && srtm2sdf "$T/$b.hgt" >/dev/null 2>&1 ) && touch "$P/sdf/.$b.ok3" && n=$((n+1)) \
    || echo "   could not convert $b"
  rm -f "$T/$b.hgt"
done
rm -rf "$T"
[ "$n" -gt 0 ] && echo "   terrain: $n tile(s) converted"
exit 0
