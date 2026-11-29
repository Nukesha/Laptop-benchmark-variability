"""Final analysis for the paper (Phase 1 only). Usage: py paper_analysis.py
Reads data/*.csv (skips sessions in data/excluded_sessions.txt), writes results/paper_*.csv|png."""
import glob, os, numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, matplotlib.ticker
from scipy import stats
rng = np.random.default_rng(2026)
os.makedirs("results", exist_ok=True)
# Data may sit in data/ (local layout) or in the repository root (GitHub layout).
CSV_GLOB = "data/*.csv" if glob.glob("data/*.csv") else "2026*.csv"
EXCL = "data/excluded_sessions.txt" if os.path.exists("data/excluded_sessions.txt") else "excluded_sessions.txt"
exc = set()
if os.path.exists(EXCL):
    for l in open(EXCL, encoding="utf-8"):
        l = l.strip()
        if l and not l.startswith("#"): exc.add(l.split()[0])
d = pd.concat([pd.read_csv(f) for f in sorted(glob.glob(CSV_GLOB))])
d = d[(d.warmup == 0) & (~d.session.isin(exc))].copy()
d["f"] = (d.f0_ghz + d.f1_ghz) / 2
main = d[(d.turbo == "on") & (d.protocol == "phase1")].copy()
ctrl = d[(d.turbo == "off") & (d.protocol == "phase1")].copy()
BEN = ["compute", "chase", "bw"]
NAME = {"compute": "compute (core-bound)", "chase": "pointer chase (DRAM latency)", "bw": "bandwidth (DRAM streaming)"}
# colorblind-safe (Okabe-Ito)
C = {"ac": "#0072B2", "bat": "#D55E00"}

def cv(x): return 100 * np.std(x, ddof=1) / np.mean(x)
def rcv(x): return 100 * 1.4826 * np.median(np.abs(x - np.median(x))) / np.median(x)

# T1 per-condition table
rows = []
for (b, c), g in main.groupby(["benchmark", "cond"]):
    s = g.seconds.values
    rows.append(dict(benchmark=b, cond=c, power=g.power.iloc[0], mode=g["mode"].iloc[0], start=g.thermal.iloc[0], n=len(s),
        median_s=np.median(s), cv_pct=cv(s), robust_cv_pct=rcv(s), max_over_median_pct=100*(s.max()/np.median(s)-1),
        mean_ghz=g.f.mean(), cv_ghz_pct=cv(g.f.values), cv_gcycles_pct=cv((g.seconds*g.f).values),
        battery_start=g.battery_pct.iloc[0]))
T1 = pd.DataFrame(rows).sort_values(["benchmark", "power", "mode", "start"])
T1.round(3).to_csv("results/paper_table1_conditions.csv", index=False)

# T2 between vs within: power source effect
rows = []
for b in BEN:
    g = main[main.benchmark == b]; ac = g[g.power == "ac"].seconds; bat = g[g.power == "bat"].seconds
    med_cond = g.groupby("cond").seconds.median()
    within = T1[T1.benchmark == b]
    rows.append(dict(benchmark=b, ac_median_s=ac.median(), bat_median_s=bat.median(), slowdown_x=bat.median()/ac.median(),
        spread_of_condition_medians_pct=100*(med_cond.max()/med_cond.min()-1),
        median_within_session_cv_ac=within[within.power=="ac"].cv_pct.median(),
        median_within_session_cv_bat=within[within.power=="bat"].cv_pct.median(),
        mannwhitney_p=stats.mannwhitneyu(ac, bat).pvalue))
pd.DataFrame(rows).round(4).to_csv("results/paper_table2_power_source.csv", index=False)

# T3 mechanism: pooled and within-condition elasticity
rows = []
for b in BEN:
    g = main[main.benchmark == b]
    sl = stats.linregress(np.log(g.f), np.log(g.seconds))
    rows.append(dict(benchmark=b, scope="pooled, all 12 sessions", elasticity=sl.slope, r2=sl.rvalue**2, p=sl.pvalue, n=len(g)))
    gp = g[g.power == "ac"]
    sl = stats.linregress(np.log(gp.f), np.log(gp.seconds))
    rows.append(dict(benchmark=b, scope="AC sessions only", elasticity=sl.slope, r2=sl.rvalue**2, p=sl.pvalue, n=len(gp)))
    gp = g[g.power == "bat"]
    sl = stats.linregress(np.log(gp.f), np.log(gp.seconds))
    rows.append(dict(benchmark=b, scope="battery sessions only", elasticity=sl.slope, r2=sl.rvalue**2, p=sl.pvalue, n=len(gp)))
pd.DataFrame(rows).round(4).to_csv("results/paper_table3_elasticity.csv", index=False)

# T4 estimator reliability: bootstrap spread of mean vs median of 30 runs, per session
rows = []
for (b, c), g in main.groupby(["benchmark", "cond"]):
    s = g.seconds.values
    bm = [np.mean(rng.choice(s, len(s))) for _ in range(2000)]
    bd = [np.median(rng.choice(s, len(s))) for _ in range(2000)]
    rows.append(dict(benchmark=b, cond=c, se_mean_pct=100*np.std(bm)/np.mean(s), se_median_pct=100*np.std(bd)/np.median(s),
                     mean_minus_median_pct=100*(np.mean(s)/np.median(s)-1)))
T4 = pd.DataFrame(rows); T4.round(3).to_csv("results/paper_table4_estimators.csv", index=False)

# control: failed 99% cap
rows = []
if len(ctrl):
    for b in BEN:
        a = main[(main.cond == "AC_PERF_COLD") & (main.benchmark == b)]; k = ctrl[ctrl.benchmark == b]
        rows.append(dict(benchmark=b, ref_cond="AC_PERF_COLD", ref_median_s=a.seconds.median(), ctrl_median_s=k.seconds.median(),
            ref_ghz=a.f.mean(), ctrl_ghz=k.f.mean(), ref_cv=cv(a.seconds.values), ctrl_cv=cv(k.seconds.values),
            mannwhitney_p=stats.mannwhitneyu(a.seconds, k.seconds).pvalue))
    pd.DataFrame(rows).round(4).to_csv("results/paper_table5_failed_control.csv", index=False)

# outlier runs: are slow runs explained by a measured clock dip?
rows = []
for (b, c), g in main.groupby(["benchmark", "cond"]):
    med = g.seconds.median(); out = g[g.seconds > 1.10 * med]
    for _, r in out.iterrows():
        rows.append(dict(benchmark=b, cond=c, idx=r.idx, seconds=r.seconds, slow_pct=100*(r.seconds/med-1), f0=r.f0_ghz, f1=r.f1_ghz,
                         cond_median_ghz=g.f.median()))
pd.DataFrame(rows).round(3).to_csv("results/paper_table6_outlier_runs.csv", index=False)

# ---------- figures ----------
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.alpha": .25, "figure.dpi": 150})
order = [c for c in ["AC_EFF_COLD","AC_EFF_HOT","AC_BAL_COLD","AC_BAL_HOT","AC_PERF_COLD","AC_PERF_HOT",
                     "BAT_EFF_COLD","BAT_EFF_HOT","BAT_BAL_COLD","BAT_BAL_HOT","BAT_PERF_COLD","BAT_PERF_HOT"]]
# Fig 1: time per condition (strip), 3 panels
fig, ax = plt.subplots(1, 3, figsize=(11, 4.2), sharey=True)
for a, b in zip(ax, BEN):
    for i, c in enumerate(order):
        g = main[(main.cond == c) & (main.benchmark == b)]
        col = C[g.power.iloc[0]]
        a.scatter(g.seconds, np.full(len(g), i) + rng.uniform(-.25, .25, len(g)), s=9, color=col, alpha=.7, lw=0)
        a.plot([g.seconds.median()]*2, [i-.38, i+.38], color="k", lw=1.4)
    a.set_title(NAME[b], fontsize=9); a.set_xlabel("run time (s), fixed work")
ax[0].set_yticks(range(len(order))); ax[0].set_yticklabels(order); ax[0].invert_yaxis()
from matplotlib.lines import Line2D
ax[0].legend(handles=[Line2D([],[],marker="o",ls="",color=C["ac"],label="plugged in"),Line2D([],[],marker="o",ls="",color=C["bat"],label="on battery"),
                      Line2D([],[],color="k",lw=1.4,label="median")], loc="upper right", frameon=False)
fig.tight_layout(); fig.savefig("results/paper_fig1_times.png"); plt.close(fig)

# Fig 2: time vs clock, log-log, with fitted slope
fig, ax = plt.subplots(1, 3, figsize=(11, 3.8))
for a, b in zip(ax, BEN):
    g = main[main.benchmark == b]
    for p in ["ac", "bat"]:
        h = g[g.power == p]; a.scatter(h.f, h.seconds, s=8, color=C[p], alpha=.55, lw=0, label={"ac":"plugged in","bat":"on battery"}[p])
    sl = stats.linregress(np.log(g.f), np.log(g.seconds)); xs = np.linspace(g.f.min(), g.f.max(), 50)
    a.plot(xs, np.exp(sl.intercept + sl.slope*np.log(xs)), color="k", lw=1)
    a.set_xscale("log"); a.set_yscale("log"); a.set_title(f"{NAME[b]}\nslope = {sl.slope:.2f}, R² = {sl.rvalue**2:.2f}", fontsize=9)
    a.set_xlabel("measured core clock (GHz)"); a.set_xticks([1,1.5,2,3,4]); a.set_xticklabels(["1","1.5","2","3","4"])
    a.set_yticks([0.5,1,2,3,4]); a.set_yticklabels(["0.5","1","2","3","4"]); a.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
ax[0].set_ylabel("run time (s)"); ax[0].legend(frameon=False)
fig.tight_layout(); fig.savefig("results/paper_fig2_time_vs_clock.png"); plt.close(fig)

# Fig 3: CV with 95% bootstrap CI vs robust CV
fig, ax = plt.subplots(1, 3, figsize=(11, 4.2), sharey=True)
for a, b in zip(ax, BEN):
    for i, c in enumerate(order):
        s = main[(main.cond == c) & (main.benchmark == b)].seconds.values
        bs = [cv(rng.choice(s, len(s))) for _ in range(1000)]
        lo, hi = np.percentile(bs, [2.5, 97.5]); col = C["ac" if c.startswith("AC") else "bat"]
        a.plot([lo, hi], [i, i], color=col, lw=1.2, alpha=.6); a.scatter(cv(s), i, s=26, color=col, zorder=3)
        a.scatter(rcv(s), i, s=26, facecolor="white", edgecolor=col, zorder=3, lw=1.2)
    a.set_title(NAME[b], fontsize=9); a.set_xlabel("coefficient of variation (%)")
ax[0].set_yticks(range(len(order))); ax[0].set_yticklabels(order); ax[0].invert_yaxis()
ax[2].legend(handles=[Line2D([],[],marker="o",ls="",color="k",label="CV (filled)"),Line2D([],[],marker="o",ls="",mfc="white",color="k",label="robust CV, MAD (open)"),
                      Line2D([],[],color="k",lw=1.2,alpha=.6,label="95% bootstrap CI of CV")], loc="upper center", bbox_to_anchor=(-0.9,-0.18), ncol=3, frameon=False)
fig.tight_layout(); fig.savefig("results/paper_fig3_cv.png", bbox_inches="tight"); plt.close(fig)

# Fig 4: run series for the two least stable compute sessions (time and clock)
fig, ax = plt.subplots(2, 2, figsize=(10, 5), sharex=True)
for j, c in enumerate(["BAT_BAL_HOT", "BAT_PERF_HOT"]):
    g = main[(main.cond == c) & (main.benchmark == "compute")].sort_values("idx")
    ax[0, j].plot(g.idx, g.seconds, color=C["bat"], lw=1, marker="o", ms=3); ax[0, j].set_title(c + " - compute", fontsize=9)
    ax[1, j].plot(g.idx, g.f0_ghz, color="#444", lw=1, marker="o", ms=3, label="clock before run")
    ax[1, j].plot(g.idx, g.f1_ghz, color="#999", lw=1, marker="s", ms=3, label="clock after run"); ax[1, j].set_xlabel("round")
ax[0, 0].set_ylabel("run time (s)"); ax[1, 0].set_ylabel("core clock (GHz)"); ax[1, 0].legend(frameon=False)
fig.tight_layout(); fig.savefig("results/paper_fig4_unstable_sessions.png"); plt.close(fig)
print("done")
for f in sorted(glob.glob("results/paper_table*.csv")):
    print("\n==", f); print(pd.read_csv(f).to_string(index=False))

# ---------------- Phase 2: naive (A) vs proposed protocol (C) ----------------
p2 = d[d.protocol.isin(["naive", "proto"])].copy()
if len(p2):
    ARM = {"naive": "A: naive (mean)", "proto": "C: protocol (median)"}
    AC_ = {"naive": "#CC79A7", "proto": "#009E73"}
    rows = []
    for (b, c), g in p2.groupby(["benchmark", "cond"]):
        s = g.seconds.values; pr = g.protocol.iloc[0]
        est = np.mean(s) if pr == "naive" else np.median(s)
        rows.append(dict(benchmark=b, session=c, arm=pr, reported_estimate_s=est, mean_s=np.mean(s), median_s=np.median(s),
                         within_cv_pct=cv(s), robust_cv_pct=rcv(s), mean_ghz=g.f.mean(), max_over_median_pct=100*(s.max()/np.median(s)-1)))
    S = pd.DataFrame(rows); S.round(4).to_csv("results/paper_table7_phase2_sessions.csv", index=False)
    rows = []
    for (b, pr), g in S.groupby(["benchmark", "arm"]):
        rows.append(dict(benchmark=b, arm=pr, sessions=len(g), mean_within_cv_pct=g.within_cv_pct.mean(),
                         between_session_cv_pct=cv(g.reported_estimate_s.values), mean_ghz=g.mean_ghz.mean()))
    A8 = pd.DataFrame(rows); A8.round(3).to_csv("results/paper_table8_phase2_arms.csv", index=False)
    fig, ax = plt.subplots(2, 3, figsize=(10.5, 5.6), sharex=True)
    for j, b in enumerate(BEN):
        g = S[S.benchmark == b]
        for k, pr in enumerate(["naive", "proto"]):
            h = g[g.arm == pr]; x = np.full(len(h), k) + np.linspace(-.12, .12, len(h))
            ax[0, j].scatter(x, h.reported_estimate_s, s=40, color=AC_[pr], zorder=3)
            ax[1, j].scatter(x, h.within_cv_pct, s=40, color=AC_[pr], zorder=3)
            ax[0, j].plot([k-.25, k+.25], [h.reported_estimate_s.mean()]*2, color="k", lw=1)
            ax[1, j].plot([k-.25, k+.25], [h.within_cv_pct.mean()]*2, color="k", lw=1)
        ax[0, j].set_title(NAME[b], fontsize=9)
        ax[1, j].set_xticks([0, 1]); ax[1, j].set_xticklabels(["A: naive\n(mean of 30)", "C: protocol\n(median of 30)"])
        ax[1, j].set_xlim(-.6, 1.6)
    ax[0, 0].set_ylabel("session estimate (s)"); ax[1, 0].set_ylabel("within-session CV (%)")
    fig.suptitle("Phase 2: 3 sessions per arm, plugged in (bars = arm mean)", fontsize=10)
    fig.tight_layout(); fig.savefig("results/paper_fig5_phase2.png"); plt.close(fig)
    print("\n== phase 2 arms"); print(A8.round(3).to_string(index=False))
