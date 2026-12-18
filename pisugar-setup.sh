#!/usr/bin/env bash
# pisugar-setup.sh -- ELMHR Pi: PiSugar 3 Plus battery. Menu warning at 20%, safe shutdown at 10%
# (never while USB-C power is plugged in). Run once after the PiSugar is installed. Safe to run again.
# Copyright 2026 Don Chase, WQ6K -- PolyForm Noncommercial 1.0.0
KIT=$(cd "$(dirname "$0")" && pwd)
E=$HOME/elmhr; U=$(id -un)
say(){ printf "\n\033[1;36m[pisugar]\033[0m %s\n" "$*"; }
bad(){ printf "\033[1;31m[pisugar] %s\033[0m\n" "$*"; }
[ -f "$E/gokit.env" ] || { bad "Run pi-install.sh first (the go-kit menu)."; exit 1; }

say "1/5 turning on I2C (the PiSugar talks over it)"
sudo raspi-config nonint do_i2c 0
sudo apt-get install -y python3-smbus2 i2c-tools
sudo usermod -aG i2c "$U"

say "2/5 looking for the PiSugar"
if sudo i2cdetect -y 1 | grep -q ' 57'; then
  echo "PiSugar found (address 0x57)."
else
  bad "No PiSugar at 0x57. Check it is seated on the pins and its switch is ON, then run this again."
  exit 1
fi
cp "$KIT/gokit/battery.py" "$E/battery.py"
R=$(ELMHR_HAT=pisugar3 python3 -c "import sys; sys.path.insert(0, '$E'); import battery; print(battery.read_state())")
echo "Reading: $R"
case "$R" in *"'percent': None"*) bad "The PiSugar did not answer a reading. Reboot and run this again."; exit 1 ;; esac

say "3/5 settings (in $E/gokit.env)"
sed -i 's/^ELMHR_HAT=.*/ELMHR_HAT=pisugar3/' "$E/gokit.env"
grep -q '^ELMHR_HAT=' "$E/gokit.env" || echo "ELMHR_HAT=pisugar3" >> "$E/gokit.env"
grep -q '^ELMHR_WARN_PCT=' "$E/gokit.env" || echo "ELMHR_WARN_PCT=20" >> "$E/gokit.env"
grep -q '^ELMHR_SOC_CUTOFF=' "$E/gokit.env" || echo "ELMHR_SOC_CUTOFF=10" >> "$E/gokit.env"
grep -q '^ELMHR_LOW_SECONDS=' "$E/gokit.env" || echo "ELMHR_LOW_SECONDS=60" >> "$E/gokit.env"
grep '^ELMHR_' "$E/gokit.env"

say "4/5 battery guard service"
sudo tee /etc/systemd/system/elmhr-battery.service >/dev/null <<EOF
[Unit]
Description=ELMHR battery guard: safe shutdown at low battery (PiSugar)

[Service]
EnvironmentFile=$E/gokit.env
ExecStart=/usr/bin/python3 -u $E/battery.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now elmhr-battery
sudo systemctl restart elmhr-battery elmhr-gokit elmhr-collect.timer

say "4b/5 power-cut recovery: PiSugar cuts power 30 s after the Pi stops, and turns it back on when power returns"
sudo tee /etc/systemd/system/elmhr-pisugar-off.service >/dev/null <<EOF
[Unit]
Description=ELMHR: PiSugar cuts its output 30 s after power-off (not on reboot)
DefaultDependencies=no
Before=poweroff.target halt.target

[Service]
Type=oneshot
Environment=ELMHR_HAT=pisugar3
ExecStart=/usr/bin/python3 $E/battery.py --cut 30

[Install]
WantedBy=poweroff.target halt.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable elmhr-pisugar-off >/dev/null 2>&1
echo "  After any shut down the PiSugar goes dark in 30 s. If it shut down on low battery,"
echo "  it starts again by itself when outside power comes back (else press the PiSugar button)."
if systemctl list-unit-files 2>/dev/null | grep -q '^pisugar-server'; then
  bad "Note: pisugar-server is also installed. Turn OFF its 'safe shutdown' in its web page so only one program shuts the Pi down."
fi

say "5/5 check"
sleep 4
for s in elmhr-battery elmhr-gokit; do printf "  %-16s %s\n" "$s" "$(systemctl is-active "$s")"; done
curl -fs http://127.0.0.1:8090/status | python3 -c "import json,sys; p=json.load(sys.stdin)['power']; print('  menu sees battery:', p.get('batt_pct'), '%', 'charging' if p.get('plugged') else 'on battery')"
say "DONE. The menu shows the battery, warns at 20% and the Pi shuts itself down safely at 10%."
echo "Test it: unplug USB-C power, watch the menu say 'on battery', then plug it back in."
