# ELMHR Go-Kit

**A Raspberry Pi EmComm field kit with one big-button menu. No commands to remember, and no internet in the field.**
Winlink mail over 1200-baud packet, APRS, net check-ins, incident channels (ICS-205), the ICS-214 activity log and
field planning tools, from the Pi's own screen or any phone on the same WiFi. Built for working when things are "mostly dark".

See it first: **[picture tour](docs/picture-tour.pdf)** (19 pages from a real kit, including the 2026 Centralia Lighted Tractor Parade).

Copyright 2026 Don Chase, WQ6K. Free for non-commercial use (PolyForm Noncommercial 1.0.0, see LICENSE.md).
Shared as-is: see **Known limits** and **Support** below.

## Version
The menu shows the version next to its title (e.g. **v1.24.1**); the same number is in the `VERSION` file.
Small fixes add a third number (1.24.1, 1.24.2 ...); new features raise the middle one (1.25).

- **1.24.4**: USB power guard: mesh radio must be on a powered USB hub (setup refuses otherwise); red banner if a mesh
  radio is plugged straight into the Pi; USB POWER OVERLOAD banner; USB power card in Check my sensors.
- **1.24.3**: the Pi keeps its system log across restarts (helps trace USB or power problems).
- **1.24.2**: no more sideways scroll bar on the Pi screen.
- **1.24.1**: running install.sh again keeps the weather sensor, mesh radio and Yeti settings; a GPS already plugged in
  is picked up straight away; the GPS satellite count no longer shows 0; weather-setup stops after 20 s with a wiring
  hint instead of waiting forever; version number on the menu.

## What you get
| Part | What it does | Address |
|---|---|---|
| Go-kit menu | Big buttons for everything below, plus Night (red) mode, safe shutdown, new-mail banner | `http://elmhr-pi.local:8090` |
| Stock up for the field | At home (internet): clock, Winlink gateway list, terrain, sunspot number in one tap | menu, *Before you deploy* |
| Winlink mail | One tap: nearest packet gateway, sends the Outbox, collects new mail (Pat) | menu; Pat at `:8080` |
| Net check-in | Saved teams with roles ("Shelter 2"), tap a call sign to check in or out, Find box for big rosters, buttons by suffix / as entered / A-Z, net script | menu |
| Incident channels (ICS-205) | Coordination / Tactical / Support channels per incident with a time period; tap to tune; big "you are on" reminder | menu |
| APRS | Direwolf + YAAC map on the Pi's screen, APRSdroid over WiFi (KISS 8001) | menu |
| ICS-214 log | Teams, check-ins, notes, channel changes, CSV, send by Winlink | `http://elmhr-pi.local:3000` |
| Field tools (optional) | Which repeaters can I reach, coverage maps (SPLAT!), HF best band and antenna planner (VOACAP), saved spots | menu |
| Clock check | Pi time against a watch or radio, fix in one tap; warns after every restart until checked (a USB GPS sets it by itself) | menu |
| GPS (optional) | USB GPS: position, grid square and satellites on the menu; sets the clock; gateways nearest to where the kit is; Save my GPS spot for field tools; YAAC beacons your real position | menu |
| Mesh messages (optional) | USB Meshtastic radio: read and send on the main channel, tap Log to put a message in ICS-214 | menu |
| Weather (optional) | BME280 board: temperature, humidity, pressure and its 3-hour trend | menu |
| Go-Kit dashboard | Winlink sessions, packets heard, stations heard, audio level, power | `http://elmhr-pi.local:3000/d/elmhr-gokit` |

Under the hood: Hamlib `rigctld`, Direwolf (AGW 8000 / KISS 8001), Pat, and the
[ELMHR ICS-214 kit](https://github.com/WQ6Kradio/elmhr-ics214) (Docker: InfluxDB + Grafana).
Everything starts by itself at power-up, and log sizes are capped to protect the SD card.

## Radios
1. Icom IC-7100   2. Icom IC-705   3. Icom IC-9700   4. Yaesu FT-991A (USB cable)
5. Any FM radio or HT with a **Digirig** (no radio control: you tune the radio by hand)

The installer asks which one. The menu then uses that radio's name, and its receive range decides which incident
channels it can tune. To add a radio, copy a file in `radios/` and change the values (Hamlib model number from `rigctl -l`).

## You need
- Raspberry Pi 4 or 5, 32 GB+ SD card, **Raspberry Pi OS (64-bit)** with desktop (or Lite if you only use phones)
- The Pi on your WiFi with internet for the install (about 30 minutes; the first start downloads about 1 GB)
- The radio **on** and plugged into the Pi by USB during the install
- Your call sign, grid square and Winlink password

## Install (one command)
Open a terminal on the Pi (or SSH in) and paste:
```bash
sudo apt install -y git && git clone https://github.com/WQ6Kradio/elmhr-gokit ~/elmhr-gokit && bash ~/elmhr-gokit/install.sh
```
It asks: call sign, grid square, a name for the Pi (default `elmhr-pi`), which radio, a PIN for the Advanced buttons,
whether to show the menu full-screen on the Pi's screen, and whether the Pi should remember your Winlink password
(recommended, so one tap checks mail). Then `sudo reboot`.

Field tools (repeater reach, coverage maps, HF planning) are a separate, optional install (about 20 minutes):
```bash
bash ~/elmhr-gokit/tools/prop-install.sh
```

Running the installers again is safe: they keep your answers. To update later:
```bash
cd ~/elmhr-gokit && git pull && bash install.sh
```

## Before every deployment
1. At home, with the Pi on a WiFi that has internet: menu > **Stock up for the field**. The banner at the top then says
   "Last stocked up: (date)". It turns amber when something did not download or the stock-up is over a month old.
2. Enter or check the incident's channels (menu > Incident channels > New incident).
3. Pick or paste the team in the ICS-214 log.

In the field the Pi needs no internet. Phones on the same WiFi as the Pi (e.g. a travel router in the kit) open the menu address.

## APRS map (YAAC) first start
The first time **APRS tracking** opens YAAC, its setup asks a few questions: enter your call sign and grid, and for the
port choose **KISS over TCP**, host `localhost`, port `8001` (that is the kit's Direwolf). After that it opens straight to the map.
With a USB GPS: in YAAC add a second port, type **GPSD**, host `localhost`, port `2947`, so beacons follow you.

## Radio settings
- **Icom:** CI-V USB baud 19200, CI-V USB Echo Back OFF, DATA MOD = USB, set USB AF output so the menu's packet audio level reads 30-50.
- **FT-991A:** CAT RATE 38400, DATA PORT/MOD SOURCE = USB (DATA-FM).
- **Digirig:** set the radio to the gateway frequency before you tap it (the menu reminds you).

## Pat version
The kit installs **Pat 1.0.0** and holds it, because Pat 1.0.1 breaks Winlink forms (ICS-213, ICS-205...) in Chromium
with a "missing cookie" message. When a fixed Pat is released: `ELMHR_PAT_VERSION=latest bash ~/elmhr-gokit/install.sh`

## Options
- **USB GPS:** a u-blox GPS dongle (e.g. VK-162 or VK-172, about $15-25). Plug it in and wait a few minutes outdoors:
  a blue banner shows your position, grid square and satellites, and the clock is set from GPS (no internet needed).
  Only u-blox GPS are picked up, so the GPS service never grabs the radio's USB cable.
  With a fix, the Winlink gateway list is sorted from where the kit is (after one **Stock up** or **Refresh gateway list**
  at home with this version), and blank locations in Field tools mean the GPS position.
- **Meshtastic radio: a POWERED USB hub is required.** The Pi's USB ports cannot power a mesh radio (it charges its
  battery and draws bursts on transmit): the Pi switches all USB ports off and on, the screen blinks and the keyboard,
  mouse and radio cable drop out. Plug the mesh radio into a hub with its own power supply. Setup refuses a mesh radio
  plugged straight into the Pi; the menu shows a red banner if one is plugged in later, and a USB POWER OVERLOAD banner
  if the ports ever switch off (the Pi cannot switch one port off by itself, so unplug it).
  Then plug it into the powered hub, then `bash ~/elmhr-gokit/tools/mesh-setup.sh` (internet needed once).
  It asks you to unplug and re-plug the mesh radio so the Pi learns its port and never opens the ham radio's cable.
  Net control can send a net script (Preamble, Closing...) to the mesh in one tap: filled in, split into up to 8 short
  numbered messages, 5 seconds apart.
  The menu gets a **Mesh messages** section: newest first, a box to send, and **Log it in ICS-214** on each message.
- **Notes:** the menu's **Notes** section is a big text box for your own notes, saved as plain text in `~/elmhr/notes/`
  (saves itself 5 seconds after you stop typing). Nothing goes in the ICS-214 log unless you tap **Log it in ICS-214**
  (the start of the note is logged). **Open in Text Editor** opens the note in Mousepad on the kit's own screen;
  after updating, restart the Pi once so this button works. T14 **Sync to Go-Kit Pi** copies the Pi's notes to `~/elmhr/notes` on the T14.
- **Copy to a USB stick:** after the event, plug a USB stick into the Pi and tap **Copy notes and ICS-214 to a USB stick**
  (under Logs and mail). Every note and every ICS-214 (printable .txt and spreadsheet .csv) goes into `ELMHR/<kit>_<date>` on the stick,
  plus a one-page `SUMMARY.txt` (each event: period, time on the air, check-ins, frequencies). The menu then lists
  the files it read back from the stick, and ejects it: remove it when the menu says so. FAT, exFAT, NTFS or ext4 sticks.
- **Check my sensors** (Sensors section): one tap shows GPS, weather sensor and mesh radio as green (working),
  amber (seen, not ready: e.g. GPS still searching, BMP280 without humidity), red (set up but not answering) or grey (not set up).
  The same cards appear at the top of the Pi screen once after each start (about 20 seconds in, for 30 seconds; Hide closes them),
  only when at least one sensor is set up.
- **Shakedown checklist** for the GPS, Meshtastic, weather and touchscreen parts: `docs/shakedown.md`.
- **Weather sensor:** a 3.3 V BME280 board (about $10) on pins 1, 6, 3 and 5 (wiring at the top of the script), then
  `bash ~/elmhr-gokit/tools/weather-setup.sh`. The menu shows temperature, humidity and pressure (trend after 3 hours) with a **Log the weather** button,
  and the Go-Kit dashboard gets temperature and pressure graphs.
- **Touchscreen on/off:** menu > Advanced (PIN) > **Touchscreen**. Takes effect after a restart; the mouse and arrow keys
  keep working. To turn it back on without a mouse, open the menu from a phone and use Advanced there.
- **12 V supply monitor:** a $5 INA219 board in the fused 12 V lead (wiring at the top of `supply-setup.sh`), then
  `bash ~/elmhr-gokit/supply-setup.sh`. Amber banner at 12.0 V, red at 11.5 V; heat banner at 70 °C (amber) and 80 °C (red).
- **Goal Zero Yeti:** `bash ~/elmhr-gokit/tools/yeti-setup.sh` shows the Yeti's charge on the menu and dashboard.
- **PiSugar 3 / 3 Plus battery:** `bash ~/elmhr-gokit/pisugar-setup.sh` (warn at 20%, safe shutdown at 10%).
- **Sync from a Linux home computer:** the ELMHR T14 tools can also copy incidents and repeater lists to the Pi
  (*Sync to Go-Kit Pi*). Not needed for Stock up for the field.

## For your members
- Print `docs/quick-card.pdf`: one large-print page with a QR code to the menu and every button explained
  (blank lines for your WiFi name, backup address and PIN). If you renamed the Pi, rebuild it with
  `python3 tools/build-quick-card.py docs/quick-card.html` after changing the address at the top of that file.
- Show them `docs/picture-tour.pdf`.

## Menu settings
`~/elmhr/gokit.env`: PIN, gateway distance (`GOKIT_MAXKM=50`), radio name and receive range, battery thresholds.
Then `sudo systemctl restart elmhr-gokit`.
Radio buttons: put your own list in `~/elmhr/gokit-modes.json` (same format as `MODES` in `gokit/gokit-control.py`).

## Known limits
- **Tested on the air with the Icom IC-7100 only.** The IC-705, IC-9700, FT-991A and Digirig profiles follow each
  radio's manual but have not been tried on real radios yet; the first user may need to adjust a setting.
- **Winlink on the Pi is 1200-baud packet only.** VARA FM (Windows software) does not run well on the Pi and is not included.
- **Incident channels:** the "can it receive?" check uses the radio profile's receive ranges; digital channels (P25, DMR) are never tuned.
- **Field tools:** predictions are a guide, not a guarantee. Terrain is SRTM (about 90 m); street-map backgrounds on
  coverage maps need internet.
- **Big rosters:** the menu shows every station (use Find for 100+). The ICS-214 page shows the first 60 as buttons;
  type any other call in its Visitor box.
- **Powered hub check:** a hub only reports that it *can* run on its own power; the Pi cannot see whether the hub's
  adapter is actually plugged in. Keep it plugged in.
- **GPS, Meshtastic and weather:** not yet tried on a real kit. GPS: u-blox USB only. Mesh: main channel and
  direct messages only. Weather: the sensor reads the air around it, so keep it out of the sun and away from the Pi.
- **Optional hardware** (INA219, Yeti, PiSugar) code is included but has had little field use.
- Sync to Go-Kit Pi from a home computer needs Linux; Stock up for the field works without any computer.

## Support
This kit is shared as-is, free, by one volunteer. There is no promised support.
Please use this repository's **Issues** page for problems and ideas, so other users can help and see the answers.
When you report a problem, include a photo of the menu and the output of:
`journalctl -u elmhr-gokit -u elmhr-direwolf -u elmhr-rigctld -n 50`

## Help
- **`ssh` says "Connection refused"**: SSH is off on the card (Raspberry Pi Imager settings were not applied). On the Pi itself:
  Raspberry menu > Preferences > Raspberry Pi Configuration > Interfaces > SSH on, or in a terminal `sudo systemctl enable --now ssh`.
- Menu says **"Not running: Radio link"** or **"radio off?"**: the radio is off or unplugged. Turn it on, then Advanced > Restart radio link.
- **No gateways listed**: tap **Stock up for the field** once with internet. A copy is kept for use without internet.
- **Amber clock banner** after a restart: tap it and compare with a watch, then **The Pi clock is right** (or set it).
- **Coverage map flat or "no terrain"**: tap **Stock up for the field** at home; it downloads terrain around home and your saved spots.
