#!/usr/bin/env python3
"""voacap-hf.py — HF band/hour reliability tables for a quarter-wave vertical (name it with HF_ANT)

Usage:
  ~/elmhr/prop/voacap-hf.py                 # all targets in ~/elmhr/prop/sites/hf-targets.txt
  ~/elmhr/prop/voacap-hf.py Seattle         # one target
Options (env vars):
  MODE=SSB|CW|VARA|FT8   (default SSB)   PWR=100 (watts)   SSN=auto (NOAA predicted)
  MONTH=6  YEAR=2026     HOME_LAT/HOME_LON (default hilltop QTH)
Output: table per target (rows = hour, columns = band, value = % reliability),
        saved to ~/elmhr/prop/hf/<target>-<MODE>.txt, plus a "best band right now" summary.
"""
import json, os, subprocess, sys, time, urllib.request

HOME = os.path.expanduser("~")
P = os.path.join(HOME, "elmhr", "prop")
ITS = os.path.join(HOME, "itshfbc")
OUT = os.path.join(P, "hf")
TARGETS = os.path.join(P, "sites", "hf-targets.txt")
os.makedirs(OUT, exist_ok=True)

ME = os.environ.get("HOME_NAME", "HOME")[:12]
HLAT = float(os.environ.get("HOME_LAT", "46.709415"))
HLON = float(os.environ.get("HOME_LON", "-122.887451"))
MODE = os.environ.get("MODE", "SSB").upper()
SNR = {"SSB": 48, "CW": 24, "VARA": 38, "FT8": 14}.get(MODE, 48)   # dB-Hz required
PWR = float(os.environ.get("PWR", "100"))
NOW = time.gmtime()
YEAR = int(os.environ.get("YEAR", NOW.tm_year))
MONTH = int(os.environ.get("MONTH", NOW.tm_mon))
BANDS = [("80m", 3.60), ("60m", 5.33), ("40m", 7.20), ("30m", 10.10), ("20m", 14.10),
         ("17m", 18.10), ("15m", 21.20), ("12m", 24.90), ("10m", 28.30)]
# Wolf River Coil ~ short vertical monopole: ITS-78 type-32 quarter-wave vertical model
TX_ANT = "samples/sample.32"
RX_ANT = "default/swwhip.voa"

DEFAULT_TARGETS = """# NAME          LAT       LON    (decimal, West negative)  — edit freely
Olympia        47.04   -122.90
Seattle        47.61   -122.33
Portland       45.52   -122.68
Yakima         46.60   -120.51
Spokane        47.66   -117.43
Boise          43.62   -116.20
SanFrancisco   37.77   -122.42
Anchorage      61.22   -149.90
"""


def get_ssn():
    if os.environ.get("SSN"):
        return float(os.environ["SSN"])
    tag = "%04d-%02d" % (YEAR, MONTH)
    try:
        url = "https://services.swpc.noaa.gov/json/solar-cycle/predicted-solar-cycle.json"
        with urllib.request.urlopen(url, timeout=8) as r:
            data = json.load(r)
        for row in data:
            if row.get("time-tag") == tag:
                return float(row["predicted_ssn"])
    except Exception:
        pass
    cache = os.path.join(OUT, ".ssn")
    if os.path.exists(cache):
        return float(open(cache).read().strip())
    print("  (no internet: using SSN=90 — set SSN=xx to override)")
    return 90.0


def ll(v, pos, neg):
    return "%s%s" % (("%.2f" % abs(v)), pos if v >= 0 else neg)


def deck(name, lat, lon, ssn):
    freqs = "".join("%5.2f" % f for _, f in BANDS) + " 0.00 0.00"
    return "\n".join([
        "LINEMAX      55       number of lines-per-page",
        "COEFFS    CCIR",
        "TIME          1   24    1    1",
        "MONTH      %4d%5.2f" % (YEAR, MONTH),
        "SUNSPOT   %4.0f." % ssn,
        "LABEL     %-20s%-20s" % (ME, name[:20]),
        "CIRCUIT  %7s %9s %9s %9s  S     0" % (ll(HLAT, "N", "S"), ll(HLON, "E", "W"),
                                             ll(lat, "N", "S"), ll(lon, "E", "W")),
        "SYSTEM       1. 145. 3.00  90. %4.1f 3.00 0.10" % SNR,
        "FPROB      1.00 1.00 1.00 0.00",
        "ANTENNA       1    1    2   30     0.000[%-21s]  0.0%9.4f" % (TX_ANT, PWR / 1000.0),
        "ANTENNA       2    2    2   30     0.000[%-21s]  0.0    0.0000" % RX_ANT,
        "FREQUENCY " + freqs,
        "METHOD       30    0",
        "EXECUTE",
        "QUIT", ""])


def run(name, lat, lon, ssn):
    run_dir = os.path.join(ITS, "run")
    with open(os.path.join(run_dir, "elmhr.dat"), "w") as fh:
        fh.write(deck(name, lat, lon, ssn))
    subprocess.run(["voacapl", "-s", ITS, "elmhr.dat", "elmhr.out"], input=b"q\n",
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    rel, km, hour, prev = {}, None, None, ""
    for line in open(os.path.join(run_dir, "elmhr.out"), errors="ignore"):
        t = line.split()
        if km is None and "AZIMUTHS" in prev and t:
            km = t[-1]
        prev = line
        if not t:
            continue
        if t[-1] == "FREQ":
            hour = int(float(t[0])) % 24
        elif t[-1] == "REL" and hour is not None:
            vals = [float(x) if x != "-" else 0.0 for x in t[1:1 + len(BANDS)]]
            rel[hour] = vals
    return rel, km


def table(name, rel, km, ssn):
    off = -time.timezone // 3600 + (1 if time.localtime().tm_isdst else 0)
    hdr = "%-14s %s" % ("UTC  local", " ".join("%4s" % b for b, _ in BANDS))
    lines = [ME + " -> %s  (%s km)  %s  %d W  SSN %.0f  %04d-%02d" % (name, km or "?", MODE, PWR, ssn, YEAR, MONTH),
             "reliability %  (## = 90+, **nn = 50-89, . = under 10)", hdr]
    for h in range(24):
        v = rel.get(h, [0] * len(BANDS))
        cells = []
        for r in v:
            p = int(round(r * 100))
            cells.append("%4s" % ("##" if p >= 90 else ("**%d" % p if p >= 50 else (str(p) if p >= 10 else "."))))
        lines.append("%02dZ  %02d:00    %s" % (h, (h + off) % 24, " ".join(cells)))
    return "\n".join(lines)


def main():
    if subprocess.run(["which", "voacapl"], stdout=subprocess.DEVNULL).returncode:
        sys.exit("voacapl not found — install it first (see appendix-voacap-install.md)")
    if not os.path.exists(TARGETS):
        open(TARGETS, "w").write(DEFAULT_TARGETS)
        print("Created %s (edit to add your own targets)" % TARGETS)
    ssn = get_ssn()
    open(os.path.join(OUT, ".ssn"), "w").write(str(ssn))
    only = sys.argv[1] if len(sys.argv) > 1 else None
    now_h = time.gmtime().tm_hour
    summary = []
    for ln in open(TARGETS):
        t = ln.split()
        if not t or t[0].startswith("#"):
            continue
        name, lat, lon = t[0], float(t[1]), float(t[2])
        if only and name != only:
            continue
        rel, km = run(name, lat, lon, ssn)
        txt = table(name, rel, km, ssn)
        print(txt + "\n")
        open(os.path.join(OUT, "%s-%s.txt" % (name, MODE)), "w").write(txt + "\n")
        v = rel.get(now_h, [0] * len(BANDS))
        best = max(range(len(BANDS)), key=lambda i: v[i])
        bb = "%-4s %3d%%" % (BANDS[best][0], round(v[best] * 100)) if v[best] >= 0.10 else "none (try later / NVIS antenna)"
        summary.append("%-14s %7s km   best now: %s" % (name, km or "?", bb))
    print("=== RIGHT NOW (%02dZ) — %s, %d W, %s ===" % (now_h, MODE, PWR, os.environ.get("HF_ANT", "quarter-wave vertical")))
    print("\n".join(summary))
    open(os.path.join(OUT, "now-%s.txt" % MODE), "w").write("\n".join(summary) + "\n")


if __name__ == "__main__":
    main()
