#!/usr/bin/env python3
"""ELMHR battery guard — hat-aware. Reads pack state and halts the Pi cleanly on brownout
so the SD card isn't corrupted.

Select your hat with the ELMHR_HAT environment variable (set in the systemd unit):
  ELMHR_HAT=pisugar3   PiSugar 3      (I2C 0x57; V=regs 0x22/0x23 mV, SOC=reg 0x2A %)
  ELMHR_HAT=x1200      Geekworm X1200 (MAX17048 @ 0x36; VCELL 0x02, SOC 0x04)
  ELMHR_HAT=ina219     generic INA219 (0x40, bus-voltage reg 0x02)   [default]

Cutoffs: if the hat reports a percentage (PiSugar/X1200) we use SOC_CUTOFF_PCT;
otherwise we fall back to VOLT_CUTOFF_V. Edit these for your pack.
"""
import os
import time
import subprocess

HAT = os.environ.get("ELMHR_HAT", "ina219").lower()
SOC_CUTOFF_PCT = float(os.environ.get("ELMHR_SOC_CUTOFF", "10"))    # % (PiSugar/X1200)
VOLT_CUTOFF_V = float(os.environ.get("ELMHR_VOLT_CUTOFF", "9.6"))   # V (INA219 / raw)
LOW_SECONDS = int(os.environ.get("ELMHR_LOW_SECONDS", "60"))        # sustain before halt


def _bus():
    from smbus2 import SMBus
    return SMBus(1)


def read_state():
    """Return dict {volts: float|None, percent: float|None} for the selected hat."""
    try:
        if HAT == "pisugar3":
            with _bus() as b:
                hi = b.read_byte_data(0x57, 0x22)
                lo = b.read_byte_data(0x57, 0x23)
                volts = ((hi << 8) | lo) / 1000.0
                pct = b.read_byte_data(0x57, 0x2A)
                plugged = bool(b.read_byte_data(0x57, 0x02) & 0x80)   # bit 7 = USB-C power connected
                return {"volts": round(volts, 3), "percent": float(pct), "plugged": plugged}
        elif HAT == "x1200":
            with _bus() as b:
                d = b.read_i2c_block_data(0x36, 0x02, 2)   # VCELL big-endian
                vcell = (d[0] << 8) | d[1]
                s = b.read_i2c_block_data(0x36, 0x04, 2)    # SOC big-endian
                soc = (s[0] << 8) | s[1]
                return {"volts": round(vcell * 78.125 / 1_000_000, 3),
                        "percent": round(soc / 256.0, 1)}
        else:  # ina219
            with _bus() as b:
                raw = b.read_word_data(0x40, 0x02)
                raw = ((raw << 8) & 0xFF00) | (raw >> 8)    # byte swap
                return {"volts": round(((raw >> 3) * 4) / 1000.0, 2), "percent": None}
    except Exception:
        return {"volts": None, "percent": None}


def read_12v():
    """12 V supply voltage from an INA219 in the fused 12 V lead (bus voltage only, no calibration needed).
    Address from ELMHR_12V_ADDR (default 0x40). Returns volts or None."""
    try:
        with _bus() as b:
            raw = b.read_word_data(int(os.environ.get("ELMHR_12V_ADDR", "0x40"), 16), 0x02)
            raw = ((raw << 8) & 0xFF00) | (raw >> 8)
            return round(((raw >> 3) * 4) / 1000.0, 2)
    except Exception:  # noqa: BLE001
        return None


def is_low(st):
    if st.get("plugged"):                  # charging from outside power: never shut down
        return False
    if st["percent"] is not None:
        return st["percent"] <= SOC_CUTOFF_PCT
    if st["volts"] is not None:
        return st["volts"] <= VOLT_CUTOFF_V
    return False


def pisugar_bits(set_mask=0, clear_mask=0):
    """PiSugar 3 register 0x02: unlock writes (0x0B=0x29), change only the given bits, lock again."""
    with _bus() as b:
        b.write_byte_data(0x57, 0x0B, 0x29)
        v = b.read_byte_data(0x57, 0x02)
        b.write_byte_data(0x57, 0x02, (v | set_mask) & ~clear_mask & 0xFF)
        b.write_byte_data(0x57, 0x0B, 0x00)


def pisugar_setup():
    """Bit 4: turn the Pi back on by itself when outside power returns after a shutdown."""
    pisugar_bits(set_mask=0x10)


def pisugar_cut(seconds):
    """Cut the PiSugar's 5 V output `seconds` after now (register 0x09 + clear bit 5) so a stopped Pi
    does not drain the battery. With bit 4 on, it powers up again when outside power comes back."""
    with _bus() as b:
        b.write_byte_data(0x57, 0x0B, 0x29)
        b.write_byte_data(0x57, 0x09, max(1, min(255, int(seconds))))
        b.write_byte_data(0x57, 0x0B, 0x00)
    pisugar_bits(clear_mask=0x20)


def main():
    low_since = None
    while True:
        st = read_state()
        if is_low(st):
            low_since = low_since or time.time()
            if time.time() - low_since >= LOW_SECONDS:
                msg = f"ELMHR low battery ({HAT}): {st}"
                print(msg + " -> shutting down", flush=True)
                subprocess.run(["/sbin/shutdown", "-h", "now", msg])
                return
        else:
            low_since = None
        time.sleep(10)


if __name__ == "__main__":
    import sys
    if HAT == "pisugar3" and "--cut" in sys.argv:      # run at power-off by elmhr-pisugar-off.service
        pisugar_cut(sys.argv[sys.argv.index("--cut") + 1] if len(sys.argv) > sys.argv.index("--cut") + 1 else 30)
        sys.exit(0)
    if HAT == "pisugar3":
        try:
            pisugar_setup()
        except Exception as e:  # noqa: BLE001
            print("could not set PiSugar auto power-on:", e, flush=True)
    main()
