#!/usr/bin/env python3
"""
analyze.py - turns data/*.csv (written by runner.py) into tables and figures in results/.

    python analyze.py phase1     # variability per condition + mechanism evidence
    python analyze.py phase2     # naive practice vs. proposed protocol (needs sessions with --protocol naive / proto)

Optional: put HWiNFO64 sensor logs (CSV) into hwinfo/ and they are merged by timestamp
(temperature, thermal-throttling flag, package power).

Requires: pandas, numpy, matplotlib   (py -m pip install pandas numpy matplotlib)

Rules built in (for scientific honesty):
  * Nothing is deleted. Warm-up rounds (warmup=1) are excluded from statistics only because you flagged them in advance.
  * Sessions can be excluded ONLY by listing them in data/excluded_sessions.txt ("<session_id> <reason>"); the list is printed.
  * Both the classical CV and a robust CV (MAD-based) are reported.
"""
import argparse
import itertools
import re
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
DATA = HERE / "data" if (HERE / "data").exists() else HERE  # GitHub layout: data in repo root
HW = HERE / "hwinfo"
OUT = HERE / "results"

MODE_ORDER = {"eff": 0, "bal": 1, "perf": 2}
MODE_COLOR = {"eff": "#2a78d6", "bal": "#eb6834", "perf": "#1baf7a"}   # first three slots of the reference palette
MODE_NAME = {"eff": "Best power efficiency", "bal": "Balanced", "perf": "Best performance"}
BENCH_NAME = {"compute": "compute-bound (LCG chain)", "chase": "pointer chasing (latency)", "bw": "sequential read (bandwidth)"}
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"

plt.rcParams.update({
    "figure.facecolor": "white", "axes.facecolor": "white", "axes.edgecolor": GRID, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "text.color": INK, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False, "font.size": 9,
    "axes.titlesize": 10, "axes.titleweight": "bold", "legend.frameon": False, "savefig.dpi": 200,
})


# ------------------------------------------------------------------ statistics helpers
def cv(x):
    x = np.asarray(x, float)
    return 100.0 * np.std(x, ddof=1) / np.mean(x) if len(x) > 1 and np.mean(x) != 0 else np.nan


def robust_cv(x):
    x = np.asarray(x, float)
    med = np.median(x)
    return 100.0 * 1.4826 * np.median(np.abs(x - med)) / med if med != 0 else np.nan


def boot_ci(x, stat=cv, B=2000, seed=0):
    x = np.asarray(x, float)
    if len(x) < 5:
        return (np.nan, np.nan)
    rng = np.random.default_rng(seed)
    vals = [stat(rng.choice(x, len(x), replace=True)) for _ in range(B)]
    return tuple(np.nanpercentile(vals, [2.5, 97.5]))


def spearman(a, b):
    a, b = pd.Series(np.asarray(a, float)), pd.Series(np.asarray(b, float))   # reset indexes so they align
    return a.rank().corr(b.rank()) if len(a) > 2 else np.nan


def elasticity(sec, ghz):
    """slope of ln(seconds) on ln(GHz). ~ -1: time is inversely proportional to clock (core-bound). ~ 0: clock does not matter."""
    m = (np.asarray(ghz) > 0) & (np.asarray(sec) > 0)
    if m.sum() < 8 or np.std(np.log(np.asarray(ghz)[m])) < 1e-6:
        return np.nan, np.nan
    lx, ly = np.log(np.asarray(ghz, float)[m]), np.log(np.asarray(sec, float)[m])
    slope = np.polyfit(lx, ly, 1)[0]
    r2 = np.corrcoef(lx, ly)[0, 1] ** 2
    return slope, r2


# ------------------------------------------------------------------ HWiNFO merge
def _pick(cols, patterns):
    for pat in patterns:
        for c in cols:
            if re.search(pat, c, re.I):
                return c
    return None


def parse_hwinfo(path, t_lo, t_hi):
    raw = pd.read_csv(path, encoding="latin-1", low_memory=False, on_bad_lines="skip")
    raw.columns = [str(c).strip() for c in raw.columns]
    if "Date" not in raw.columns or "Time" not in raw.columns:
        print(f"  ! {path.name}: no Date/Time columns, skipped")
        return None
    best, best_overlap = None, -1
    for dayfirst in (True, False):          # HWiNFO uses the system date format; pick the reading that overlaps the runs
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ts = pd.to_datetime(raw["Date"].astype(str) + " " + raw["Time"].astype(str), dayfirst=dayfirst, errors="coerce")
        overlap = ((ts >= t_lo) & (ts <= t_hi)).sum()
        if overlap > best_overlap:
            best, best_overlap = ts, overlap
    raw["ts"] = best
    raw = raw.dropna(subset=["ts"]).copy()
    cols = list(raw.columns)
    temp = _pick(cols, [r"^CPU Package \[.*C\]", r"^Core Max \[.*C\]", r"Core Temperatures \(avg\)"])
    clock = _pick(cols, [r"Average Effective Clock", r"Core Clocks \(avg\)"])
    power = _pick(cols, [r"^CPU Package Power"])
    thr = [c for c in cols if re.search(r"Thermal Throttling", c, re.I)]
    plim = [c for c in cols if re.search(r"Power Limit Exceeded", c, re.I)]
    print(f"  {path.name}: {len(raw)} samples; temp={temp!r} clock={clock!r} power={power!r} "
          f"throttle cols={len(thr)} power-limit cols={len(plim)}  (check these are the columns you expect)")
    out = pd.DataFrame({"ts": raw["ts"]})
    out["hw_temp"] = pd.to_numeric(raw[temp], errors="coerce") if temp else np.nan
    out["hw_clock_mhz"] = pd.to_numeric(raw[clock], errors="coerce") if clock else np.nan
    out["hw_power_w"] = pd.to_numeric(raw[power], errors="coerce") if power else np.nan
    out["hw_thermal_throttle"] = raw[thr].astype(str).apply(lambda s: s.str.strip().str.lower().eq("yes")).any(axis=1).astype(int) if thr else np.nan
    out["hw_power_limit"] = raw[plim].astype(str).apply(lambda s: s.str.strip().str.lower().eq("yes")).any(axis=1).astype(int) if plim else np.nan
    return out


def merge_hwinfo(df):
    files = sorted(HW.glob("*.csv")) if HW.exists() else []
    if not files:
        return df
    print("Merging HWiNFO logs:")
    t_lo, t_hi = df["t0"].min() - pd.Timedelta(minutes=5), df["t1"].max() + pd.Timedelta(minutes=5)
    logs = [parse_hwinfo(f, t_lo, t_hi) for f in files]
    logs = [l for l in logs if l is not None]
    if not logs:
        return df
    hw = pd.concat(logs).sort_values("ts").reset_index(drop=True)
    new = {k: [] for k in ["hw_temp_mean", "hw_temp_max", "hw_clock_mhz", "hw_power_w", "hw_thermal_throttle", "hw_power_limit", "hw_n"]}
    ts = hw["ts"].values
    for t0, t1 in zip(df["t0"].values, df["t1"].values):
        lo, hi = np.searchsorted(ts, t0 - np.timedelta64(1, "s")), np.searchsorted(ts, t1 + np.timedelta64(1, "s"), side="right")
        w = hw.iloc[lo:hi]
        new["hw_n"].append(len(w))
        new["hw_temp_mean"].append(w["hw_temp"].mean() if len(w) else np.nan)
        new["hw_temp_max"].append(w["hw_temp"].max() if len(w) else np.nan)
        new["hw_clock_mhz"].append(w["hw_clock_mhz"].mean() if len(w) else np.nan)
        new["hw_power_w"].append(w["hw_power_w"].mean() if len(w) else np.nan)
        new["hw_thermal_throttle"].append(w["hw_thermal_throttle"].max() if len(w) else np.nan)
        new["hw_power_limit"].append(w["hw_power_limit"].max() if len(w) else np.nan)
    for k, v in new.items():
        df[k] = v
    print(f"  runs with at least one sensor sample: {(df['hw_n'] > 0).mean() * 100:.0f}%")
    return df


# ------------------------------------------------------------------ loading
def load_runs():
    files = sorted(DATA.glob("20*_*.csv")) if DATA.exists() else []
    files = [f for f in files if f.name != "excluded_sessions.csv"]
    if not files:
        sys.exit("No data/*.csv found. Run runner.py first.")
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    excl = DATA / "excluded_sessions.txt"
    if excl.exists():
        rows = [l.strip() for l in excl.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
        ids = [r.split()[0] for r in rows]
        print(f"Excluded sessions ({len(ids)}), reported in the paper:")
        for r in rows:
            print("   ", r)
        df = df[~df["session"].isin(ids)]
    for c in ["seconds", "value", "f0_ghz", "f1_ghz", "idx", "warmup"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["ghz"] = df[["f0_ghz", "f1_ghz"]].replace(-1, np.nan).mean(axis=1)
    df["gcycles"] = df["seconds"] * df["ghz"]          # time x clock: cycles spent on the probed core
    df["t0"] = pd.to_datetime(df["ts_start"])
    df["t1"] = pd.to_datetime(df["ts_end"])
    n_warm = int((df["warmup"] == 1).sum())
    print(f"Loaded {len(df)} run rows from {len(files)} files ({n_warm} warm-up rows are kept but not analysed).")
    df = merge_hwinfo(df)
    return df


def cond_sort_key(g):
    first = g.iloc[0]
    return (0 if first["power"] == "ac" else 1, MODE_ORDER[first["mode"]], {"cold": 0, "hot": 1, "na": 2}[first["thermal"]], first["turbo"] == "off", first["cond"])


def short(cond):
    return cond.replace("_", " ")


# ------------------------------------------------------------------ phase 1
def phase1():
    df = load_runs()
    df = df[(df["protocol"] == "phase1") & (df["warmup"] == 0)].copy()
    if df.empty:
        sys.exit("No phase1 rows found (runner.py --protocol phase1).")
    OUT.mkdir(exist_ok=True)

    rows = []
    for (bench, cond), g in df.groupby(["benchmark", "cond"]):
        g = g.sort_values(["session", "idx"])
        s = g["seconds"].values
        slope, r2 = elasticity(s, g["ghz"].values)
        lo, hi = boot_ci(s)
        k = min(5, len(g) // 3)
        row = dict(
            benchmark=bench, cond=cond, power=g["power"].iloc[0], mode=g["mode"].iloc[0], thermal=g["thermal"].iloc[0],
            turbo=g["turbo"].iloc[0], sessions=g["session"].nunique(), n=len(g),
            mean_s=s.mean(), median_s=np.median(s), sd_s=s.std(ddof=1), cv_pct=cv(s), cv_ci_lo=lo, cv_ci_hi=hi,
            robust_cv_pct=robust_cv(s), range_pct=100 * (s.max() - s.min()) / np.median(s),
            drift_spearman=spearman(g["idx"], s),
            first_vs_last_pct=100 * (np.median(s[:k]) / np.median(s[-k:]) - 1) if k >= 2 else np.nan,
            mean_ghz=g["ghz"].mean(), cv_ghz_pct=cv(g["ghz"].dropna()) if g["ghz"].notna().sum() > 2 else np.nan,
            cv_gcycles_pct=cv(g["gcycles"].dropna()) if g["gcycles"].notna().sum() > 2 else np.nan,
            elasticity=slope, elasticity_r2=r2,
        )
        if "hw_temp_mean" in g:
            row.update(hw_temp_mean=g["hw_temp_mean"].mean(), hw_temp_max=g["hw_temp_max"].max(),
                       hw_throttle_share=g["hw_thermal_throttle"].mean() if g["hw_thermal_throttle"].notna().any() else np.nan,
                       hw_power_limit_share=g["hw_power_limit"].mean() if g["hw_power_limit"].notna().any() else np.nan)
        rows.append(row)
    summ = pd.DataFrame(rows)
    summ["_k"] = summ.apply(lambda r: (0 if r["power"] == "ac" else 1, MODE_ORDER[r["mode"]], {"cold": 0, "hot": 1, "na": 2}[r["thermal"]], r["turbo"] == "off", r["cond"]), axis=1)
    summ = summ.sort_values(["benchmark", "_k"]).drop(columns="_k")
    summ.round(4).to_csv(OUT / "phase1_summary.csv", index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 30):
        print("\n=== Phase 1: variability per condition (seconds, fixed work; lower CV = more repeatable) ===")
        print(summ[["benchmark", "cond", "n", "median_s", "cv_pct", "cv_ci_lo", "cv_ci_hi", "robust_cv_pct", "drift_spearman",
                    "mean_ghz", "cv_ghz_pct", "cv_gcycles_pct", "elasticity", "elasticity_r2"]].round(2).to_string(index=False))

    # ---------- figures
    benches = [b for b in ["compute", "chase", "bw"] if b in df["benchmark"].unique()]
    conds = [g["cond"].iloc[0] for _, g in sorted(df.groupby("cond"), key=lambda kv: cond_sort_key(kv[1]))]
    mode_of = df.groupby("cond")["mode"].first()

    # 1) boxplots of seconds per condition
    fig, axes = plt.subplots(1, len(benches), figsize=(4.6 * len(benches), 4.4), squeeze=False)
    for ax, b in zip(axes[0], benches):
        data = [df[(df["benchmark"] == b) & (df["cond"] == c)]["seconds"].values for c in conds]
        kw = dict(patch_artist=True, widths=0.6, medianprops=dict(color=INK, lw=1.2),
                  flierprops=dict(marker="o", markersize=3, markerfacecolor="none", markeredgecolor=INK2))
        try:
            bp = ax.boxplot(data, orientation="horizontal", **kw)   # matplotlib >= 3.10
        except TypeError:
            bp = ax.boxplot(data, vert=False, **kw)                 # older matplotlib
        for patch, c in zip(bp["boxes"], conds):
            patch.set(facecolor=MODE_COLOR[mode_of[c]], alpha=0.55, edgecolor=INK2, lw=0.8)
        ax.set_yticks(range(1, len(conds) + 1))
        ax.set_yticklabels([short(c) for c in conds] if ax is axes[0][0] else [])
        ax.invert_yaxis()
        ax.set_xlabel("run time, s (fixed work)")
        ax.set_title(BENCH_NAME[b])
    handles = [plt.Rectangle((0, 0), 1, 1, fc=MODE_COLOR[m], alpha=0.55) for m in MODE_ORDER]
    fig.legend(handles, [MODE_NAME[m] for m in MODE_ORDER], loc="lower center", ncol=3)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(OUT / "fig_box.png")
    plt.close(fig)

    # 2) CV per condition with bootstrap CI
    fig, axes = plt.subplots(1, len(benches), figsize=(4.6 * len(benches), 4.4), squeeze=False)
    for ax, b in zip(axes[0], benches):
        sub = summ[summ["benchmark"] == b].set_index("cond").reindex(conds)
        y = np.arange(len(conds))
        ax.barh(y, sub["cv_pct"], color=[MODE_COLOR[mode_of[c]] for c in conds], height=0.6)
        err = np.array([sub["cv_pct"] - sub["cv_ci_lo"], sub["cv_ci_hi"] - sub["cv_pct"]]).clip(min=0)
        ax.errorbar(sub["cv_pct"], y, xerr=err, fmt="none", ecolor=INK2, elinewidth=1, capsize=2)
        ax.set_yticks(y)
        ax.set_yticklabels([short(c) for c in conds] if ax is axes[0][0] else [])
        ax.invert_yaxis()
        ax.set_xlabel("coefficient of variation of run time, %")
        ax.set_title(BENCH_NAME[b])
    fig.legend(handles, [MODE_NAME[m] for m in MODE_ORDER], loc="lower center", ncol=3)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(OUT / "fig_cv.png")
    plt.close(fig)

    # 3) time series per condition (seconds against run index), one figure per benchmark
    ncol = 4
    nrow = int(np.ceil(len(conds) / ncol))
    for b in benches:
        fig, axes = plt.subplots(nrow, ncol, figsize=(3.2 * ncol, 2.3 * nrow), squeeze=False, sharey=True)
        for ax in axes.ravel():
            ax.set_visible(False)
        for ax, c in zip(axes.ravel(), conds):
            ax.set_visible(True)
            g = df[(df["benchmark"] == b) & (df["cond"] == c)].sort_values("idx")
            ax.plot(g["idx"], g["seconds"], "-o", ms=3, lw=1, color=MODE_COLOR[mode_of[c]])
            ax.set_title(short(c), fontsize=8)
            ax.set_xlabel("run #", fontsize=8)
        fig.supylabel("run time, s")
        fig.suptitle(f"Run time over the session - {BENCH_NAME[b]}", fontweight="bold")
        fig.tight_layout()
        fig.savefig(OUT / f"fig_series_{b}.png")
        plt.close(fig)

    # 4) measured clock over the session (separate figure: no dual axes)
    fig, axes = plt.subplots(nrow, ncol, figsize=(3.2 * ncol, 2.3 * nrow), squeeze=False, sharey=True)
    for ax in axes.ravel():
        ax.set_visible(False)
    for ax, c in zip(axes.ravel(), conds):
        ax.set_visible(True)
        g = df[df["cond"] == c].groupby("idx")["ghz"].mean()
        ax.plot(g.index, g.values, "-o", ms=3, lw=1, color=MODE_COLOR[mode_of[c]])
        ax.set_title(short(c), fontsize=8)
        ax.set_xlabel("run #", fontsize=8)
    fig.supylabel("effective clock, GHz (probe)")
    fig.suptitle("Effective core clock over the session", fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT / "fig_clock_series.png")
    plt.close(fig)

    # 5) mechanism: ln(time) vs ln(clock)
    fig, axes = plt.subplots(1, len(benches), figsize=(4.6 * len(benches), 4.0), squeeze=False)
    for ax, b in zip(axes[0], benches):
        g = df[(df["benchmark"] == b) & (df["ghz"] > 0)]
        for m in MODE_ORDER:
            gm = g[g["mode"] == m]
            ax.scatter(np.log(gm["ghz"]), np.log(gm["seconds"]), s=10, alpha=0.7, color=MODE_COLOR[m], label=MODE_NAME[m])
        slope, r2 = elasticity(g["seconds"].values, g["ghz"].values)
        if not np.isnan(slope):
            xs = np.log(g["ghz"].values)
            p = np.polyfit(xs, np.log(g["seconds"].values), 1)
            xx = np.linspace(xs.min(), xs.max(), 20)
            ax.plot(xx, np.polyval(p, xx), color=INK, lw=1.2)
            ax.text(0.04, 0.05, f"slope = {slope:.2f}   R² = {r2:.2f}", transform=ax.transAxes, fontsize=9)
        ax.set_xlabel("ln(effective clock, GHz)")
        ax.set_ylabel("ln(run time, s)")
        ax.set_title(BENCH_NAME[b])
    axes[0][0].legend(fontsize=8, loc="upper right")
    fig.tight_layout()
    fig.savefig(OUT / "fig_mechanism.png")
    plt.close(fig)

    print(f"\nWrote tables and figures to {OUT}/")
    print("How to read the mechanism columns: elasticity ~ -1 and cv_gcycles << cv_pct  => clock changes explain the variance;")
    print("elasticity ~ 0 => the clock does not drive this benchmark (e.g. DRAM-latency bound).")
    print("Remember: correlation is not mechanism. Use the turbo-off control condition to test it (see the guide).")


# ------------------------------------------------------------------ phase 2
def perm_test(a, b, seed=0, max_perm=20000):
    """two-sided permutation test on the difference of means of two small samples (exact if feasible)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    obs = abs(a.mean() - b.mean())
    pool = np.concatenate([a, b])
    n = len(a)
    idxs = list(itertools.combinations(range(len(pool)), n))
    if len(idxs) > max_perm:
        rng = np.random.default_rng(seed)
        idxs = [tuple(rng.choice(len(pool), n, replace=False)) for _ in range(max_perm)]
    cnt = 0
    for ix in idxs:
        m = np.zeros(len(pool), bool)
        m[list(ix)] = True
        if abs(pool[m].mean() - pool[~m].mean()) >= obs - 1e-12:
            cnt += 1
    return cnt / len(idxs)


def phase2():
    df = load_runs()
    df = df[df["protocol"].isin(["naive", "proto"])].copy()
    if df.empty:
        sys.exit("No naive/proto rows found.")
    OUT.mkdir(exist_ok=True)
    rows, per_session = [], []
    for bench in [b for b in ["compute", "chase", "bw"] if b in df["benchmark"].unique()]:
        arms = {"A: naive, mean of all runs": [], "B: naive + statistics only (drop first 3, median)": [], "C: proposed protocol (median after warm-up)": []}
        within = {k: [] for k in arms}
        for sess, g in df[df["benchmark"] == bench].groupby("session"):
            g = g.sort_values("idx")
            prot = g["protocol"].iloc[0]
            counted = g[g["warmup"] == 0]["seconds"].values
            if prot == "naive":
                arms["A: naive, mean of all runs"].append(counted.mean())
                within["A: naive, mean of all runs"].append(cv(counted))
                arms["B: naive + statistics only (drop first 3, median)"].append(np.median(counted[3:]))
                within["B: naive + statistics only (drop first 3, median)"].append(cv(counted[3:]))
            else:
                arms["C: proposed protocol (median after warm-up)"].append(np.median(counted))
                within["C: proposed protocol (median after warm-up)"].append(cv(counted))
            per_session.append(dict(benchmark=bench, session=sess, protocol=prot, n=len(counted), mean_s=counted.mean(),
                                    median_s=np.median(counted), cv_pct=cv(counted), mean_ghz=g["ghz"].mean()))
        for k, vals in arms.items():
            if len(vals) < 2:
                continue
            vals = np.asarray(vals)
            rows.append(dict(benchmark=bench, arm=k, sessions=len(vals), reported_value_mean_s=vals.mean(),
                             between_session_cv_pct=cv(vals), between_ci_lo=boot_ci(vals, B=2000)[0] if len(vals) >= 5 else np.nan,
                             between_ci_hi=boot_ci(vals, B=2000)[1] if len(vals) >= 5 else np.nan,
                             mean_within_session_cv_pct=np.nanmean(within[k])))
        c_key = "C: proposed protocol (median after warm-up)"
        for a_key in ["A: naive, mean of all runs", "B: naive + statistics only (drop first 3, median)"]:
            if len(within[a_key]) >= 2 and len(within[c_key]) >= 2:
                p = perm_test(within[a_key], within[c_key])
                rows.append(dict(benchmark=bench, arm=f"permutation test on within-session CV, {a_key[0]} vs C",
                                 sessions=len(within[a_key]) + len(within[c_key]), p_value=p))
    summ = pd.DataFrame(rows)
    summ.round(4).to_csv(OUT / "phase2_summary.csv", index=False)
    pd.DataFrame(per_session).round(4).to_csv(OUT / "phase2_per_session.csv", index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_colwidth", 70):
        print("\n=== Phase 2: does the protocol improve reliability? ===")
        print(summ.round(3).to_string(index=False))
    print("\nPermutation-test rows: see column p_value. With ~5 sessions per arm the test has little power:")
    print("report effect sizes with intervals and say so; do not claim more than the data show.")

    # figure: per-session medians by arm, per benchmark
    ps = pd.DataFrame(per_session)
    benches = list(ps["benchmark"].unique())
    fig, axes = plt.subplots(1, len(benches), figsize=(4.4 * len(benches), 3.8), squeeze=False)
    for ax, b in zip(axes[0], benches):
        g = ps[ps["benchmark"] == b]
        for x, (prot, col) in enumerate([("naive", "#eb6834"), ("proto", "#2a78d6")]):
            v = g[g["protocol"] == prot]["median_s"].values
            ax.scatter(np.full(len(v), x) + np.random.default_rng(1).uniform(-0.06, 0.06, len(v)), v, s=28, color=col)
            if len(v):
                ax.hlines(np.median(v), x - 0.2, x + 0.2, color=INK, lw=1.2)
        ax.set_xticks([0, 1])
        ax.set_xticklabels(["naive", "proposed"])
        ax.set_xlim(-0.5, 1.5)
        ax.set_ylabel("session median run time, s")
        ax.set_title(BENCH_NAME.get(b, b))
    fig.tight_layout()
    fig.savefig(OUT / "fig_phase2_sessions.png")
    plt.close(fig)
    print(f"Wrote {OUT}/phase2_summary.csv, phase2_per_session.csv, fig_phase2_sessions.png")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["phase1", "phase2"])
    args = ap.parse_args()
    {"phase1": phase1, "phase2": phase2}[args.what]()
