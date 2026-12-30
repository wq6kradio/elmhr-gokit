#!/usr/bin/env python3
"""winlink-log.py — copy Pat's Winlink sessions into InfluxDB (measurement `winlink`) for Grafana.

Reads Pat's own event log (~/.local/state/pat/eventlog.json): every "connect" attempt and every
"exchange" (the mail session). Re-writes all sessions each run (same timestamp = overwrite, no duplicates).
Run every 2 min by winlink-log.timer.     Usage: winlink-log.py [--dry]
Writes: winlink,gateway=AC7SR-10,transport=varafm,result=ok
          sent=1i,received=2i,dur_s=31i,freq_khz=145010,subjects="> ICS-213 | < Re: test",error="-"  <start>
"""
import glob, json, os, re, sys, urllib.request
from datetime import datetime

EVLOG = os.path.expanduser(os.environ.get("PAT_EVENTLOG", "~/.local/state/pat/eventlog.json"))
MBOX = os.path.expanduser(os.environ.get("PAT_MBOX", "~/.local/share/pat/mailbox"))
ENV = os.path.expanduser("~/elmhr/cwlp/influx.env")
DRY = "--dry" in sys.argv


def tag(s):
    return re.sub(r"[ ,=\\]", "_", str(s or "?"))


def fstr(s):  # never empty: Flux sort() scrambles rows with "" string values
    return '"%s"' % (str(s).replace("\\", "/").replace('"', "'") or "-")


def subject(mid):
    for f in glob.glob(os.path.join(MBOX, "*", "*", mid + ".b2f")):
        try:
            with open(f, "rb") as fh:
                for line in fh:
                    if not line.strip():
                        break
                    if line.lower().startswith(b"subject:"):
                        return line[8:].decode("utf-8", "replace").strip()
        except OSError:
            pass
    return mid


def unix(ts):  # Pat log_time is RFC3339 with nanoseconds
    ts = re.sub(r"(\.\d{6})\d+", r"\1", ts).replace("Z", "+00:00")
    return int(datetime.fromisoformat(ts).timestamp())


def parse_url(op):  # "connect varafm:///AC7SR-10?freq=145010" -> (varafm, AC7SR-10, 145010)
    m = re.match(r"connect (\w+)://[^/]*/+([^?/]+)(?:.*[?&]freq=([\d.]+))?", op or "")
    return (m.group(1), m.group(2).upper(), float(m.group(3)) if m.group(3) else None) if m else (None, None, None)


try:
    events = [json.loads(l) for l in open(EVLOG) if l.strip().startswith("{")]
except FileNotFoundError:
    sys.exit("[winlink] no Pat event log yet at %s (make one Winlink connection first)" % EVLOG)

lines, last = [], {}
for e in events:
    if e.get("what") == "connect":
        tr, gw, fq = parse_url(e.get("operation"))
        f = e.get("freq")  # Pat: {"hz":..,"khz":..,"desc":..} = dial freq used for the attempt
        fq = (f.get("khz") if isinstance(f, dict) else None) or fq
        last = {"transport": tr or e.get("network"), "gateway": gw, "freq": fq}
        if not e.get("success"):  # connect attempt that never got through
            lines.append("winlink,gateway=%s,transport=%s,result=fail sent=0i,received=0i,dur_s=0i,%serror=%s,subjects=\"-\" %d" % (
                tag(gw), tag(last["transport"]), "freq_khz=%g," % fq if fq else "", fstr(e.get("error", "")),
                unix(e["log_time"])))
    elif e.get("what") == "exchange":
        sent, recv = e.get("sent") or [], e.get("received") or []
        subj = " | ".join(["> " + subject(m) for m in sent] + ["< " + subject(m) for m in recv])
        fq = last.get("freq")
        lines.append("winlink,gateway=%s,transport=%s,result=%s sent=%di,received=%di,dur_s=%di,%serror=%s,subjects=%s %d" % (
            tag(e.get("targetcall") or last.get("gateway")), tag(last.get("transport") or e.get("network")),
            "ok" if e.get("success") else "error", len(sent), len(recv), max(0, e["end"] - e["start"]),
            "freq_khz=%g," % fq if fq else "", fstr(e.get("error", "")), fstr(subj), e["start"]))
        last = {}

if DRY:
    print("\n".join(lines))
elif lines:
    cfg = dict(l.strip().split("=", 1) for l in open(ENV) if "=" in l and not l.startswith("#"))
    req = urllib.request.Request(
        "%s/api/v2/write?org=%s&bucket=%s&precision=s" % (cfg.get("INFLUX_URL", "http://localhost:8086").rstrip("/"),
                                                         cfg.get("INFLUX_ORG", "elmhr"), cfg.get("INFLUX_BUCKET", "cwlp")),
        data="\n".join(lines).encode(), headers={"Authorization": "Token " + cfg["INFLUX_TOKEN"]})
    urllib.request.urlopen(req, timeout=10)
print("[winlink] %d sessions/attempts from %s" % (len(lines), EVLOG), file=sys.stderr)
