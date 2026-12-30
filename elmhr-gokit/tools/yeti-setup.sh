#!/usr/bin/env bash
# yeti-setup.sh -- show a Goal Zero Yeti's battery on the go-kit menu (Yeti on the same WiFi as the Pi).
# Usage: bash yeti-setup.sh            (searches the WiFi for the Yeti)
#        bash yeti-setup.sh 192.168.1.50   (you know its address)
# Copyright 2026 Don Chase, WQ6K -- PolyForm Noncommercial 1.0.0
ENV=$HOME/elmhr/gokit.env
bad(){ printf "\033[1;31m[yeti] %s\033[0m\n" "$*"; }
IP=$1
if [ -z "$IP" ]; then
  NET=$(hostname -I | tr ' ' '\n' | grep -E '^(192\.168|10\.|172\.(1[6-9]|2[0-9]|3[01]))' | grep -v '^172\.1[78]\.' | head -1 | cut -d. -f1-3)
  [ -n "$NET" ] || { bad "The Pi is not on a WiFi network."; exit 1; }
  echo "Looking for a Yeti on $NET.x (about 20 seconds)..."
  IP=$(seq 1 254 | xargs -P 64 -I{} sh -c "curl -s -m 2 http://$NET.{}/sysinfo | grep -qi -e yeti -e model && echo $NET.{}" | head -1)
fi
[ -n "$IP" ] || { bad "No Yeti found. In the Goal Zero app, connect the Yeti to this same WiFi, then run this again."; exit 1; }
S=$(curl -s -m 4 "http://$IP/state")
echo "$S" | grep -q socPercent || { bad "$IP answered, but not like a Yeti: $S"; exit 1; }
echo "Found the Yeti at $IP: $(echo "$S" | python3 -c 'import json,sys;s=json.load(sys.stdin);print("%s%% charged, in %s W, out %s W"%(s.get("socPercent"),s.get("wattsIn"),s.get("wattsOut")))')"
grep -q '^YETI_IP=' "$ENV" && sed -i "s/^YETI_IP=.*/YETI_IP=$IP/" "$ENV" || printf 'YETI_IP=%s\nYETI_WARN=20\n' "$IP" >> "$ENV"
sudo systemctl restart elmhr-gokit
echo "Done. The go-kit menu now shows the Yeti; a banner appears at 20% (red at 10%)."
echo "Tip: in your router, reserve this address ($IP) for the Yeti so it never changes."
