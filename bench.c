/*
 * bench.c - micro-benchmarks for studying run-to-run variability on laptops.
 *
 * One executable, several modes:
 *   bench compute [--iters N]            compute-bound (serial integer multiply-add chain, no memory traffic)
 *   bench chase   [--kb K] [--steps N]   pointer chasing over a random cycle (memory-latency bound)
 *   bench bw      [--kb K] [--reps R]    sequential read bandwidth over an array
 *   bench probe   [--ms X]               estimate the effective core clock (GHz) and print it
 *   bench spin    [--seconds S]          busy loop used as heat load (start one process per logical CPU)
 *   bench version
 *
 * Common options (all timed modes):
 *   --pin CPU        pin the thread to logical CPU number CPU (default: no pinning)
 *   --high           raise process/thread priority
 *   --probe-ms X     length of the clock probes taken right before / after the timed region (default 30)
 *
 * Every timed run prints ONE line starting with "RESULT" with key=value fields:
 *   seconds = duration of the timed region (the main measurement; work is fixed, so lower = faster)
 *   f0, f1  = effective core clock in GHz measured right BEFORE / right AFTER the timed region
 *   value   = derived metric (Giter/s for compute, ns per step for chase, GB/s for bw)
 *
 * The clock probe runs a chain of dependent 1-cycle ADD instructions (x86-64 only).
 * Because the chain is latency-bound at exactly 1 cycle per ADD, (number of ADDs / elapsed time) = core clock.
 *
 * Build:  gcc -O2 -o bench bench.c        (add -lm is not needed)
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

#ifdef _WIN32
#include <windows.h>
#include <malloc.h>
#else
#include <time.h>
#include <sched.h>
#include <unistd.h>
#endif

#define BENCH_VERSION "1.0"

static volatile uint64_t g_sink; /* keeps results alive so the compiler cannot delete the work */

/* ---------- time ---------- */
static double now_s(void) {
#ifdef _WIN32
    static LARGE_INTEGER freq;
    LARGE_INTEGER c;
    if (freq.QuadPart == 0) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&c);
    return (double)c.QuadPart / (double)freq.QuadPart;
#else
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
#endif
}

/* ---------- memory ---------- */
static void *alloc64(size_t n) {
#ifdef _WIN32
    return _aligned_malloc(n, 64);
#else
    void *p = NULL;
    if (posix_memalign(&p, 64, n) != 0) return NULL;
    return p;
#endif
}
static void free64(void *p) {
#ifdef _WIN32
    _aligned_free(p);
#else
    free(p);
#endif
}

/* ---------- scheduling ---------- */
static int pin_cpu(int cpu) {
    if (cpu < 0) return 0;
#ifdef _WIN32
    if (cpu > 62) return -1;
    DWORD_PTR mask = ((DWORD_PTR)1) << cpu;
    return SetThreadAffinityMask(GetCurrentThread(), mask) != 0 ? 0 : -1;
#else
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(cpu, &set);
    return sched_setaffinity(0, sizeof(set), &set);
#endif
}

static void raise_priority(void) {
#ifdef _WIN32
    SetPriorityClass(GetCurrentProcess(), HIGH_PRIORITY_CLASS);
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_HIGHEST);
#else
    if (nice(-5) == -1) { /* needs privileges; ignore */ }
#endif
}

/* ---------- effective clock probe ---------- */
#if defined(__x86_64__)
/* NOTE: the chain must use "add reg, reg", not "add reg, imm": recent Intel cores (Golden Cove, i.e. 12th gen)
 * can fold chains of add-immediate at the rename stage with ~zero latency, which made the probe read ~14 GHz. */
#define ADD1 __asm__ __volatile__("add %1, %0" : "+r"(x) : "r"(y));
#define ADD8 ADD1 ADD1 ADD1 ADD1 ADD1 ADD1 ADD1 ADD1
static double probe_ghz(double ms) {
    uint64_t x = 0, chunks = 0;
    uint64_t y = 3 + (g_sink & 1); /* non-constant to the compiler, small odd/even value, irrelevant to timing */
    double t0 = now_s(), t1;
    do {
        for (int i = 0; i < 20000; i++) { ADD8 }
        chunks += 20000;
        t1 = now_s();
    } while (t1 - t0 < ms / 1000.0);
    g_sink += x;
    return 8.0 * (double)chunks / (t1 - t0) / 1e9;
}
#else
static double probe_ghz(double ms) { (void)ms; return -1.0; }
#endif

/* ---------- RNG ---------- */
static uint64_t rng_state = 0x9E3779B97F4A7C15ULL;
static uint64_t rng_next(void) {
    uint64_t x = rng_state;
    x ^= x >> 12; x ^= x << 25; x ^= x >> 27;
    rng_state = x;
    return x * 0x2545F4914F6CDD1DULL;
}

/* ---------- workloads ---------- */
static double run_compute(uint64_t iters, double probe_ms, double *f0, double *f1, uint64_t *chk) {
    uint64_t x = 88172645463325252ULL;
    *f0 = probe_ghz(probe_ms);
    double t0 = now_s();
    for (uint64_t i = 0; i < iters; i++) {
        x = x * 6364136223846793005ULL + 1442695040888963407ULL; /* imul (3c) + add (1c): serial chain */
    }
    double t1 = now_s();
    *f1 = probe_ghz(probe_ms);
    *chk = x;
    return t1 - t0;
}

typedef struct { uint64_t next; uint64_t pad[7]; } node_t; /* one node = one 64-byte cache line */

static double run_chase(size_t kb, uint64_t steps, double probe_ms, double *f0, double *f1, uint64_t *chk) {
    size_t n = kb * 1024 / sizeof(node_t);
    if (n < 16) n = 16;
    node_t *a = (node_t *)alloc64(n * sizeof(node_t));
    uint32_t *perm = (uint32_t *)malloc(n * sizeof(uint32_t));
    if (!a || !perm) { fprintf(stderr, "allocation failed\n"); exit(2); }
    for (size_t i = 0; i < n; i++) perm[i] = (uint32_t)i;
    for (size_t i = n - 1; i > 0; i--) { /* Sattolo: yields one single cycle through all nodes */
        size_t j = (size_t)(rng_next() % i);
        uint32_t t = perm[i]; perm[i] = perm[j]; perm[j] = t;
    }
    for (size_t i = 0; i < n; i++) {
        a[perm[i]].next = perm[(i + 1) % n];
        for (int k = 0; k < 7; k++) a[perm[i]].pad[k] = 0;
    }
    uint64_t p = perm[0];
    free(perm);
    *f0 = probe_ghz(probe_ms);
    double t0 = now_s();
    for (uint64_t s = 0; s < steps; s++) p = a[p].next; /* each load depends on the previous one */
    double t1 = now_s();
    *f1 = probe_ghz(probe_ms);
    *chk = p;
    free64(a);
    return t1 - t0;
}

static double run_bw(size_t kb, int reps, double probe_ms, double *f0, double *f1, uint64_t *chk) {
    size_t n = kb * 1024 / 8;
    n &= ~(size_t)3;
    uint64_t *a = (uint64_t *)alloc64(n * 8);
    if (!a) { fprintf(stderr, "allocation failed\n"); exit(2); }
    for (size_t i = 0; i < n; i++) a[i] = (uint64_t)i * 2654435761ULL;
    uint64_t s0 = 0, s1 = 0, s2 = 0, s3 = 0;
    *f0 = probe_ghz(probe_ms);
    double t0 = now_s();
    for (int r = 0; r < reps; r++) {
        uint64_t m = (uint64_t)r;
        for (size_t i = 0; i < n; i += 4) {
            s0 += a[i] ^ m; s1 += a[i + 1] ^ m; s2 += a[i + 2] ^ m; s3 += a[i + 3] ^ m;
        }
    }
    double t1 = now_s();
    *f1 = probe_ghz(probe_ms);
    *chk = s0 + s1 + s2 + s3;
    free64(a);
    return t1 - t0;
}

static void run_spin(double seconds) {
    double end = now_s() + seconds;
    double a0 = 1.0, a1 = 1.1, a2 = 1.2, a3 = 1.3, a4 = 1.4, a5 = 1.5, a6 = 1.6, a7 = 1.7;
    do {
        for (int i = 0; i < 1000000; i++) {
            a0 = a0 * 0.9999999 + 0.1; a1 = a1 * 0.9999998 + 0.1;
            a2 = a2 * 0.9999997 + 0.1; a3 = a3 * 0.9999996 + 0.1;
            a4 = a4 * 0.9999995 + 0.1; a5 = a5 * 0.9999994 + 0.1;
            a6 = a6 * 0.9999993 + 0.1; a7 = a7 * 0.9999992 + 0.1;
        }
    } while (now_s() < end);
    g_sink += (uint64_t)(a0 + a1 + a2 + a3 + a4 + a5 + a6 + a7);
}

/* ---------- main ---------- */
static const char *arg_value(int argc, char **argv, const char *name) {
    for (int i = 2; i < argc - 1; i++)
        if (strcmp(argv[i], name) == 0) return argv[i + 1];
    return NULL;
}
static int arg_flag(int argc, char **argv, const char *name) {
    for (int i = 2; i < argc; i++)
        if (strcmp(argv[i], name) == 0) return 1;
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: bench compute|chase|bw|probe|spin|version [options]\n");
        return 1;
    }
    const char *mode = argv[1];
    if (strcmp(mode, "version") == 0) {
        printf("bench version=%s compiled=%s_%s\n", BENCH_VERSION, __DATE__, __TIME__);
        return 0;
    }

    const char *v;
    int pin = (v = arg_value(argc, argv, "--pin")) ? atoi(v) : -1;
    double probe_ms = (v = arg_value(argc, argv, "--probe-ms")) ? atof(v) : 30.0;
    if (arg_flag(argc, argv, "--high")) raise_priority();
    if (pin >= 0 && pin_cpu(pin) != 0) {
        fprintf(stderr, "warning: could not pin to cpu %d\n", pin);
        pin = -2; /* reported in the output so the problem is visible in the data */
    }

    double f0 = 0, f1 = 0, secs = 0;
    uint64_t chk = 0;

    if (strcmp(mode, "compute") == 0) {
        uint64_t iters = (v = arg_value(argc, argv, "--iters")) ? strtoull(v, NULL, 10) : 1000000000ULL;
        secs = run_compute(iters, probe_ms, &f0, &f1, &chk);
        printf("RESULT bench=compute seconds=%.6f f0=%.4f f1=%.4f pin=%d iters=%llu chk=%llu value=%.5f unit=Giter/s\n",
               secs, f0, f1, pin, (unsigned long long)iters, (unsigned long long)chk, (double)iters / secs / 1e9);
    } else if (strcmp(mode, "chase") == 0) {
        size_t kb = (v = arg_value(argc, argv, "--kb")) ? (size_t)strtoull(v, NULL, 10) : 65536;
        uint64_t steps = (v = arg_value(argc, argv, "--steps")) ? strtoull(v, NULL, 10) : 10000000ULL;
        secs = run_chase(kb, steps, probe_ms, &f0, &f1, &chk);
        printf("RESULT bench=chase seconds=%.6f f0=%.4f f1=%.4f pin=%d kb=%zu steps=%llu chk=%llu value=%.4f unit=ns/step\n",
               secs, f0, f1, pin, kb, (unsigned long long)steps, (unsigned long long)chk, secs / (double)steps * 1e9);
    } else if (strcmp(mode, "bw") == 0) {
        size_t kb = (v = arg_value(argc, argv, "--kb")) ? (size_t)strtoull(v, NULL, 10) : 262144;
        int reps = (v = arg_value(argc, argv, "--reps")) ? atoi(v) : 40;
        secs = run_bw(kb, reps, probe_ms, &f0, &f1, &chk);
        double gb = (double)(kb * 1024 / 8 & ~(size_t)3) * 8.0 * reps / 1e9;
        printf("RESULT bench=bw seconds=%.6f f0=%.4f f1=%.4f pin=%d kb=%zu reps=%d chk=%llu value=%.4f unit=GB/s\n",
               secs, f0, f1, pin, kb, reps, (unsigned long long)chk, gb / secs);
    } else if (strcmp(mode, "probe") == 0) {
        double ms = (v = arg_value(argc, argv, "--ms")) ? atof(v) : 300.0;
        printf("PROBE ghz=%.4f pin=%d ms=%.0f\n", probe_ghz(ms), pin, ms);
    } else if (strcmp(mode, "spin") == 0) {
        double s = (v = arg_value(argc, argv, "--seconds")) ? atof(v) : 10.0;
        run_spin(s);
        printf("SPIN done seconds=%.1f\n", s);
    } else {
        fprintf(stderr, "unknown mode: %s\n", mode);
        return 1;
    }
    return 0;
}
