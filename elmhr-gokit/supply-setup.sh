#!/usr/bin/env bash
# supply-setup.sh -- ELMHR Pi: 12 V supply monitor with an INA219 sensor in the fused 12 V lead.
# Menu banner: amber at 12.0 V, red at 11.5 V (change ELMHR_12V_WARN / ELMHR_12V_LOW in ~/elmhr/gokit.env).
# Safe to run again. Copyright 2026 Don Chase, WQ6K -- PolyForm Noncommercial 1.0.0
#
# WIRING (Pi off). INA219 board -> Pi header, on TOP of the header (the PiSugar uses the underside):
#   VCC -> pin 17 (3.3 V)    GND -> pin 9 (ground)    SDA -> pin 3    SCL -> pin 5
# 12 V side, in the RED lead AFTER the fuse:   supply + -> VIN+    VIN- -> DC-DC converter + (and the radio)
#   and the 12 V negative (black) -> the INA219's GND too, so it can measure the voltage.
BASE=${ELMHR_BASE:-https://wq6k-shack.preview.emergentagent.com/pi}
E=$HOME/elmhr
say(){ printf "\n\033[1;36m[12v]\033[0m %s\n" "$*"; }
bad(){ printf "\033[1;31m[12v] %s\033[0m\n" "$*"; }
[ -f "$E/gokit.env" ] || { bad "Run pi-install.sh first (the go-kit menu)."; exit 1; }

say "1/4 I2C on"
sudo raspi-config nonint do_i2c 0
sudo apt-get install -y python3-smbus2 i2c-tools
sudo usermod -aG i2c "$(id -un)"

say "2/4 looking for the INA219"
ADDR=""
for a in 40 41 44 45; do sudo i2cdetect -y 1 | grep -q " $a" && { ADDR=0x$a; break; }; done
[ -n "$ADDR" ] || { bad "No INA219 found (0x40/41/44/45). Check the 4 wires to pins 17, 9, 3 and 5, then run again."; sudo i2cdetect -y 1; exit 1; }
echo "INA219 found at $ADDR"
if [ -f "$HOME/elmhr-gokit/gokit/battery.py" ]; then cp "$HOME/elmhr-gokit/gokit/battery.py" "$E/battery.py"
else curl -fsSL "$BASE/battery.py" -o "$E/battery.py" || { bad "download failed"; exit 1; }; fi
V=$(ELMHR_12V_ADDR=$ADDR python3 -c "import sys; sys.path.insert(0, '$E'); import battery; print(battery.read_12v())")
echo "12 V supply reads: $V V"
case "$V" in None|0.0) bad "It answers but reads $V V: is VIN- connected and the 12 V black lead on the INA219 GND?";; esac

say "3/4 settings"
sed -i '/^ELMHR_12V/d' "$E/gokit.env"
printf 'ELMHR_12V=ina219\nELMHR_12V_ADDR=%s\nELMHR_12V_WARN=12.0\nELMHR_12V_LOW=11.5\n' "$ADDR" >> "$E/gokit.env"
sudo systemctl restart elmhr-gokit elmhr-collect.timer

say "4/4 check"
sleep 4
curl -fs http://127.0.0.1:8090/status | python3 -c "import json,sys; print('  menu sees 12 V supply:', json.load(sys.stdin)['power'].get('supply_v'), 'V')"
say "DONE. The menu shows the 12 V supply, amber banner at 12.0 V, red at 11.5 V."
echo "For a lead-acid battery you may prefer: ELMHR_12V_WARN=11.9 and ELMHR_12V_LOW=11.6 in $E/gokit.env"
