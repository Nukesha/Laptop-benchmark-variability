#!/usr/bin/env python3
"""
runner.py - runs one measurement SESSION and appends every single run to data/<session>.csv

A session = one condition (power source / power mode / thermal start / turbo / protocol) measured in rounds.
Each round runs every selected benchmark once (compute, chase, bw), so the benchmarks are interleaved in time.

Example (Phase 1, plugged in, High performance, cold start):
    python runner.py --cond AC_PERF_COLD --protocol phase1 --power ac --mode perf --thermal cold --cooldown 300

Standard library only (no pip install needed).
"""
import argparse
import csv
import ctypes
import datetime as dt
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"

COLUMNS = [
    "session", "cond", "protocol", "power", "mode", "thermal", "turbo",
    "benchmark", "idx", "warmup", "ts_start", "ts_end",
    "seconds", "value", "unit", "f0_ghz", "f1_ghz",
    "pin", "prio", "ac_line", "battery_pct", "params", "checksum", "note",
]


# ---------------------------------------------------------------- system helpers
def power_status():
    """Return (ac_line, battery_pct): ac_line 1=plugged, 0=on battery, -1=unknown; pct -1 if unknown."""
    try:
        if os.name == "nt":
            class SPS(ctypes.Structure):
                _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                            ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                            ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
            s = SPS()
            if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
                return -1, -1
            ac = {0: 0, 1: 1}.get(s.ACLineStatus, -1)
            pct = s.BatteryLifePercent if s.BatteryLifePercent <= 100 else -1
            return ac, pct
        base = Path("/sys/class/power_supply")
        ac, pct = -1, -1
        if base.exists():
            for p in base.iterdir():
                t = (p / "type").read_text().strip() if (p / "type").exists() else ""
                if t == "Mains" and (p / "online").exists():
                    ac = int((p / "online").read_text().strip())
                if t == "Battery" and (p / "capacity").exists():
                    pct = int((p / "capacity").read_text().strip())
        return ac, pct
    except Exception:
        return -1, -1


def system_info():
    info = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python": sys.version.split()[0],
        "logical_cpus": os.cpu_count(),
    }
    if os.name == "nt":
        try:
            out = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, text=True, timeout=10)
            info["powercfg_activescheme"] = out.stdout.strip()
        except Exception:
            pass
    return info


def now_iso():
    return dt.datetime.now().isoformat(timespec="milliseconds")


def find_bench(explicit):
    if explicit:
        return Path(explicit)
    for name in ("bench.exe", "bench"):
        p = HERE / name
        if p.exists():
            return p
    sys.exit("bench executable not found. Compile first: gcc -O2 -o bench bench.c (see README.md)")


def parse_result(text):
    for line in text.splitlines():
        if line.startswith("RESULT"):
            d = {}
            for tok in line.split()[1:]:
                k, _, v = tok.partition("=")
                d[k] = v
            return d
    return None


def bench_args(name, a):
    """Command-line parameters per benchmark. Work is FIXED within a study, so seconds are comparable."""
    s = a.scale
    if name == "compute":
        return ["compute", "--iters", str(max(1, int(1_000_000_000 * s)))]
    if name == "chase":
        return ["chase", "--kb", str(a.chase_kb), "--steps", str(max(1, int(10_000_000 * s)))]
    if name == "bw":
        return ["bw", "--kb", str(a.bw_kb), "--reps", str(max(1, int(40 * s)))]
    sys.exit(f"unknown benchmark {name}")


def countdown(seconds, label):
    end = time.time() + seconds
    while True:
        left = int(end - time.time())
        if left <= 0:
            break
        print(f"\r{label}: {left // 60:02d}:{left % 60:02d} left   ", end="", flush=True)
        time.sleep(1 if left > 1 else left)
    print(f"\r{label}: done" + " " * 20)


def heat_soak(bench, seconds):
    n = os.cpu_count() or 4
    print(f"Heat soak: {n} busy processes for {seconds} s ...")
    procs = [subprocess.Popen([str(bench), "spin", "--seconds", str(seconds)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(n)]
    countdown(seconds, "heat soak")
    for p in procs:
        p.wait()


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cond", required=True, help="short condition name, e.g. AC_PERF_COLD (used in file names)")
    ap.add_argument("--protocol", choices=["phase1", "naive", "proto"], default="phase1")
    ap.add_argument("--power", choices=["ac", "bat"], required=True, help="what YOU say the power source is (checked automatically)")
    ap.add_argument("--mode", choices=["eff", "bal", "perf"], required=True, help="Windows power mode: eff=Best power efficiency, bal=Balanced, perf=Best performance")
    ap.add_argument("--thermal", choices=["cold", "hot", "na"], default="na", help="thermal state at session start")
    ap.add_argument("--turbo", choices=["on", "off"], default="on", help="label only: 'off' if you disabled boost (max processor state 99%%)")
    ap.add_argument("--runs", type=int, default=30, help="counted rounds per benchmark (default 30)")
    ap.add_argument("--warmup", type=int, default=0, help="extra leading rounds, recorded but flagged warmup=1")
    ap.add_argument("--bench", default="compute,chase,bw", help="comma-separated benchmarks")
    ap.add_argument("--pin", type=int, default=-1, help="logical CPU to pin to (-1 = no pinning)")
    ap.add_argument("--high", action="store_true", help="raise priority of the benchmark process")
    ap.add_argument("--pause", type=float, default=0.0, help="seconds to sleep after each round")
    ap.add_argument("--cooldown", type=int, default=0, help="idle seconds to wait before the first run")
    ap.add_argument("--heat-soak", type=int, default=0, help="seconds of all-core load before the first run")
    ap.add_argument("--scale", type=float, default=1.0, help="multiply amount of work (use 0.01 only for smoke tests)")
    ap.add_argument("--chase-kb", type=int, default=65536, help="working set of the pointer-chase test, KiB (default 64 MiB, beyond L3)")
    ap.add_argument("--bw-kb", type=int, default=262144, help="working set of the bandwidth test, KiB (default 256 MiB)")
    ap.add_argument("--bench-bin", default=None, help="path to bench executable")
    ap.add_argument("--note", default="", help="free text, e.g. room temperature, what else was running")
    ap.add_argument("--force", action="store_true", help="do not abort if the detected power source differs from --power")
    a = ap.parse_args()

    bench = find_bench(a.bench_bin)
    names = [b.strip() for b in a.bench.split(",") if b.strip()]
    DATA_DIR.mkdir(exist_ok=True)

    ac, pct = power_status()
    want = 1 if a.power == "ac" else 0
    if ac != -1 and ac != want and not a.force:
        sys.exit(f"STOP: you said --power {a.power}, but Windows reports {'plugged in' if ac == 1 else 'on battery'}. "
                 f"Fix the charger or the label (use --force to override).")
    if ac == -1:
        print("warning: could not detect the power source automatically; the label is trusted.")
    if a.power == "bat" and 0 <= pct < 30:
        print(f"warning: battery is at {pct}%. Below ~30% some laptops limit performance; charge first for clean data.")

    session = f"{dt.datetime.now():%Y%m%d_%H%M%S}_{a.cond}"
    csv_path = DATA_DIR / f"{session}.csv"
    meta = {
        "session": session, "args": vars(a), "bench_binary": str(bench), "system": system_info(),
        "bench_version": subprocess.run([str(bench), "version"], capture_output=True, text=True).stdout.strip(),
        "started": now_iso(), "battery_pct_at_start": pct,
    }
    (DATA_DIR / f"{session}.meta.json").write_text(json.dumps(meta, indent=2))

    print(f"Session {session}: {a.cond}, protocol={a.protocol}, {a.power}/{a.mode}/{a.thermal}/turbo-{a.turbo}")
    print(f"Benchmarks: {names}; {a.runs} counted rounds (+{a.warmup} warm-up). Output: {csv_path}")
    print("Close browsers, messengers, updates and sync clients now. Do not touch the laptop while it runs.")

    if a.cooldown:
        countdown(a.cooldown, "cooldown (idle)")
    if a.heat_soak:
        heat_soak(bench, a.heat_soak)

    extra = []
    if a.pin >= 0:
        extra += ["--pin", str(a.pin)]
    if a.high:
        extra += ["--high"]

    total_rounds = a.warmup + a.runs
    failures = 0
    t_session = time.time()
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        for rnd in range(1, total_rounds + 1):
            is_warm = 1 if rnd <= a.warmup else 0
            line = []
            for name in names:
                cmd = [str(bench)] + bench_args(name, a) + extra
                ac_now, pct_now = power_status()
                ts0 = now_iso()
                try:
                    out = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
                except subprocess.TimeoutExpired:
                    out = None
                ts1 = now_iso()
                res = parse_result(out.stdout) if out is not None and out.returncode == 0 else None
                if res is None:
                    failures += 1
                    print(f"\nrun failed ({name}, round {rnd}): {out.stderr.strip() if out else 'timeout'}")
                    if failures >= 3:
                        sys.exit("3 failures, stopping. Partial data kept.")
                    continue
                w.writerow({
                    "session": session, "cond": a.cond, "protocol": a.protocol, "power": a.power, "mode": a.mode,
                    "thermal": a.thermal, "turbo": a.turbo, "benchmark": name, "idx": rnd, "warmup": is_warm,
                    "ts_start": ts0, "ts_end": ts1, "seconds": res["seconds"], "value": res["value"],
                    "unit": res["unit"], "f0_ghz": res["f0"], "f1_ghz": res["f1"], "pin": res["pin"],
                    "prio": "high" if a.high else "normal", "ac_line": ac_now, "battery_pct": pct_now,
                    "params": " ".join(cmd[1:]), "checksum": res.get("chk", ""), "note": a.note,
                })
                fh.flush()
                line.append(f"{name}={float(res['seconds']):.3f}s@{(float(res['f0']) + float(res['f1'])) / 2:.2f}GHz")
            tag = "W" if is_warm else " "
            print(f"[{rnd:>3}/{total_rounds}]{tag} " + "  ".join(line), flush=True)
            if a.pause and rnd < total_rounds:
                time.sleep(a.pause)

    meta["finished"] = now_iso()
    meta["duration_s"] = round(time.time() - t_session, 1)
    meta["failures"] = failures
    (DATA_DIR / f"{session}.meta.json").write_text(json.dumps(meta, indent=2))
    print(f"\nDone in {meta['duration_s']} s. Saved {csv_path.name}.")
    print("Next: write down in your lab notebook the start/end time of this session (needed to merge HWiNFO logs).")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted. The partial CSV is kept; add its session id to data/excluded_sessions.txt with a reason.")
