# ELMHR field tools for the go-kit menu  --  Copyright 2026 Don Chase, WQ6K
# Free for non-commercial use under the PolyForm Noncommercial License 1.0.0.
"""Repeater ranking (SPLAT!), repeater coverage maps (SPLAT!), HF best band (VOACAP) and the
Goal Zero Yeti battery reading. Scripts live in ~/elmhr/prop (installed by prop-install.sh).
One tool runs at a time in the background; the menu polls JOB through /status."""
import json, os, re, shutil, subprocess, threading, time, urllib.request

P = os.path.expanduser("~/elmhr/prop")
SPOTS = os.path.join(P, "sites", "spots.json")
JOB = {"state": "idle"}
LOCK = threading.Lock()
VANTS = {  # key: (label, gain dBd incl. feedline, fixed height m or None = on a mast you give)
    "duck": ("Rubber duck on the radio", -5.0, 1.5),
    "mag": ("Mag-mount on a car roof", 0.0, 1.5),
    "jpole": ("J-pole on a mast", -1.0, None),
    "vert": ("Vertical (collinear) on a mast", 2.0, None),
    "yagi": ("Yagi on a mast, aimed at the repeater", 5.0, None),
}
VPWR = [5, 25, 50]


def vstation(b):
    """(label, ERP W, height m) for the VHF/UHF antenna and power the operator picked."""
    k = b.get("vant") if b.get("vant") in VANTS else "duck"
    label, gain, h = VANTS[k]
    try:
        w = int(b.get("vpwr"))
    except (TypeError, ValueError):
        w = 5
    w = w if w in VPWR else 5
    if h is None:
        try:
            h = max(1.0, min(30.0, float(b.get("vup") or 6)))
        except ValueError:
            h = 6.0
        label += " %.0f m up" % h
    return "%s, %d W" % (label, w), round(w * 10 ** (gain / 10), 2), h
HF_MODES = ["SSB", "CW", "VARA", "FT8"]
YETI_IP = os.environ.get("YETI_IP", "").strip()
YETI_WARN = float(os.environ.get("YETI_WARN", "20"))
YETI = {"t": 0, "d": None}
SAFE = re.compile(r"^(paths|maps)/[\w.\-]+\.(png|kml)$")


def grid_ll(g):
    """Maidenhead grid (4 or 6 characters) -> centre lat, lon."""
    g = g.strip().upper()
    if not re.fullmatch(r"[A-R]{2}\d{2}([A-X]{2})?", g):
        return None
    lon = (ord(g[0]) - 65) * 20 - 180 + int(g[2]) * 2
    lat = (ord(g[1]) - 65) * 10 - 90 + int(g[3])
    if len(g) == 6:
        lon += (ord(g[4]) - 65) * 5 / 60 + 2.5 / 60
        lat += (ord(g[5]) - 65) * 2.5 / 60 + 1.25 / 60
    else:
        lon, lat = lon + 1, lat + 0.5
    return round(lat, 5), round(lon, 5)


def where(text, locator):
    """'46.61, -123.23' or a grid square; blank = Pat's locator. Returns (lat, lon, label) or None."""
    t = (text or "").strip() or (locator or "")
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*[,; ]\s*(-?\d+(?:\.\d+)?)\s*", t)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        return (lat, lon, "%.4f, %.4f" % (lat, lon)) if -90 <= lat <= 90 and -180 <= lon <= 180 else None
    ll = grid_ll(t)
    return (ll[0], ll[1], "grid " + t.upper()) if ll else None


def _names(fname):
    try:
        return [l.split()[0] for l in open(os.path.join(P, "sites", fname))
                if l.strip() and not l.lstrip().startswith("#")]
    except OSError:
        return []


def spots():
    try:
        return json.load(open(SPOTS))
    except (OSError, ValueError):
        return []


def save_spot(b, locator):
    """Saved field spots in ~/elmhr/prop/sites/spots.json:
    {action: save|delete, name, where}  or  {action: add_rpt|del_rpt, name, call, freq, where, agl}.
    A spot with its own repeaters uses them instead of repeaters.txt (deployments away from home)."""
    name = re.sub(r"\s+", " ", str(b.get("name", ""))).strip()[:40]
    if not name:
        return {"error": "Give the spot a name."}
    a = b.get("action")
    old = next((x for x in spots() if x["name"].lower() == name.lower()), None)
    s = [x for x in spots() if x is not old and x["name"].lower() != name.lower()]
    if a == "save":
        loc = where(b.get("where"), locator)
        if not loc:
            return {"error": "Type the spot's location first (46.6123, -123.2345 or a grid square)."}
        s.append({"name": name, "where": "%.5f, %.5f" % (loc[0], loc[1]), "repeaters": (old or {}).get("repeaters", [])})
    elif a in ("add_rpt", "del_rpt"):
        if not old:
            return {"error": "Save the spot first, then add its repeaters."}
        call = re.sub(r"[^A-Z0-9/-]", "", str(b.get("call", "")).upper())[:12]
        if not call:
            return {"error": "Type the repeater's call sign."}
        rl = [r for r in old.get("repeaters", []) if r["call"] != call]
        if a == "add_rpt":
            loc = where(b.get("where"), "")
            try:
                freq = float(b.get("freq"))
                agl = float(b.get("agl") or 30)
            except (TypeError, ValueError):
                return {"error": "Type the repeater's output frequency in MHz, e.g. 146.860."}
            if not loc or not 28 <= freq <= 1300:
                return {"error": "Type the repeater's location (46.6123, -123.2345) and frequency in MHz."}
            rl.append({"call": call, "lat": loc[0], "lon": loc[1], "freq": freq, "agl": agl})
        old["repeaters"] = sorted(rl, key=lambda r: r["call"])
        s.append(old)
    elif a != "delete":
        return {"error": "unknown action"}
    s.sort(key=lambda x: x["name"].lower())
    os.makedirs(os.path.dirname(SPOTS), exist_ok=True)
    json.dump(s, open(SPOTS, "w"), indent=1)
    return {"ok": True, "spots": s}


def spot_repeaters(spot_name):
    """(extra env, repeater names) for a tool run: the spot's own list if it has one, else repeaters.txt."""
    sp = next((x for x in spots() if x["name"] == spot_name), None)
    if not sp or not sp.get("repeaters"):
        return {}, _names("repeaters.txt")
    f = os.path.join(P, "sites", "spot-%s.txt" % re.sub(r"\W+", "-", sp["name"]).strip("-"))
    with open(f, "w") as fh:
        fh.write("# repeaters for saved spot %s (written by the go-kit menu)\n" % sp["name"])
        for r in sp["repeaters"]:
            fh.write("%s %.5f %.5f %.4f %g\n" % (r["call"], r["lat"], r["lon"], r["freq"], r["agl"]))
    return {"RPT_LIST": f}, [r["call"] for r in sp["repeaters"]]


def info():
    return {"installed": os.path.isfile(os.path.join(P, "splat-path.sh")),
            "voacap": shutil.which("voacapl") is not None, "spots": spots(),
            "repeaters": _names("repeaters.txt"), "targets": _names("hf-targets.txt"),
            "vants": [[k, v[0]] for k, v in VANTS.items()], "vmast": [k for k, v in VANTS.items() if v[2] is None],
            "vpwr": [[str(w), "%d W" % w] for w in VPWR], "modes": HF_MODES, "job": JOB}


def _existing(names):
    return [n for n in names if os.path.isfile(os.path.join(P, n))]


def _flat_warning():
    sdf = os.path.join(P, "sdf")
    if os.path.isdir(sdf) and any(f.endswith(".sdf") for f in os.listdir(sdf)):
        return ""
    return ("WARNING: NO TERRAIN DATA - results assume flat ground and are too optimistic.\n"
            "Connect the Pi to the internet and run the tool again (it downloads the terrain once).\n\n")


def _work(cmd, env, finish):
    try:
        p = subprocess.run(cmd, env=dict(os.environ, **env), capture_output=True, text=True, timeout=3600,
                           stdin=subprocess.DEVNULL)
        text, files = finish(p)
        if text and cmd[0].endswith((".sh",)):
            text = _flat_warning() + text
        JOB.update(state="ok" if text else "bad", text=text or ("The tool stopped with an error:\n" + (p.stdout + p.stderr)[-1500:]),
                   files=files, t=int(time.time()))
    except Exception as e:  # noqa: BLE001
        JOB.update(state="bad", text="The tool failed: %s" % e, files=[], t=int(time.time()))


def start(b, locator):
    if not info()["installed"]:
        return {"error": "Field tools are not installed yet. Run prop-install.sh on the Pi."}
    kind = b.get("tool")
    if kind == "clear":                      # Close button: forget the last result
        with LOCK:
            if JOB.get("state") != "busy":
                JOB.clear()
                JOB.update(state="idle")
        return {"ok": True}
    loc = where(b.get("where"), locator)
    if kind in ("rank", "hf", "ant") and not loc:
        return {"error": "Could not read the location. Use 46.6123, -123.2345 or a grid square like CN86."}
    rl_env, rl_names = spot_repeaters(b.get("spot"))
    if kind in ("rank", "map") and not rl_names:
        return {"error": "Your repeater list is empty. Add your local repeaters first: in Field tools, save a spot and add its "
                         "repeaters, or type them into ~/elmhr/prop/sites/repeaters.txt (one per line: CALL LAT LON MHz), "
                         "or copy the list from a home computer with Sync to Go-Kit Pi."}
    with LOCK:
        if JOB.get("state") == "busy":
            return {"error": "Another tool is still working. Please wait for it to finish."}
        if kind == "rank":
            label, erp, agl = vstation(b)
            name = "Field-" + time.strftime("%m%d-%H%M")
            env = {"HOME_NAME": name, "HOME_LAT": str(loc[0]), "HOME_LON": str(loc[1]), "HOME_AGL": str(agl), "ERP": str(erp), **rl_env}
            cmd = [os.path.join(P, "splat-path.sh")]
            title = "Repeaters reachable from %s with %s" % (loc[2], label)

            def finish(p, name=name, title=title):
                try:
                    rank = open(os.path.join(P, "paths", name + "-ranking.txt")).read()
                except OSError:
                    return "", []
                files = sorted(f for f in os.listdir(os.path.join(P, "paths")) if f.startswith(name + "-to-") and f.endswith("-profile.png"))
                return (title + "\n\n" + rank + "\nVerdict = your signal at the repeater: -95 dBm or better full quieting, "
                        "-110 good, -118 scratchy"), ["paths/" + f for f in files]
        elif kind == "hf":
            if not info()["voacap"]:
                return {"error": "VOACAP is not installed yet. Run prop-install.sh on the Pi."}
            mode = b.get("mode") if b.get("mode") in HF_MODES else "SSB"
            env = {"MODE": mode, "PWR": "100", "HOME_LAT": str(loc[0]), "HOME_LON": str(loc[1]), "HOME_NAME": str(loc[2])[:12]}
            cmd = ["python3", os.path.join(P, "voacap-hf.py")]
            title = "HF from %s, %s, 100 W" % (loc[2], mode)

            def finish(p, mode=mode, title=title):
                try:
                    now = open(os.path.join(P, "hf", "now-%s.txt" % mode)).read()
                except OSError:
                    return "", []
                tables = "\n\n".join(open(os.path.join(P, "hf", "%s-%s.txt" % (n, mode))).read().strip()
                                     for n in _names("hf-targets.txt")
                                     if os.path.isfile(os.path.join(P, "hf", "%s-%s.txt" % (n, mode))))
                return title + "\n\nBEST BAND RIGHT NOW\n" + now + "\n24-HOUR TABLES\n" + tables, []
        elif kind == "ant":
            if not info()["voacap"]:
                return {"error": "VOACAP is not installed yet. Run prop-install.sh on the Pi."}
            mode = b.get("mode") if b.get("mode") in HF_MODES else "SSB"
            env = {"MODE": mode, "PWR": "100", "HOME_LAT": str(loc[0]), "HOME_LON": str(loc[1]), "HOME_NAME": str(loc[2])[:12]}
            cmd = ["python3", os.path.join(P, "antenna-plan.py")]
            wire = b.get("wire") or {}
            if wire.get("kind") == "vertical":
                try:
                    cmd += ["vertical", "%.1f" % float(wire["len"]), "%d" % max(0, min(120, int(float(wire["up"]))))]
                except (KeyError, TypeError, ValueError):
                    return {"error": "Give your vertical's height in metres and its number of radials, e.g. 10 and 8."}
            elif wire.get("kind") in ("dipole", "longwire", "invl"):
                try:
                    cmd += [wire["kind"], "%.1f" % float(wire["len"]), "%.1f" % float(wire["up"])]
                except (KeyError, TypeError, ValueError):
                    return {"error": "Give your wire's length and height in metres, e.g. 20 and 6."}
            title = "Antenna plan from %s, %s, 100 W" % (loc[2], mode)

            def finish(p, mode=mode, title=title):
                try:
                    return title + "\n\n" + open(os.path.join(P, "hf", "antenna-plan-%s.txt" % mode)).read() + (
                        "\nHigher = more hours per day that band works. LOCAL is NVIS range (nets, EOC); REGION is farther."), []
                except OSError:
                    return "", []
        elif kind == "map":
            rpt = b.get("rpt")
            if rpt not in rl_names:
                return {"error": "Pick a repeater from the list."}
            mlabel, merp, magl = vstation(b)
            env = {"RANGE": str(int(b.get("range") or 40)), "HT_W": str(round(5 * 10 ** -0.5, 2)),
                   "MOB_W": str(merp), "MOB_AGL": str(magl), **rl_env}
            cmd = [os.path.join(P, "splat-rptmap.sh"), rpt]

            def finish(p, rpt=rpt, mlabel=mlabel):
                files = _existing(["maps/%s-hears-%s%s" % (rpt, k, e) for e in (".png", "-ck.png", ".kml") for k in ("HT", "MOB")])
                if not files:
                    return "", []
                return ("Where %s hears you. Left: 5 W handheld, rubber duck. Right: your setup, %s. Colour keys below.\n"
                        "Colours = your signal at the repeater: -95 dBm or better full quieting, -110 good, -118 scratchy.\n"
                        "Open the .kml file in Google Earth to see it on the map." % (rpt, mlabel)), files
        else:
            return {"error": "unknown tool"}
        JOB.clear()
        JOB.update(state="busy", tool=kind, text="Working on it. This takes 1 to 10 minutes on the Pi...", t=int(time.time()), files=[])
    threading.Thread(target=_work, args=(cmd, env, finish), daemon=True).start()
    return {"ok": True}


def safe_file(rel):
    """Path inside ~/elmhr/prop for /prop/<rel>, or None."""
    return os.path.join(P, rel) if SAFE.match(rel or "") and os.path.isfile(os.path.join(P, rel)) else None


def yeti():
    """Goal Zero Yeti battery over its local WiFi API (GET http://YETI_IP/state). Cached 20 s."""
    if not YETI_IP:
        return None
    if time.time() - YETI["t"] < 20:
        return YETI["d"]
    try:
        s = json.load(urllib.request.urlopen("http://%s/state" % YETI_IP, timeout=3))
        d = {"ok": True, "pct": s.get("socPercent"), "win": s.get("wattsIn"), "wout": s.get("wattsOut"),
             "mins": s.get("timeToEmptyFull"), "warn": YETI_WARN}
    except Exception:  # noqa: BLE001
        d = {"ok": False, "warn": YETI_WARN}
    YETI.update(t=time.time(), d=d)
    return d
