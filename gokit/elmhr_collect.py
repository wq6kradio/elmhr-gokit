#!/usr/bin/env python3
# ELMHR go-kit collector  --  Copyright 2026 Don Chase, WQ6K
# Free for non-commercial use under the PolyForm Noncommercial License 1.0.0.
"""Every 2 minutes (elmhr-collect.timer): packets heard/sent by Direwolf and Pi power -> InfluxDB, then
Pat's Winlink sessions (winlink-log.py). Same timestamp = overwrite, so overlapping runs never double count.
Writes:  packet,dir=rx,call=N7GWK-10 level=42i,n=1i <t>      packet,dir=tx,call=WQ6K-10 n=1i <t>
         power temp_c=48.2,undervolt=0i,undervolt_boot=0i[,batt_pct=87,batt_v=4.01] <now>
Usage: elmhr_collect.py [--dry]
"""
import os, re, subprocess, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(HERE, "cwlp", "influx.env")


def power():
    st = {}
    try:
        st["temp_c"] = round(int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000, 1)
    except (OSError, ValueError):
        pass
    try:
        t = int(subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True,
                               timeout=5).stdout.strip().split("=")[1], 16)
        st["undervolt"] = t & 1                       # low supply voltage right now
        st["undervolt_boot"] = 1 if t & 0x10000 else 0  # happened since power-up
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    if os.environ.get("ELMHR_HAT"):                   # battery hat (PiSugar 3, X1200, INA219) once installed
        try:
            sys.path.insert(0, HERE)
            import battery
            b = battery.read_state()
            if b["percent"] is not None:
                st["batt_pct"] = b["percent"]
            if b["volts"] is not None:
                st["batt_v"] = b["volts"]
            if b.get("plugged") is not None:
                st["plugged"] = 1 if b["plugged"] else 0
        except Exception:  # noqa: BLE001
            pass
    if os.environ.get("ELMHR_12V") == "ina219":       # 12 V supply sensor (supply-setup.sh)
        try:
            sys.path.insert(0, HERE)
            import battery
            v = battery.read_12v()
            if v is not None:
                st["supply_v"] = v
        except Exception:  # noqa: BLE001
            pass
    return st


def tag(s):
    return re.sub(r"[ ,=\\]", "_", s)


def packets():
    log = subprocess.run(["journalctl", "-u", "elmhr-direwolf", "--since", "-10min", "-o", "short-unix", "--no-pager"],
                         capture_output=True, text=True).stdout
    lines = []
    for row in log.splitlines():
        m = re.match(r"(\d+)\.\d+ \S+ [^:]+: ?(.*)", row)
        if not m:
            continue
        t, text = int(m.group(1)), re.sub(r"\x1b\[[0-9;]*m", "", m.group(2))
        rx = re.match(r"(\S+) audio level = (\d+)", text)
        tx = re.match(r"\[\d+[LH]\] ([A-Za-z0-9/-]+)>", text)
        if rx:
            lines.append("packet,dir=rx,call=%s level=%si,n=1i %d" % (tag(rx.group(1)), rx.group(2), t))
        elif tx:
            lines.append("packet,dir=tx,call=%s n=1i %d" % (tag(tx.group(1)), t))
    return lines


def write(lines):
    cfg = dict(l.strip().split("=", 1) for l in open(ENV) if "=" in l and not l.startswith("#"))
    req = urllib.request.Request(
        "%s/api/v2/write?org=%s&bucket=%s&precision=s" % (cfg["INFLUX_URL"].rstrip("/"), cfg["INFLUX_ORG"], cfg["INFLUX_BUCKET"]),
        data="\n".join(lines).encode(), headers={"Authorization": "Token " + cfg["INFLUX_TOKEN"]})
    urllib.request.urlopen(req, timeout=10)


if __name__ == "__main__":
    p = power()
    fields = ",".join("%s=%s" % (k, "%di" % v if k.startswith("undervolt") or k == "plugged" else v) for k, v in p.items())
    lines = packets() + (["power %s %d" % (fields, time.time())] if fields else [])
    if os.environ.get("YETI_IP"):                     # Goal Zero Yeti over WiFi (yeti-setup.sh)
        sys.path.insert(0, HERE)
        import elmhr_tools
        y = elmhr_tools.yeti() or {}
        if y.get("ok"):
            yf = ",".join("%s=%s" % (k, float(y[k])) for k in ("pct", "win", "wout", "mins") if isinstance(y.get(k), (int, float)))
            if yf:
                lines.append("yeti %s %d" % (yf, time.time()))
    if "--dry" in sys.argv:
        print("\n".join(lines))
    elif lines:
        write(lines)
    print("[collect] %d points (packets + power)" % len(lines), file=sys.stderr)
    wl = os.path.join(HERE, "cwlp", "winlink-log.py")
    if os.path.exists(wl):
        subprocess.run([sys.executable, wl] + (["--dry"] if "--dry" in sys.argv else []))
