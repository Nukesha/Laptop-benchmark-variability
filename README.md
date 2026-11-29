# Laptop benchmark variability kit

Code and data for the study *"Architectural Sources of Performance Variability on Consumer Laptops: Effects of Frequency
Scaling, Thermal Limits, and the Memory Hierarchy"* (Student Research Challenge, Architecture of Computers).
Done by : Ashik Patteri (student number 76614) and Nuraiym Nurzhanova (student number 77244)

The kit measures how much the run time of three fixed-work micro-benchmarks varies from run to run under different
power sources, Windows power modes and thermal states, and tests whether a measurement protocol reduces that variability.

## Contents

| File | Purpose |
|---|---|
| `bench.c` | The micro-benchmarks and a clock probe (single C file, no dependencies) |
| `runner.py` | Runs one measurement session and writes `data/<session>.csv` (standard library only) |
| `analyze.py` | Statistics and figures: `phase1` (conditions, mechanism) and `phase2` (protocol comparison) |
| `build.bat`, `scan_cores.bat` | Windows helpers (compile; clock per logical CPU) |
| `data/` | Raw measurements: one CSV and one `.meta.json` (arguments, system info) per session |
| `hwinfo/` | Optional HWiNFO64 sensor logs (CSV), merged by timestamp for temperature and throttling flags |
| `results/` | Generated tables and figures |

## Benchmarks (all with fixed work, so run time is directly comparable)

* `compute` - serial chain of 64-bit multiply-add (LCG), 10^9 iterations; no memory traffic, bound by core clock.
* `chase` - pointer chasing over a random single-cycle permutation of 64 MiB (64-byte nodes, larger than the L3 cache),
  10^7 dependent loads; bound by DRAM latency (includes TLB effects).
* `bw` - sequential 64-bit reads over 256 MiB, 40 passes (~10.7 GB); bound by memory bandwidth of one thread.

Each run is a new process. Allocation and initialisation are outside the timed region. Right before and right after the
timed region the program estimates the effective core clock (`f0`, `f1`) with a chain of dependent 1-cycle `add reg, reg`
instructions (x86-64 only). It must be `reg, reg`: chains of add-immediate are folded by the renamer of recent Intel cores.

## Build and run (Windows 11, MinGW-w64 gcc, Python 3)

```
build.bat
py runner.py --cond AC_PERF_COLD --protocol phase1 --power ac --mode perf --thermal cold --cooldown 480 --pin 2 --runs 30
py analyze.py phase1
```

Linux/macOS: `gcc -O2 -o bench bench.c`, then `python3 runner.py ...` (clock probe needs x86-64).

Compiler used for the published data: see `data/*.meta.json` (`bench_version` field) and record `gcc --version` in the paper.

## Reproducing the study

The exact commands for every condition and for the protocol comparison are listed in `COMMANDS.md`. Analysis needs
`pandas`, `numpy`, `matplotlib`. Raw data are never edited; sessions are excluded only through `data/excluded_sessions.txt`
with a stated reason.

## Data dictionary (one row per benchmark run)

| Column | Meaning |
|---|---|
| `session`, `cond` | Session id (timestamp + condition) and condition name |
| `protocol` | `phase1` (characterisation), `naive` or `proto` (protocol comparison) |
| `power` | `ac` plugged in / `bat` on battery (checked against Windows at session start) |
| `mode` | Windows power mode: `eff` efficiency, `bal` balanced, `perf` best performance |
| `thermal` | State at session start: `cold` (idle cooldown first), `hot` (all-core heat soak first), `na` |
| `turbo` | `on`, or `off` when boost was disabled (maximum processor state 99 %) for the mechanism control |
| `benchmark`, `idx` | `compute`/`chase`/`bw` and the round number (1-based, includes warm-up rounds) |
| `warmup` | 1 for warm-up rounds declared in advance; excluded from statistics, kept in the file |
| `ts_start`, `ts_end` | Local wall-clock time of the run (used to merge sensor logs) |
| `seconds` | **Main measurement**: duration of the timed region |
| `value`, `unit` | Derived metric: Giter/s, ns per load, GB/s |
| `f0_ghz`, `f1_ghz` | Effective clock of the executing core right before / after the timed region |
| `pin` | Logical CPU the process was pinned to (-1 none, -2 pinning failed) |
| `prio` | `normal` or `high` process priority |
| `ac_line`, `battery_pct` | Power source and battery charge reported by Windows at the run (-1 unknown) |
| `params` | Exact benchmark arguments |
| `checksum` | Result of the computation (guards against the compiler removing the work) |
| `note` | Free text (ambient temperature, anything unusual) |

Columns added by `analyze.py` when HWiNFO logs are present: `hw_temp_mean`, `hw_temp_max` (degrees C), `hw_clock_mhz`,
`hw_power_w`, `hw_thermal_throttle` and `hw_power_limit` (1 if any such flag was "Yes" in the run window), `hw_n` (samples).

## Scope and limitations
* Phase 1 (13 sessions): characterisation of power source, power mode and thermal start; one of them, AC_PERF_COLD_NOTURBO, is a failed control (the "maximum processor state 99%" setting did not change the clock). Phase 2 (6 sessions: 3 naive NAIVE_S1-3 + 3 protocol PROTO_S1-3, alternating, plugged in) compares the naive practice with the proposed protocol; the protocol was written down in PROTOCOL.md before Phase 2 data were collected (the Phase 2 power modes were switched manually between sessions). Phase 2 has only 3 sessions per arm: no significance claims.
* One laptop: Intel Core i5-1235U (12 logical CPUs), Windows 11, benchmarks pinned to logical CPU 2 (a P-core).
* The power mode (eff/bal/perf) is a label set manually in Windows Settings; the recorded "powercfg_activescheme" always shows "Balanced" because the Windows power-mode slider is separate from the power plan.
* Battery state of charge declined from 97% to 76% during the battery block; the order of sessions and battery level are not separated from the effect of the condition.
* Compiler: gcc (MinGW-W64 x86_64-ucrt-posix-seh, built by Brecht Sanders, r3) 16.2.0

## Reproduce
1. `build.bat` (needs 64-bit MinGW-w64 gcc), 2. run the run_*.bat scripts (see COMMANDS.md),
3. `py -m pip install pandas numpy matplotlib scipy`, 4. `py analyze.py phase1`, `py analyze.py phase2` and `py paper_analysis.py` (all numbers, tables and figures in the paper come from paper_analysis.py and session_comparison.py`; Phase 2 is run with `run_phase2.bat`)
