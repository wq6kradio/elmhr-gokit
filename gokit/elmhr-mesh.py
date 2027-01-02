#!/usr/bin/env python3
# ELMHR Meshtastic link  --  Copyright 2026 Don Chase, WQ6K
# Free for non-commercial use under the PolyForm Noncommercial License 1.0.0.
"""Keeps the USB Meshtastic radio's text messages for the go-kit menu (service elmhr-mesh, set up by mesh-setup.sh).
Main channel (0) and direct messages to this radio. Listens on 127.0.0.1:8216 only:
  GET  /mesh                      -> {"connected", "port", "me", "msgs": [{id, t, name, text, dm, mine, logged}]}
  POST /mesh {"text": "..."}      -> sends on the main channel
  POST /mesh {"logged": id}       -> marks a message as put in the ICS-214 log
Settings (~/elmhr/gokit.env): MESH_PORT=/dev/serial/by-id/...  (only this port is ever opened)."""
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = os.environ.get("MESH_PORT", "").strip()
SAVE = os.path.expanduser("~/elmhr/mesh-messages.json")
MAXLEN = 200                                   # Meshtastic text limit is about 228 bytes
LOCK = threading.Lock()
S = {"iface": None, "connected": False, "me": "", "myid": "", "hub": ""}
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elmhr_usb  # noqa: E402  the mesh radio must be on a powered USB hub
try:
    MSGS = json.load(open(SAVE))[-100:]
except (OSError, ValueError):
    MSGS = []


def save():
    tmp = SAVE + ".tmp"
    json.dump(MSGS[-100:], open(tmp, "w"))
    os.replace(tmp, SAVE)


def add(name, text, dm=False, mine=False, t=None):
    with LOCK:
        MSGS.append({"id": (MSGS[-1]["id"] + 1) if MSGS else 1, "t": int(t or time.time()), "name": name,
                     "text": text, "dm": dm, "mine": mine, "logged": False})
        del MSGS[:-100]
        save()


def node_name(iface, nid):
    u = ((iface.nodes or {}).get(nid) or {}).get("user") or {}
    return u.get("longName") or u.get("shortName") or nid or "?"


def on_text(packet, interface):
    d = packet.get("decoded") or {}
    text = (d.get("text") or "").strip()
    if not text:
        return
    dm = packet.get("toId") == S["myid"]
    if not dm and int(packet.get("channel", 0) or 0) != 0:
        return                                   # other channels are not shown
    add(node_name(interface, packet.get("fromId")), text, dm=dm, t=packet.get("rxTime"))


def on_lost(interface=None, **_):
    S["connected"] = False


def run():
    from pubsub import pub
    import meshtastic.serial_interface
    pub.subscribe(on_text, "meshtastic.receive.text")
    pub.subscribe(on_lost, "meshtastic.connection.lost")
    while True:
        S["hub"] = elmhr_usb.hub_power(PORT) if PORT and os.path.exists(PORT) else ""
        if S["hub"] in ("direct", "unpowered"):
            print("[mesh] radio is on the Pi's own USB power (%s): not using it, use a powered USB hub" % S["hub"], flush=True)
        elif PORT and os.path.exists(PORT):
            try:
                iface = meshtastic.serial_interface.SerialInterface(devPath=PORT)
                info = iface.getMyNodeInfo() or {}
                S.update(iface=iface, connected=True, myid=(info.get("user") or {}).get("id", ""),
                         me=(info.get("user") or {}).get("longName", ""))
                print("[mesh] connected to %s on %s" % (S["me"] or "radio", PORT), flush=True)
                while S["connected"] and os.path.exists(PORT) and elmhr_usb.hub_power(PORT) == S["hub"]:
                    time.sleep(5)
                try:
                    iface.close()
                except Exception:  # noqa: BLE001
                    pass
            except Exception as e:  # noqa: BLE001
                print("[mesh] %s" % e, flush=True)
        S.update(iface=None, connected=False)
        time.sleep(15)


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path != "/mesh":
            return self._send(404, {"error": "not found"})
        with LOCK:
            msgs = list(MSGS[-50:])
        self._send(200, {"connected": S["connected"], "port": PORT, "me": S["me"], "hub": S["hub"], "msgs": msgs})

    def do_POST(self):
        try:
            b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self._send(400, {"error": "bad request"})
        if "logged" in b:
            with LOCK:
                for m in MSGS:
                    if m["id"] == b["logged"]:
                        m["logged"] = True
                save()
            return self._send(200, {"ok": True})
        text = " ".join(str(b.get("text", "")).split())
        if not text:
            return self._send(400, {"error": "Type a message first"})
        if len(text.encode()) > MAXLEN:
            return self._send(400, {"error": "Message too long for the mesh: keep it under %d letters" % MAXLEN})
        if not S["connected"]:
            if S["hub"] in ("direct", "unpowered"):
                return self._send(503, {"error": "The mesh radio is on the Pi's own USB power. Unplug it and use a powered USB hub."})
            return self._send(503, {"error": "The Meshtastic radio is not connected. Is it plugged in and on?"})
        try:
            S["iface"].sendText(text)
        except Exception as e:  # noqa: BLE001
            return self._send(500, {"error": "Could not send: %s" % e})
        add("Me" + (" (%s)" % S["me"] if S["me"] else ""), text, mine=True)
        self._send(200, {"ok": True})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=run, daemon=True).start()
    print("[mesh] ELMHR Meshtastic link on 127.0.0.1:8216, radio port %s" % (PORT or "(not set)"), flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8216), H).serve_forever()
