"""Summarizes per-container CPU use and throttling from profile.sh's cpustat.txt.

Each cpustat.txt line is: <unix time> <container> <usage_usec> <nr_periods> <nr_throttled> <throttled_usec>,
sampled from the container's cgroup cpu.stat about once a second. Throttled time is how long the
container had runnable threads but had used up its CPU quota for the period, summed over periods.

    python3 scripts/profile_throttling.py <run>/cpustat.txt
"""

import sys
from collections import defaultdict


def main(path):
    samples = defaultdict(list)
    for line in open(path):
        parts = line.split()
        if len(parts) != 6:
            continue
        t, name = float(parts[0]), parts[1]
        samples[name].append((t, *map(int, parts[2:])))
    if not samples:
        print("no cpu.stat samples")
        return

    # Per-second deltas; the busiest stretch of the API marks the burst.
    deltas = {}
    for name, rows in samples.items():
        rows.sort()
        deltas[name] = [(b[0], (b[0] - a[0]), b[1] - a[1], b[2] - a[2], b[3] - a[3], b[4] - a[4])
                        for a, b in zip(rows, rows[1:])]
    api = next((n for n in deltas if "-api-" in n), None)
    burst = None
    if api and deltas[api]:
        # Burst = the contiguous seconds where the API used at least half its peak CPU rate.
        rates = [d[2] / d[1] for d in deltas[api]]
        peak = max(rates)
        busy = [d[0] for d, r in zip(deltas[api], rates) if r >= peak / 2]
        burst = (min(busy) - 1.5, max(busy) + 0.5)

    def summarize(rows, label):
        wall = sum(r[1] for r in rows)
        usage, periods, throttled, throttled_us = (sum(r[i] for r in rows) for i in (2, 3, 4, 5))
        if wall <= 0:
            return f"{label}: no data"
        return (f"{label}: {wall:5.1f} s wall, CPU {usage / 1e6:6.2f} s ({usage / 1e6 / wall:4.2f} CPUs avg), "
                f"throttled in {throttled}/{periods} periods ({100 * throttled / periods if periods else 0:4.1f}%), "
                f"{throttled_us / 1e3:7.0f} ms throttled ({100 * throttled_us / 1e6 / wall:4.1f}% of wall)")

    for name in sorted(deltas):
        rows = deltas[name]
        print(name)
        print("   " + summarize(rows, "whole recording"))
        if burst:
            print("   " + summarize([r for r in rows if burst[0] <= r[0] <= burst[1]], "burst only     "))
    if burst and api:
        print(f"\nper second during the burst ({api}):")
        for r in deltas[api]:
            if burst[0] <= r[0] <= burst[1]:
                print(f"   CPU {r[2] / 1e3 / r[1]:5.0f} ms/s, throttled {r[4]:3d}/{r[3]:3d} periods, "
                      f"{r[5] / 1e3 / r[1]:4.0f} ms/s throttled")


if __name__ == "__main__":
    main(sys.argv[1])
