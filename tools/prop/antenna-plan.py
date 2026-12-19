#!/usr/bin/env python3
"""antenna-plan.py — compare candidate HF antennas with VOACAP before you hang wire.

Uses voacap-hf.py's engine. For each antenna and band it counts the HOURS per day
with >= 50 % reliability, averaged over two target groups from hf-targets.txt:
  LOCAL  (< 250 km, e.g. Olympia/Seattle/Portland — NVIS / EmComm nets)
  REGION (>= 250 km — Spokane, Boise, California, Alaska ...)
Usage:  ~/elmhr/prop/antenna-plan.py            (MODE/PWR/SSN/MONTH env vars as voacap-hf.py)
Edit CANDIDATES below, or test YOUR wire from the command line:
  antenna-plan.py longwire 80ft 25ft    # end-fed long/random wire, far end 25 ft up
  antenna-plan.py invl 21m 10m          # inverted-L: 21 m total, 10 m vertical
  antenna-plan.py vertical 33ft 8       # ground-mounted vertical 33 ft tall, 8 radials
  antenna-plan.py dipole 20m 6m         # dipole/doublet, total 20 m long, 6 m up
  (lengths: plain number = metres, or add ft / m)
"""
import importlib.util, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("vhf", os.path.join(HERE, "voacap-hf.py"))
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)

ANT_DIR = os.path.join(v.ITS, "antennas", "elmhr")
os.makedirs(ANT_DIR, exist_ok=True)

# name, VOACAP type, params (see ~/itshfbc/antennas/samples/sample.23 / .38 / .41)
CANDIDATES = [
    (os.environ.get("HF_ANT", "Quarter-wave vertical") + " (now)", None, "samples/sample.32"),
    ("NVIS dipole 40m @ 4 m", 23, [("Antenna Length", -0.50), ("Antenna Height", 4.0), ("Gain ab dipole", 0.0)]),
    ("Dipole 40m @ 10 m", 23, [("Antenna Length", -0.50), ("Antenna Height", 10.0), ("Gain ab dipole", 0.0)]),
    ("Random wire 16 m (53 ft) 9:1", 41, [("Slope from Hor", 20.0), ("Wire Length", 16.0), ("Feed Height", 1.5)]),
    ("Long wire 40 m (130 ft) 9:1", 41, [("Slope from Hor", 10.0), ("Wire Length", 40.0), ("Feed Height", 1.5)]),
    ("Inverted-L 21 m, 10 m up", 38, [("Antenna Length", 21.34), ("Antenna Height", 10.0)]),
]


def meters(x):
    x = x.lower().strip()
    return float(x[:-2]) * 0.3048 if x.endswith("ft") else float(x.rstrip("m"))


def radial_loss(n):
    """Rough ground loss of a ground-mounted vertical, dB, by number of radials (estimate, not a model)."""
    for k, db in ((32, 0.0), (16, -1.0), (8, -2.0), (4, -3.0), (1, -5.0)):
        if n >= k:
            return db
    return -7.0


def custom(argv):
    if argv[0].lower() == "vertical":
        L, n = meters(argv[1]), int(float(argv[2]))
        tag = "vertical %.0f m (%.0f ft), %d radials" % (L, L / 0.3048, n)
        return [(tag, 32, [("Antenna Height", L), ("Gain ab dipole", radial_loss(n))])]
    kind, L, H = argv[0].lower(), meters(argv[1]), meters(argv[2])
    tag = "%s %.0f m (%.0f ft), %.0f m up" % (kind, L, L / 0.3048, H)
    if kind == "longwire":
        slope = math.degrees(math.asin(max(0.0, min(1.0, (H - 1.5) / L))))
        return [(tag, 41, [("Slope from Hor", slope), ("Wire Length", L), ("Feed Height", 1.5)])]
    if kind == "invl":
        return [(tag, 38, [("Antenna Length", L), ("Antenna Height", H)])]
    if kind == "dipole":
        # VOACAP dipole length is in wavelengths when negative; give metres directly
        return [(tag, 23, [("Antenna Length", L), ("Antenna Height", H), ("Gain ab dipole", 0.0)])]
    sys.exit("type must be longwire, invl, dipole or vertical")


def write_ant(i, typ, params):
    rows = ["  0.00  [ 1] Max Gain dBi..:", "  %-4d  [ 2] Antenna Type..:" % typ,
            "   4    [ 3] Dielectric....:", ".00500  [ 4] Conductivity..:", "10.000  [ 5] Operating Freq:"]
    for n, (label, val) in enumerate(params, start=6):
        rows.append("%6.2f  [%2d] %-14s:" % (val, n, label[:14]))
    path = os.path.join(ANT_DIR, "cand%d.voa" % i)
    with open(path, "w") as fh:
        fh.write("ELMHR candidate %d :type %d\n %d     %d parameters\n" % (i, typ, len(rows), len(rows)))
        fh.write("\n".join(rows) + "\n")
    return "elmhr/cand%d.voa" % i


def targets():
    if not os.path.exists(v.TARGETS):
        open(v.TARGETS, "w").write(v.DEFAULT_TARGETS)
    out = []
    for ln in open(v.TARGETS):
        t = ln.split()
        if t and not t[0].startswith("#"):
            out.append((t[0], float(t[1]), float(t[2])))
    return out


def dist(lat, lon):
    p = math.radians
    h = (math.sin(p(lat - v.HLAT) / 2) ** 2 +
         math.cos(p(v.HLAT)) * math.cos(p(lat)) * math.sin(p(lon - v.HLON) / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(h))


def main():
    global CANDIDATES
    if len(sys.argv) >= 4:
        CANDIDATES = CANDIDATES[:1] + custom(sys.argv[1:4])
    elif len(sys.argv) > 1:
        sys.exit(__doc__)
    ssn = v.get_ssn()
    tg = targets()
    groups = {"LOCAL <250 km": [t for t in tg if dist(t[1], t[2]) < 250],
              "REGION 250 km+": [t for t in tg if dist(t[1], t[2]) >= 250]}
    report = ["ANTENNA PLAN — " + os.environ.get("HOME_NAME", "HOME")[:12] + "  %s %d W  SSN %.0f  %04d-%02d" % (v.MODE, v.PWR, ssn, v.YEAR, v.MONTH),
              "value = hours/day with >= 50 % reliability (avg over group targets)", ""]
    for gname, members in groups.items():
        if not members:
            continue
        report.append("== %s: %s" % (gname, ", ".join(m[0] for m in members)))
        report.append("%-30s %s  BEST" % ("", " ".join("%4s" % b for b, _ in v.BANDS)))
        for i, (name, typ, params) in enumerate(CANDIDATES):
            v.TX_ANT = params if typ is None else write_ant(i, typ, params)
            hours = [0.0] * len(v.BANDS)
            for tname, lat, lon in members:
                rel, _ = v.run(tname, lat, lon, ssn)
                for h in range(24):
                    for b, r in enumerate(rel.get(h, [0] * len(v.BANDS))):
                        hours[b] += (r >= 0.5) / len(members)
            best = max(range(len(v.BANDS)), key=lambda b: hours[b])
            report.append("%-30s %s  %s" % (name[:30], " ".join("%4.0f" % x for x in hours),
                                            v.BANDS[best][0] if hours[best] >= 1 else "-"))
        report.append("")
    txt = "\n".join(report)
    print(txt)
    open(os.path.join(v.OUT, "antenna-plan-%s.txt" % v.MODE), "w").write(txt + "\n")


if __name__ == "__main__":
    main()
