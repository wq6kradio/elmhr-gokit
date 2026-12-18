#!/usr/bin/env bash
# wifi-fix.sh -- make the go-kit Pi rejoin WiFi reliably after a reboot.
# Turns off WiFi power saving, makes every saved WiFi retry forever, and lists what the Pi can hear.
# Copyright 2026 Don Chase, WQ6K -- PolyForm Noncommercial 1.0.0
say(){ printf "\n\033[1;36m[wifi]\033[0m %s\n" "$*"; }
say "1/4 WiFi power saving OFF (a common cause of a Pi 4 dropping or not finding WiFi)"
printf '[connection]\nwifi.powersave = 2\n' | sudo tee /etc/NetworkManager/conf.d/elmhr-wifi-powersave-off.conf >/dev/null
sudo raspi-config nonint do_wifi_country US 2>/dev/null; sudo rfkill unblock wifi

say "2/4 saved WiFi networks: join by themselves, never give up"
nmcli -t -f NAME,TYPE con show | awk -F: '$2=="802-11-wireless"{print $1}' | while read -r c; do
  sudo nmcli con modify "$c" connection.autoconnect yes connection.autoconnect-retries 0 && echo "  $c: retries forever"
done

say "3/4 restarting WiFi"
sudo systemctl restart NetworkManager; sleep 12

say "4/4 what the Pi hears now (strongest first)"
nmcli -f IN-USE,SSID,CHAN,SIGNAL,SECURITY dev wifi list --rescan yes | head -12
echo
echo "Connected: $(nmcli -t -f ACTIVE,SSID dev wifi | awk -F: '$1=="yes"{print $2}')   address: $(hostname -I | cut -d' ' -f1)"
echo "Tips: a phone hotspot is easiest for the Pi on 2.4 GHz with WPA2 security (iPhone: 'Maximize Compatibility' ON)."
echo "      Plug the radio's USB into a BLACK (USB 2) port: the blue USB 3 ports can drown out 2.4 GHz WiFi."
