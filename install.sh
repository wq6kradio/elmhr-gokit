#!/usr/bin/env bash
# ELMHR Go-Kit installer -- Copyright 2026 Don Chase, WQ6K
# Free for non-commercial use under the PolyForm Noncommercial License 1.0.0 (see LICENSE.md).
#
# Turns a fresh Raspberry Pi (Raspberry Pi OS, 64-bit recommended) into an EmComm go-kit:
#   radio control (Hamlib) + Direwolf 1200-baud packet/APRS + Pat Winlink + ICS-214 log (Docker)
#   + big-button go-kit menu (:8090) + Go-Kit dashboard (:3000) + collectors + log limits.
# Run:   sudo apt install -y git && git clone https://github.com/WQ6Kradio/elmhr-gokit ~/elmhr-gokit && bash ~/elmhr-gokit/install.sh
# Safe to run again: it keeps your answers in ~/elmhr/gokit-setup.env and your PIN in ~/elmhr/gokit.env.
KIT=$(cd "$(dirname "$0")" && pwd)
E=$HOME/elmhr; U=$(id -un)
say(){ printf "\n\033[1;36m[elmhr-gokit]\033[0m %s\n" "$*"; }
bad(){ printf "\033[1;31m[elmhr-gokit] %s\033[0m\n" "$*"; }
[ "$(id -u)" = 0 ] && { bad "Run this as your normal user (not with sudo). It asks for sudo itself."; exit 1; }
mkdir -p "$E/cwlp"
SETUP=$E/gokit-setup.env
[ -f "$SETUP" ] && . "$SETUP"

say "1/10 a few questions (Enter keeps the value in [brackets])"
read -rp "Your callsign [${CALL:-}]: " A; CALL=$(echo "${A:-$CALL}" | tr '[:lower:]' '[:upper:]' | tr -cd 'A-Z0-9/')
[ -n "$CALL" ] || { bad "A callsign is needed."; exit 1; }
read -rp "Your grid square, 6 characters, e.g. CN86nr [${GRID:-}]: " A; GRID=${A:-$GRID}
[ -n "$GRID" ] || { bad "A grid square is needed (it sorts the gateways by distance)."; exit 1; }
read -rp "Name of this Pi on the network [${PINAME:-elmhr-pi}]: " A; PINAME=$(echo "${A:-${PINAME:-elmhr-pi}}" | tr -cd 'a-zA-Z0-9-')
echo; echo "Which radio is connected to the Pi?"
i=0; for f in "$KIT"/radios/*.env; do i=$((i+1)); R[$i]=$(basename "$f" .env); printf "  %d) %s\n" $i "$(. "$f"; echo "$NAME")"; done
DEF=1; for n in $(seq 1 $i); do [ "${R[$n]}" = "${RADIO:-}" ] && DEF=$n; done
read -rp "Pick 1-$i [$DEF]: " A; A=${A:-$DEF}
RADIO=${R[$A]}; [ -n "$RADIO" ] || { bad "Pick a number from the list."; exit 1; }
. "$KIT/radios/$RADIO.env"
echo "Radio: $NAME"
cat > "$SETUP" <<EOF
CALL=$CALL
GRID=$GRID
PINAME=$PINAME
RADIO=$RADIO
EOF
if [ ! -f "$E/gokit.env" ]; then
  echo; echo "Pick a PIN for the menu's Advanced buttons (restart services, restart the Pi). Digits only."
  read -rp "PIN [7100]: " PIN
  PIN=$(echo "${PIN:-7100}" | tr -cd '0-9'); PIN=${PIN:-7100}
else
  PIN=$(grep -o '^GOKIT_PIN=.*' "$E/gokit.env" | cut -d= -f2)
fi
read -rp "Show the menu full-screen on a screen attached to the Pi? (Y/n): " KIOSK
WLPW=""
if ! python3 -c 'import json,os,sys; sys.exit(0 if json.load(open(os.path.expanduser("~/.config/pat/config.json"))).get("secure_login_password") else 1)' 2>/dev/null; then
  echo "If the Pi remembers your Winlink password, one tap checks mail with no typing."
  read -rp "Save your Winlink password on the Pi? (y/N): " A
  if [ "$A" = y ] || [ "$A" = Y ]; then
    read -rsp "Winlink password: " WLPW
    echo
  fi
fi

say "2/10 the radio must be ON and plugged into the Pi now"
DEV=""; CARD=""
if [ -n "$SERIAL_MATCH" ]; then
  DEV=$(ls /dev/serial/by-id/ 2>/dev/null | grep -E "$SERIAL_MATCH" | head -1)
  [ -n "$DEV" ] || { bad "No USB serial port matching '$SERIAL_MATCH'. Turn the radio on, plug in the USB cable, wait 10 s and run again."; ls /dev/serial/by-id/ 2>/dev/null; exit 1; }
  DEV=/dev/serial/by-id/$DEV; echo "Radio serial port: $DEV"
fi
CARD=$(sed -n 's/^ *[0-9]* \[\([^ ]*\) *\]:.*/\1/p' /proc/asound/cards | grep -E "$AUDIO_MATCH" | head -1)
[ -n "$CARD" ] || { bad "No USB sound card matching '$AUDIO_MATCH'. Is the radio's USB cable plugged in?"; cat /proc/asound/cards; exit 1; }
echo "Radio sound card: $CARD"

say "3/10 software (Hamlib, Direwolf, Python, Chromium) - this takes a while"
sudo apt-get update -qq
sudo apt-get install -y libhamlib-utils direwolf python3 python3-smbus2 i2c-tools curl ca-certificates alsa-utils
case "$KIOSK" in n|N) ;; *) sudo apt-get install -y chromium || sudo apt-get install -y chromium-browser ;; esac
sudo usermod -aG dialout,audio,systemd-journal,video,i2c "$U" 2>/dev/null
[ "$(hostname)" = "$PINAME" ] || { sudo raspi-config nonint do_hostname "$PINAME" 2>/dev/null || sudo hostnamectl set-hostname "$PINAME"; echo "Pi name set to $PINAME (after restart)"; }

say "4/10 Pat (Winlink)"
# Pat 1.0.1 breaks Winlink forms in Chromium ("missing cookie"), so the kit installs a known-good Pat and holds it.
# When a fixed Pat is out:  ELMHR_PAT_VERSION=latest bash install.sh
PATV=${ELMHR_PAT_VERSION:-1.0.0}
HAVE=$(dpkg-query -W -f='${Version}' pat 2>/dev/null)
if [ "$PATV" = latest ] || [ "$HAVE" != "$PATV" ]; then
  ARCH=$(dpkg --print-architecture)
  if [ "$PATV" = latest ]; then
    URL=$(curl -fsSL https://api.github.com/repos/la5nta/pat/releases/latest | python3 -c "import json,sys; a=[x['browser_download_url'] for x in json.load(sys.stdin)['assets'] if x['name'].endswith('_linux_$ARCH.deb')]; print(a[0] if a else '')")
    sudo apt-mark unhold pat >/dev/null 2>&1
  else
    URL="https://github.com/la5nta/pat/releases/download/v$PATV/pat_${PATV}_linux_$ARCH.deb"
  fi
  [ -n "$URL" ] && curl -fsSL "$URL" -o /tmp/pat.deb || { bad "Could not download Pat ($PATV, $ARCH). Check the internet and run again."; exit 1; }
  sudo apt-get install -y --allow-downgrades /tmp/pat.deb
fi
[ "$PATV" = latest ] || sudo apt-mark hold pat >/dev/null
echo "Pat $(dpkg-query -W -f='${Version}' pat) installed$([ "$PATV" = latest ] || echo ' and held (forms work in every browser)')"
mkdir -p "$HOME/.config/pat"
CALL="$CALL" GRID="$GRID" WLPW="$WLPW" python3 - <<'EOF'
import json, os
p = os.path.expanduser("~/.config/pat/config.json")
c = json.load(open(p)) if os.path.exists(p) else {}
c.update(mycall=os.environ["CALL"], locator=os.environ["GRID"], http_addr="0.0.0.0:8080")
if os.environ.get("WLPW"):
    c["secure_login_password"] = os.environ["WLPW"]
c.setdefault("ax25", {})["engine"] = "agwpe"
c.setdefault("agwpe", {}).update(addr="localhost:8000", radio_port=0)
c.setdefault("connect_aliases", {}).setdefault("telnet", "telnet://{mycall}:CMSTelnet@cms.winlink.org:8772/wl2k")
json.dump(c, open(p, "w"), indent=2)
EOF
chmod 600 "$HOME/.config/pat/config.json"; unset WLPW

say "5/10 radio control + Direwolf packet modem"
if [ "$RIG_MODEL" != none ]; then
  sudo tee /etc/systemd/system/elmhr-rigctld.service >/dev/null <<EOF
[Unit]
Description=ELMHR radio control ($NAME) on 127.0.0.1:4532

[Service]
User=$U
ExecStart=/usr/bin/rigctld -m $RIG_MODEL -r $DEV -s $BAUD -t 4532 -T 127.0.0.1 ${RIG_CONF:+--set-conf=$RIG_CONF}
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
  PTTLINE="PTT RIG 2 localhost:4532"
else
  PTTLINE="PTT ${PTT//@DEV@/$DEV}"
fi
cat > "$E/direwolf.conf" <<EOF
# ELMHR Go-Kit Direwolf ($NAME) -- made by install.sh
ADEVICE plughw:CARD=$CARD,0
ARATE 48000
CHANNEL 0
MYCALL $CALL
MODEM 1200
$PTTLINE
AGWPORT 8000
KISSPORT 8001
EOF
sudo tee /etc/systemd/system/elmhr-direwolf.service >/dev/null <<EOF
[Unit]
Description=ELMHR Direwolf 1200-baud packet / APRS (AGW 8000, KISS 8001)
After=sound.target elmhr-rigctld.service

[Service]
User=$U
ExecStart=/usr/bin/direwolf -t 0 -c $E/direwolf.conf
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
# keep the desktop's sound system off the radio's sound card (Direwolf needs it alone)
mkdir -p "$HOME/.config/wireplumber/main.lua.d" "$HOME/.config/wireplumber/wireplumber.conf.d"
cat > "$HOME/.config/wireplumber/main.lua.d/51-elmhr-radio.lua" <<EOF
table.insert(alsa_monitor.rules, { matches = {{{ "device.name", "matches", "$WP_MATCH" }}},
  apply_properties = { ["device.disabled"] = true } })
EOF
cat > "$HOME/.config/wireplumber/wireplumber.conf.d/51-elmhr-radio.conf" <<EOF
monitor.alsa.rules = [ { matches = [ { device.name = "~$WP_MATCH" } ]
  actions = { update-props = { device.disabled = true } } } ]
EOF
systemctl --user restart wireplumber 2>/dev/null

say "6/10 Docker + ICS-214 activity log"
if ! command -v docker >/dev/null; then curl -fsSL https://get.docker.com | sudo sh; fi
sudo usermod -aG docker "$U"
if [ ! -f /etc/docker/daemon.json ]; then
  echo '{"log-driver": "json-file", "log-opts": {"max-size": "5m", "max-file": "2"}}' | sudo tee /etc/docker/daemon.json >/dev/null
  sudo systemctl restart docker
fi
sudo systemctl enable --now docker
ICS=$HOME/elmhr-ics214
[ -d "$ICS/.git" ] && git -C "$ICS" pull -q || git clone -q https://github.com/WQ6Kradio/elmhr-ics214 "$ICS"
if [ ! -f "$ICS/settings.env" ]; then
  cat > "$ICS/settings.env" <<EOF
# ELMHR ICS-214 settings (made by the go-kit installer; change with: ./start.sh setup)
CALLSIGN=$CALL
GRAFANA_PASSWORD=elmhr
LISTEN=0.0.0.0
ICS214_URL=http://$PINAME.local:8214
DASH_HOST=$PINAME.local
GRAFANA_PORT=3000
TIMEZONE=$(case "$(cat /etc/timezone 2>/dev/null)" in
  America/Denver|America/Boise) echo MST7MDT,M3.2.0,M11.1.0 ;; America/Phoenix) echo MST7 ;;
  America/Chicago) echo CST6CDT,M3.2.0,M11.1.0 ;; America/New_York|America/Detroit) echo EST5EDT,M3.2.0,M11.1.0 ;;
  America/Anchorage) echo AKST9AKDT,M3.2.0,M11.1.0 ;; Pacific/Honolulu) echo HST10 ;; *) echo PST8PDT,M3.2.0,M11.1.0 ;; esac)
EOF
fi
cat > "$ICS/docker-compose.override.yml" <<'EOF'
# ELMHR Go-Kit add-on (made by install.sh): the collector writes to InfluxDB (this Pi only)
# and Grafana shows the Go-Kit dashboard next to ICS-214.
services:
  influxdb:
    ports:
      - "127.0.0.1:8086:8086"
  grafana:
    environment:
      GF_SECURITY_ALLOW_EMBEDDING: "true"
      GF_AUTH_ANONYMOUS_ENABLED: "true"          # field operators open the log with no Grafana login
      GF_AUTH_ANONYMOUS_ORG_ROLE: "Editor"       # the check-in and note forms need it
    volumes:
      - ./grafana/elmhr-pi:/dashboards-pi:ro
EOF
mkdir -p "$ICS/grafana/elmhr-pi"
cp "$KIT/gokit/gokit-dash.json" "$ICS/grafana/elmhr-pi/gokit.json"
cat > "$ICS/grafana/provisioning/dashboards/elmhr-pi.yml" <<'EOF'
apiVersion: 1
providers:
  - name: ELMHR Go-Kit
    type: file
    disableDeletion: true
    allowUiUpdates: false
    updateIntervalSeconds: 30
    options:
      path: /dashboards-pi
EOF
(cd "$ICS" && sudo docker compose --env-file settings.env up -d) || bad "ICS-214 kit did not start - run again later (first start downloads about 1 GB)"

say "7/10 go-kit menu, collector and settings"
cp "$KIT"/gokit/{gokit-control.py,elmhr_collect.py,elmhr_tools.py,elmhr_ics205.py,elmhr_usb.py,battery.py,stock-up.sh} "$E/"
cp "$KIT/gokit/winlink-log.py" "$E/cwlp/winlink-log.py"
chmod +x "$E/gokit-control.py" "$E/elmhr_collect.py" "$E/cwlp/winlink-log.py"
OLDHAT=$(grep -o '^ELMHR_HAT=.*' "$E/gokit.env" 2>/dev/null | cut -d= -f2)
cp "$E/gokit.env" "$E/gokit.env.old" 2>/dev/null || : > "$E/gokit.env.old"   # keep sensor/mesh/Yeti settings added later
cat > "$E/gokit.env" <<EOF
# ELMHR go-kit menu settings (sudo systemctl restart elmhr-gokit after a change)
GOKIT_PIN=$PIN
GOKIT_MAXKM=50
GOKIT_RIG=$([ "$RIG_MODEL" = none ] && echo none || echo hamlib)
GOKIT_RIG_SVC=elmhr-rigctld
GOKIT_RIG_PORT=4532
GOKIT_DATA_MODE=$DATA_MODE
GOKIT_RADIO=${SHORT:-radio}
GOKIT_RADIO_RX=${RX_MHZ:-136-174,400-520}
# battery hat once installed (pisugar-setup.sh sets this): pisugar3, x1200 or ina219
ELMHR_HAT=$OLDHAT
ELMHR_WARN_PCT=20
ELMHR_SOC_CUTOFF=10
EOF
while IFS= read -r L; do                       # settings from weather-setup, mesh-setup, yeti-setup ... stay
  K=${L%%=*}; case "$L" in ''|'#'*|*[!A-Za-z0-9_]*=*) continue;; esac
  grep -q "^$K=" "$E/gokit.env" || echo "$L" >> "$E/gokit.env"
done < "$E/gokit.env.old"
rm -f "$E/gokit.env.old"
chmod 600 "$E/gokit.env"
cat > "$E/cwlp/influx.env" <<'EOF'
# ELMHR: the ICS-214 kit's InfluxDB (open on this Pi only)
INFLUX_URL=http://127.0.0.1:8086
INFLUX_ORG=elmhr
INFLUX_BUCKET=cwlp
INFLUX_TOKEN=elmhr-ics214-local-token
EOF
sudo tee /etc/systemd/system/elmhr-gokit.service >/dev/null <<EOF
[Unit]
Description=ELMHR go-kit menu (port 8090)
After=network.target elmhr-rigctld.service

[Service]
User=$U
EnvironmentFile=-$E/gokit.env
ExecStart=/usr/bin/python3 -u $E/gokit-control.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
sudo tee /etc/systemd/system/elmhr-collect.service >/dev/null <<EOF
[Unit]
Description=ELMHR collector: packets, power, Winlink -> InfluxDB

[Service]
Type=oneshot
User=$U
EnvironmentFile=-$E/gokit.env
ExecStart=/usr/bin/python3 $E/elmhr_collect.py
EOF
sudo tee /etc/systemd/system/elmhr-collect.timer >/dev/null <<'EOF'
[Unit]
Description=ELMHR collector every 2 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=2min

[Install]
WantedBy=timers.target
EOF

say "8/10 menu buttons that need root, and log limits"
SC=/usr/bin/systemctl; SD=/usr/sbin/shutdown; [ -x $SD ] || SD=/sbin/shutdown
# Pi clock helper: Sync to Go-Kit Pi (on the T14) sets the clock with it -- no internet in the field
sudo tee /usr/local/bin/elmhr-setclock >/dev/null <<'CLK'
#!/bin/sh
# elmhr-setclock SECONDS -- set the clock to the T14's time (UTC seconds). Only accepts a sane number.
case "$1" in ''|*[!0-9]*) echo "usage: elmhr-setclock SECONDS"; exit 2;; esac
[ "$1" -gt 1700000000 ] && [ "$1" -lt 4100000000 ] || { echo "time out of range"; exit 2; }
date -u -s "@$1" >/dev/null || exit 1
command -v fake-hwclock >/dev/null && fake-hwclock save >/dev/null 2>&1
[ -e /dev/rtc0 ] && command -v hwclock >/dev/null && hwclock -w 2>/dev/null
date
CLK
sudo chmod 755 /usr/local/bin/elmhr-setclock
# Touchscreen on/off helper (Advanced on the menu): mouse and keyboard keep working
sudo tee /usr/local/bin/elmhr-touch >/dev/null <<'TCH'
#!/bin/sh
# elmhr-touch on|off -- off makes the desktop ignore touchscreens (after a restart); on undoes it
R=/etc/udev/rules.d/90-elmhr-touch-off.rules
case "$1" in
  off) echo 'ENV{ID_INPUT_TOUCHSCREEN}=="1", ENV{LIBINPUT_IGNORE_DEVICE}="1"' > $R ;;
  on)  rm -f $R ;;
  *) echo "usage: elmhr-touch on|off"; exit 2 ;;
esac
udevadm control --reload 2>/dev/null; udevadm trigger --subsystem-match=input --action=change 2>/dev/null
exit 0
TCH
sudo chmod 755 /usr/local/bin/elmhr-touch
sudo tee /usr/local/bin/elmhr-usb >/dev/null <<'USB'
#!/usr/bin/python3
"""elmhr-usb mount | eject MOUNTPOINT -- the go-kit menu's "Copy to a USB stick" (USB sticks only, never the boot disk)"""
import json, os, pwd, subprocess, sys
def parts():
    d = json.loads(subprocess.run(["lsblk", "-J", "-p", "-o", "NAME,TRAN,TYPE,FSTYPE,MOUNTPOINTS,LABEL,SIZE"], capture_output=True, text=True).stdout or "{}")
    for disk in d.get("blockdevices", []):
        if disk.get("tran") != "usb" or disk.get("type") != "disk":
            continue
        kids = disk.get("children") or [disk]
        mps = [m for k in kids for m in (k.get("mountpoints") or []) if m]
        if any(m == "/" or m.startswith("/boot") for m in mps):
            continue
        for k in kids:
            if k.get("fstype") in ("vfat", "exfat", "ntfs", "ext4"):
                yield k
u = pwd.getpwnam(os.environ.get("SUDO_USER") or "root")
cmd = sys.argv[1] if len(sys.argv) > 1 else ""
if cmd == "mount":
    p = next(parts(), None)
    if not p:
        print(json.dumps({"error": "No USB stick found. Plug one in (FAT, exFAT, NTFS or ext4) and tap again."})); sys.exit(0)
    mp = next((m for m in (p.get("mountpoints") or []) if m), "")
    if not mp:
        mp = "/mnt/elmhr-usb"; os.makedirs(mp, exist_ok=True)
        o = ["-o", "uid=%d,gid=%d,umask=022" % (u.pw_uid, u.pw_gid)] if p["fstype"] != "ext4" else []
        r = subprocess.run(["mount"] + o + [p["name"], mp], capture_output=True, text=True)
        if r.returncode:
            print(json.dumps({"error": "Could not open the USB stick: " + r.stderr.strip()[-120:]})); sys.exit(0)
    d = os.path.join(mp, "ELMHR"); os.makedirs(d, exist_ok=True); os.chown(d, u.pw_uid, u.pw_gid)
    print(json.dumps({"mp": mp, "dir": d, "label": p.get("label") or p.get("size") or "USB stick"}))
elif cmd == "eject" and len(sys.argv) > 2 and any(sys.argv[2] in (p.get("mountpoints") or []) for p in parts()):
    subprocess.run(["sync"]); r = subprocess.run(["umount", sys.argv[2]], capture_output=True, text=True)
    print(json.dumps({"ok": r.returncode == 0, "error": r.stderr.strip()[-120:]}))
else:
    print(json.dumps({"error": "usage: elmhr-usb mount | eject MOUNTPOINT"}))
USB
sudo chmod 755 /usr/local/bin/elmhr-usb
# USB GPS (optional): gpsd finds it when plugged in; the menu shows the position and sets the clock from it
# Only u-blox GPS dongles (e.g. VK-162): gpsd's own rules would also grab CP210x radio cables like the IC-7100's
printf '# ELMHR: replaces gpsd'"'"'s rules so gpsd never opens the radio'"'"'s USB port. u-blox GPS only.\nACTION=="add", SUBSYSTEM=="tty", ATTRS{idVendor}=="1546", SYMLINK+="gps%%n", TAG+="systemd", ENV{SYSTEMD_WANTS}="gpsdctl@%%k.service"\n' | sudo tee /etc/udev/rules.d/60-gpsd.rules >/dev/null
sudo udevadm control --reload 2>/dev/null
sudo apt-get install -y gpsd gpsd-clients >/dev/null || bad "gpsd did not install (only needed for a USB GPS)"
printf '# ELMHR: USB GPS found automatically when plugged in\nSTART_DAEMON="true"\nUSBAUTO="true"\nDEVICES=""\nGPSD_OPTIONS="-n"\n' | sudo tee /etc/default/gpsd >/dev/null
sudo systemctl enable --now gpsd.socket >/dev/null 2>&1; sudo systemctl restart gpsd 2>/dev/null
for G in /dev/gps*; do [ -e "$G" ] && sudo systemctl restart "gpsdctl@$(basename "$(readlink -f "$G")").service" 2>/dev/null; done   # GPS already plugged in
sudo tee /etc/sudoers.d/elmhr-gokit >/dev/null <<EOF
# ELMHR go-kit menu: the only root actions its buttons may run
$U ALL=(root) NOPASSWD: $SC start elmhr-direwolf, $SC restart elmhr-direwolf, $SC restart elmhr-rigctld, $SC restart pat@$U, $SD -h now, $SD -r now, /usr/local/bin/elmhr-setclock, /usr/local/bin/elmhr-touch, /usr/local/bin/elmhr-usb
EOF
sudo chmod 440 /etc/sudoers.d/elmhr-gokit
sudo visudo -cf /etc/sudoers.d/elmhr-gokit >/dev/null || { bad "sudoers check failed, removed it"; sudo rm -f /etc/sudoers.d/elmhr-gokit; }
sudo mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=100M\n' | sudo tee /etc/systemd/journald.conf.d/elmhr.conf >/dev/null
sudo systemctl restart systemd-journald

# keep the system log across restarts, so a problem in the field can still be traced after a reboot
sudo mkdir -p /var/log/journal && sudo systemctl restart systemd-journald 2>/dev/null
say "9/10 start everything (and at every power-up)"
sudo systemctl daemon-reload
UNITS="elmhr-direwolf pat@$U elmhr-gokit elmhr-collect.timer"
[ "$RIG_MODEL" != none ] && UNITS="elmhr-rigctld $UNITS"
sudo systemctl enable $UNITS >/dev/null 2>&1
sudo systemctl restart $UNITS
BR=$(command -v chromium || command -v chromium-browser)
mkdir -p "$HOME/.config/autostart" "$HOME/Desktop"
# YAAC (APRS map on the Pi's own screen): Java + YAAC from its author's site, once
if [ ! -f "$HOME/YAAC/YAAC.jar" ]; then
  sudo apt-get install -y default-jre unzip >/dev/null || bad "Java did not install (the APRS map YAAC needs it)"
  if curl -fsSL https://www.ka2ddo.org/ka2ddo/YAAC.zip -o /tmp/YAAC.zip; then
    mkdir -p "$HOME/YAAC" && unzip -oq /tmp/YAAC.zip -d "$HOME/YAAC" && echo "YAAC installed in ~/YAAC"
  else bad "Could not download YAAC (APRS map). APRS still works with APRSdroid; run install.sh again later."; fi
fi
# YAAC helper: runs inside the desktop session so the menu can open/close the APRS map (YAAC) on this screen
cat > "$HOME/elmhr/yaac-helper.sh" <<'YEOF'
#!/bin/bash
# ELMHR: open/close YAAC when the go-kit menu asks (APRS button on the Pi's own screen)
F=$HOME/elmhr/.yaac-cmd
while sleep 1; do
  [ -f "$F" ] || continue
  c=$(cat "$F"); rm -f "$F"
  case "$c" in
    start) pgrep -f YAAC.jar >/dev/null || ( cd "$HOME/YAAC" && nohup java -Xmx1g -jar YAAC.jar >/tmp/yaac.log 2>&1 & ) ;;
    stop)  pkill -f YAAC.jar ;;
    edit:*) f=${c#edit:}   # a note from the menu's Notes section, opened in the Text Editor
      case "$f" in "$HOME"/elmhr/notes/*.txt)
        if command -v mousepad >/dev/null; then nohup mousepad "$f" >/dev/null 2>&1 & else nohup xdg-open "$f" >/dev/null 2>&1 & fi ;; esac ;;
  esac
done
YEOF
chmod +x "$HOME/elmhr/yaac-helper.sh"
mkdir -p "$HOME/elmhr/notes"; command -v mousepad >/dev/null || sudo apt-get install -y mousepad >/dev/null || true   # Text Editor for Notes
pkill -f yaac-helper.sh 2>/dev/null; [ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ] && { nohup bash "$HOME/elmhr/yaac-helper.sh" >/dev/null 2>&1 & }   # new helper now, else at next start
printf '[Desktop Entry]\nType=Application\nName=ELMHR YAAC helper\nExec=/bin/bash %s\nX-GNOME-Autostart-enabled=true\nNoDisplay=true\n' "$HOME/elmhr/yaac-helper.sh" > "$HOME/.config/autostart/elmhr-yaac-helper.desktop"
case "$KIOSK" in
  n|N) rm -f "$HOME/.config/autostart/elmhr-kiosk.desktop" ;;
  *) cat > "$HOME/elmhr/kiosk.sh" <<KEOF
#!/bin/bash
# ELMHR: wait until the go-kit menu answers (up to 3 min), then open it full screen - no "page not found" at boot
for i in \$(seq 90); do curl -fs -o /dev/null http://localhost:8090/status && break; sleep 2; done
exec $BR --kiosk --disable-pinch --overscroll-history-navigation=0 --noerrdialogs --disable-infobars --password-store=basic --no-first-run http://localhost:8090
KEOF
  chmod +x "$HOME/elmhr/kiosk.sh"
  cat > "$HOME/.config/autostart/elmhr-kiosk.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=ELMHR Go-Kit menu (full screen)
Exec=/bin/bash $HOME/elmhr/kiosk.sh
X-GNOME-Autostart-enabled=true
EOF
  ;;
esac
[ -n "$BR" ] && printf '[Desktop Entry]\nType=Application\nName=ELMHR Go-Kit menu\nExec=%s --app=http://localhost:8090 --password-store=basic\nIcon=applications-internet\nTerminal=false\n' "$BR" > "$HOME/Desktop/elmhr-menu.desktop" && chmod +x "$HOME/Desktop/elmhr-menu.desktop"

say "10/10 check"
sleep 8
for s in $UNITS docker; do printf "  %-22s %s\n" "$s" "$(systemctl is-active "$s")"; done
curl -fs http://127.0.0.1:8090/status >/dev/null && echo "  menu                   OK" || bad "menu did not answer: journalctl -u elmhr-gokit -n 30"
say "DONE. Restart the Pi once:  sudo reboot     Then on a phone on the same WiFi open:"
echo "   Menu:        http://$PINAME.local:8090"
echo "   Winlink:     http://$PINAME.local:8080"
echo "   ICS-214 log: http://$PINAME.local:3000   (user admin, password elmhr)"
echo "   Dashboard:   http://$PINAME.local:3000/d/elmhr-gokit"
echo "Battery hat (PiSugar 3 / 3 Plus) later:  bash $KIT/pisugar-setup.sh"
echo "Printable quick card for your members:   $KIT/docs/quick-card.pdf"
