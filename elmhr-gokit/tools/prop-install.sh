#!/usr/bin/env bash
# prop-install.sh -- ELMHR field tools on the Pi go-kit: repeater ranking + coverage maps (SPLAT!)
# and HF best band (VOACAP). Safe to run again. Takes 10-20 minutes the first time (VOACAP is compiled).
# Copyright 2026 Don Chase, WQ6K -- PolyForm Noncommercial 1.0.0
BASE=${ELMHR_BASE:-https://wq6k-shack.preview.emergentagent.com/pi}
P=$HOME/elmhr/prop
say(){ printf "\n\033[1;36m[elmhr-tools]\033[0m %s\n" "$*"; }
bad(){ printf "\033[1;31m[elmhr-tools] %s\033[0m\n" "$*"; }

say "1/5 programs (SPLAT!, graphs, image tools, compiler for VOACAP)"
sudo apt-get update -qq
sudo apt-get install -y splat gnuplot-nox imagemagick wget unzip git build-essential gfortran automake autoconf libtool \
  || { bad "apt install failed. Check the internet and run this again."; exit 1; }

say "2/5 ELMHR scripts"
mkdir -p "$P/sites" "$P/paths" "$P/maps" "$P/hf"
KITP="$(cd "$(dirname "$0")" && pwd)/prop"      # the scripts ship in the kit (tools/prop); download only if missing
for f in splat-path.sh splat-site.sh splat-rptmap.sh splat-kml-fix.sh voacap-hf.py antenna-plan.py terrain-rebuild.sh; do
  if [ -f "$KITP/$f" ]; then cp "$KITP/$f" "$P/$f"
  else curl -fsSL "$BASE/prop/$f" -o "$P/$f" || { bad "could not download $f"; exit 1; }; fi
done
chmod +x "$P"/*.sh "$P"/*.py

say "3/5 VOACAP (HF predictions)"
if command -v voacapl >/dev/null && [ -d "$HOME/itshfbc" ]; then
  echo "VOACAP already installed: $(command -v voacapl)"
else
  echo "Compiling VOACAP. This takes about 10 minutes on a Pi 4 -- time for coffee."
  [ -d "$HOME/voacapl" ] || git clone -q https://github.com/jawatson/voacapl.git "$HOME/voacapl"
  ( cd "$HOME/voacapl" && autoreconf -f -i >/dev/null 2>&1; ./configure >/dev/null && make -j4 >/dev/null && sudo make install >/dev/null ) \
    || { bad "VOACAP did not compile. The repeater tools still work; send me the last lines of: cd ~/voacapl && make"; }
  command -v makeitshfbc >/dev/null && makeitshfbc >/dev/null 2>&1
fi

say "4/5 your repeater and HF target lists"
if [ ! -s "$P/sites/repeaters.txt" ] || grep -q "46.00000" "$P/sites/repeaters.txt" 2>/dev/null; then
  echo "You can copy them from a Linux ELMHR home computer, or skip and add repeaters in the go-kit menu later."
  read -rp "Home computer with your lists (Linux ELMHR station), e.g. don@mypc.local -- most people press Enter to skip: " T14
  if [ -n "$T14" ]; then
    scp "$T14:elmhr/prop/sites/repeaters.txt" "$T14:elmhr/prop/sites/hf-targets.txt" "$P/sites/" \
      && echo "Copied repeaters.txt and hf-targets.txt from the T14." \
      || bad "Copy failed. You can run this again later, or edit $P/sites/repeaters.txt by hand."
  fi
else
  echo "Keeping $P/sites/repeaters.txt ($(grep -cvE '^\s*(#|$)' "$P/sites/repeaters.txt") repeaters)"
fi
[ -s "$P/sites/repeaters.txt" ] || printf '# NAME   LAT        LON          FREQ_MHz  ANT_AGL_m\n# West longitude NEGATIVE. Lines with # are ignored.\n' > "$P/sites/repeaters.txt"

say "5/5 check"
for c in splat srtm2sdf gnuplot convert; do command -v $c >/dev/null && echo "  $c OK" || bad "  $c missing"; done
command -v voacapl >/dev/null && echo "  voacapl OK" || bad "  voacapl missing (HF best band will not work yet)"
echo "  repeaters: $(grep -cvE '^\s*(#|$)' "$P/sites/repeaters.txt")"
sudo systemctl restart elmhr-gokit 2>/dev/null
echo
echo "Done. Open the go-kit menu -> Field tools. The first run downloads terrain for the area (needs internet once);"
echo "after that the tools work without internet in the same area."
