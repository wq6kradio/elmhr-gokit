#!/usr/bin/env python3
# ELMHR go-kit menu  --  Copyright 2026 Don Chase, WQ6K
# Free for non-commercial use under the PolyForm Noncommercial License 1.0.0.
"""Big-button go-kit menu for a phone and for the Pi's own screen.    http://elmhr-pi.local:8090

Radio: rigctld 127.0.0.1:4533 (rigctld-7100)   Winlink: Pat web 127.0.0.1:8080 (pat@USER)
Packet: elmhr-direwolf   Settings: ~/elmhr/gokit.env (GOKIT_PIN, GOKIT_MAXKM, ELMHR_HAT)
Radio buttons come from MODES below, or from ~/elmhr/gokit-modes.json if that file exists (same format).
Root actions (restart services, reboot, shut down) go through sudo and /etc/sudoers.d/elmhr-gokit.
"""
import calendar, glob, json, os, pwd, re, shutil, signal, socket, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import elmhr_collect  # noqa: E402  power() lives there (same folder)
import elmhr_tools  # noqa: E402  field tools (SPLAT!, VOACAP) and the Yeti reading
import elmhr_ics205  # noqa: E402  incident channel plans (ICS-205)
import elmhr_usb  # noqa: E402  USB power guard (mesh radio must be on a powered hub)

USER = pwd.getpwuid(os.getuid()).pw_name
T14 = os.environ.get("GOKIT_SITE", "pi") == "t14"          # same menu on the T14 (mouse), started by t14-screen.sh
VERSION = "1.24.4"                                   # shown on the menu; bump for each release (1.24.2 ...)
PORT = int(os.environ.get("GOKIT_PORT", "8091" if T14 else "8090"))
PIN = os.environ.get("GOKIT_PIN", "")
MAXKM = float(os.environ.get("GOKIT_MAXKM", "50"))
PAT = "http://127.0.0.1:8080"
ICS = "http://127.0.0.1:8214"
PATCFG = os.path.expanduser("~/.config/pat/config.json")
GWFILE = os.path.join(HERE, "gateways-packet.json")
RIG_SVC = os.environ.get("GOKIT_RIG_SVC", "rigctld-7100")      # radio control service (kit: elmhr-rigctld)
RIG_PORT = os.environ.get("GOKIT_RIG_PORT", "4533")
DATA_MODE = os.environ.get("GOKIT_DATA_MODE", "PKTFM")         # packet mode: PKTFM (FM-D) or FM
RADIO = os.environ.get("GOKIT_RADIO", "IC-7100")                # short radio name shown on the screen
MANUAL = os.environ.get("GOKIT_RIG", "hamlib") == "none"       # radio tuned by hand (Digirig etc.)
RIG = ["rigctl", "-m", "2", "-r", "127.0.0.1:" + RIG_PORT]
SYSTEMCTL = "/usr/bin/systemctl"
SHUTDOWN = "/usr/sbin/shutdown" if os.path.exists("/usr/sbin/shutdown") else "/sbin/shutdown"
SERVICES = ({} if MANUAL else {RIG_SVC: "Radio link"}) | {"elmhr-direwolf": "Packet modem", "pat@" + USER: "Winlink"}
MODES = [
    {"label": "APRS tracking", "sub": "144.390 packet", "freq": 144390000, "mode": "PKTFM"},
    {"label": "Voice FM - mic on", "sub": "stay on this frequency", "freq": 0, "mode": "FM"},
    {"label": "Voice 146.520", "sub": "national simplex calling", "freq": 146520000, "mode": "FM"},
]
MFILE = os.path.join(HERE, "gokit-modes.json")
if os.path.isfile(MFILE):
    MODES = json.load(open(MFILE))
for _m in MODES:
    _m["mode"] = DATA_MODE if _m["mode"] == "PKTFM" else _m["mode"]

CONN = {"state": "idle"}
CONN_LOCK = threading.Lock()
MAIL = {"n": 0}                            # new-mail banner, stays until someone taps it
WARN_PCT = float(os.environ.get("ELMHR_WARN_PCT", "20"))
OFF_PCT = float(os.environ.get("ELMHR_SOC_CUTOFF", "10"))
ALERTS = {"heat_warn": float(os.environ.get("ELMHR_HEAT_WARN", "70")), "heat_red": float(os.environ.get("ELMHR_HEAT_RED", "80")),
          "v12_warn": float(os.environ.get("ELMHR_12V_WARN", "12.0")), "v12_red": float(os.environ.get("ELMHR_12V_LOW", "11.5"))}
GW = {"t": 0, "data": None}


def rig(*cmd):
    try:
        p = subprocess.run(RIG + list(cmd), capture_output=True, text=True, timeout=8)
    except (subprocess.TimeoutExpired, OSError):   # radio unplugged or off: rigctld stops answering
        return [], 1
    # rigctl may print a "rigctld: Hamlib x.y" banner line first; keep only the answers
    return [l.strip() for l in p.stdout.splitlines() if l.strip() and "Hamlib" not in l], p.returncode


def tune(freq, mode):
    if MANUAL:                             # no radio control: the operator tunes by hand
        return True
    rig("V", "VFOA")                       # out of memory mode so the frequency can be set
    if freq:
        _, rc = rig("F", str(freq))
        if rc:
            return False
    _, rc = rig("M", mode, "0")
    return rc == 0


def listening(port):
    return subprocess.run(["ss", "-tln", "sport = :%d" % port], capture_output=True, text=True).stdout.count("LISTEN") > 0


def active(svc):
    if T14:                                # the T14 runs these by hand / as user services, not system services
        up = {RIG_SVC: listening(int(RIG_PORT)), "elmhr-direwolf": listening(8000),
              "pat@" + USER: listening(8080)}.get(svc, False)
        return "active" if up else "inactive"
    return subprocess.run([SYSTEMCTL, "is-active", svc], capture_output=True, text=True).stdout.strip()


def sudo(*cmd):
    return subprocess.run(["sudo", "-n"] + list(cmd), capture_output=True, text=True, timeout=60).returncode == 0


def pat_cfg():
    try:
        return json.load(open(PATCFG))
    except (OSError, ValueError):
        return {}


def gateways(refresh=False):
    """Packet gateways from Pat's Winlink list, nearest first. Saves a copy for use without internet."""
    if not refresh and GW["data"] and time.time() - GW["t"] < 600:
        return gw_here(GW["data"])
    q = "/api/rmslist?mode=packet" + ("&force-download=true" if refresh else "")
    base, tmp, err = PAT, None, ""
    if T14 and not listening(8080):        # T14: Pat's web only runs with VARA FM, so start a quiet one briefly
        base = "http://127.0.0.1:8092"
        try:
            tmp = subprocess.Popen(["pat", "http", "--addr", "127.0.0.1:8092"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(40):
                if listening(8092):
                    break
                time.sleep(0.25)
            else:
                err = "Pat did not start on the T14"
        except OSError:
            err = "Pat is not installed on this computer"
    try:
        if err:
            raise OSError(err)
        raw = json.load(urllib.request.urlopen(base + q, timeout=90 if refresh else 30))
        seen, gws = set(), []
        for r in raw or []:
            m = re.search(r"freq=([\d.]+)", r.get("url") or "")
            modes = r.get("modes") or ""
            if not m or r.get("distance") is None or ("9600" in modes and "1200" not in modes):
                continue                   # 1200 baud only (that is what Direwolf runs)
            g = {"call": r["callsign"], "khz": float(m.group(1)), "km": round(r["distance"]),
                 "grid": r.get("gridsquare", ""), "url": r["url"].split("?")[0]}
            if (g["call"], g["khz"]) not in seen:
                seen.add((g["call"], g["khz"]))
                gws.append(g)
        gws.sort(key=lambda g: g["km"])
        near = [g for g in gws if g["km"] <= MAXKM] or gws[:5]
        if near:                           # "all": so the list can follow a GPS away from home
            json.dump({"updated": int(time.time()), "list": near, "all": gws}, open(GWFILE, "w"))
    except (OSError, ValueError, KeyError, TypeError) as e:
        err = err or ("Could not download the list (%s)" % e)   # no internet / Pat busy: use the saved copy
    finally:
        if tmp:
            tmp.terminate()
    try:
        data = json.load(open(GWFILE))
        data["saved"] = time.time() - data["updated"] > 120
    except (OSError, ValueError, KeyError):
        data = {"updated": None, "list": [], "saved": True}
    data["maxkm"] = MAXKM
    data["error"] = err
    GW.update(t=time.time(), data=data)
    return gw_here(data)


def km_between(a, b):
    import math
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def gw_here(data):
    """Nearest first from where the kit is: the GPS position when it has a fix, else the home grid."""
    out = {k: v for k, v in data.items() if k != "all"}
    g = {} if T14 else gps_state()
    out["from"] = "home"
    if g.get("fix"):
        here, gws = (g["lat"], g["lon"]), []
        for x in data.get("all") or data.get("list") or []:
            ll = elmhr_tools.grid_ll(x.get("grid") or "")
            if ll:
                gws.append(dict(x, km=round(km_between(here, ll))))
        if gws:
            gws.sort(key=lambda x: x["km"])
            out.update(list=[x for x in gws if x["km"] <= MAXKM] or gws[:5], grid=g["grid"])
            out["from"] = "gps"
    return out


def here_locator():
    """Field tools' blank location: the GPS position when it has a fix, else Pat's grid square."""
    g = {} if T14 else gps_state()
    return "%.5f, %.5f" % (g["lat"], g["lon"]) if g.get("fix") else pat_cfg().get("locator", "")


WX = {"t": 0, "d": None}
PRESS = os.path.expanduser("~/elmhr/.pressure.json")     # pressure every 10 min, 6 hours, for the trend


def weather():
    """BME280 reading (weather-setup.sh) with sea-level pressure and the 3-hour trend. Cached 60 s."""
    if T14 or os.environ.get("ELMHR_WEATHER") != "bme280":
        return None
    if time.time() - WX["t"] < 60:
        return WX["d"]
    w = elmhr_collect.weather()
    if w and w.get("hpa"):
        g = gps_state()
        alt = g.get("alt") if g.get("fix") and g.get("alt") is not None else (
            float(os.environ["ELMHR_ALT_FT"]) / 3.281 if os.environ.get("ELMHR_ALT_FT") else None)
        if alt is not None:
            w["slp"] = round(w["hpa"] / (1 - alt / 44330.0) ** 5.255, 1)
        try:
            hist = json.load(open(PRESS))
        except (OSError, ValueError):
            hist = []
        now = int(time.time())
        if not hist or now - hist[-1][0] >= 600:
            hist = [h for h in hist if now - h[0] <= 6 * 3600] + [[now, w["hpa"]]]
            json.dump(hist, open(PRESS, "w"))
        old = [h for h in hist if now - h[0] >= 3 * 3600 - 300]
        if old:
            d = w["hpa"] - old[-1][1]
            w["trend"] = "falling fast" if d <= -3 else "falling" if d <= -1 else "rising fast" if d >= 3 else "rising" if d >= 1 else "steady"
    WX.update(t=time.time(), d=w)
    return w


def wx_log():
    """One-tap weather note in the ICS-214 log (deployment record)."""
    WX["t"] = 0                                       # fresh reading
    w = weather()
    if not w:
        return {"error": "No weather sensor reading. Is the BME280 connected? (weather-setup.sh)"}
    p = w.get("slp") or w.get("hpa")
    note = "Weather: %d F (%.1f C)%s%s%s" % (round(w["temp_c"] * 9 / 5 + 32), w["temp_c"],
                                            ", %d%% humidity" % w["hum"] if w.get("hum") is not None else "",
                                            ", %.2f inHg%s" % (p * 0.02953, "" if w.get("slp") else " at the kit") if p else "",
                                            ", pressure %s" % w["trend"] if w.get("trend") else "")
    r = ics("/log", {"call": pat_cfg().get("mycall", ""), "note": note})
    return r if r.get("error") else {"ok": True, "note": note}


NOTES = os.path.expanduser("~/elmhr/notes")   # plain text, one file per note; T14 Sync copies them to the T14
NOTE_RE = re.compile(r"^[\w.-]+\.txt$")


def notes_list():
    out = []
    for f in sorted(glob.glob(os.path.join(NOTES, "*.txt")), key=os.path.getmtime, reverse=True)[:100]:
        try:
            first = next((ln.strip() for ln in open(f, errors="replace") if ln.strip()), "")
        except OSError:
            continue
        out.append({"name": os.path.basename(f), "title": first[:70] or "(empty)",
                    "t": time.strftime("%b %d %H:%M", time.localtime(os.path.getmtime(f)))})
    return {"notes": out, "editor": T14 or os.path.exists(os.path.expanduser("~/elmhr/yaac-helper.sh"))}


def notes(b, local):
    """Notes section: save / open / log one line in ICS-214 / open in the Text Editor. Nothing is logged unless asked."""
    act, name = b.get("action"), os.path.basename(str(b.get("name") or ""))
    if name and not NOTE_RE.match(name):
        return {"error": "bad note name"}
    path = os.path.join(NOTES, name) if name else ""
    if act == "save":
        text = str(b.get("text") or "")[:100000]
        if not text.strip():
            return {"error": "The note is empty"}
        os.makedirs(NOTES, exist_ok=True)
        if not name:
            name = "%s-%s.txt" % ("t14" if T14 else "pi", time.strftime("%Y-%m-%d_%H%M%S"))
            path = os.path.join(NOTES, name)
        with open(path + ".tmp", "w") as f:
            f.write(text if text.endswith("\n") else text + "\n")
        os.replace(path + ".tmp", path)
        return {"ok": True, "name": name}
    if not name or not os.path.isfile(path):
        return {"error": "Note not found"}
    if act == "open":
        return {"ok": True, "name": name, "text": open(path, errors="replace").read()}
    if act == "log":
        words = " ".join(open(path, errors="replace").read().split())
        note = "Note: " + (words if len(words) <= 80 else words[:77] + "...")
        r = ics("/log", {"call": pat_cfg().get("mycall", ""), "note": note})
        return r if r.get("error") else {"ok": True, "note": note}
    if act == "edit":
        if not local:
            return {"error": "The Text Editor opens on the kit's own screen: use the menu there"}
        if T14:
            for cmd in (["mousepad", path], ["xed", path], ["xdg-open", path]):
                try:
                    subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return {"ok": True}
                except OSError:
                    continue
            return {"error": "No text editor found"}
        if not os.path.exists(os.path.expanduser("~/elmhr/yaac-helper.sh")):
            return {"error": "Text Editor helper not installed: run install.sh again"}
        with open(os.path.expanduser("~/elmhr/.yaac-cmd"), "w") as f:   # the desktop helper opens Mousepad
            f.write("edit:" + path)
        return {"ok": True}
    return {"error": "bad action"}


def usb_copy():
    """After the event: every note and every ICS-214 (text + CSV) onto a USB stick, then eject it."""
    def helper(*a):
        r = subprocess.run(["sudo", "-n", "/usr/local/bin/elmhr-usb"] + list(a), capture_output=True, text=True, timeout=60)
        try:
            return json.loads(r.stdout)
        except ValueError:
            return {"error": "USB helper not installed: run install.sh again"}
    m = helper("mount")
    if m.get("error"):
        return m
    out = os.path.join(m["dir"], "%s_%s" % (socket.gethostname(), time.strftime("%Y-%m-%d_%H%M")))
    try:
        os.makedirs(os.path.join(out, "notes"), exist_ok=True)
        nn = 0
        for f in glob.glob(os.path.join(NOTES, "*.txt")):
            shutil.copy2(f, os.path.join(out, "notes"))
            nn += 1
        sh = ics("/shifts")
        logs, bad, summ = 0, "", []
        for name in sh.get("shifts", []):
            safe = re.sub(r"[^\w.-]+", "_", name).strip("_") or "shift"
            try:
                for kind in ("text", "csv"):
                    q = urllib.parse.urlencode({"shift": name})
                    data = urllib.request.urlopen("%s/%s?%s" % (ICS, kind, q), timeout=30).read()
                    open(os.path.join(out, "ICS214_%s.%s" % (safe, "txt" if kind == "text" else "csv")), "wb").write(data)
                logs += 1
                summ.append(urllib.request.urlopen("%s/summary?%s" % (ICS, q), timeout=30).read().decode())
            except OSError:
                bad = name
        with open(os.path.join(out, "SUMMARY.txt"), "w") as f:      # one-page after-action summary
            f.write("ELMHR AFTER-ACTION SUMMARY\nKit: %s    Copied: %s\nNotes: %d    ICS-214 logs: %d\n\n"
                    % (socket.gethostname(), time.strftime("%Y-%m-%d %H:%M"), nn, logs))
            f.write("\n".join(summ) if summ else "No ICS-214 events in the log.\n")
        files = []                                               # read back from the stick, to confirm the copy
        for root, _, fs in os.walk(out):
            for n in sorted(fs):
                fp = os.path.join(root, n)
                files.append({"name": os.path.relpath(fp, out), "kb": max(1, round(os.path.getsize(fp) / 1024))})
        os.sync()
    except OSError as e:
        helper("eject", m["mp"])
        return {"error": "Could not write to the USB stick: %s" % e.strerror}
    e = helper("eject", m["mp"])
    where = "%s on %s" % (out[len(m["mp"]):].lstrip("/"), m["label"])
    msg = "Copied %d note(s) and %d ICS-214 log(s) to %s." % (nn, logs, where)
    if sh.get("error"):
        msg += " ICS-214 not copied: " + sh["error"]
    elif bad:
        msg += " Could not copy: " + bad
    return {"ok": True, "folder": where, "files": files,
            "msg": msg + (" Safe to remove the stick." if e.get("ok") else " Wait a moment before removing the stick.")}


MS = {"busy": False}


def mesh_script(b):
    """Net control: send a net script (ICS-214 net scripts, filled in) to the mesh, split into numbered messages."""
    if MS["busy"]:
        return {"error": "Still sending the last script to the mesh"}
    name = re.sub(r"[^\w-]", "", str(b.get("name", "")))
    s = ics("/scripts?" + urllib.parse.urlencode({"name": name, "fill": 1}))
    if s.get("error"):
        return s
    words, parts, cur = " ".join(s.get("stext", "").replace("...", " ").split()).split(" "), [], ""
    for w in words:
        if cur and len((cur + " " + w).encode()) > 180:
            parts.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        parts.append(cur)
    if not parts:
        return {"error": "That script is empty"}
    if len(parts) > 8:
        return {"error": "Too long for the mesh (%d messages). Shorten the script, or send a short summary by hand." % len(parts)}
    if len(parts) > 1:
        parts = ["(%d/%d) %s" % (i + 1, len(parts), p) for i, p in enumerate(parts)]
    first = mesh({"text": parts[0]})
    if first.get("error"):
        return first

    def rest():
        try:
            for p in parts[1:]:
                time.sleep(5)                               # gentle on the mesh: one message every 5 seconds
                mesh({"text": p})
        finally:
            MS["busy"] = False
    MS["busy"] = True
    threading.Thread(target=rest, daemon=True).start()
    return {"ok": True, "parts": len(parts)}


MESH = "http://127.0.0.1:8216/mesh"


def mesh(b=None):
    """Meshtastic messages (elmhr-mesh service, mesh-setup.sh). b: {"text"} sends, {"log": id} logs in ICS-214."""
    if not os.environ.get("MESH_PORT"):
        return {"setup": False}
    try:
        if b and "log" in b:
            m = next((x for x in mesh()["msgs"] if x["id"] == b["log"]), None)
            if not m:
                return {"error": "That message is gone. Reload the menu."}
            who = "me" if m["mine"] else m["name"]
            call = (re.findall(r"\b[A-Z0-9]{1,3}\d[A-Z]{1,4}\b", m["name"].upper()) or [""])[0] if not m["mine"] else ""
            note = "Mesh %s %s: %s" % ("sent by" if m["mine"] else "from", who, m["text"])
            r = ics("/log", {"call": call, "note": note if len(note) <= 100 else note[:97] + "..."})
            if r.get("error"):
                return r
            b = {"logged": m["id"]}
        req = urllib.request.Request(MESH, data=json.dumps(b).encode() if b else None, headers={"Content-Type": "application/json"})
        try:
            return dict(json.load(urllib.request.urlopen(req, timeout=20)), setup=True)
        except urllib.error.HTTPError as e:
            return dict(json.load(e), setup=True)
    except (OSError, ValueError):
        return {"setup": True, "connected": False, "msgs": [], "error": "The mesh service is not running (sudo systemctl restart elmhr-mesh)"}


def t14_patweb(b=None):
    """T14: start Pat's web (if VARA FM did not) and open it in Firefox (Pat forms work best there)."""
    if b and b.get("after_vara"):          # new mail: wait until VARA FM has closed, or its clean-up stops this Pat
        def later():
            for _ in range(60):
                if subprocess.run(["pgrep", "-f", "[V]ARAFM.exe"], stdout=subprocess.DEVNULL).returncode:
                    break
                time.sleep(1)
            time.sleep(5)
            t14_patweb()
        threading.Thread(target=later, daemon=True).start()
        return {"ok": True}
    if not listening(8080):
        try:
            subprocess.Popen(["pat", "http"], start_new_session=True,
                             stdout=open("/tmp/pat-http.log", "w"), stderr=subprocess.STDOUT)
        except OSError:
            return {"ok": False, "error": "Pat is not installed on this computer"}
        for _ in range(40):
            if listening(8080):
                break
            time.sleep(0.25)
        else:
            return {"ok": False, "error": "Pat did not start: " + open("/tmp/pat-http.log").read().strip()[-200:]}
    for cmd in (["firefox", "--new-tab", "http://localhost:8080/ui"], ["xdg-open", "http://localhost:8080/ui"]):
        try:
            subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True}
        except OSError:
            continue
    return {"ok": False, "error": "No browser found"}


VARA_CACHE = os.path.expanduser("~/elmhr/gateways-varafm.txt")   # same list as ELMHR Tools > VARA FM gateway
VARA_RES = "/tmp/vara-result"                                    # written by vara-fm-start.sh after the mail check


def vara_refresh():
    """T14: fresh VARA FM gateway list from Winlink (through the pat command), saved for use without internet."""
    try:
        out = subprocess.run(["pat", "rmslist", "-d", "-s", "-m", "varafm"], capture_output=True, text=True,
                             timeout=90).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    rows = []
    for line in out.splitlines():
        m = re.match(r"(\S+)\s+\[([^\]]*)\]\s+(\S+).*freq=([\d.]+)", line)
        if ":///" in line and m and m.group(3) not in ("NaN", ""):
            rows.append("%s|%s|%s|%s" % (m.group(1), m.group(4), m.group(3), m.group(2).replace(" ", "")))
    if rows:
        open(VARA_CACHE, "w").write("\n".join(rows) + "\n")
    return bool(rows)


def vara_list():
    gws = []
    try:
        for line in open(VARA_CACHE):
            c, k, d, g = (line.strip().split("|") + ["", "", "", ""])[:4]
            try:
                gws.append({"call": c, "khz": float(k), "km": round(float(d)), "grid": g})
            except ValueError:
                continue
        upd = int(os.path.getmtime(VARA_CACHE))
    except OSError:
        upd = None
    gws.sort(key=lambda x: x["km"])
    res = ""
    try:
        if os.path.getmtime(VARA_RES) > time.time() - 3600:
            res = open(VARA_RES).read().strip()
    except OSError:
        pass
    return {"list": [x for x in gws if x["km"] <= MAXKM] or gws[:5], "updated": upd, "maxkm": MAXKM,
            "running": listening(8300), "result": res, "new": max(0, inbox_n() - VSTART["n"]) if res else 0}


VARA_TERM = "/tmp/elmhr-vara-term.pid"
VSTART = {"n": 0}


def inbox_n():
    """Messages in Pat's inbox on this computer (any callsign)."""
    import glob
    return len(glob.glob(os.path.expanduser("~/.local/share/pat/mailbox/*/in/*.b2f")))   # the terminal window of the last VARA FM mail check


def stop_vara():
    """T14: end any VARA FM session started here: its terminal window, VARA FM and Pat."""
    try:
        pid = int(open(VARA_TERM).read())
        try:
            os.killpg(pid, signal.SIGTERM)
        except OSError:
            os.kill(pid, signal.SIGTERM)
    except (OSError, ValueError):
        pass
    subprocess.run(["pkill", "-f", "VARAFM.exe"])
    subprocess.run(["pkill", "-x", "pat"])
    for _ in range(15):
        if not listening(8300) and not listening(8080):
            break
        time.sleep(1)
    time.sleep(1)


def vara_connect(b):
    g = next((x for x in vara_list()["list"] if x["call"] == b.get("call") and abs(x["khz"] - float(b.get("khz") or 0)) < 0.01), None)
    if not g:
        return {"ok": False, "error": "That gateway is not in the list."}
    if CONN.get("state") == "busy":
        return {"ok": False, "error": "A packet mail check is still running. Please wait."}
    try:
        os.remove(VARA_RES)
    except OSError:
        pass
    yaac(False, True)                      # APRS map off: VARA FM needs the radio and its sound card
    subprocess.run(["pkill", "-x", "direwolf"])
    stop_vara()                            # an earlier VARA FM window still open: close it first
    VSTART["n"] = inbox_n()
    # the window closes by itself after the mail check (good or not), so no VARA FM is left running
    cmd = ("echo $$ > /tmp/elmhr-vara-term.pid; VARA_FREQ=%d VARA_GW=%s ELMHR_AUTOCLOSE=1 \"$HOME/elmhr/vara-fm-start.sh\"; sleep 3"
           % (int(round(g["khz"] * 1000)), g["call"]))
    try:
        subprocess.Popen(["x-terminal-emulator", "-e", "bash", "-c", cmd], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        return {"ok": False, "error": "Could not open a terminal: %s" % e}
    return {"ok": True}


PIADDR = os.path.expanduser("~/elmhr/.pi-addr")   # same file as ELMHR Tools > Sync to Go-Kit Pi


VARA_C = os.path.expanduser("~/.wine-vara/drive_c")


def vara_versions():
    """T14: VARA FM versions kept side by side by vara-fm-version.sh (C:\\VARA FM is a link to the chosen one)."""
    link, vdir = os.path.join(VARA_C, "VARA FM"), os.path.join(VARA_C, "VARA-FM-versions")
    if not os.path.islink(link):
        return {"setup": False, "running": listening(8300)}
    vs = sorted((d for d in os.listdir(vdir) if os.path.isfile(os.path.join(vdir, d, "VARAFM.exe"))), reverse=True) \
        if os.path.isdir(vdir) else []
    return {"setup": True, "current": os.path.basename(os.readlink(link).rstrip("/")), "versions": vs,
            "running": listening(8300)}


def vara_pick(b):
    v = str(b.get("version", ""))
    info = vara_versions()
    if not info["setup"] or v not in info.get("versions", []):
        return {"ok": False, "error": "That VARA FM version is not installed"}
    if info["running"]:
        return {"ok": False, "error": "VARA FM is running. Close its window first, then pick the version."}
    link = os.path.join(VARA_C, "VARA FM")
    tmp = link + ".new"
    try:
        if os.path.lexists(tmp):
            os.remove(tmp)
        os.symlink(os.path.join(VARA_C, "VARA-FM-versions", v), tmp)
        os.replace(tmp, link)
    except OSError as e:
        return {"ok": False, "error": "Could not switch: %s" % e}
    return {"ok": True, "current": v}


def pi_addr():
    try:
        return open(PIADDR).read().strip() or "don@elmhr-pi.local"
    except OSError:
        return "don@elmhr-pi.local"


def sync_pi(b):
    """T14: run sync-to-pi.sh in a terminal window so the operator sees each step."""
    a = (b.get("addr") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+", a):
        return {"ok": False, "error": "Give the Pi as user@address, e.g. don@elmhr-pi.local or don@192.168.1.28"}
    sh = os.path.expanduser("~/elmhr/sync-to-pi.sh")
    if not os.path.exists(sh):
        return {"ok": False, "error": "sync-to-pi.sh is missing. Run the T14 screen installer again."}
    open(PIADDR, "w").write(a + "\n")
    cmd = 'bash "%s" "%s"; echo; read -rp "Press Enter to close..."' % (sh, a)
    try:
        subprocess.Popen(["x-terminal-emulator", "-e", "bash", "-c", cmd], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        return {"ok": False, "error": "Could not open a terminal: %s" % e}
    return {"ok": True}


def _pat_err(e):
    """Pat's own error text from a failed /api/connect."""
    try:
        body = e.read().decode(errors="replace").strip()
        j = json.loads(body)
        body = j.get("error") or j.get("Error") or body
    except (ValueError, AttributeError, OSError):
        pass
    return str(body or e)[:200]


def _done(state, text):
    CONN.update(state=state, text=text, t=int(time.time()))


def _t14_connect(g):
    """T14: Direwolf comes from packet-up.sh; Pat's web is used if VARA FM started it, else the pat command."""
    if listening(8300):                    # a VARA FM session holds the radio and sound card: end it
        CONN["text"] = "Closing VARA FM first..."
        stop_vara()
    if not listening(8000):
        CONN["text"] = "Starting the packet modem (Direwolf)..."
        r = subprocess.run([os.path.expanduser("~/elmhr/packet-up.sh")], capture_output=True, text=True, timeout=60)
        if r.returncode:
            return _done("bad", "Packet modem did not start: " + (r.stdout + r.stderr).strip().splitlines()[-1:][0]
                         if (r.stdout + r.stderr).strip() else "Packet modem did not start")
    if not tune(int(round(g["khz"] * 1000)), DATA_MODE):
        return _done("bad", "The radio did not answer. Is it turned on?")
    url = g["url"].replace("ax25://", "ax25+agwpe://", 1)
    box = os.path.expanduser("~/.local/share/pat/mailbox/%s/in" % pat_cfg().get("mycall", "").upper())
    before = len(os.listdir(box)) if os.path.isdir(box) else 0
    try:
        dwpos = os.path.getsize("/tmp/direwolf.log")
    except OSError:
        dwpos = 0
    CONN["text"] = "Connecting to %s on %.3f MHz. This takes 1 to 3 minutes..." % (g["call"], g["khz"] / 1000)
    err = ""
    if listening(8080):
        try:
            urllib.request.urlopen(PAT + "/api/connect?url=" + urllib.parse.quote(url, safe=""), timeout=900)
        except urllib.error.HTTPError as e:
            err = _pat_err(e)
    else:
        r = subprocess.run(["pat", "connect", url], capture_output=True, text=True, timeout=900)
        if r.returncode:
            tail = (r.stdout + r.stderr).strip().splitlines()
            err = tail[-1] if tail else "no connection"
    n = max(0, (len(os.listdir(box)) if os.path.isdir(box) else 0) - before)
    if err:
        try:
            with open("/tmp/direwolf.log", errors="replace") as f:
                f.seek(dwpos)
                linked = ("Connected to " + g["call"]) in f.read()
        except OSError:
            linked = False
        if not linked:
            return _done("bad", "%s did not answer. Try again, or tap the next gateway. (Pat: %s)" % (g["call"], err))
        if n:
            MAIL.update(n=MAIL["n"] + n, call=g["call"], t=int(time.time()))
        return _done("warn", "Connected to %s and exchanged mail (%d new), but the session ended early: %s. "
                     "Check Pat's Outbox: anything still there was not sent." % (g["call"], n, err))
    if n:
        MAIL.update(n=MAIL["n"] + n, call=g["call"], t=int(time.time()))
    _done("ok", "Mail checked through %s: %d new message%s." % (g["call"], n, "" if n == 1 else "s"))


def _connect(g):
    try:
        if T14:
            return _t14_connect(g)
        if active("elmhr-direwolf") != "active":
            CONN["text"] = "Starting the packet modem..."
            sudo(SYSTEMCTL, "start", "elmhr-direwolf")
            time.sleep(5)
        if not tune(int(round(g["khz"] * 1000)), DATA_MODE):
            return _done("bad", "The radio did not answer. Is it turned on?")
        CONN["text"] = "Connecting to %s on %.3f MHz. This takes 1 to 3 minutes..." % (g["call"], g["khz"] / 1000)
        t0 = int(time.time()) - 2
        try:
            r = urllib.request.urlopen(PAT + "/api/connect?url=" + urllib.parse.quote(g["url"], safe=""), timeout=900)
        except urllib.error.HTTPError as e:
            # Pat reports an error also when the gateway hangs up at the end; Direwolf's log tells if we linked
            log = subprocess.run(["journalctl", "-u", "elmhr-direwolf", "--since", "@%d" % t0, "--no-pager", "-o", "cat"],
                                 capture_output=True, text=True).stdout
            if ("Connected to " + g["call"]) not in log:
                return _done("bad", "%s did not answer. Try again, or tap the next gateway. (Pat: %s)" % (g["call"], _pat_err(e)))
            return _done("warn", "Connected to %s and exchanged mail, but the session ended early: %s. "
                                 "Check Pat's Outbox: anything still there was not sent." % (g["call"], _pat_err(e)))
        n = (json.load(r) or {}).get("NumReceived", 0)
        if n:
            MAIL.update(n=MAIL["n"] + n, call=g["call"], t=int(time.time()))
        _done("ok", "Mail checked through %s: %d new message%s." % (g["call"], n, "" if n == 1 else "s"))
    except Exception as e:  # noqa: BLE001
        _done("bad", "Could not connect: %s" % e)


def connect(call, khz):
    g = next((x for x in gateways()["list"] if x["call"] == call and abs(x["khz"] - float(khz)) < 0.01), None)
    if not g:
        return {"ok": False, "error": "That gateway is not in the list."}
    with CONN_LOCK:
        if CONN["state"] == "busy":
            return {"ok": False, "error": "Already connecting, please wait."}
        CONN.clear()
        CONN.update(state="busy", call=call, text="Tuning the radio...", t=int(time.time()))
    threading.Thread(target=_connect, args=(g,), daemon=True).start()
    return {"ok": True}


CLOCK_OK = os.path.expanduser("~/elmhr/.clock-ok")   # holds the boot id of the start whose clock was checked


def boot_id():
    return open("/proc/sys/kernel/random/boot_id").read().strip()


def clock_checked():
    """True once the clock was checked/set since this start (no clock battery: every start can be wrong)."""
    try:
        if open(CLOCK_OK).read().strip() == boot_id():
            return True
    except OSError:
        pass
    r = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], capture_output=True, text=True)
    return r.stdout.strip() == "yes"


def mark_clock():
    with open(CLOCK_OK, "w") as f:
        f.write(boot_id() + "\n")


def set_clock(b):
    """Set the Pi clock to a time read off a watch or radio: {"date": "2026-12-07", "time": "14:05", "zone": "local"|"utc"}."""
    if b.get("confirm"):                      # "The Pi clock is right"
        mark_clock()
        return {"ok": True, "now": int(time.time())}
    try:
        t = time.strptime("%s %s" % (b.get("date", ""), b.get("time", "")), "%Y-%m-%d %H:%M")
    except ValueError:
        return {"ok": False, "error": "Type the date and the time (hours:minutes)"}
    secs = int(calendar.timegm(t) if b.get("zone") == "utc" else time.mktime(t))
    if not sudo("/usr/local/bin/elmhr-setclock", str(secs)):
        return {"ok": False, "error": "Could not set the clock (update the go-kit: pi-install.sh)"}
    mark_clock()
    return {"ok": True, "now": int(time.time())}


STOCK_LOG = "/tmp/stock-up.log"
STOCK = {"p": None}


def stock_up(start):
    """Pi: stock itself for the field from the internet (stock-up.sh), no home computer needed."""
    p = STOCK["p"]
    running = bool(p and p.poll() is None)
    if start and not running:
        STOCK["p"] = subprocess.Popen(["bash", os.path.join(os.path.expanduser("~/elmhr"), "stock-up.sh")],
                                      stdout=open(STOCK_LOG, "w"), stderr=subprocess.STDOUT, start_new_session=True)
        running = True
    try:
        log = open(STOCK_LOG).read()
    except OSError:
        log = ""
    lines = [l.strip() for l in log.splitlines() if l.strip()]
    return {"running": running, "log": lines[-14:], "rc": None if running or not p else p.returncode}


def last_sync():
    """What sync-to-pi.sh on the T14 last copied here (gateways, terrain, sunspots, lists)."""
    try:
        return json.load(open(os.path.expanduser("~/elmhr/.last-sync.json")))
    except (OSError, ValueError):
        return None


GPS = {"present": False}                      # USB GPS through gpsd (Pi only): position, satellites, clock


def grid6(lat, lon):
    """Maidenhead grid square, 6 characters (e.g. CN86nr)."""
    lon, lat = lon + 180, lat + 90
    return "%s%s%d%d%s%s" % (chr(65 + int(lon // 20)), chr(65 + int(lat // 10)), int(lon % 20 // 2), int(lat % 10),
                             chr(97 + int(lon % 2 * 12)), chr(97 + int(lat % 1 * 24)))


def gps_watch():
    """Background: read gpsd (port 2947). Keeps GPS up to date and sets the clock from GPS once per start."""
    import socket
    while True:
        try:
            with socket.create_connection(("127.0.0.1", 2947), timeout=10) as sk:
                sk.sendall(b'?WATCH={"enable":true,"json":true}\n')
                buf = b""
                while True:
                    d = sk.recv(4096)
                    if not d:
                        break
                    buf += d
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        try:
                            m = json.loads(line)
                        except ValueError:
                            continue
                        gps_msg(m)
        except OSError:
            pass
        GPS.clear()
        GPS["present"] = False
        time.sleep(15)


def gps_msg(m):
    c = m.get("class")
    if c == "DEVICES":
        GPS["present"] = bool(m.get("devices"))
    elif c == "DEVICE":
        GPS["present"] = bool(m.get("activated"))          # 0 when the GPS was unplugged
    elif c == "SKY":
        sats = m.get("satellites") or []
        if sats or "nSat" in m:            # u-blox: some SKY reports carry only accuracy figures, no satellites
            GPS["sats"] = m.get("uSat", sum(1 for x in sats if x.get("used")))
            GPS["seen"] = m.get("nSat", len(sats))
    elif c == "TPV":
        GPS["present"] = True
        GPS["fix"] = int(m.get("mode", 0)) >= 2 and "lat" in m and "lon" in m
        GPS["t"] = int(time.time())
        if GPS["fix"]:
            GPS.update(lat=round(m["lat"], 5), lon=round(m["lon"], 5), grid=grid6(m["lat"], m["lon"]),
                       alt=round(m["altHAE"] if "altHAE" in m else m.get("alt", 0)) if ("altHAE" in m or "alt" in m) else None)
            gps_clock(m.get("time", ""))


def gps_clock(iso):
    """Set the Pi clock from GPS time once per start (no internet needed)."""
    if GPS.get("clock") or not iso:
        return
    try:
        secs = calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return
    if clock_checked() and abs(secs - time.time()) < 2:
        GPS["clock"] = True
        return
    if abs(secs - time.time()) < 2 or sudo("/usr/local/bin/elmhr-setclock", str(secs)):
        mark_clock()
        GPS["clock"] = True


def gps_state():
    g = dict(GPS)
    if g.get("t") and time.time() - g["t"] > 30:       # gpsd quiet: GPS unplugged
        g["fix"] = False
    return g


def usb_vendors():
    out = set()
    for f in glob.glob("/sys/bus/usb/devices/*/idVendor"):
        try:
            out.add(open(f).read().strip().lower())
        except OSError:
            pass
    return out


def sensors():
    """Check my sensors: is each optional sensor plugged in, set up and giving readings? ok / warn / bad / off."""
    res = []
    g, ublox = gps_state(), "1546" in usb_vendors()
    if g.get("fix"):
        res.append(("GPS", "ok", "Working: %s, %d satellites in use%s" % (g.get("grid", ""), g.get("sats", 0),
                                                                     ", clock set by GPS" if g.get("clock") else "")))
    elif not ublox:
        res.append(("GPS", "off", "Not plugged in (only u-blox USB GPS work: lsusb shows 1546)"))
    elif not GPS.get("present") and not g.get("t"):
        res.append(("GPS", "bad", "Plugged in, but the GPS service is not answering: sudo systemctl restart gpsd"))
    else:
        res.append(("GPS", "warn", "Plugged in, searching: %d satellites seen. Put it where it sees the sky (first fix up to 5 min)"
                    % g.get("seen", 0)))
    if os.environ.get("ELMHR_WEATHER") != "bme280":
        res.append(("Weather", "off", "Not set up (bash ~/elmhr-gokit/tools/weather-setup.sh)"))
    else:
        WX["t"] = 0
        w = weather()
        if not w or w.get("temp_c") is None:
            res.append(("Weather", "bad", "Set up, but no reading: check the 4 wires (pins 1, 6, 3, 5)"))
        elif w.get("hum") is None:
            res.append(("Weather", "warn", "Working, but it is a BMP280 (no humidity): %d F, %.2f inHg"
                        % (round(w["temp_c"] * 9 / 5 + 32), w["hpa"] * 0.02953)))
        else:
            res.append(("Weather", "ok", "Working: %d F, %d%% humidity, %.2f inHg at the kit"
                        % (round(w["temp_c"] * 9 / 5 + 32), w["hum"], w["hpa"] * 0.02953)))
    mp = os.environ.get("MESH_PORT", "")
    hub = elmhr_usb.hub_power(mp) if mp and os.path.exists(mp) else ""
    if not mp:
        w = elmhr_usb.warning()
        res.append(("Mesh radio", "bad", w) if w else ("Mesh radio", "off", "Not set up (bash ~/elmhr-gokit/tools/mesh-setup.sh)"))
    elif hub in ("direct", "unpowered"):
        res.append(("Mesh radio", "bad", "Plugged %s. Unplug it and use a powered USB hub: the Pi's USB power is not enough"
                    % ("straight into the Pi" if hub == "direct" else "into a hub with no power supply")))
    else:
        m = mesh()
        if m.get("error") and "not running" in m["error"]:
            res.append(("Mesh radio", "bad", m["error"]))
        elif not m.get("connected"):
            res.append(("Mesh radio", "bad", "Set up, but the Meshtastic radio is not connected: is it plugged in and on?"))
        else:
            res.append(("Mesh radio", "ok", "Connected" + (" as %s" % m["me"] if m.get("me") else "")))
    n = elmhr_usb.overloads()
    res.append(("USB power", "bad", "Overloaded %d time(s) since the Pi started: the USB ports switched off and on. "
                "Something draws too much power (a mesh radio or charging device): put it on a powered USB hub" % n)
               if n else ("USB power", "ok", "No overloads since the Pi started"))
    return {"sensors": [{"name": a, "state": b, "text": c} for a, b, c in res]}


TOUCH_OFF = "/etc/udev/rules.d/90-elmhr-touch-off.rules"


def touch_set(on):
    """Touchscreen on/off (mouse and keyboard keep working). Takes full effect after a restart."""
    if not sudo("/usr/local/bin/elmhr-touch", "on" if on else "off"):
        return {"ok": False, "error": "Could not change the touchscreen (update the go-kit: run install.sh again)"}
    return {"ok": True, "touch": on}


def status():
    out, rc = rig("f", "m") if not MANUAL else ([], 1)
    freq = int(out[0]) if rc == 0 and out and out[0].isdigit() else None
    log = subprocess.run(["journalctl", "-u", "elmhr-direwolf", "-n", "300", "--no-pager", "-o", "short-unix"],
                         capture_output=True, text=True).stdout
    lv = re.findall(r"^(\d+)\.\d+ .*audio level = (\d+)", log, re.M)
    try:
        urllib.request.urlopen("http://127.0.0.1:3000/api/health", timeout=2)
        logbook = "active"
    except OSError:
        logbook = "down"
    if T14:                                # Direwolf writes its log to /tmp/direwolf.log on the T14
        try:
            log = open("/tmp/direwolf.log", errors="replace").read()[-20000:]
            mt = int(os.path.getmtime("/tmp/direwolf.log"))
            lv = [(str(mt), x) for x in re.findall(r"audio level = (\d+)", log)] if listening(8000) else []
        except OSError:
            lv = []
    services = {name: active(s) for s, name in SERVICES.items()}
    services["Logbook"] = logbook
    cfg = pat_cfg()
    return {"freq": freq, "mode": out[1] if rc == 0 and len(out) > 1 else "",
            "level": int(lv[-1][1]) if lv else None, "level_age": int(time.time()) - int(lv[-1][0]) if lv else None,
            "services": services, "power": {} if T14 else elmhr_collect.power(), "site": "t14" if T14 else "pi", "conn": CONN, "mail": MAIL,
            "warn_pct": WARN_PCT, "off_pct": OFF_PCT, "alerts": ALERTS,
            "yeti": None if T14 else elmhr_tools.yeti(), "sync": None if T14 else last_sync(), "clock_ok": T14 or clock_checked(), "now": int(time.time()), "job": elmhr_tools.JOB,
            "pw_saved": bool(cfg.get("secure_login_password")), "call": cfg.get("mycall", ""), "manual": MANUAL,
            "gps": None if T14 else gps_state(), "touch": T14 or not os.path.exists(TOUCH_OFF), "weather": weather(), "ver": VERSION,
            "usbw": "" if T14 else elmhr_usb.warning(os.environ.get("MESH_PORT", "")), "usbover": 0 if T14 else elmhr_usb.overloads()}


def ics(path, body=None):
    """Talk to the ICS-214 kit's service (port 8214 on this Pi). Returns its JSON, or {"error": ...}."""
    req = urllib.request.Request(ICS + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=15))
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except ValueError:
            return {"error": "ICS-214 log error %d" % e.code}
    except OSError:
        return {"error": "The ICS-214 log is not running (Logbook)."}


def net(b):
    a, call = b.get("action"), str(b.get("call", "")).strip().upper()
    if a == "start":
        name = str(b.get("name", "")).strip() or "Net"
        return ics("/shift", {"action": "start", "name": name, "mode": "inout", "team": str(b.get("team", ""))})
    if a == "end":
        return ics("/shift", {"action": "end"})
    if a == "checkin":
        return ics("/checkin", {"call": call})
    if a == "note":
        return ics("/log", {"call": call, "note": str(b.get("note", ""))})
    if a == "sort":
        return ics("/roster", {"action": "sort", "team": str(b.get("team", "")), "sort": str(b.get("sort", ""))})
    return {"error": "unknown action"}


def chan(b, local):
    """Put the radio on an incident channel and note it in the ICS-214 log."""
    try:
        inc, c = elmhr_ics205.find(str(b.get("incident", "")), int(b.get("i", -1)))
    except ValueError:
        inc = c = None
    if not c:
        return {"ok": False, "error": "That channel is gone. Reload the menu."}
    if c["can"] == "none":
        return {"ok": False, "error": "The %s cannot receive this channel (digital, or outside its range)." % RADIO}
    label = "%s%s %s MHz" % (c["function"] or "Channel", " (%s)" % c["name"] if c["name"] else "", c["rx"])
    if not MANUAL:
        for st in elmhr_ics205.rig_steps(c):
            _, rc = rig(*st)
            if rc and st[0] in ("V", "M", "F"):
                return {"ok": False, "error": "The radio did not answer. Is it turned on?"}
        yaac(False, local)                     # off the APRS channel: close the APRS map
    r = ics("/log", {"call": pat_cfg().get("mycall", ""), "note": "Radio to %s, incident %s" % (label, inc["name"])})
    return {"ok": True, "label": label, "can": c["can"], "manual": MANUAL, "logged": not r.get("error")}


ADMIN = {
    "restart_radio": [SYSTEMCTL, "restart", RIG_SVC],
    "restart_packet": [SYSTEMCTL, "restart", "elmhr-direwolf"],
    "restart_winlink": [SYSTEMCTL, "restart", "pat@" + USER],
    "reboot": [SHUTDOWN, "-r", "now"],
}


def admin(b):
    if T14:                                # no PIN on the T14: only these two
        if b.get("action") == "refresh":
            v = vara_refresh()
            d = gateways(refresh=True)
            if v and d["saved"]:
                return {"ok": False, "error": "VARA FM list updated, packet list not: %s" % (d.get("error") or "?")}
            return {"ok": not d["saved"], "error": (d.get("error") or "No new list") + ". Kept the saved list."}
        if b.get("action") == "restart_radio":
            return {"ok": subprocess.run([SYSTEMCTL, "--user", "restart", RIG_SVC]).returncode == 0}
        return {"ok": False, "error": "Not on the T14"}
    if not PIN or str(b.get("pin", "")) != PIN:
        time.sleep(1.5)                    # slow down guessing
        return {"ok": False, "error": "Wrong PIN"}
    a = b.get("action")
    if a == "check":
        return {"ok": True}
    if a == "exit_kiosk":                  # close the full-screen menu on the Pi's own screen
        r = subprocess.run(["pkill", "-f", "chromium.*--kiosk"], capture_output=True)
        return {"ok": r.returncode == 0, "error": "The full-screen menu is not open on the Pi's screen"}
    if a == "refresh":
        d = gateways(refresh=True)
        return {"ok": not d["saved"], "error": "No internet: kept the saved list"}
    if a in ("touch_on", "touch_off"):
        return touch_set(a == "touch_on")
    if a in ADMIN:
        return {"ok": sudo(*ADMIN[a])}
    return {"ok": False, "error": "unknown action"}


PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>ELMHR go-kit</title><style>
html,body{overflow-x:hidden;max-width:100vw;touch-action:manipulation;-webkit-user-select:none;user-select:none}input,select{-webkit-user-select:text;user-select:text}
body{margin:0;background:#0d0e12;color:#eee;font:20px system-ui,sans-serif;max-width:720px;margin:auto}
body.night{filter:grayscale(1) sepia(1) saturate(6) hue-rotate(-50deg) brightness(.55)}
header{display:flex;align-items:center;gap:10px;padding:12px 14px;border-bottom:1px solid #2a2d35}
header h1{font-size:22px;margin:0;flex:1}#clk{font-size:16px;color:#aab;text-align:right;line-height:1.25}
.nb{width:auto;min-height:48px;padding:6px 14px;background:#2a2d35;font-size:16px;text-align:center}
.st{padding:12px 14px;display:grid;grid-template-columns:1fr 1fr;gap:10px}.box{background:#181b21;border-radius:12px;padding:12px}
.k{color:#9aa0aa;font-size:15px}.v{font-size:26px;font-weight:700;margin-top:2px}.sm{font-size:17px;margin-top:4px}
.ok{color:#73bf69}.btn.cur{background:#1d3b2a;border:2px solid #73bf69}.bad{color:#ff5a6a}.warn{color:#f5b73b}
.msg{margin:4px 14px;padding:12px 14px;border-radius:12px;background:#181b21;font-size:20px;display:none}
.msg.ok,.msg.bad,.msg.warn{display:block}
h2{font-size:18px;color:#9aa0aa;margin:18px 14px 6px;text-transform:uppercase;letter-spacing:.05em}
.btns{padding:0 14px;display:grid;gap:10px}
button,a.btn{display:block;box-sizing:border-box;width:100%;min-height:76px;border:0;border-radius:12px;background:#2f63c9;color:#fff;
font:600 22px system-ui,sans-serif;text-align:left;padding:12px 18px;text-decoration:none}
button small,a.btn small{display:block;font-weight:400;opacity:.85;font-size:16px;margin-top:2px}
button.gw{background:#1f7a4d}.gw.vara{background:#0e6b6b}#chans button{text-align:left;background:#14466e}#chans button.on{background:#1f7a4d;outline:3px solid #7fd19b}
#chans button.listen{background:#4a4f5c}#chans button.none{background:#2a2d35;color:#8a8f99}
.irow{border:2px solid #3a3f4b;border-radius:12px;padding:8px;display:grid;grid-template-columns:1fr 1fr;gap:6px}.irow input,.irow select{min-height:52px;font-size:18px}button.gw span{float:right;font-weight:400}button.voice{background:#5a3fa0}
a.btn{background:#2a2d35}button.off{background:#8a1f2b}button.adv{background:#2a2d35;min-height:56px;font-size:18px}
#adv{display:none}#adv button{background:#3a3f4b}.info{padding:4px 14px;font-size:16px;color:#aab}
.foot{color:#777;font-size:13px;text-align:center;padding:18px}
.banner{display:none;margin:10px 14px 0;padding:16px 18px;border-radius:14px;font:700 24px system-ui,sans-serif;line-height:1.3}
.banner small{display:block;font-weight:400;font-size:18px;margin-top:4px}
#batt,.banner.red{background:#8a1f2b;color:#fff}.banner.amber{background:#f5b73b;color:#111}.banner.gps{background:#1e3a5f;color:#fff;font-size:20px}#mail{background:#f5b73b;color:#111;cursor:pointer}#sync{display:block;font-size:15px;padding:8px 12px}#sync.ok{background:#1d3b2a;color:#cfe9d8}
input{box-sizing:border-box;width:100%;min-height:60px;border-radius:12px;border:2px solid #3a3f4b;background:#181b21;color:#fff;
font:22px system-ui,sans-serif;padding:8px 14px}
.grid{padding:0 14px 10px;display:grid;grid-template-columns:1fr 1fr;gap:8px}
.grid button{min-height:64px;background:#2a2d35;font-size:20px;padding:8px 12px}.grid button.in{background:#1f7a4d}
select{box-sizing:border-box;width:100%;min-height:60px;border-radius:12px;border:2px solid #3a3f4b;background:#181b21;color:#fff;font:20px system-ui,sans-serif;padding:8px 10px}
button.tool{background:#6b4a14}.subh{margin:14px 0 2px;color:#e6b35a;font-weight:700;font-size:17px;letter-spacing:.5px}pre#toolout{margin:10px 14px;padding:12px;background:#181b21;border-radius:12px;font:14px monospace;white-space:pre;overflow-x:auto;display:none}
#toolfiles{padding:0 14px;display:grid;grid-template-columns:1fr 1fr;gap:8px}#toolfiles img{width:100%;max-height:420px;object-fit:contain;background:#fff;border-radius:8px}
#toolfiles a{color:#8ab4ff;font-size:17px}.t14 .pionly{display:none!important}.t14only{display:none}.t14 .t14only{display:grid;margin-top:10px}
.t14 button,.t14 .btn,.t14 select{cursor:pointer}</style></head><body>
<header><h1>ELMHR Go-Kit <span id="call"></span> <small id="ver" style="font-size:.55em;opacity:.7"></small></h1><div id="clk"></div><button class="nb" onclick="night()">Night</button></header>
<div id="bootsens" style="display:none;margin:10px 14px 0;border:3px solid #3a6ea5;border-radius:14px;padding:10px"><div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px"><b style="font:700 20px system-ui,sans-serif">Sensors at start-up</b><button class="adv" style="min-height:48px;width:auto;padding:0 18px" onclick="$('bootsens').style.display='none'">Hide</button></div><div id="bootlist" style="display:grid;gap:8px"></div></div>
<div class="pionly"><div class="banner red" id="usbw"></div><div class="banner red" id="usbo" style="cursor:pointer" onclick="USBHIDE=USBN;this.style.display='none'"></div><div class="banner" id="yeti"></div><div class="banner" id="heat"></div><div class="banner" id="v12"></div><div class="banner" id="batt"></div><div class="banner gps" id="gps"></div><div class="banner gps" id="wx"></div><div class="btns" id="wxlogb" style="display:none;margin-top:10px"><button class="adv" onclick="wxLog()">Log the weather<small>puts the reading in the ICS-214 log</small></button></div></div><div class="banner" id="mail" onclick="seen()"></div><div id="onch" style="display:none;margin:10px 14px 0;padding:12px 18px;border-radius:14px;cursor:pointer" onclick="$('incsel').scrollIntoView({block:'center'})"></div><div class="banner amber pionly" id="clockw" onclick="ckOpen(1)" style="cursor:pointer">&#9888; The Pi has restarted and its clock has not been checked. Log times may be wrong.<small>Tap here to check the time.</small></div><div class="banner pionly" id="sync"></div>
<div class="st"><div class="box"><div class="k">Radio</div><div class="v" id="f">-</div><div class="sm" id="m">-</div></div>
<div class="box"><div class="k">Systems</div><div class="sm" id="s">checking...</div><div class="sm" id="pw"></div></div></div>
<div class="msg" id="msg"></div>
<h2>Incident channels (ICS-205)</h2><div class="info" id="incinfo">Loading...</div>
<div class="btns"><select id="incsel" onchange="incPick()"></select></div>
<div id="incins" style="display:none;margin:0 14px 10px;padding:12px 14px;border-radius:12px;background:#2b2410;border:2px solid #f5b73b;font-size:19px;line-height:1.35"></div>
<div class="grid" id="chans"></div>
<div class="grid"><button onclick="incEdit(0)">New incident</button><button onclick="incEdit(1)">Edit this incident</button></div>
<div id="incform" style="display:none" class="btns"><input id="iname" placeholder="Incident name, e.g. Centralia flood drill">
<div class="info" style="padding:0">Operational period: from / to (to may be blank)</div>
<div class="grid" style="padding:0"><input id="ifrom" type="datetime-local"><input id="ito" type="datetime-local"></div>
<textarea id="iins" rows="3" placeholder="Special instructions (optional), one per line, e.g. Net control is the EOC" style="box-sizing:border-box;width:100%;border-radius:12px;border:2px solid #3a3f4b;background:#181b21;color:#fff;font:20px system-ui,sans-serif;padding:8px 14px"></textarea>
<div id="irows"></div><button class="adv" onclick="incRow()">+ Add a channel</button>
<div class="info" style="padding:0">TX MHz blank = simplex. Tone = the CTCSS (PL) tone the repeater needs. Non-ham channels (police, fire, NWS) are listen only.</div>
<button class="gw" onclick="incSave()">Save incident</button>
<div class="grid" style="padding:0"><button class="adv" onclick="$('incform').style.display='none'">Cancel</button><button class="off" onclick="incDel()">Delete incident</button></div></div>
<h2>Check Winlink mail</h2><div class="info" id="gwinfo">Loading gateways...</div><div class="btns" id="gws"></div>
<div class="t14only" style="display:none" id="varabox"><h2>Check mail by VARA FM</h2><div class="info" id="vinfo"></div><div class="info" id="vres"></div><div class="btns" id="vgws"></div></div>
<h2>Net check-in</h2><div class="info" id="netinfo">Loading the net...</div>
<div class="btns" id="netstart" style="display:none"><input id="netname" placeholder="Net name, e.g. Centralia ARES net">
<select id="netteam"></select>
<button onclick="netGo('start')">Start the net<small>opens a new ICS-214 log</small></button></div>
<div id="netrun" style="display:none"><div class="btns"><input id="nfind" placeholder="Find: type part of a call, name or role" autocapitalize="characters" autocomplete="off" oninput="netShow()" onkeydown="if(event.key==='Enter')netFindGo()">
<select id="nsort" onchange="netSort()"><option value="suffix">Order: by suffix (ROJ, K...)</option><option value="team">Order: as entered in the team</option><option value="call">Order: by call sign A-Z</option></select></div>
<div class="info" id="nfound" style="display:none"></div><div class="grid" id="roster"></div>
<div class="btns"><input id="nc" placeholder="Callsign" autocapitalize="characters" autocomplete="off">
<input id="nn" placeholder="Note (optional)" maxlength="100">
<button class="gw" onclick="logIt()">Log it<small>check-in, or the note if you typed one</small></button>
<button class="adv" onclick="netGo('end')">End the net</button></div></div>
<div id="radiowrap"><h2>Radio</h2><div class="btns" id="modes"></div></div>
<div id="meshbox" style="display:none"><h2>Mesh messages (Meshtastic)</h2><div class="info" id="meshinfo"></div>
<div class="btns"><input id="mtext" placeholder="Message to the mesh (main channel)" maxlength="200" onkeydown="if(event.key==='Enter')meshSend()">
<button class="gw" onclick="meshSend()">Send to the mesh<small>main channel, everyone on it sees it</small></button></div>
<div class="btns" id="meshscr" style="margin-top:10px"></div><div class="btns" id="meshlist"></div></div>
<h2>Notes</h2><div class="info" id="noteinfo">Your own notes, saved on the kit. Not in the ICS-214 log unless you tap Log it.</div>
<div class="btns"><textarea id="notetxt" rows="7" placeholder="Type a note..." oninput="noteDirty()" style="box-sizing:border-box;width:100%;border-radius:12px;border:2px solid #3a3f4b;background:#181b21;color:#fff;font:20px system-ui,sans-serif;padding:10px 14px;-webkit-user-select:text;user-select:text"></textarea>
<button class="gw" onclick="noteSave()">Save the note<small id="notestate">new note</small></button>
<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px"><button class="adv" onclick="noteNew()">New note<small>clears the box</small></button>
<button class="adv" onclick="noteLog()">Log it in ICS-214<small>the start of the note goes in the log</small></button></div>
<button class="adv" id="noteed" style="display:none" onclick="noteEdit()">Open in Text Editor<small>for long notes, on this screen</small></button></div>
<div class="btns" id="notelist" style="margin-top:10px"></div>
<h2>Field tools</h2><div class="info" id="toolinfo">Loading tools...</div>
<div class="btns" id="toolbox" style="display:none"><select id="spot" onchange="pick()"></select>
<input id="where" placeholder="Where? 46.6123, -123.2345 or grid CN86">
<div class="info" style="padding:0" id="whereinfo">Blank = your Pat grid square. Copy the numbers from Google Maps by long-pressing a spot.</div>
<div class="grid" style="padding:0"><button onclick="spotSave()">Save this spot</button><button onclick="spotDel()">Forget spot</button></div>
<button class="gw pionly" id="gpsspot" style="display:none" onclick="gpsSpot()">Save my GPS spot<small>names where the kit is now, for the tools below</small></button>
<div id="spotrpt" style="display:none"><div class="info" style="padding:0" id="srinfo"></div><div class="grid" style="padding:0" id="srlist"></div>
<div class="grid" style="padding:0"><input id="rcall" placeholder="Repeater call" autocapitalize="characters"><input id="rfreq" inputmode="decimal" placeholder="Output MHz"></div>
<input id="rwhere" placeholder="Repeater location 46.6123, -123.2345"><button class="adv" onclick="rptAdd()">Add repeater to this spot</button></div>
<div class="subh">VHF / UHF repeaters (2 m, 70 cm)</div>
<select id="vant" onchange="vMast()"></select><div class="grid" style="padding:0"><select id="vpwr"></select><input id="vup" inputmode="decimal" placeholder="Mast height, m (6)"></div><button class="tool" id="tb-rank" onclick="tool('rank')">VHF/UHF: which repeaters can I reach?<small>ranking from this spot, 2 to 10 minutes</small></button>
<select id="rpt"></select><button class="tool" id="tb-map" onclick="tool('map')">VHF/UHF: repeater coverage map<small>a 5 W handheld beside your setup above, 5 to 15 minutes</small></button>
<div class="subh">HF (80 m to 10 m)</div>
<select id="hfmode"></select><button class="tool" id="tb-hf" onclick="tool('hf')">HF: which band works right now?<small>VOACAP, 100 W, about 1 minute</small></button>
<button class="tool" id="tb-ant" onclick="tool('ant')">HF: which antenna should I put up?<small>NVIS dipole, dipole, vertical, random and long wire, inverted-L; 5 to 10 minutes</small></button>
<select id="wkind" onchange="wKind()"><option value="">Also test my own wire? No</option><option value="dipole">My dipole</option><option value="longwire">My end-fed / long wire</option><option value="invl">My inverted-L</option><option value="vertical">My vertical</option></select>
<div class="grid" style="padding:0"><input id="wlen" inputmode="decimal" placeholder="Length, m"><input id="wup" inputmode="decimal" placeholder="Height up, m"></div></div>
<div id="toolres"><pre id="toolout"></pre><div id="toolfiles"></div><div class="btns" id="toolx" style="display:none"><button class="tool" style="background:#3a3f4b" onclick="toolClose()">\u2715 Close this result</button></div></div>
<div id="viewer" style="display:none;position:fixed;inset:0;background:#111;z-index:9;flex-direction:column"><button onclick="unview()" style="min-height:64px;margin:8px;background:#1f4e8c">&#9664; Back to the menu</button>
<div class="info" id="vnote" style="padding:0 12px 6px"></div><div id="vmap" style="flex:1;display:flex;background:#222"></div></div>
<div class="pionly"><h2>Sensors</h2><div class="btns"><button class="adv" onclick="sensCheck(this)">Check my sensors<small>GPS, weather sensor and mesh radio: seen and working?</small></button>
<div id="senslist" style="display:none;gap:8px"></div></div></div>
<div class="pionly"><h2>Clock</h2><div class="btns"><button onclick="ckOpen()">Check the Pi clock<small>compare with a watch or radio, fix it in one tap</small></button>
<div id="ck" style="display:none"><div class="info" style="padding:0">Pi clock now:</div><div id="ckpi" style="font-size:34px;font-weight:700;padding:4px 0 10px"></div>
<div class="info" style="padding:0">Type the time on your watch or radio:</div>
<div class="grid" style="padding:0"><input id="ckd" type="date"><input id="ckt" type="time"></div>
<select id="ckz"><option value="local">That is local time</option><option value="utc">That is UTC / Zulu</option></select>
<div class="info" style="padding:6px 0" id="ckdiff"></div>
<button onclick="ckRight()">The Pi clock is right<small>it matches my watch or radio</small></button>
<button class="gw" onclick="ckSet()">Set the Pi clock to this time<small>tap the moment your watch reaches that minute</small></button>
<button class="adv" onclick="$('ck').style.display='none'">Close</button></div></div></div>
<h2>Logs and mail</h2><div class="btns">
<a class="btn" id="pat" href="#">Read and write mail<small>Winlink (Pat)</small></a>
<a class="btn" id="ics" href="#">ICS-214 activity log<small>who checked in, notes</small></a>
<a class="btn pionly" id="dash" href="#">Go-kit dashboard<small>mail sessions, packets heard, power</small></a>
<button class="adv pionly" onclick="usbCopy(this)">Copy notes and ICS-214 to a USB stick<small>after the event: plug the stick into the Pi, tap, wait</small></button>
<div class="info" id="usblist" style="display:none;border:2px solid #2f9e5b;border-radius:12px;padding:10px 14px"></div></div>
<div class="t14only btns"><button class="adv" onclick="act('refresh','Refreshing gateway list')">Refresh gateway list<small>from the internet</small></button>
<button class="adv" onclick="act('restart_radio','Restarting radio link')">Restart radio link<small>after re-plugging the IC-7100 USB</small></button><div class="info" id="t14msg"></div></div>
<div class="t14only" id="vverbox"><h2>VARA FM version</h2><div class="info" id="vvinfo">Which VARA FM program the gateway buttons and the VARA FM launcher start.</div><div class="btns" id="vvers"></div></div>
<div class="t14only" style="display:none" id="syncbox"><h2>Go-Kit Pi</h2><div class="info">Before deploying: copies gateways, terrain, sunspots, repeater lists and incidents to the Pi and sets its clock. The Pi must be on the same WiFi.</div>
<div class="btns"><input id="piaddr" placeholder="don@elmhr-pi.local"><button class="adv" style="background:#1f4e8c" onclick="syncPi()">Sync to Go-Kit Pi<small>opens a terminal window showing each step</small></button><div class="info" id="syncmsg"></div></div></div>
<div class="pionly"><div class="pionly"><h2>Before you deploy</h2><div class="info">With the Pi on a WiFi that has internet (at home), this downloads everything the field needs: clock, Winlink gateway list, terrain around home and your saved spots, and the sunspot number. Takes 1 to 10 minutes.</div>
<div class="btns"><button class="btn" id="stockb" onclick="stockGo()">Stock up for the field<small>needs internet, once before deploying</small></button></div><div class="info" id="stockres" style="white-space:pre-wrap;font-family:monospace;font-size:13px"></div></div>
<h2>Power</h2><div class="btns"><button class="off" onclick="off()">Shut down the Pi safely<small>do this before unplugging power</small></button>
<button id="exitbtn" style="display:none" onclick="ex()">Exit to the Pi desktop<small>closes this full-screen menu, it returns at next start</small></button>
<button class="adv" onclick="adv()">Advanced (PIN)</button>
<div id="adv" class="btns" style="padding:0">
<button onclick="act('refresh','Refreshing gateway list')">Refresh gateway list<small>needs internet</small></button>
<button onclick="act('restart_radio','Restarting radio link')">Restart radio link<small>after re-plugging the radio USB</small></button>
<button onclick="act('restart_packet','Restarting packet modem')">Restart packet modem<small>Direwolf</small></button>
<button onclick="act('restart_winlink','Restarting Winlink')">Restart Winlink<small>Pat</small></button>
<button onclick="act('exit_kiosk','Closing full screen')">Exit full screen<small>back to the Pi's desktop (menu returns at next start)</small></button>
<button class="pionly" id="touchb" onclick="touchGo()">Touchscreen: on<small>tap to turn it off (mouse and keys keep working)</small></button>
<button onclick="act('reboot','Restarting the Pi')">Restart the Pi<small>back in about 2 minutes</small></button>
<div class="info" id="lvl"></div></div></div></div>
<div class="foot">ELMHR &middot; Copyright 2026 Don Chase, WQ6K</div>
<script>const SITE='__SITE__';const RADIO='__RADIO__';if(SITE==='t14'){document.body.classList.add('t14');document.title='ELMHR T14';document.querySelector('h1').firstChild.textContent='ELMHR T14 ';}
const M=__MODES__,H=location.hostname,$=i=>document.getElementById(i);let PIN=null,ST={},shown=0;
$('pat').href='http://'+H+':8080';$('ics').href='http://'+H+':3000';$('dash').href='http://'+H+':3000/d/elmhr-gokit';
const LOCAL=SITE!=='t14'&&['localhost','127.0.0.1'].includes(location.hostname);
if(SITE==='t14'){$('ics').target='_blank';$('pat').onclick=async e=>{e.preventDefault();msg('Opening Pat in Firefox...','warn');
const j=await post('/patweb');msg(j.ok?'Pat is open in Firefox (it may be behind this window)':j.error,j.ok?'ok':'bad')}}
if(LOCAL)['pat','ics','dash'].forEach(i=>$(i).onclick=e=>{e.preventDefault();page($(i).href)});
if(localStorage.night==='1')document.body.classList.add('night');
function night(){localStorage.night=document.body.classList.toggle('night')?'1':'0'}
let MT;function msg(t,c){const m=$('msg');m.textContent=t;m.className='msg '+(c||'');clearTimeout(MT);if(t&&c!=='bad'&&c!=='warn')MT=setTimeout(()=>{if(m.textContent===t)msg('')},90000)}
async function post(u,b){const r=await fetch(u,{method:'POST',body:JSON.stringify(b||{})});return r.json()}
let OFS=0;const piNow=()=>new Date(Date.now()+OFS),p2=n=>String(n).padStart(2,'0');
function ckShow(){if($('ck').style.display=='none')return;const d=piNow();
$('ckpi').textContent=d.toLocaleDateString([],{weekday:'short',month:'short',day:'numeric',year:'numeric'})+'  '+p2(d.getHours())+':'+p2(d.getMinutes())+':'+p2(d.getSeconds())+'  ('+p2(d.getUTCHours())+':'+p2(d.getUTCMinutes())+'Z)';
const w=ckWant();if(w===null){$('ckdiff').textContent='';return}
const m=Math.round((w-d.getTime())/60000);
$('ckdiff').innerHTML=Math.abs(m)<=1?'<span style="color:#7fd19b">&#10004; The Pi clock is right (within a minute).</span>':
'<span style="color:#f5b73b">&#9888; The Pi clock is '+fmtM(Math.abs(m))+(m>0?' behind':' ahead')+'.</span>'}
function fmtM(m){const d=Math.floor(m/1440),h=Math.floor(m%1440/60),n=m%60;return [d?d+' day'+(d>1?'s':''):'',h?h+' h':'',n?n+' min':''].filter(Boolean).join(' ')}
function ckWant(){const d=$('ckd').value,t=$('ckt').value;if(!d||!t)return null;
return $('ckz').value=='utc'?Date.parse(d+'T'+t+':00Z'):new Date(d+'T'+t+':00').getTime()}
async function ckRight(){const j=await post('/clock',{confirm:true});if(j.ok){$('clockw').style.display='none';msg('Clock checked','ok');$('ck').style.display='none'}else msg('Could not save','bad')}
function ckOpen(go){const d=piNow();$('ck').style.display='block';if(go)$('ck').scrollIntoView({block:'center'});
$('ckd').value=d.getFullYear()+'-'+p2(d.getMonth()+1)+'-'+p2(d.getDate());$('ckt').value=p2(d.getHours())+':'+p2(d.getMinutes());ckShow()}
async function ckSet(){if(!$('ckd').value||!$('ckt').value)return msg('Type the date and the time first','bad');
const j=await post('/clock',{date:$('ckd').value,time:$('ckt').value,zone:$('ckz').value});
if(j.ok){OFS=j.now*1000-Date.now();$('clockw').style.display='none';msg('Pi clock set to '+$('ckt').value+($('ckz').value=='utc'?'Z':' local'),'ok');clk();ckShow()}else msg(j.error||'Could not set the clock','bad')}
['ckd','ckt','ckz'].forEach(i=>$(i).addEventListener('input',ckShow));setInterval(ckShow,1000);
function clk(){const d=piNow(),p=p2;
$('clk').innerHTML=p(d.getHours())+':'+p(d.getMinutes())+' local<br>'+p(d.getUTCHours())+':'+p(d.getUTCMinutes())+'Z'}
M.forEach((p,i)=>{const b=document.createElement('button');if(p.mode==='FM')b.className='voice';
b.innerHTML=p.label+'<small>'+p.sub+'</small>';b.onclick=async()=>{msg('Switching the radio...','warn');
const j=await post('/mode',{preset:i});msg(j.ok?'Radio set: '+p.label+({first:'. Before the APRS map (YAAC) opens the first time: its setup will ask your call sign and grid, and for the port choose KISS over TCP, host localhost, port 8001. With a USB GPS plugged in, also add a port: GPSD, host localhost, port 2947, so your beacons show where you really are. Note these, then tap APRS tracking again to open the map.',starting:'. Starting the APRS map (YAAC), about 30 seconds...',closing:'. Closing the APRS map.',open:'. The APRS map is already open.'}[j.yaac]||''):'The radio did not answer. Is it turned on?',j.ok?(j.yaac==='first'?'warn':'ok'):'bad');load()};
$('modes').appendChild(b)});
async function syncPi(){const k=await post('/syncpi',{addr:$('piaddr').value.trim()});
$('syncmsg').innerHTML=k.ok?'<b style="color:#4ade80">Sync started in the terminal window. It may ask for the Pi password. Read the steps there, then press Enter to close it.</b>':'<b style="color:#f87171">'+k.error+'</b>'}
async function vverLoad(){if(SITE!=='t14')return;const j=await (await fetch('/varaver')).json(),b=$('vvers');b.innerHTML='';
if(!j.setup){$('vvinfo').textContent='Only one VARA FM is installed. To keep more versions side by side, use VARA FM version in ELMHR Tools once.';return}
$('vvinfo').textContent='The gateway buttons and the VARA FM launcher start the green one.'+(j.running?' VARA FM is running now: close it before switching.':'');
j.versions.forEach(v=>{const e=document.createElement('button');e.className=v===j.current?'btn cur':'btn';e.innerHTML='VARA FM '+v+'<small>'+(v===j.current?'in use':'tap to use this one')+'</small>';
e.onclick=async()=>{if(v===j.current)return;const k=await post('/varaver',{version:v});msg(k.ok?'VARA FM '+v+' will be used from now on':k.error,k.ok?'ok':'bad');vverLoad()};b.appendChild(e)})}
let STKT=null;async function stockShow(j){$('stockres').textContent=(j.log||[]).join('\\n');$('stockb').disabled=j.running;
if(j.running){clearTimeout(STKT);STKT=setTimeout(async()=>stockShow(await (await fetch('/stockup')).json()),3000)}else if(STKT!==null){STKT=null;load()}}
async function stockGo(){if(!confirm('Stock up the Pi for the field now? The Pi must be on a WiFi with internet.'))return;STKT=0;stockShow(await post('/stockup',{}))}
async function syncInit(){if(SITE!=='t14')return;$('syncbox').style.display='block';const j=await (await fetch('/syncpi')).json();if(!$('piaddr').value)$('piaddr').value=j.addr}
let VRES=null;
async function vgws(){if(SITE!=='t14')return;const j=await (await fetch('/vara')).json(),box=$('vgws');$('varabox').style.display='block';
if(j.result!==VRES){const first=VRES!==null;VRES=j.result;const ok=j.result.startsWith('ok'),c=j.result.split(' ')[1]||'';
if(ok&&j.new&&first){post('/patweb',{after_vara:1});msg(j.new+' new message'+(j.new>1?'s':'')+': Pat opens in Firefox once VARA FM has closed (about 20 seconds)','ok')}$('vres').innerHTML=j.result?
'<b style="color:'+(ok?'#4ade80':'#f87171')+'">'+(ok?'Mail checked by VARA FM through '+c+': '+(j.new?j.new+' new message'+(j.new>1?'s':'')+', Pat opens in Firefox to read '+(j.new>1?'them':'it'):'no new messages')+'. VARA FM has closed; Read and write mail opens Pat any time.':c+' did not answer by VARA FM (or the link dropped). VARA FM has closed; click the same or the next gateway.')+'</b>':''}
if(!j.list.length){$('vinfo').textContent='No VARA FM gateway list yet. Click Refresh gateway list below.';box.innerHTML='';return}
$('vinfo').textContent=(j.running?'VARA FM is running. ':'')+'Nearest first. Click one: VARA FM starts in a terminal window, the IC-7100 tunes and Pat checks mail; the window closes by itself afterwards. Clicking another gateway first closes the old one. List from '+new Date(j.updated*1000).toLocaleDateString()+'.';
if(box.childElementCount===j.list.length)return;box.innerHTML='';
j.list.forEach(g=>{const b=document.createElement('button');b.className='gw vara';
b.innerHTML=g.call+'<span>'+(g.khz/1000).toFixed(3)+'</span><small>'+g.km+' km away \u00b7 VARA FM</small>';
b.onclick=async()=>{const k=await post('/vara',{call:g.call,khz:g.khz});
if(!k.ok)return msg(k.error,'bad');$('vres').textContent='VARA FM is starting in the terminal window. If Pat asks for your Winlink password, type it there.';VRES='';msg('VARA FM starting for '+g.call,'warn')};box.appendChild(b)})}
let SYI=0;async function gws(){vgws();if(!SYI){SYI=1;syncInit();vverLoad()}const j=await (await fetch('/gateways')).json(),box=$('gws');const sg=JSON.stringify(j)+'|'+(ST.freq||'')+'|'+JSON.stringify(ST.conn||'');if(sg===GSIG)return;GSIG=sg;box.innerHTML='';
if(!j.list.length){$('gwinfo').textContent=(SITE==='t14'?'No gateway list yet. Click Refresh gateway list below.':'No gateway list yet. Connect the Pi to the internet once, then use Advanced > Refresh gateway list.');return}
j.list.forEach(g=>{const b=document.createElement('button');b.className='gw';
b.innerHTML=g.call+'<span>'+(g.khz/1000).toFixed(3)+'</span><small>'+g.km+' km away'+(g.km>j.maxkm?' (nothing closer)':'')+'</small>';
b.onclick=()=>connect(g);box.appendChild(b)});
$('gwinfo').textContent=(j.from==='gps'?'Nearest to where the kit is now (GPS, grid '+j.grid+'). ':'Nearest first. ')+'Tap one to send and receive mail. List from '+new Date(j.updated*1000).toLocaleDateString()+(j.saved?' (saved copy)':'')+'.'}
async function connect(g){if(ST.conn&&ST.conn.state==='busy')return msg('Already connecting, please wait.','warn');
if(!confirm((ST.manual?'First set the radio to '+(g.khz/1000).toFixed(3)+' MHz FM by hand.\\n\\n':'')+'Check Winlink mail through '+g.call+' on '+(g.khz/1000).toFixed(3)+' MHz?'))return;
if(!ST.pw_saved)openPat();
const j=await post('/connect',{call:g.call,khz:g.khz});msg(j.ok?'Tuning the radio...':j.error,j.ok?'warn':'bad');shown=0;load()}
async function adv(){if(PIN===null){const p=prompt('Advanced PIN');if(!p)return;
const j=await post('/admin',{pin:p,action:'check'});if(!j.ok)return msg('Wrong PIN','bad');PIN=p}
$('adv').style.display=$('adv').style.display==='grid'?'none':'grid'}
async function act(a,t){if(a==='reboot'&&!confirm('Restart the Pi now?'))return;msg(t+'...','warn');const tm=$('t14msg');tm.textContent=t+'... (up to a minute)';
const j=await post('/admin',{pin:PIN,action:a});msg(j.ok?t+': done':(j.error||t+': failed'),j.ok?'ok':'bad');tm.textContent=$('msg').textContent;if(a==='refresh')gws()}
async function touchGo(){const on=!ST.touch;
if(!confirm(on?'Turn the touchscreen back on?\\n\\nIt works again after the Pi restarts.':'Turn the touchscreen off?\\n\\nThe mouse and arrow keys keep working. It stops answering touches after the Pi restarts. To turn it back on: Advanced (PIN) here, or from a phone.'))return;
const j=await post('/admin',{pin:PIN,action:on?'touch_on':'touch_off'});if(!j.ok)return msg(j.error||'Could not change the touchscreen','bad');ST.touch=on;touchShow();
if(confirm('Touchscreen will be '+(on?'on':'off')+' after a restart. Restart the Pi now?'))post('/admin',{pin:PIN,action:'reboot'}).then(()=>msg('Restarting the Pi','warn'));else msg('Touchscreen '+(on?'on':'off')+' after the next restart','ok')}
function touchShow(){$('touchb').innerHTML=ST.touch?'Touchscreen: on<small>tap to turn it off (mouse and keys keep working)</small>':'Touchscreen: OFF<small>tap to turn it back on</small>'}
function gpsShow(g){const b=$('gps'),fx=!!(g&&g.fix);$('gpsspot').style.display=fx?'block':'none';
$('whereinfo').textContent=fx?'Blank = where the GPS says the kit is now. Or copy numbers from Google Maps by long-pressing a spot.':'Blank = your Pat grid square. Copy the numbers from Google Maps by long-pressing a spot.';
if(!g||!g.present){b.style.display='none';return}b.style.display='block';
if(!g.fix){b.innerHTML='GPS: looking for satellites'+(g.seen?' ('+g.seen+' seen)':'')+'... Outdoors with a view of the sky works best.';return}
b.innerHTML='GPS: '+Math.abs(g.lat).toFixed(5)+(g.lat<0?' S':' N')+', '+Math.abs(g.lon).toFixed(5)+(g.lon<0?' W':' E')+' &middot; grid '+g.grid+(g.alt!=null?' &middot; '+Math.round(g.alt*3.281)+' ft':'')+(g.sats!=null?' &middot; '+g.sats+' satellites':'')+(g.clock?' &middot; clock set by GPS':'')}
async function gpsSpot(){const g=ST.gps;if(!g||!g.fix)return msg('The GPS has no fix yet','warn');
const n=prompt('Name for this spot, e.g. Fairgrounds (GPS: '+g.lat.toFixed(5)+', '+g.lon.toFixed(5)+')');if(!n)return;
const w=g.lat.toFixed(5)+', '+g.lon.toFixed(5),j=await post('/spots',{action:'save',name:n,where:w});if(j.error)return msg(j.error,'bad');
spotList(j.spots);$('spot').value=n.trim();$('where').value=w;spotRpt();msg('Spot saved from GPS: '+n,'ok')}
async function usbCopy(b){b.disabled=true;msg('Copying to the USB stick... do not remove it','ok');
try{const j=await post('/usb',{});msg(j.error||j.msg,j.error?'bad':'ok');const L=$('usblist');
if(j.files){L.style.display='block';L.innerHTML='<b>On the stick now: '+esc(j.folder)+'</b><br>'+j.files.map(f=>esc(f.name)+' \u00b7 '+f.kb+' KB').join('<br>')}else L.style.display='none'}
catch(e){msg('Copy did not finish: check the stick','bad')}b.disabled=false}
let MSCR=0;async function meshScripts(){if(MSCR)return;const j=await (await fetch('/meshscripts')).json();const L=$('meshscr');L.innerHTML='';
(j.scripts||[]).forEach(s=>{const b=document.createElement('button');b.className='adv';b.innerHTML='Send '+esc(s.label)+' to the mesh<small>net script, filled in, a few short messages</small>';
b.onclick=async()=>{if(!confirm('Send the '+s.label+' script to everyone on the mesh?'))return;const k=await post('/meshscript',{name:s.value});
msg(k.error||('Sending '+s.label+' to the mesh: '+k.parts+' message(s), 5 seconds apart'),k.error?'bad':'ok');MSIG='';setTimeout(meshLoad,2000)};L.appendChild(b)});MSCR=1}
function sensRender(L,list){const C={ok:['#1f6f43','#fff','\u2713'],warn:['#f5b73b','#111','!'],bad:['#8a1f2b','#fff','\u2717'],off:['#262a33','#bbb','-']};
L.innerHTML=list.map(x=>{const c=C[x.state]||C.off;return '<div style="background:'+c[0]+';color:'+c[1]+';border-radius:12px;padding:12px 16px;font:18px system-ui,sans-serif"><b>'+c[2]+' '+esc(x.name)+'</b><br>'+esc(x.text)+'</div>'}).join('')}
async function sensCheck(b){b.disabled=true;const L=$('senslist');L.style.display='grid';L.innerHTML='<div class="info">Checking...</div>';
try{const j=await (await fetch('/sensors')).json();sensRender(L,j.sensors)}catch(e){L.innerHTML='<div class="info">Could not check the sensors</div>'}b.disabled=false}
async function bootSens(){try{const j=await (await fetch('/sensors_boot')).json();if(!j.show)return;sensRender($('bootlist'),j.sensors);$('bootsens').style.display='block';
setTimeout(()=>{$('bootsens').style.display='none'},30000)}catch(e){}}
if(SITE!=='t14')setTimeout(bootSens,20000);
async function wxLog(){const j=await post('/wxlog',{});msg(j.error||'Logged: '+j.note,j.error?'bad':'ok')}
function wxShow(w){const b=$('wx');$('wxlogb').style.display=w?'grid':'none';if(!w){b.style.display='none';return}b.style.display='block';
const f=Math.round(w.temp_c*9/5+32),p=w.slp||w.hpa;b.innerHTML='Weather: '+f+' &deg;F ('+w.temp_c.toFixed(1)+' &deg;C)'+(w.hum!=null?' &middot; '+w.hum+'% humidity':'')+
(p?' &middot; '+(p*0.02953).toFixed(2)+' inHg'+(w.slp?'':' (here, not sea level)'):'')+(w.trend?' &middot; pressure '+w.trend+' (3 h)':'')}
let NOTE='',NDIRTY=false,NTIMER=0;const NLOCAL=['localhost','127.0.0.1'].includes(location.hostname);
async function notesLoad(){const j=await (await fetch('/notes')).json();$('noteed').style.display=j.editor&&NLOCAL?'block':'none';const L=$('notelist');L.innerHTML='';
(j.notes||[]).forEach(n=>{const b=document.createElement('button');b.className='adv';if(n.name===NOTE)b.style.borderColor='#2f9e5b';
b.innerHTML=esc(n.title)+'<small>'+esc(n.t)+(n.name===NOTE?' \u00b7 open now':'')+'</small>';b.onclick=()=>noteOpen(n.name);L.appendChild(b)});
if(!(j.notes||[]).length)L.innerHTML='<div class="info">No saved notes yet.</div>'}
function noteState(t){$('notestate').textContent=t}
function noteDirty(){NDIRTY=true;noteState('not saved yet');clearTimeout(NTIMER);NTIMER=setTimeout(()=>{if($('notetxt').value.trim())noteSave(true)},5000)}
async function noteSave(auto){clearTimeout(NTIMER);const t=$('notetxt').value;if(!t.trim()){if(!auto)msg('The note is empty','bad');return false}
const j=await post('/notes',{action:'save',name:NOTE,text:t});if(j.error){msg(j.error,'bad');return false}
NOTE=j.name;NDIRTY=false;noteState('saved '+new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}));if(!auto)msg('Note saved','ok');notesLoad();return true}
async function noteOpen(n){if(NDIRTY&&!await noteSave(true))return;const j=await post('/notes',{action:'open',name:n});if(j.error)return msg(j.error,'bad');
NOTE=n;NDIRTY=false;$('notetxt').value=j.text;noteState('saved');notesLoad();$('notetxt').scrollIntoView({block:'center'})}
async function noteNew(){if(NDIRTY&&!await noteSave(true))return;NOTE='';$('notetxt').value='';noteState('new note');notesLoad();$('notetxt').focus()}
async function noteLog(){if((NDIRTY||!NOTE)&&!await noteSave(true))return;const j=await post('/notes',{action:'log',name:NOTE});msg(j.error||'Logged: '+j.note,j.error?'bad':'ok')}
async function noteEdit(){if((NDIRTY||!NOTE)&&!await noteSave(true))return;const j=await post('/notes',{action:'edit',name:NOTE});
msg(j.error||'Opening in the Text Editor. Save there, then tap the note here to see the change.',j.error?'bad':'ok')}
notesLoad();
let USBN=0,USBHIDE=0,MSIG='';async function meshLoad(){const j=await (await fetch('/mesh')).json();$('meshbox').style.display=j.setup?'block':'none';if(!j.setup)return;meshScripts();
$('meshinfo').textContent=j.error&&!j.msgs?j.error:j.connected?'Connected'+(j.me?' to '+j.me:'')+'. Newest first. Tap Log on a message to put it in the ICS-214 log.':'The Meshtastic radio is not connected. Is it plugged in and turned on?';
const sg=JSON.stringify(j.msgs)+JSON.stringify(NET.shift?NET.stations:0);if(sg===MSIG)return;MSIG=sg;const L=$('meshlist');L.innerHTML='';
(j.msgs||[]).slice().reverse().forEach(m=>{const d=document.createElement('div');d.className='info';d.style.cssText='background:#1b1e24;border-radius:12px;padding:12px;font-size:18px;color:#e5e7eb';
const t=new Date(m.t*1000);d.innerHTML='<b>'+(m.mine?'You':esc(m.name))+(m.dm?' (to you only)':'')+'</b> '+p2(t.getHours())+':'+p2(t.getMinutes())+'<br>'+esc(m.text)+' ';
const b=document.createElement('button');b.className=m.logged?'':'adv';b.style.cssText='min-height:48px;margin-top:8px;width:100%';b.innerHTML=m.logged?'In the ICS-214 log &#10003;':'Log it in ICS-214';
b.onclick=async()=>{if(m.logged)return;const k=await post('/mesh',{log:m.id});if(k.error)return msg(k.error,'bad');msg('Mesh message logged','ok');meshLoad()};d.appendChild(b);
const c=!m.mine&&(m.name.toUpperCase().match(/\\b[A-Z0-9]{1,3}\\d[A-Z]{1,4}\\b/)||[])[0],r=c&&NET.shift&&(NET.stations||[]).find(x=>x.call===c);
if(r&&r.status!=='in'){const n=document.createElement('button');n.className='gw';n.style.cssText='min-height:48px;margin-top:8px;width:100%';
n.innerHTML='Check in '+c+' on the net<small>'+esc(NET.shift)+'</small>';n.onclick=()=>netGo('checkin',c);d.appendChild(n)}L.appendChild(d)})}
function esc(x){return String(x).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
async function meshSend(){const t=$('mtext').value.trim();if(!t)return msg('Type a message first','warn');const j=await post('/mesh',{text:t});
if(j.error)return msg(j.error,'bad');$('mtext').value='';msg('Sent to the mesh','ok');meshLoad()}
meshLoad();setInterval(meshLoad,10000);
async function seen(){openPat();await post('/mail_seen');load()}
let INC={list:[],current:''},ISEL='';const FN=['Coordination','Tactical','Support','Command','Air-ground','Other'];
async function incLoad(){INC=await (await fetch('/incidents')).json();const s=$('incsel');s.innerHTML='';
if(!INC.list.length){$('incinfo').textContent='No incidents yet. Tap New incident, or make them on the T14 and run Sync to Go-Kit Pi.';$('incsel').style.display='none';$('chans').innerHTML='';return}
$('incsel').style.display='';if(!ISEL)ISEL=localStorage.getItem('isel')||'';if(ISEL!=='__none__'&&!INC.list.find(i=>i.name===ISEL))ISEL=INC.current;
{const o=document.createElement('option');o.value='__none__';o.textContent='No incident (hide the channels)';s.appendChild(o)}
INC.list.forEach(i=>{const o=document.createElement('option');o.value=i.name;o.textContent=i.name+({now:' (now)',upcoming:' (coming up)',ended:' (ended)'}[i.status]);s.appendChild(o)});
s.value=ISEL;incShow()}
function incPick(){ISEL=$('incsel').value;localStorage.setItem('isel',ISEL);incShow()}
function onCh(){const b=$('onch'),i=INC.list.find(x=>x.name===ISEL);if(!i||!ST.freq||i.status==='ended'){b.style.display='none';return}
const c=i.channels.find(c=>Math.abs(ST.freq-parseFloat(c.rx)*1e6)<500);b.style.display='block';
if(c){const l=c.can==='listen';b.style.background=l?'#4a4f5c':'#1f7a4d';b.style.color='#fff';
b.innerHTML='<div style="font-size:16px;opacity:.85">ON '+i.name.replace(/</g,'&lt;')+' &middot; '+c.rx+' MHz</div><div style="font:800 34px system-ui,sans-serif;line-height:1.15">'+
((c.function||'Channel')+(c.name?' \u2014 '+c.name:'')).replace(/</g,'&lt;')+'</div>'+(l?'<div style="font-size:18px;font-weight:700">LISTEN ONLY \u2014 do not transmit</div>':'')}
else{b.style.background='#2a2d35';b.style.color='#cfd3da';b.innerHTML='<div style="font-size:18px">Radio is not on a '+i.name.replace(/</g,'&lt;')+' channel ('+(ST.freq/1e6).toFixed(3)+' MHz). Tap to see the channels.</div>'}}
let GSIG='',ISIG='';
function incShow(){const i=INC.list.find(x=>x.name===ISEL);onCh();const sg=ISEL+'|'+JSON.stringify(i||{})+'|'+(ST.freq||'');if(sg===ISIG)return;ISIG=sg;
if(ISEL==='__none__'){$('incinfo').textContent='No incident chosen: normal operation. Pick an incident in the list below to show its channels.';$('incins').style.display='none';$('chans').innerHTML='';return}
if(!i)return;
$('incinfo').innerHTML=({now:'<b>In effect now</b>',upcoming:'&#9888; <b>Not started yet</b>',ended:'&#9888; <b>This incident has ended</b>'}[i.status])+
': '+i.from+(i.to?' to '+i.to:' (no end set)')+'. Tap a channel to put the radio on it.';
const ins=i.instructions||[],ib=$('incins');ib.style.display=ins.length?'block':'none';ib.innerHTML='';
if(ins.length){const h=document.createElement('b');h.textContent='Special instructions';ib.appendChild(h);ins.forEach(t=>{const d=document.createElement('div');d.textContent='\u2022 '+t;ib.appendChild(d)})}
const g=$('chans');g.innerHTML='';i.channels.forEach((c,n)=>{const b=document.createElement('button');
const sh=c.tx&&c.tx!==c.rx?(parseFloat(c.tx)>parseFloat(c.rx)?' +':' -'):'',on=ST.freq&&Math.abs(ST.freq-parseFloat(c.rx)*1e6)<500;
b.className=(c.can!=='talk'?c.can:'')+(on?' on':'');
b.innerHTML=(c.function||'Channel')+(on?' &#9664; ON':'')+'<span style="float:right">'+c.rx+sh+'</span><small>'+[c.name,c.tone?'tone '+c.tone:'',c.mode!=='FM'?c.mode:'',
c.can==='listen'?'LISTEN ONLY':c.can==='none'?RADIO+' cannot receive':'',c.remarks].filter(Boolean).join(' &middot; ')+'</small>';
b.onclick=()=>chanGo(i,n,c);g.appendChild(b)})}
async function chanGo(i,n,c){if(c.can==='none')return msg('The '+RADIO+' cannot receive '+(c.function||'this channel')+' (digital, or outside its range).','bad');
if(ST.manual&&!confirm('Set the radio by hand to '+c.rx+' MHz'+(c.tx&&c.tx!==c.rx?', TX '+c.tx:'')+(c.tone?', tone '+c.tone:'')+'.\\n\\nLog it as done?'))return;
msg('Switching the radio...','warn');const j=await post('/chan',{incident:i.name,i:n});
if(!j.ok)return msg(j.error,'bad');msg('Radio on '+j.label+(j.can==='listen'?'. LISTEN ONLY, do not transmit.':'. Ready to talk.')+(j.logged?' Noted in the ICS-214 log.':''),j.can==='listen'?'warn':'ok');load()}
function incRow(c){c=c||{};const d=document.createElement('div');d.className='irow';
d.innerHTML='<select data-k="function">'+FN.map(f=>'<option>'+f+'</option>').join('')+'</select><input data-k="name" placeholder="Channel name, e.g. W7EOC rptr">'+
'<input data-k="rx" inputmode="decimal" placeholder="RX MHz"><input data-k="tx" inputmode="decimal" placeholder="TX MHz (blank = same)">'+
'<input data-k="tone" inputmode="decimal" placeholder="Tone, e.g. 110.9"><select data-k="mode"><option>FM</option><option>AM</option><option>USB</option><option>LSB</option><option>Digital</option></select>'+
'<input data-k="remarks" placeholder="Remarks" style="grid-column:1/3">';
d.querySelectorAll('[data-k]').forEach(e=>{const v=c[e.dataset.k];if(v!==undefined&&v!==''){if(e.tagName==='SELECT'&&![...e.options].some(o=>o.value===v)){const o=document.createElement('option');o.textContent=v;e.appendChild(o)}e.value=v}});
$('irows').appendChild(d)}
let IOLD='';function incEdit(ed){const i=ed&&INC.list.find(x=>x.name===ISEL);if(ed&&!i)return msg('No incident to edit yet','warn');
IOLD=i?i.name:'';$('iname').value=IOLD;$('ifrom').value=i?i.from.replace(' ','T'):'';$('ito').value=i&&i.to?i.to.replace(' ','T'):'';$('irows').innerHTML='';$('iins').value=i?(i.instructions||[]).join('\\n'):'';
const ch=i?i.channels:[{function:'Coordination'},{function:'Tactical'},{function:'Tactical'},{function:'Support'},{function:'Support'}];
ch.forEach(incRow);for(let k=ch.length;k<5;k++)incRow();$('incform').style.display='grid';$('iname').focus()}
async function incSave(){const rows=[...$('irows').children].map(d=>{const o={};d.querySelectorAll('[data-k]').forEach(e=>o[e.dataset.k]=e.value.trim());return o});
const j=await post('/incidents',{old:IOLD,name:$('iname').value,from:$('ifrom').value,to:$('ito').value,instructions:$('iins').value,channels:rows});
if(!j.ok)return msg(j.error,'bad');ISEL=j.name;$('incform').style.display='none';msg('Incident saved: '+j.name,'ok');incLoad()}
async function incDel(){if(!IOLD)return $('incform').style.display='none';if(!confirm('Delete incident '+IOLD+'?'))return;
const j=await post('/incidents',{action:'delete',name:IOLD});msg(j.ok?'Incident deleted':j.error,j.ok?'ok':'bad');$('incform').style.display='none';ISEL='';incLoad()}
async function netLoad(){const j=await (await fetch('/net')).json();
if(j.error){$('netinfo').textContent=j.error;$('netstart').style.display=$('netrun').style.display='none';return}
NET=j;const run=!!j.shift,st=j.stations||[];$('netstart').style.display=run?'none':'grid';$('netrun').style.display=run?'block':'none';
const tm=$('netteam');if(!tm.options.length)(j.teams||['Net roster']).forEach(t=>{const o=document.createElement('option');o.value=t;o.textContent='Team: '+t;tm.appendChild(o)});
if(!run){$('netinfo').textContent='No net running. Type a name, pick the team, then Start the net.';return}
const on=st.filter(s=>s.status==='in').length;$('netinfo').textContent=j.shift+' (team '+(j.team||'Net roster')+'): '+on+' checked in. Tap a call to check it in (tap again to check out).';
if(j.sort)$('nsort').value=j.sort;netShow();MSIG='';meshLoad()}
let NET={stations:[]};
function netHits(){const f=$('nfind').value.trim().toUpperCase();return (NET.stations||[]).filter(s=>!f||(s.call+' '+s.name+' '+s.role).toUpperCase().includes(f))}
function netShow(){const st=netHits(),all=(NET.stations||[]).length,f=$('nfind').value.trim(),nf=$('nfound');
nf.style.display=f?'block':'none';nf.textContent=st.length?st.length+' of '+all+' stations match "'+f+'"'+(st.length===1?'. Press Enter or tap it to check in.':''):'No station matches "'+f+'". Type the full call in the Callsign box below to log a visitor.';
const g=$('roster');g.innerHTML='';st.forEach(s=>{const b=document.createElement('button');if(s.status==='in')b.className='in';
b.innerHTML=s.call+'<small>'+(s.role?s.role+' &middot; ':'')+(s.status?s.status+' '+s.at:(s.name||'&nbsp;'))+'</small>';b.onclick=()=>netTap(s.call);g.appendChild(b)})}
function netTap(c){if($('nfind').value){$('nfind').value=''}netGo('checkin',c)}
function netFindGo(){const h=netHits();if(h.length===1)netTap(h[0].call);else msg(h.length?'More than one match: keep typing or tap one':'No match','warn')}
async function netSort(){const j=await post('/net',{action:'sort',team:NET.team||'',sort:$('nsort').value});
if(j.error)msg(j.error,'bad');else msg('Buttons sorted '+{suffix:'by suffix',team:'in team order',call:'by call sign'}[j.sort]+' for team '+j.team,'ok');netLoad()}
async function netGo(a,call,note){if(a==='end'&&!confirm('End the net now? The log is kept.'))return;
const j=await post('/net',{action:a,call:call,note:note,name:$('netname').value,team:$('netteam').value});
if(j.error)msg(j.error,'bad');else msg(a==='checkin'?j.call+' '+j.note:a==='note'?'Note logged for '+(call||'the net'):a==='start'?'Net started':'Net ended','ok');netLoad()}
function logIt(){const c=$('nc').value.trim(),n=$('nn').value.trim();if(!c&&!n)return msg('Type a callsign first','warn');
netGo(n?'note':'checkin',c,n);$('nc').value='';$('nn').value=''}
let JK='',SP=[],RL=[];let VMAST=[];function vMast(){$('vup').style.visibility=VMAST.includes($('vant').value)?'visible':'hidden'}
function wKind(){const v=$('wkind').value==='vertical';$('wlen').placeholder=v?'Height, m':'Length, m';$('wup').placeholder=v?'Radials (0 = ground rod)':'Height up, m'}
function opts(id,list){const s=$(id);if(s.options.length)return;list.forEach(([v,t])=>{const o=document.createElement('option');o.value=v;o.textContent=t;s.appendChild(o)})}
async function tools(){const j=await (await fetch('/tools')).json();
if(!j.installed){$('toolinfo').textContent='Field tools are not installed yet. Run prop-install.sh on the Pi.';return}
$('toolbox').style.display='grid';$('toolinfo').textContent='Pick a spot, then a tool. One tool runs at a time; you can keep using the menu.';
opts('vant',j.vants);opts('vpwr',j.vpwr);VMAST=j.vmast||[];vMast();opts('hfmode',j.modes.map(m=>[m,'HF mode: '+m]));
opts('rpt',j.repeaters.length?j.repeaters.map(r=>[r,'Repeater: '+r]):[['','No repeaters in repeaters.txt yet']]);RL=j.repeaters;spotList(j.spots);showJob(j.job)}
function spotList(s){SP=s||[];const e=$('spot'),v=e.value;e.innerHTML='';[['','Saved spots ('+SP.length+')']].concat(SP.map(x=>[x.name,x.name])).forEach(([a,t])=>{
const o=document.createElement('option');o.value=a;o.textContent=t;e.appendChild(o)});e.value=v;spotRpt()}
function spotRpt(){const x=SP.find(s=>s.name===$('spot').value),r=(x&&x.repeaters)||[],sel=$('rpt');$('spotrpt').style.display=x?'block':'none';
sel.innerHTML='';(r.length?r.map(q=>q.call):RL).forEach(c=>{const o=document.createElement('option');o.value=c;o.textContent='Repeater: '+c;sel.appendChild(o)});
if(!x)return;$('srinfo').textContent=r.length?x.name+' uses its own '+r.length+' repeater'+(r.length>1?'s':'')+'. Tap one to remove it.':
x.name+' uses your home repeater list. Add repeaters here for a deployment away from home.';
const g=$('srlist');g.innerHTML='';r.forEach(q=>{const b=document.createElement('button');b.innerHTML=q.call+'<small>'+q.freq.toFixed(3)+' MHz</small>';
b.onclick=async()=>{if(!confirm('Remove '+q.call+' from '+x.name+'?'))return;const j=await post('/spots',{action:'del_rpt',name:x.name,call:q.call});if(j.error)return msg(j.error,'bad');spotList(j.spots)};g.appendChild(b)})}
async function rptAdd(){const n=$('spot').value;const j=await post('/spots',{action:'add_rpt',name:n,call:$('rcall').value,freq:$('rfreq').value,where:$('rwhere').value});
if(j.error)return msg(j.error,'bad');msg('Added '+$('rcall').value.toUpperCase()+' to '+n,'ok');$('rcall').value=$('rfreq').value=$('rwhere').value='';spotList(j.spots)}
function pick(){const x=SP.find(s=>s.name===$('spot').value);if(x)$('where').value=x.where;spotRpt()}
async function spotSave(){const n=prompt('Name for this spot, e.g. Fairgrounds');if(!n)return;
const j=await post('/spots',{action:'save',name:n,where:$('where').value});if(j.error)return msg(j.error,'bad');spotList(j.spots);$('spot').value=n.trim();msg('Spot saved: '+n,'ok')}
async function spotDel(){const n=$('spot').value;if(!n)return msg('Pick a saved spot first','warn');if(!confirm('Forget '+n+'?'))return;
const j=await post('/spots',{action:'delete',name:n});if(j.error)return msg(j.error,'bad');spotList(j.spots);$('where').value='';msg('Forgot '+n,'ok')}
function toolAt(k){const b=$('tb-'+k);if(b&&b.nextElementSibling!==$('toolres'))b.after($('toolres'))}
async function tool(t){toolAt(t);const j=await post('/tools',{tool:t,spot:$('spot').value,where:$('where').value,vant:$('vant').value,vpwr:$('vpwr').value,vup:$('vup').value,mode:$('hfmode').value,rpt:$('rpt').value,
wire:{kind:$('wkind').value,len:$('wlen').value,up:$('wup').value}});
const o=$('toolout');o.style.display='block';o.scrollIntoView({block:'nearest'});
if(j.error){o.textContent=j.error;return msg(j.error,'bad')}o.textContent='Working on it. This can take a few minutes; you can keep using the menu.';msg(o.textContent,'warn');tools()}
async function toolClose(){await post('/tools',{tool:'clear'});JK='';$('toolout').style.display='none';$('toolfiles').innerHTML='';$('toolx').style.display='none'}
function showJob(J){if(!J||J.state==='idle')return;toolAt(J.tool);const k=J.state+J.t,o=$('toolout');o.style.display='block';
if(J.state==='busy'){o.textContent=J.text+' ('+Math.floor((Date.now()/1000-J.t)/60)+' min so far)';return}
if(k===JK)return;JK=k;o.textContent=J.text;$('toolx').style.display='grid';const f=$('toolfiles');f.innerHTML='';(J.files||[]).forEach(n=>{
f.innerHTML+=n.endsWith('.png')?'<a href="#" data-n="'+n+'" onclick="view(this.dataset.n);return false"><img src="/prop/'+n+'"></a>':'<a href="/prop/'+n+'">Download '+n.split('/')[1]+' for Google Earth</a>'})}
function leaf(){if(window.L)return Promise.resolve();return new Promise((ok,no)=>{const c=document.createElement('link');c.rel='stylesheet';c.href='https://unpkg.com/leaflet@1.9.4/dist/leaflet.css';document.head.appendChild(c);
const s=document.createElement('script');s.src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js';s.onload=ok;s.onerror=no;document.head.appendChild(s);setTimeout(no,8000)})}
function view(n){const v=$('viewer'),m=$('vmap');v.style.display='flex';m.innerHTML='<div id="lm" style="width:100%;height:100%"></div>';
const plain=()=>{m.innerHTML='<img src="/prop/'+n+'" style="max-width:100%;max-height:100%;margin:auto;background:#fff">';$('vnote').textContent='No map background (needs internet). Tap Back to return.'};
if(n.indexOf('maps/')!==0||n.endsWith('-ck.png'))return plain();$('vnote').textContent='Loading the map...';
fetch('/prop/'+n.replace(/[.]png$/,'.kml')).then(r=>r.ok?r.text():Promise.reject()).then(t=>{const d=new DOMParser().parseFromString(t,'text/xml'),g=k=>parseFloat(d.getElementsByTagName(k)[0].textContent);
const b=[[g('south'),g('west')],[g('north'),g('east')]];return leaf().then(()=>{const map=L.map('lm');L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:17,attribution:'&copy; OpenStreetMap'}).addTo(map);
L.imageOverlay('/prop/'+n,b,{opacity:0.55}).addTo(map);map.fitBounds(b);$('vnote').textContent='Pinch or use + / - to zoom. Colours: your signal at the repeater.'})}).catch(plain)}
function page(u){const v=$('viewer'),m=$('vmap');v.style.display='flex';$('vnote').textContent='';
m.innerHTML='<iframe src="'+u+'" style="flex:1;border:0;background:#fff"></iframe>'}
function openPat(){const u='http://'+H+':8080';if(SITE==='t14')return $('pat').onclick({preventDefault(){}});LOCAL?page(u):window.open(u,'elmhr-pat')}
function unview(){$('viewer').style.display='none';$('vmap').innerHTML=''}
document.addEventListener('keydown',e=>{if(e.key==='Escape')unview()});
if(['localhost','127.0.0.1'].includes(location.hostname))$('exitbtn').style.display='block';
async function ex(){if(!confirm('Close the full-screen menu and go to the Pi desktop?'))return;await post('/exit')}
async function off(){if(!confirm('Shut down the Pi now?'))return;const j=await post('/shutdown');
msg(j.ok?'Shutting down. Unplug power when the green light on the Pi stops blinking.':'Shut down failed',j.ok?'ok':'bad')}
function showSync(y,now){const b=$('sync');if(SITE==='t14'){b.style.display='none';return}
if(!y){b.className='banner amber';b.innerHTML='&#9888; Not stocked for the field yet. Before deploying, tap <b>Stock up for the field</b> (Pi on home WiFi), or run <b>Sync to Go-Kit Pi</b> on a home computer.';return}
const d=new Date(y.t*1000),ds=d.toLocaleDateString([],{month:'short',day:'numeric',year:'numeric'}),
days=Math.floor((now-y.t)/86400);let miss=(y.missing||'').split(',').filter(Boolean);
let age=days<0?' (check the Pi clock)':days==0?' (today)':days==1?' (yesterday)':' ('+days+' days ago)';
let t=(y.src==='pi'?'Last stocked up: <b>':'Last synced from your home computer: <b>')+ds+'</b>'+age;
if(miss.includes('clock'))t+='<br>&#9888; Pi clock was not set. Check the time before logging.';miss=miss.filter(m=>m!='clock');
if(miss.length)t+='<br>&#9888; Not done: '+miss.join(', ');
if(days>30)t+='<br>&#9888; Over a month old. Stock up again before deploying.';
b.className='banner '+(miss.length||days>30||(y.missing||'').includes('clock')?'amber':'ok');b.innerHTML=t}
let LBUSY=0,LFAIL=0;const LOST=()=>SITE==='t14'?'Lost contact with the screen program. Close this window and open ELMHR Go-Kit Screen (T14) again.':'Lost contact with the Pi. Is it turned on and on the same WiFi?';
async function load(){if(LBUSY)return;LBUSY=1;try{const ac=new AbortController(),tm=setTimeout(()=>ac.abort(),25000);const j=await (await fetch('/status',{signal:ac.signal})).json();clearTimeout(tm);ST=j;LFAIL=0;if($('msg').textContent===LOST())msg('');$('call').textContent=j.call?'\\u00b7 '+j.call:'';$('ver').textContent=j.ver?'v'+j.ver:'';
if(j.manual){$('f').textContent='by hand';$('f').className='v';$('radiowrap').style.display='none'}else{
$('f').textContent=j.freq?(j.freq/1e6).toFixed(3):'radio off?';$('f').className='v '+(j.freq?'':'bad');}
$('m').textContent=j.manual?'tune the radio yourself':j.mode==='PKTFM'?'FM-D data (mic off)':j.mode==='FM'?'FM voice (mic on)':(j.mode||'-');
const bad=Object.entries(j.services).filter(([k,v])=>v!=='active').map(([k])=>k),p=j.power||{};let s=bad.length?
'<span class="bad">Not running: '+bad.join(', ')+'</span>':'<span class="ok">All systems OK</span>';
if(p.undervolt)s+='<br><span class="bad">LOW POWER: check the supply</span>';
if(p.batt_pct!=null)s+='<br>Battery '+Math.round(p.batt_pct)+'%'+(p.plugged?' (charging)':'');if(p.temp_c!=null)s+=(p.temp_c>75?'<br><span class="warn">':'<br><span>')+'Pi '+Math.round(p.temp_c)+'&deg;C</span>';
const bt=$('batt');if(p.batt_pct!=null&&!p.plugged&&p.batt_pct<=j.warn_pct){bt.style.display='block';
bt.innerHTML='BATTERY LOW: '+Math.round(p.batt_pct)+'%<small>Plug in power now. The Pi shuts itself down safely at '+Math.round(j.off_pct)+'%.</small>'}else bt.style.display='none';
if(j.usbw!=null){const w=$('usbw');w.style.display=j.usbw?'block':'none';if(j.usbw)w.innerHTML='&#9888; MESH RADIO ON PI POWER<small>'+esc(j.usbw)+'</small>';
USBN=j.usbover||0;const o=$('usbo');o.style.display=USBN>USBHIDE?'block':'none';
if(USBN>USBHIDE)o.innerHTML='&#9888; USB POWER OVERLOAD ('+USBN+'x since start)<small>The Pi switched its USB ports off and on. Something draws too much power: put the mesh radio or any charging device on a powered USB hub. If the keyboard or mouse stopped working, restart the Pi. Tap to hide.</small>'}
const A=j.alerts,ht=$('heat'),vb=$('v12');if(p.supply_v!=null)s+='<br>12 V supply '+p.supply_v.toFixed(1)+' V';
if(p.temp_c!=null&&p.temp_c>=A.heat_warn){const r=p.temp_c>=A.heat_red;ht.className='banner '+(r?'red':'amber');ht.style.display='block';
ht.innerHTML=(r?'PI TOO HOT: ':'PI GETTING HOT: ')+Math.round(p.temp_c)+'&deg;C<small>'+(r?'Open the case lid now and get air to the Pi. It slows down to protect itself.':'Open the case lid or move the kit out of the sun.')+'</small>'}else ht.style.display='none';
if(p.supply_v!=null&&p.supply_v<=A.v12_warn){const r=p.supply_v<=A.v12_red;vb.className='banner '+(r?'red':'amber');vb.style.display='block';
vb.innerHTML='12 V SUPPLY '+(r?'VERY LOW: ':'LOW: ')+p.supply_v.toFixed(1)+' V<small>'+(r?'Swap or charge the 12 V battery now. The radio may drop out on transmit.':'The 12 V battery is running down. Plan a swap or charge.')+'</small>'}else vb.style.display='none';
const y=j.yeti,yb=$('yeti');if(y){s+=y.ok?'<br>Yeti '+Math.round(y.pct)+'% &middot; in '+Math.round(y.win)+' W &middot; out '+Math.round(y.wout)+' W':'<br><span class="warn">Yeti not answering on WiFi</span>';
if(y.ok&&y.pct<=y.warn){const r=y.pct<=y.warn/2;yb.className='banner '+(r?'red':'amber');yb.style.display='block';
yb.innerHTML='YETI BATTERY '+(r?'VERY LOW: ':'LOW: ')+Math.round(y.pct)+'%<small>'+(y.win>5?'Charging at '+Math.round(y.win)+' W.':'Put out the solar panels or plug the Yeti in.')+(y.mins>0?' About '+Math.floor(y.mins/60)+' h '+(y.mins%60)+' min left at this load.':'')+'</small>'}else yb.style.display='none'}else yb.style.display='none';
OFS=j.now*1000-Date.now();if(INC.list.length)incShow();$('clockw').style.display=j.clock_ok===false?'block':'none';showJob(j.job);showSync(j.sync,j.now);gpsShow(j.gps);wxShow(j.weather);if(SITE!=='t14')touchShow();const ml=$('mail');if(j.mail.n>0){ml.style.display='block';ml.innerHTML='&#9993; '+j.mail.n+' NEW MESSAGE'+(j.mail.n>1?'S':'')+
'<small>Came in through '+j.mail.call+'. Tap here to read them.</small>'}else ml.style.display='none';
$('s').innerHTML=s;$('pw').innerHTML=j.pw_saved?'':'<span class="warn">Pat asks for the Winlink password</span>';
$('lvl').textContent='Packet audio level: '+(j.level===null?'no packets heard yet':j.level+' (aim 30-50)'+(j.level_age>600?', old':''));
const c=j.conn;if(c.state==='busy')msg(c.text,'warn');else if(c.t&&c.t!==shown&&c.state!=='idle'){shown=c.t;msg(c.text,c.state)}
}catch(e){if(++LFAIL>=2)msg(LOST(),'bad')}finally{LBUSY=0}}
clk();setInterval(clk,10000);gws();tools();incLoad();setInterval(incLoad,60000);netLoad();setInterval(netLoad,20000);load();setInterval(load,5000);setInterval(vgws,5000);
</script></body></html>"""


YAAC_JAR = os.path.expanduser("~/YAAC/YAAC.jar")


def yaac(aprs, local):
    """APRS tapped on the Pi's own screen opens YAAC; any other mode closes it. The desktop-session helper
    (~/elmhr/yaac-helper.sh, started at login) reads ~/elmhr/.yaac-cmd and does the actual start/stop."""
    if not os.path.isfile(YAAC_JAR):
        return ""
    running = subprocess.run(["pgrep", "-f", "YAAC.jar"], capture_output=True).returncode == 0
    if T14:                                # aprs-start.sh brings up rigctld, Direwolf, 144.390 FM-D and YAAC
        if aprs and not running:
            subprocess.Popen(["x-terminal-emulator", "-e", os.path.expanduser("~/elmhr/aprs-start.sh")],
                             start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return "starting"
        if not aprs and running:
            subprocess.run(["pkill", "-f", "YAAC.jar"])
            return "closing"
        return "open" if aprs and running else ""
    cmd = "start" if aprs and local and not running else "stop" if not aprs and running else ""
    first = os.path.expanduser("~/elmhr/.yaac-first-done")
    if cmd == "start" and not os.path.exists(first):
        # first time: YAAC's own setup asks for the port, and its window would cover the menu, so show the
        # settings first and open YAAC on the next tap
        open(first, "w").close()
        return "first"
    if cmd:
        with open(os.path.expanduser("~/elmhr/.yaac-cmd"), "w") as f:
            f.write(cmd)
    return {"start": "starting", "stop": "closing"}.get(cmd, "open" if aprs and running else "")


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/status":
            return self._send(200, status())
        if self.path == "/gateways":
            return self._send(200, gateways())
        if self.path == "/syncpi" and T14:
            return self._send(200, {"addr": pi_addr()})
        if self.path == "/vara" and T14:
            return self._send(200, vara_list())
        if self.path == "/varaver" and T14:
            return self._send(200, vara_versions())
        if self.path == "/stockup" and not T14:
            return self._send(200, stock_up(False))
        if self.path == "/net":
            return self._send(200, ics("/roster"))
        if self.path == "/tools":
            return self._send(200, elmhr_tools.info())
        if self.path == "/notes":
            return self._send(200, notes_list())
        if not T14 and self.path == "/sensors":
            return self._send(200, sensors())
        if not T14 and self.path == "/sensors_boot":       # startup card: once per Pi start, on the Pi's own screen
            seen = os.path.expanduser("~/elmhr/.sensors-shown")
            try:
                done = open(seen).read().strip() == boot_id()
            except OSError:
                done = False
            if done or self.client_address[0] not in ("127.0.0.1", "::1"):
                return self._send(200, {"show": False})
            r = sensors()
            with open(seen, "w") as f:
                f.write(boot_id() + "\n")
            return self._send(200, {"show": any(x["state"] != "off" for x in r["sensors"]), **r})
        if self.path == "/meshscripts":
            j = ics("/scripts")
            try:
                return self._send(200, {"scripts": json.loads(j.get("scriptsjson", "[]"))})
            except ValueError:
                return self._send(200, {"scripts": []})
        if self.path == "/mesh":
            return self._send(200, mesh())
        if self.path == "/incidents":
            return self._send(200, elmhr_ics205.load_all())
        if self.path.startswith("/prop/"):
            f = elmhr_tools.safe_file(urllib.parse.unquote(self.path[6:]))
            if not f:
                return self._send(404, {"error": "not found"})
            ctype = "image/png" if f.endswith(".png") else "application/vnd.google-earth.kml+xml"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            if f.endswith(".kml"):
                self.send_header("Content-Disposition", 'attachment; filename="%s"' % os.path.basename(f))
            self.end_headers()
            with open(f, "rb") as fh:
                self.wfile.write(fh.read())
            return
        if self.path in ("/", "/index.html"):
            return self._send(200, PAGE.replace("__MODES__", json.dumps(MODES)).replace("__SITE__", "t14" if T14 else "pi").replace("__RADIO__", RADIO),
                              "text/html; charset=utf-8")
        self._send(404, {"error": "not found"})

    def do_POST(self):
        try:
            b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path == "/mode":
                i = int(b.get("preset", -1))
                if not 0 <= i < len(MODES):
                    return self._send(400, {"error": "bad preset"})
                ok = tune(MODES[i]["freq"], MODES[i]["mode"])
                return self._send(200, {"ok": ok, "yaac": yaac(MODES[i]["freq"] == 144390000, self.client_address[0] in ("127.0.0.1", "::1")) if ok else ""})
            if self.path == "/connect":
                return self._send(200, connect(b.get("call"), b.get("khz", 0)))
            if self.path == "/admin":
                return self._send(200, admin(b))
            if self.path == "/net":
                return self._send(200, net(b))
            if self.path == "/tools":
                return self._send(200, elmhr_tools.start(b, here_locator()))
            if self.path == "/mesh":
                return self._send(200, mesh(b))
            if self.path == "/wxlog":
                return self._send(200, wx_log())
            if self.path == "/notes":
                return self._send(200, notes(b, self.client_address[0] in ("127.0.0.1", "::1")))
            if self.path == "/meshscript":
                return self._send(200, mesh_script(b))
            if not T14 and self.path == "/usb":
                return self._send(200, usb_copy())
            if self.path == "/spots":
                return self._send(200, elmhr_tools.save_spot(b, pat_cfg().get("locator", "")))
            if not T14 and self.path == "/stockup":
                return self._send(200, stock_up(True))
            if T14 and self.path == "/syncpi":
                return self._send(200, sync_pi(b))
            if T14 and self.path == "/vara":
                return self._send(200, vara_connect(b))
            if T14 and self.path == "/varaver":
                return self._send(200, vara_pick(b))
            if T14 and self.path == "/patweb":
                return self._send(200, t14_patweb(b))
            if T14 and self.path in ("/exit", "/clock", "/shutdown"):
                return self._send(403, {"error": "Not on the T14"})
            if self.path == "/exit":                # only from the Pi's own screen, no PIN needed
                if self.client_address[0] not in ("127.0.0.1", "::1"):
                    return self._send(403, {"error": "Exit works only on the Pi's own screen"})
                r = subprocess.run(["pkill", "-f", "chromium.*--kiosk"], capture_output=True)
                return self._send(200, {"ok": r.returncode == 0})
            if self.path == "/chan":
                return self._send(200, chan(b, self.client_address[0] in ("127.0.0.1", "::1")))
            if self.path == "/incidents":
                return self._send(200, elmhr_ics205.delete(b.get("name")) if b.get("action") == "delete"
                                  else elmhr_ics205.save(b))
            if self.path == "/clock":
                return self._send(200, set_clock(b))
            if self.path == "/mail_seen":
                MAIL.clear()
                MAIL["n"] = 0
                return self._send(200, {"ok": True})
            if self.path == "/shutdown":
                self._send(200, {"ok": True})
                threading.Timer(2, sudo, args=(SHUTDOWN, "-h", "now")).start()
                return
            self._send(404, {"error": "not found"})
        except Exception as e:  # noqa: BLE001
            self._send(500, {"error": str(e)})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print("[gokit] ELMHR go-kit menu on :%d (user %s)" % (PORT, USER), flush=True)
    if not T14:
        threading.Thread(target=gps_watch, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
