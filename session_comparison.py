"""Retrospective comparison of reporting choices (Table 5 of the paper).
Usage: py session_comparison.py
Reads data/*.csv (or *.csv in this folder), skips excluded sessions the turbo-off control and the Phase 2 sessions,
and writes results/paper_table7_reporting_choices.csv: the between-session coefficient of variation
of the reported value for each reporting choice, with a 95% bootstrap CI over sessions (2000 resamples, seed 2026).
Also prints first-run deviations and within-session drift (Spearman) per session."""
import glob, os, numpy as np, pandas as pd
from scipy import stats

files = sorted(glob.glob("data/*.csv")) or sorted(glob.glob("2026*.csv"))
exc_file = "data/excluded_sessions.txt" if os.path.exists("data/excluded_sessions.txt") else "excluded_sessions.txt"
exc = set()
if os.path.exists(exc_file):
    for l in open(exc_file, encoding="utf-8"):
        l = l.strip()
        if l and not l.startswith("#"): exc.add(l.split()[0])
d = pd.concat([pd.read_csv(f) for f in files])
d = d[(d.warmup == 0) & (~d.session.isin(exc))].copy()
d["f"] = (d.f0_ghz + d.f1_ghz) / 2
d["gc"] = d.seconds * d.f                      # work in giga-cycles
main = d[(d.turbo == "on") & (d.protocol == "phase1")]
rng = np.random.default_rng(2026)
def cv(x): x = np.asarray(x, float); return 100 * np.std(x, ddof=1) / np.mean(x)

EST = {
    "first run only":                      lambda g: g.sort_values("idx").seconds.iloc[0],
    "mean of 30 runs":                     lambda g: g.seconds.mean(),
    "median, first 3 dropped":             lambda g: g[g.idx > 3].seconds.median(),
    "median giga-cycles, first 3 dropped": lambda g: g[g.idx > 3].gc.median(),
}
rows = []
for scope, sub in [("all 12 sessions", main), ("6 plugged-in sessions", main[main.power == "ac"]),
                   ("6 battery sessions", main[main.power == "bat"])]:
    for name, fn in EST.items():
        for b in ["compute", "chase", "bw"]:
            vals = np.array([fn(g) for _, g in sub[sub.benchmark == b].groupby("cond")])
            bs = [cv(rng.choice(vals, len(vals))) for _ in range(2000)]
            lo, hi = np.percentile(bs, [2.5, 97.5])
            rows.append(dict(scope=scope, reported=name, benchmark=b, between_session_cv_pct=cv(vals),
                             ci_low=lo, ci_high=hi, range_pct=100 * (vals.max() / vals.min() - 1)))
os.makedirs("results", exist_ok=True)
T = pd.DataFrame(rows).round(2)
T.to_csv("results/paper_table7_reporting_choices.csv", index=False)
print(T.to_string(index=False))

print("\nFirst run vs session median, drift, CV with and without the first 3 runs")
rows = []
for (b, c), g in main.groupby(["benchmark", "cond"]):
    g = g.sort_values("idx"); s = g.seconds.values
    rho, p = stats.spearmanr(g.idx, s)
    rows.append(dict(benchmark=b, cond=c, run1_vs_median_pct=100 * (s[0] / np.median(s) - 1), spearman_rho=rho, p=p,
                     cv=cv(s), cv_drop3=cv(s[3:]), cv_gcycles=cv(g.gc)))
X = pd.DataFrame(rows).round(3)
X.to_csv("results/paper_table8_first_runs_drift.csv", index=False)
print(X.to_string(index=False))
print("sessions with significant drift (p<0.05):", int((X.p < 0.05).sum()), "of", len(X))

# ---- Phase 2 extras (Section 3.5 of the paper) ----
p2 = d[d.protocol.isin(["naive", "proto"])]
if len(p2):
    print("\nPhase 2: within-session CV of seconds vs giga-cycles, and mean clock (arm means of session values)")
    rows = []
    for (b, c), g in p2.groupby(["benchmark", "cond"]):
        rows.append(dict(benchmark=b, arm=g.protocol.iloc[0], session=c, cv_seconds=cv(g.seconds), cv_gcycles=cv(g.gc),
                         mean_ghz=g.f.mean(), sd_ghz=g.f.std()))
    P = pd.DataFrame(rows)
    print(P.groupby(["benchmark", "arm"])[["cv_seconds", "cv_gcycles", "mean_ghz", "sd_ghz"]].mean().round(3).to_string())
    print("\nNaive sessions: median of rounds 1-3 vs median of rounds 4-30 (%)")
    for b in ["compute", "chase", "bw"]:
        x = p2[(p2.benchmark == b) & (p2.protocol == "naive")]
        print(f"  {b}: {100 * (x[x.idx <= 3].seconds.median() / x[x.idx > 3].seconds.median() - 1):+.1f}%")
