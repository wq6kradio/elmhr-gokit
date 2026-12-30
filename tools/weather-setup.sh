#!/usr/bin/env bash
# weather-setup.sh -- ELMHR Pi: temperature, humidity and air pressure (with trend) on the go-kit menu
# from a BME280 sensor board (about $10). Safe to run again. Copyright 2026 Don Chase, WQ6K -- PolyForm Noncommercial 1.0.0
#
# WIRING (Pi off). BME280 board -> Pi header:
#   VIN (or VCC) -> pin 1 (3.3 V)    GND -> pin 6 (ground)    SDA -> pin 3    SCL -> pin 5
#   Already have the 12 V monitor (INA219) on pins 3 and 5? Both boards share those two pins: join the wires
#   (a small splice, or a header splitter). Use a 3.3 V board, not a 5 V-only one.
#   Keep the sensor out of the sun and away from the Pi's heat (a short cable outside the case reads true air).
E=$HOME/elmhr
say(){ printf "\n\033[1;36m[weather]\033[0m %s\n" "$*"; }
bad(){ printf "\033[1;31m[weather] %s\033[0m\n" "$*"; }
[ -f "$E/gokit.env" ] || { bad "Run install.sh first (the go-kit menu)."; exit 1; }

say "1/3 I2C on"
sudo raspi-config nonint do_i2c 0
sudo apt-get install -y python3-smbus2 i2c-tools >/dev/null
sudo usermod -aG i2c "$(id -un)"

say "2/3 looking for the BME280"
ADDR=""
for a in 76 77; do sudo i2cdetect -y 1 | grep -q " $a" && { ADDR=0x$a; break; }; done
[ -n "$ADDR" ] || { bad "No BME280 found (0x76/0x77). Check the 4 wires to pins 1, 6, 3 and 5, then run again."; sudo i2cdetect -y 1; exit 1; }
echo "Sensor found at $ADDR"
read -rp "Height of your usual operating spot above sea level, in feet (for sea-level pressure, Enter to skip): " FT
FT=$(echo "$FT" | tr -cd '0-9')
sed -i '/^ELMHR_WEATHER=/d;/^ELMHR_WEATHER_ADDR=/d;/^ELMHR_ALT_FT=/d' "$E/gokit.env"
printf 'ELMHR_WEATHER=bme280\nELMHR_WEATHER_ADDR=%s\n' "$ADDR" >> "$E/gokit.env"
[ -n "$FT" ] && echo "ELMHR_ALT_FT=$FT" >> "$E/gokit.env"

say "3/3 check"
ELMHR_WEATHER=bme280 ELMHR_WEATHER_ADDR=$ADDR python3 -c "import sys; sys.path.insert(0, '$E'); import elmhr_collect; print(elmhr_collect.weather())"
sudo systemctl restart elmhr-gokit
echo "Done. The menu shows the weather at the top (the pressure trend appears after 3 hours)."
