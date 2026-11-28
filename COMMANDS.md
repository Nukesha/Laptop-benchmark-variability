# Exact commands

All commands are run in `cmd` or PowerShell inside the kit folder. `--pin 2` pins the benchmark to logical CPU 2, which on a
12th-gen Intel hybrid CPU is normally the first thread of a performance core (check with `scan_cores.bat`).
Before every session set the Windows power mode in Settings > System > Power & battery (separate setting for plugged in
and on battery), close all other programs, and keep room conditions similar.

## Phase 1 - characterisation (30 counted rounds per condition; three benchmarks interleaved in every round)

Cold start (idle cooldown first), replace POWER/MODE/NAME:

```
py runner.py --cond NAME --protocol phase1 --power POWER --mode MODE --thermal cold --cooldown 480 --pin 2 --runs 30
```

Hot start (all-core heat soak first):

```
py runner.py --cond NAME --protocol phase1 --power POWER --mode MODE --thermal hot --heat-soak 180 --pin 2 --runs 30
```

Names, in the randomised order used (AC block first, then battery block; seed 2026):

| # | NAME | POWER | MODE | start |
|---|---|---|---|---|
| 1 | AC_BAL_HOT | ac | bal | hot |
| 2 | AC_BAL_COLD | ac | bal | cold |
| 3 | AC_EFF_HOT | ac | eff | hot |
| 4 | AC_PERF_HOT | ac | perf | hot |
| 5 | AC_PERF_COLD | ac | perf | cold |
| 6 | AC_EFF_COLD | ac | eff | cold |
| 7 | BAT_EFF_COLD | bat | eff | cold |
| 8 | BAT_BAL_COLD | bat | bal | cold |
| 9 | BAT_PERF_COLD | bat | perf | cold |
| 10 | BAT_EFF_HOT | bat | eff | hot |
| 11 | BAT_PERF_HOT | bat | perf | hot |
| 12 | BAT_BAL_HOT | bat | bal | hot |

Mechanism control (boost disabled; plugged in, best performance, cold start):

```
py runner.py --cond AC_PERF_COLD_NOTURBO --protocol phase1 --power ac --mode perf --thermal cold --turbo off --cooldown 480 --pin 2 --runs 30
```

## Phase 2 - protocol comparison (5 sessions per arm, alternate naive and proto in time)

Naive practice (Balanced, plugged in, no pinning, normal priority, start right after normal use, no warm-up):

```
py runner.py --cond NAIVE_S1 --protocol naive --power ac --mode bal --runs 30
```

Proposed protocol (draft; fix MODE after Phase 1 and write the final protocol in the paper BEFORE running Phase 2):

```
py runner.py --cond PROTO_S1 --protocol proto --power ac --mode MODE --heat-soak 180 --warmup 3 --pin 2 --high --runs 30
```

## Analysis

```
py analyze.py phase1
py analyze.py phase2
```
