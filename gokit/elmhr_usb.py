"""elmhr_usb.py -- ELMHR Pi: USB power guard.

The Pi's USB ports share about 1.2 A (Pi 4). A mesh radio charging its battery, plus the touchscreen, can go over it:
the Pi then switches every USB port off and on (screen blinks, keyboard/mouse/radio cable drop out).
  hub_power(dev)   -> "powered" | "unpowered" | "direct" | "" : how a USB device reaches the Pi
  mesh_like()      -> [(sysfs name, product)] USB devices that look like a mesh radio
  overloads()      -> USB over-current events since the Pi started (kernel counters)
Limit: a hub only says it *can* be self-powered; the Pi cannot see whether its power adapter is plugged in.
Copyright 2026 Don Chase, WQ6K -- PolyForm Noncommercial 1.0.0"""
import glob, os, re

SYS = "/sys/bus/usb/devices"
ONBOARD = {"2109:3431", "0424:9514", "0424:2514", "0424:ec00", "0424:9512"}   # hubs built into Raspberry Pi boards
MESHV = {"2886": "Seeed", "239a": "RAK / nRF52", "303a": "ESP32"}  # common Meshtastic boards
DEVRE = re.compile(r"^\d+-[\d.]+$")


def _rd(d, f):
    try:
        return open(os.path.join(d, f)).read().strip()
    except OSError:
        return ""


def _usbdev(devnode):
    """/dev/ttyACM1 (or a /dev/serial/by-id link) -> /sys/.../1-1.2 (the USB device)."""
    tty = os.path.basename(os.path.realpath(devnode))
    p = os.path.realpath("/sys/class/tty/%s/device" % tty)
    while p != "/" and not DEVRE.match(os.path.basename(p)):
        p = os.path.dirname(p)
    return p if p != "/" else ""


def _chain(d):
    """Powered / unpowered / direct for the USB device folder d."""
    hubs = []
    p = os.path.dirname(d)
    while DEVRE.match(os.path.basename(p)):
        ident = "%s:%s" % (_rd(p, "idVendor"), _rd(p, "idProduct"))
        if ident not in ONBOARD:
            hubs.append(p)
        p = os.path.dirname(p)
    if not hubs:
        return "direct"
    try:
        return "powered" if any(int(_rd(h, "bmAttributes") or "0", 16) & 0x40 for h in hubs) else "unpowered"
    except ValueError:
        return "unpowered"


def hub_power(devnode):
    d = _usbdev(devnode) if devnode.startswith("/dev/") else devnode
    return _chain(d) if d else ""


def mesh_like():
    out = []
    for d in glob.glob(SYS + "/*"):
        name = os.path.basename(d)
        if DEVRE.match(name) and _rd(d, "idVendor").lower() in MESHV and _rd(d, "bDeviceClass") != "09":
            out.append((os.path.realpath(d), _rd(d, "product") or MESHV[_rd(d, "idVendor").lower()]))
    return out


def overloads():
    n = 0
    for f in glob.glob(SYS + "/*:*/*-port*/over_current_count"):
        try:
            n += int(_rd(os.path.dirname(f), "over_current_count") or 0)
        except ValueError:
            pass
    return n


def warning(mesh_port=""):
    """One plain-English problem, or "" when the USB power looks safe."""
    bad = []
    if mesh_port and os.path.exists(mesh_port) and hub_power(mesh_port) in ("direct", "unpowered"):
        bad.append(("The mesh radio", hub_power(mesh_port)))
    for d, prod in ([] if bad else mesh_like()):
        h = _chain(d)
        if h in ("direct", "unpowered"):
            bad.append(("A mesh radio (%s)" % prod, h))
            break
    if bad:
        who, h = bad[0]
        return ("%s is %s. UNPLUG IT NOW: it can overload the Pi's USB power (screen blinks, keyboard, mouse and "
                "radio cable drop out). Use a powered USB hub." % (who, "plugged straight into the Pi" if h == "direct"
                                                                    else "on a USB hub with no power supply"))
    return ""


if __name__ == "__main__":      # mesh-setup.sh: python3 elmhr_usb.py /dev/serial/by-id/...  -> prints the state
    import sys
    print(hub_power(sys.argv[1]) if len(sys.argv) > 1 else "")
