# ELMHR Go-Kit v1.24 hardware shakedown (GPS, Meshtastic, weather)

Do this outdoors with the full kit. Tick each line; note anything odd with a photo of the menu.

## 0. Update
- [ ] After each part below: **Check my sensors** shows it green
- [ ] Pi on home WiFi: `cd ~/elmhr-gokit && git pull && bash install.sh` (Enter keeps your answers)
- [ ] Menu > **Stock up for the field** (saves the full gateway list, needed for GPS-sorted gateways)

## 1. GPS (u-blox USB dongle)
- [ ] Plug the GPS into the Pi, put it where it sees the sky
- [ ] Within about 5 minutes a blue **GPS:** banner shows position, grid square, height and satellites
- [ ] Banner says **clock set by GPS**; the amber clock warning is gone
- [ ] Compare the position with a phone map: within about 10 m
- [ ] Radio still works: tap a Radio button, the IC-7100 changes (GPS did not take its USB port)
- [ ] Check Winlink mail says **Nearest to where the kit is now (GPS...)**
- [ ] Field tools > **Save my GPS spot** > name it > the spot appears in Saved spots
- [ ] Field tools with a blank location runs from the GPS position (title shows the numbers)
- [ ] APRS tracking > YAAC: add port GPSD, localhost, 2947; a beacon heard on aprs.fi shows where you are
- [ ] Unplug the GPS: the banner goes away within a minute

## 2. Meshtastic radio

**Powered USB hub required:** plug the mesh radio into a hub with its own power supply, never straight into the Pi.
- [ ] Plugged straight into the Pi: red MESH RADIO ON PI POWER banner appears; mesh-setup.sh refuses.
- [ ] On the powered hub: banner gone, Check my sensors shows Mesh and USB power green.
- [ ] Home WiFi with internet: `bash ~/elmhr-gokit/tools/mesh-setup.sh`, follow the unplug / plug steps
- [ ] Ends with **Connected**; the menu has **Mesh messages (Meshtastic)**
- [ ] Send a message from a phone on the mesh: it appears on the menu within a few seconds
- [ ] Type a reply on the menu, **Send to the mesh**: the phone receives it
- [ ] **Log it in ICS-214** on one message: the ICS-214 page shows "Mesh from ..."
- [ ] Start a net; a mesh message from a roster station (its name contains the call sign, e.g. "KK7ROJ Bob")
      shows **Check in KK7ROJ on the net**; tap it, the station turns green in Net check-in
- [ ] Radio still works (mesh did not take the IC-7100's port)

## 3. Weather sensor (BME280)
- [ ] Pi off: wire VIN pin 1, GND pin 6, SDA pin 3, SCL pin 5 (share 3 and 5 with the INA219 if fitted)
- [ ] `bash ~/elmhr-gokit/tools/weather-setup.sh` finds the sensor and prints a reading
- [ ] Menu shows **Weather:** with °F, humidity and inHg; compare with a phone weather app
      (temperature within a few degrees in the shade, pressure within about 0.05 inHg)
- [ ] **Log the weather**: the ICS-214 page shows the reading
- [ ] After 3 hours the banner shows the pressure trend
- [ ] Go-Kit dashboard (`:3000/d/elmhr-gokit`) > Weather row shows temperature and pressure graphs

## 4. Touchscreen switch
- [ ] Advanced (PIN) > Touchscreen: on > off > restart: touches do nothing, mouse and arrow keys work
- [ ] From a phone: Advanced > Touchscreen: OFF > on > restart: touches work again

## 5. Notes
- [ ] Type a note, wait 5 seconds: the button says **saved**; the note is in the list
- [ ] **Log it in ICS-214**: the ICS-214 page shows "Note: ..."
- [ ] **Open in Text Editor** on the Pi screen opens Mousepad (restart the Pi once after updating)
- [ ] T14 **Sync to Go-Kit Pi**: the note appears in `~/elmhr/notes` on the T14

## 6. USB stick
- [ ] Plug a USB stick into the Pi, tap **Copy notes and ICS-214 to a USB stick**
- [ ] The menu says how many notes and logs were copied and Safe to remove the stick
- [ ] On the T14 the stick has `ELMHR/<kit>_<date>` with the notes and ICS214_*.txt / .csv files

## If something fails
`journalctl -u elmhr-gokit -u elmhr-mesh -u gpsd -n 50` and a photo of the menu.
