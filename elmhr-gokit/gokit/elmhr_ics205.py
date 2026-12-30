"""elmhr_ics205.py -- incident channel plans (from an ICS-205) for the ELMHR go-kit menu.

One plain-text file per incident in ~/elmhr/incidents/ -- the same files the T14 makes and
"Sync to Go-Kit Pi" copies over. Example:

    Incident: Centralia flood drill
    From: 2026-12-12 08:00
    To: 2026-12-12 16:00
    Instructions: Net control is the EOC. Check in on Coordination first.
    # Function | Channel name | RX MHz | TX MHz (blank = same) | Tone | Mode | Remarks
    Coordination | W7EOC repeater | 147.200 | 147.800 | 110.9 | FM | net control
    Tactical 1 | Simplex | 146.520 | | | FM |
    Support | NWS Seattle | 162.550 | | | FM | weather, listen only

Copyright 2026 Don Chase, WQ6K -- PolyForm Noncommercial 1.0.0
"""
import os
import re
import time

DIR = os.path.expanduser("~/elmhr/incidents")
FMT = "%Y-%m-%d %H:%M"
MODES = ["FM", "AM", "USB", "LSB", "Digital"]
HEAD = "# Function | Channel name | RX MHz | TX MHz (blank = same) | Tone | Mode | Remarks\n"
# US amateur bands (MHz); a channel the radio receives outside these is listen only
HAM = [(1.8, 2.0), (3.5, 4.0), (5.3305, 5.4065), (7.0, 7.3), (10.1, 10.15), (14.0, 14.35), (18.068, 18.168),
       (21.0, 21.45), (24.89, 24.99), (28.0, 29.7), (50.0, 54.0), (144.0, 148.0), (420.0, 450.0)]
# what the radio can receive, from the radio profile picked at install (default: the IC-7100)
RX = [tuple(float(x) for x in r.split("-")) for r in
      os.environ.get("GOKIT_RADIO_RX", "0.03-199.999,400-470").split(",") if r.strip()]


def _t(s):
    try:
        return time.mktime(time.strptime(s.strip(), FMT))
    except ValueError:
        return None


def _mhz(s):
    try:
        v = float(str(s).strip())
        return v if 0 < v < 3000 else None
    except ValueError:
        return None


def _in(f, bands):
    return f is not None and any(a <= f <= b for a, b in bands)


def parse(text):
    inc = {"name": "", "from": "", "to": "", "instructions": [], "channels": []}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"Instructions\s*:\s*(.*)$", line, re.I)
        if m:
            inc["instructions"].append(m.group(1).strip())
            continue
        m = re.match(r"(Incident|From|To)\s*:\s*(.*)$", line, re.I)
        if m:
            inc[{"incident": "name"}.get(m.group(1).lower(), m.group(1).lower())] = m.group(2).strip()
            continue
        p = [x.strip() for x in line.split("|")] + [""] * 7
        if _mhz(p[2]):
            inc["channels"].append({"function": p[0], "name": p[1], "rx": p[2], "tx": p[3], "tone": p[4],
                                    "mode": p[5] or "FM", "remarks": p[6]})
    return inc


def check(c):
    """What the radio can do with this channel: talk, listen (not a ham frequency) or nothing."""
    rx, tx = _mhz(c["rx"]), _mhz(c["tx"]) or _mhz(c["rx"])
    if c["mode"].lower().startswith("dig") or not _in(rx, RX):
        return "none"
    return "talk" if _in(rx, HAM) and _in(tx, HAM) and _in(tx, RX) else "listen"


def slug(name):
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[:60] or "incident"


def status(inc, now):
    a, b = _t(inc["from"]) or 0, _t(inc["to"]) if inc["to"] else None
    return "upcoming" if now < a else "ended" if b and now > b else "now"


def load_all(now=None):
    now = now or time.time()
    out = []
    for f in sorted(os.listdir(DIR)) if os.path.isdir(DIR) else []:
        if f.endswith(".txt"):
            inc = parse(open(os.path.join(DIR, f), errors="replace").read())
            if inc["name"]:
                inc["status"] = status(inc, now)
                for c in inc["channels"]:
                    c["can"] = check(c)
                out.append(inc)
    # current = in its time period (latest start wins), else the next one coming up, else the last one that ended
    key = lambda i: _t(i["from"]) or 0  # noqa: E731
    pick = (sorted([i for i in out if i["status"] == "now"], key=key)[-1:] or
            sorted([i for i in out if i["status"] == "upcoming"], key=key)[:1] or
            sorted(out, key=key)[-1:])
    return {"list": sorted(out, key=key, reverse=True), "current": pick[0]["name"] if pick else ""}


def save(b):
    name = re.sub(r"\s+", " ", str(b.get("name", ""))).strip()[:80]
    if not name:
        return {"ok": False, "error": "Type the incident name"}
    fr, to = str(b.get("from", "")).replace("T", " ")[:16], str(b.get("to", "")).replace("T", " ")[:16]
    if not _t(fr):
        return {"ok": False, "error": "Set the start date and time"}
    if to and (not _t(to) or _t(to) <= _t(fr)):
        return {"ok": False, "error": "The end must be after the start (or leave it blank)"}
    rows = []
    for c in b.get("channels", []):
        c = {k: re.sub(r"[|\r\n]", " ", str(c.get(k, ""))).strip()[:60]
             for k in ("function", "name", "rx", "tx", "tone", "mode", "remarks")}
        if not c["rx"] and not c["name"]:
            continue
        if not _mhz(c["rx"]):
            return {"ok": False, "error": "Channel %s: RX MHz must be a number like 147.200" % (c["function"] or c["name"])}
        if c["tx"] and not _mhz(c["tx"]):
            return {"ok": False, "error": "Channel %s: TX MHz must be a number or blank" % (c["function"] or c["name"])}
        if c["tone"] and not re.fullmatch(r"\d{2,3}(\.\d)?", c["tone"]):
            return {"ok": False, "error": "Channel %s: tone must look like 110.9, or blank" % (c["function"] or c["name"])}
        rows.append(" | ".join([c["function"], c["name"], c["rx"], c["tx"], c["tone"], c["mode"] or "FM", c["remarks"]]))
    if not rows:
        return {"ok": False, "error": "Enter at least one channel (RX MHz)"}
    ins = [re.sub(r"\s+", " ", x).strip()[:300] for x in str(b.get("instructions", "")).splitlines()]
    ins = "".join("Instructions: %s\n" % x for x in ins[:20] if x)
    os.makedirs(DIR, exist_ok=True)
    old = str(b.get("old", ""))
    if old and old != name and os.path.isfile(os.path.join(DIR, slug(old) + ".txt")):
        os.remove(os.path.join(DIR, slug(old) + ".txt"))
    with open(os.path.join(DIR, slug(name) + ".txt"), "w") as f:
        f.write("# ELMHR incident channel plan (ICS-205)\nIncident: %s\nFrom: %s\nTo: %s\n%s%s%s\n"
                % (name, fr, to, ins, HEAD, "\n".join(rows)))
    return {"ok": True, "name": name}


def delete(name):
    p = os.path.join(DIR, slug(str(name)) + ".txt")
    if not os.path.isfile(p):
        return {"ok": False, "error": "No such incident"}
    os.remove(p)
    return {"ok": True}


def find(name, i):
    for inc in load_all()["list"]:
        if inc["name"] == name and 0 <= i < len(inc["channels"]):
            return inc, inc["channels"][i]
    return None, None


def rig_steps(c):
    """rigctl commands that put the IC-7100 on this channel (repeater offset and tone only when it can talk)."""
    rx, tx = _mhz(c["rx"]), _mhz(c["tx"]) or _mhz(c["rx"])
    mode = c["mode"].upper() if c["mode"].upper() in ("FM", "AM", "USB", "LSB") else "FM"
    steps = [["V", "VFOA"], ["M", mode, "0"], ["F", str(int(round(rx * 1e6)))]]
    if mode == "FM":
        shift = round((tx - rx) * 1e6) if c["can"] == "talk" else 0
        steps += [["R", "+" if shift > 0 else "-" if shift < 0 else "None"]]
        if shift:
            steps += [["O", str(abs(shift))]]
        tone = c["tone"] if c["can"] == "talk" else ""
        steps += [["C", str(int(round(float(tone) * 10)))], ["U", "TONE", "1"]] if tone else [["U", "TONE", "0"]]
    return steps
