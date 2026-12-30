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


def weather():
    """BME280 (or BMP280, no humidity) on I2C bus 1, set up by weather-setup.sh.
    Returns {"temp_c", "hum", "hpa"} (station pressure) or None."""
    if os.environ.get("ELMHR_WEATHER") != "bme280":
        return None
    try:
        from smbus2 import SMBus
        addr = int(os.environ.get("ELMHR_WEATHER_ADDR", "0x76"), 16)
        with SMBus(1) as bus:
            chip = bus.read_byte_data(addr, 0xD0)                 # 0x60 BME280, 0x58 BMP280
            c = bus.read_i2c_block_data(addr, 0x88, 26)
            u = lambda i: c[i] | c[i + 1] << 8
            s16 = lambda v: v - 65536 if v > 32767 else v
            T1, T2, T3 = u(0), s16(u(2)), s16(u(4))
            P = [u(6)] + [s16(u(i)) for i in range(8, 24, 2)]
            if chip == 0x60:
                bus.write_byte_data(addr, 0xF2, 0x01)            # humidity x1
            bus.write_byte_data(addr, 0xF4, 0x25)                # temp x1, pressure x1, one reading now
            time.sleep(0.05)
            d = bus.read_i2c_block_data(addr, 0xF7, 8)
            h = bus.read_i2c_block_data(addr, 0xE1, 7) if chip == 0x60 else None
            H1 = c[25] if chip == 0x60 else 0
    except Exception:  # noqa: BLE001
        return None
    adc_p, adc_t, adc_h = d[0] << 12 | d[1] << 4 | d[2] >> 4, d[3] << 12 | d[4] << 4 | d[5] >> 4, d[6] << 8 | d[7]
    v1 = (adc_t / 16384.0 - T1 / 1024.0) * T2
    v2 = (adc_t / 131072.0 - T1 / 8192.0) ** 2 * T3
    tf = v1 + v2
    out = {"temp_c": round(tf / 5120.0, 1)}
    v1 = tf / 2.0 - 64000.0
    v2 = v1 * v1 * P[5] / 32768.0 + v1 * P[4] * 2.0
    v2 = v2 / 4.0 + P[3] * 65536.0
    v1 = (P[2] * v1 * v1 / 524288.0 + P[1] * v1) / 524288.0
    v1 = (1.0 + v1 / 32768.0) * P[0]
    if v1:
        pa = (1048576.0 - adc_p - v2 / 4096.0) * 6250.0 / v1
        pa += (P[8] * pa * pa / 2147483648.0 + pa * P[7] / 32768.0 + P[6]) / 16.0
        out["hpa"] = round(pa / 100.0, 1)
    if h:
        H2, H3 = h[0] | h[1] << 8, h[2]
        H2 = H2 - 65536 if H2 > 32767 else H2
        H4 = h[3] << 4 | h[4] & 0x0F
        H5 = h[5] << 4 | h[4] >> 4
        H4, H5 = (H4 - 4096 if H4 > 2047 else H4), (H5 - 4096 if H5 > 2047 else H5)
        H6 = h[6] - 256 if h[6] > 127 else h[6]
        x = tf - 76800.0
        x = (adc_h - (H4 * 64.0 + H5 / 16384.0 * x)) * (H2 / 65536.0 * (1.0 + H6 / 67108864.0 * x * (1.0 + H3 / 67108864.0 * x)))
        x *= 1.0 - H1 * x / 524288.0
        out["hum"] = round(max(0.0, min(100.0, x)))
    return out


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
    w = weather()
    if w:
        lines.append("weather %s %d" % (",".join("%s=%s" % (k, float(v)) for k, v in w.items()), time.time()))
    if "--dry" in sys.argv:
        print("\n".join(lines))
    elif lines:
        write(lines)
    print("[collect] %d points (packets + power)" % len(lines), file=sys.stderr)
    wl = os.path.join(HERE, "cwlp", "winlink-log.py")
    if os.path.exists(wl):
        subprocess.run([sys.executable, wl] + (["--dry"] if "--dry" in sys.argv else []))
