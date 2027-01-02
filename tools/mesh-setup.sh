#!/usr/bin/env bash
# mesh-setup.sh -- ELMHR Pi: show Meshtastic text messages on the go-kit menu, send replies, log them in ICS-214.
# Needs internet once (it downloads the Meshtastic Python package). Safe to run again.
# Copyright 2026 Don Chase, WQ6K -- PolyForm Noncommercial 1.0.0
# The Pi only ever opens the one USB port found here, so it never talks to the radio's CAT cable by mistake.
KIT=$(cd "$(dirname "$0")/.." && pwd); E=$HOME/elmhr; U=$(id -un)
say(){ printf "\n\033[1;36m[mesh]\033[0m %s\n" "$*"; }
bad(){ printf "\033[1;31m[mesh] %s\033[0m\n" "$*"; }
[ -f "$E/gokit.env" ] || { bad "Run install.sh first (the go-kit menu)."; exit 1; }

say "1/4 Meshtastic software (internet needed this once)"
sudo apt-get install -y python3-venv >/dev/null
[ -x "$E/mesh-venv/bin/python" ] || python3 -m venv "$E/mesh-venv"
"$E/mesh-venv/bin/pip" install -q --upgrade meshtastic || { bad "Could not download Meshtastic. Check the internet and run again."; exit 1; }
cp "$KIT/gokit/elmhr-mesh.py" "$E/elmhr-mesh.py"

say "2/4 find the Meshtastic radio's USB port"
read -rp "UNPLUG the Meshtastic radio's USB cable now (leave the ham radio plugged in), then press Enter. " _
BEFORE=$(ls /dev/serial/by-id/ 2>/dev/null)
read -rp "Now PLUG the Meshtastic radio in, wait 10 seconds, then press Enter. " _
sleep 2
NEW=$(comm -13 <(echo "$BEFORE" | sort) <(ls /dev/serial/by-id/ 2>/dev/null | sort) | head -1)
[ -n "$NEW" ] || { bad "No new USB port appeared. Try another USB cable (some are charge-only) and run again."; exit 1; }
MP=/dev/serial/by-id/$NEW
echo "Meshtastic radio: $MP"
cp "$KIT/gokit/elmhr_usb.py" "$E/elmhr_usb.py"
case "$(python3 "$E/elmhr_usb.py" "$MP")" in
  powered) echo "On a powered USB hub: good." ;;
  *) bad "The mesh radio is plugged straight into the Pi (or into a hub with no power supply)."
     bad "The Pi's USB ports cannot power it: the screen blinks and the keyboard, mouse and radio cable drop out."
     bad "Unplug it, plug it into a POWERED USB hub (a hub with its own power supply), then run this again."
     exit 1 ;;
esac
sed -i '/^MESH_PORT=/d' "$E/gokit.env"; echo "MESH_PORT=$MP" >> "$E/gokit.env"
sudo usermod -aG dialout "$U"

say "3/4 mesh service (starts at every power-up)"
sudo tee /etc/systemd/system/elmhr-mesh.service >/dev/null <<EOF
[Unit]
Description=ELMHR Meshtastic link for the go-kit menu (127.0.0.1:8216)

[Service]
User=$U
EnvironmentFile=-$E/gokit.env
ExecStart=$E/mesh-venv/bin/python -u $E/elmhr-mesh.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable elmhr-mesh >/dev/null 2>&1
sudo systemctl restart elmhr-mesh elmhr-gokit

say "4/4 check"
sleep 20
if curl -fs http://127.0.0.1:8216/mesh | grep -q '"connected": true'; then
  echo "Connected. The menu now has a Mesh messages section."
else
  bad "Not connected yet. Is the Meshtastic radio on? Look at: journalctl -u elmhr-mesh -n 20"
fi
