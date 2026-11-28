# Measurement protocol (fixed BEFORE Phase 2 data were collected; written 2026-11-29)

Derived from Phase 1 (13 sessions, i5-1235U laptop). Phase 1 findings used:
(1) power source dominates the run time (battery 1.9-2.6x slower, CV up to 10 %), plugged-in sessions were stable in all three power modes;
(2) a clock ramp-up transient was observed in the first round of one session (BAT_BAL_HOT);
(3) the median was more reliable than the mean for compute/chase in the presence of rare slow runs.

## Arms
**A (naive, what a student usually does):** plugged in, Windows power mode Balanced, no core pinning, normal priority,
no warm-up, no heat-soak, start right after normal use, report the MEAN of 30 runs.

**C (proposed protocol):** plugged in, power mode Best Performance fixed, 180 s all-core heat-soak before measuring,
3 declared warm-up rounds (recorded, excluded), pinned to P-core (logical CPU 2), high priority, report the MEDIAN of the 30 counted runs.

## Design
3 sessions per arm, alternating N,P,N,P,N,P, 30 counted rounds x 3 benchmarks per session, same laptop and desk, no other programs.

## Pre-declared reliability metrics (all computed by analyze.py phase2 / paper_phase2.py)
1. Within-session CV of seconds (lower = more stable), per benchmark.
2. Between-session reproducibility: CV across the 3 session-level estimates (mean for A, median for C). Lower = more reproducible.
Result will be reported whichever way it goes. With n = 3 sessions per arm no significance claim is made; effects are described with the spread.
