"""Recomputes every number reported in the paper directly from the raw session CSV files.
Usage: py verify_numbers.py   (run in the repository folder)"""
import glob, json, itertools, numpy as np, pandas as pd, sys
from scipy import stats
R = sys.argv[1] if len(sys.argv) > 1 else "."
d = pd.concat([pd.read_csv(f) for f in sorted(glob.glob(R + "/2026*.csv"))])
d = d[~d.session.str.contains("TEST")]
d["f"] = (d.f0_ghz + d.f1_ghz) / 2; d["gc"] = d.seconds * d.f
cv = lambda x: 100 * np.std(np.asarray(x, float), ddof=1) / np.mean(x)
out = []
def chk(label, paper, value, fmt="{:.2f}"):
    out.append((label, paper, fmt.format(value) if not isinstance(value, str) else value))
c = d[d.warmup == 0]
p1 = c[(c.protocol == "phase1") & (c.turbo == "on")]
ctrl = c[c.turbo == "off"]
p2 = c[c.protocol.isin(["naive", "proto"])]
# counts
chk("Phase 1 conditions", "12", str(p1.cond.nunique()))
chk("Rounds per condition", "30", str(p1.groupby("cond").idx.nunique().unique()))
chk("Total sessions (excl. smoke test)", "19", str(c.session.nunique()))
chk("Total counted runs", "1,710", str(len(c)))
chk("Phase 2 sessions per arm", "3", str(p2.groupby("protocol").session.nunique().to_dict()))
chk("Phase 2 warm-up rows (proto only)", "3 rounds per proto session", str(d[d.warmup == 1].groupby("cond").idx.nunique().to_dict()))
# Table 1 params
chk("Benchmark params", "1e9 / 1e7 / 64 MiB / 40 x 256 MiB", "; ".join(c.groupby("benchmark").params.first().str.split(" --pin").str[0]))
chk("bw bytes read (GB)", "10.7", 40 * 256 * 2**20 / 1e9)
# Table 2
for b in ["compute", "chase", "bw"]:
    a = p1[(p1.benchmark == b) & (p1.power == "ac")]; t = p1[(p1.benchmark == b) & (p1.power == "bat")]
    chk(f"T2 {b} median AC (s)", "", a.seconds.median(), "{:.3f}")
    chk(f"T2 {b} median battery (s)", "", t.seconds.median(), "{:.3f}")
    chk(f"T2 {b} slowdown", "", t.seconds.median() / a.seconds.median(), "{:.2f}x")
    ca = a.groupby("cond").seconds.apply(cv).median(); cb = t.groupby("cond").seconds.apply(cv).median()
    chk(f"T2 {b} within CV AC / bat (%)", "", f"{ca:.2f} / {cb:.2f}  (ratio {cb/ca:.1f}x)")
    chk(f"T2 {b} Mann-Whitney p", "<.001", stats.mannwhitneyu(a.seconds, t.seconds).pvalue, "{:.1e}")
    med = a.groupby("cond").seconds.median()
    chk(f"3.1 {b} AC condition medians spread (%)", "", 100 * (med.max() / med.min() - 1), "{:.1f}")
# clocks
g = p1.groupby(["power", "cond", "benchmark"]).f.mean()
chk("3.1 AC session mean clock range (GHz)", "4.25-4.34", f"{g['ac'].min():.3f}-{g['ac'].max():.3f}")
chk("3.1 Battery session mean clock range (GHz)", "1.31-3.07", f"{g['bat'].min():.3f}-{g['bat'].max():.3f}")
cm = p1[p1.benchmark == "compute"].groupby("cond").f.mean()
chk("3.1 compute clocks BAT_BAL hot/cold", "3.06 / 2.14", f"{cm['BAT_BAL_HOT']:.2f} / {cm['BAT_BAL_COLD']:.2f}")
chk("3.1 compute clocks BAT_EFF hot/cold", "2.12 / 1.35", f"{cm['BAT_EFF_HOT']:.2f} / {cm['BAT_EFF_COLD']:.2f}")
chk("3.1 compute clocks BAT_PERF cold/hot", "~1.33", f"{cm['BAT_PERF_COLD']:.2f} / {cm['BAT_PERF_HOT']:.2f}")
bp = p1[p1.power == "bat"].groupby("cond").battery_pct.agg(["first", "last"])
chk("2.3 battery charge range on battery", "97% -> 76%", f"{bp['first'].max()} -> {bp['last'].min()}")
# Table 3 elasticity
def el(x):
    s, i, r, p, se = stats.linregress(np.log(x.f), np.log(x.seconds)); return f"{s:.2f} (R2 {r*r:.2f}, n={len(x)})"
for b in ["compute", "chase", "bw"]:
    x = p1[p1.benchmark == b]
    chk(f"T3 {b} all / AC / bat", "", " | ".join(el(y) for y in [x, x[x.power == "ac"], x[x.power == "bat"]]))
chk("3.2 halving clock -> chase longer by (%)", "48", 100 * (2**0.57 - 1), "{:.1f}")
ch = p1[p1.benchmark == "chase"]
chk("3.2 ns per load AC (median)", "112", ch[ch.power == "ac"].seconds.median() / 1e7 * 1e9, "{:.0f}")
chk("3.2 ns per load at ~1.3 GHz (BAT_PERF sessions median)", "213", ch[ch.cond.str.startswith("BAT_PERF")].seconds.median() / 1e7 * 1e9, "{:.0f}")
for b in ["compute", "chase"]:
    x = p1[(p1.benchmark == b) & (p1.idx > 3)]
    v1 = x.groupby("cond").seconds.median(); v2 = x.groupby("cond").gc.median()
    chk(f"3.2 {b} between-session CV seconds -> gcycles (%)", "54.6->0.75 / chase 20.4", f"{cv(v1):.2f} -> {cv(v2):.2f}")
# Table 4 failed control
ref = p1[p1.cond == "AC_PERF_COLD"]
for b in ["compute", "chase", "bw"]:
    r = ref[ref.benchmark == b]; k = ctrl[ctrl.benchmark == b]
    chk(f"T4 {b}", "", f"med {r.seconds.median():.3f}/{k.seconds.median():.3f}  clock {r.f.mean():.2f}/{k.f.mean():.2f}  CV {cv(r.seconds):.2f}/{cv(k.seconds):.2f}  p={stats.mannwhitneyu(r.seconds, k.seconds).pvalue:.3f}  diff {100*(k.seconds.median()/r.seconds.median()-1):+.1f}%")
# 3.4
dev = p1.sort_values("idx").groupby(["power", "benchmark", "cond"]).apply(lambda g: abs(g.seconds.iloc[0] / g.seconds.median() - 1) > 0.10)
chk("3.4 first run >10% off: battery / AC", "5 of 18 / 0 of 18", f"{dev['bat'].sum()} of {len(dev['bat'])} / {dev['ac'].sum()} of {len(dev['ac'])}")
s = p1[(p1.cond == "BAT_BAL_HOT") & (p1.benchmark == "compute")].sort_values("idx")
chk("3.4 BAT_BAL_HOT first compute run vs median", "+49%, clocks 2.03/2.13, later 3.1", f"{100*(s.seconds.iloc[0]/s.seconds.median()-1):+.0f}%, {s.f0_ghz.iloc[0]:.2f}/{s.f1_ghz.iloc[0]:.2f}, median clock {s.f.median():.2f}")
chk("3.4 BAT_BAL_HOT CV all -> drop first 3", "8.8 -> 1.0", f"{cv(s.seconds):.2f} -> {cv(s.seconds.iloc[3:]):.2f}")
s = p1[(p1.cond == "BAT_PERF_HOT") & (p1.benchmark == "compute")].sort_values("idx")
chk("3.4 BAT_PERF_HOT last compute run vs median", "+57%, normal clock", f"{100*(s.seconds.iloc[-1]/s.seconds.median()-1):+.0f}%, clocks {s.f0_ghz.iloc[-1]:.2f}/{s.f1_ghz.iloc[-1]:.2f} vs median {s.f.median():.2f}")
dr = p1.groupby(["benchmark", "cond"]).apply(lambda g: stats.spearmanr(g.idx, g.seconds).pvalue < 0.05)
chk("3.4 significant drift sessions (of 36), of which bw", "9, 7", f"{dr.sum()} of {len(dr)}, bw {dr['bw'].sum()}")
# Phase 2
for b in ["compute", "chase", "bw"]:
    rows = {}
    for arm in ["naive", "proto"]:
        x = p2[(p2.benchmark == b) & (p2.protocol == arm)]
        rows[arm] = x
    A = rows["naive"].groupby("cond"); C = rows["proto"].groupby("cond")
    repA = A.seconds.mean(); repB = rows["naive"][rows["naive"].idx > 3].groupby("cond").seconds.median(); repC = C.seconds.median()
    wA = A.seconds.apply(cv); wC = C.seconds.apply(cv)
    chk(f"T5 {b} within CV A / C", "", f"{wA.mean():.2f} / {wC.mean():.2f}")
    chk(f"T5 {b} between CV A / B / C", "", f"{cv(repA):.2f} / {cv(repB):.2f} / {cv(repC):.2f}")
    chk(f"T5 {b} clock A / C", "", f"{rows['naive'].f.mean():.2f} / {rows['proto'].f.mean():.2f}")
    chk(f"3.5 {b} reported value A / C (s)", "compute 0.928 both", f"{repA.mean():.4f} / {repC.mean():.4f}")
    vals = list(wA) + list(wC); obs = abs(np.mean(vals[3:]) - np.mean(vals[:3])); cnt = 0; tot = 0
    for comb in itertools.combinations(range(6), 3):
        g1 = [vals[i] for i in comb]; g2 = [vals[i] for i in range(6) if i not in comb]
        cnt += abs(np.mean(g2) - np.mean(g1)) >= obs - 1e-12; tot += 1
    chk(f"T5 {b} permutation p (within CV, A vs C)", "", cnt / tot, "{:.2f}")
    gA = rows["naive"].groupby("cond").gc.apply(cv).mean(); gC = rows["proto"].groupby("cond").gc.apply(cv).mean()
    sdA = rows["naive"].groupby("cond").f.std().mean(); sdC = rows["proto"].groupby("cond").f.std().mean()
    chk(f"3.5 {b} gcycle CV A / C; clock SD A / C", "compute 1.56/1.66; 0.07/0.10", f"{gA:.2f} / {gC:.2f}; {sdA:.3f} / {sdC:.3f}")
    n = rows["naive"]
    chk(f"3.5 {b} naive first-3 vs rest (median)", "bw 3.6, chase 1.3, compute ~0", 100 * (n[n.idx <= 3].seconds.median() / n[n.idx > 3].seconds.median() - 1), "{:+.1f}")
ts = p2.groupby("cond").agg(start=("ts_start", "min"), end=("ts_end", "max"), mode=("mode", "first"), pin=("pin", "first"), prio=("prio", "first"), bat0=("battery_pct", "first"), bat1=("battery_pct", "last")).sort_values("start")
chk("2.4 Phase 2 order/time/mode/pin/prio/battery", "A,C alternating 04:14-04:52; bal vs perf; 78->93%", "\n      " + ts.to_string().replace("\n", "\n      "))
chk("4.1 plugged-in within-session CV range Phase 1 (%)", "1-4% (incl. Phase 2 naive)", f"{p1[p1.power=='ac'].groupby(['benchmark','cond']).seconds.apply(cv).min():.2f}-{p1[p1.power=='ac'].groupby(['benchmark','cond']).seconds.apply(cv).max():.2f}")
for l, p, v in out: print(f"{l:55s} | paper: {p:28s} | data: {v}")
