"""Chooses the CPU placement for the stack from the CPU topology Docker exposes to containers.

Reads, from stdin, lines of "<logical cpu> <package id> <core id>" for every CPU containers may use
(scripts/cpu-layout.sh collects them inside a throwaway container, so on Docker Desktop they describe
the Docker VM, not the host). Groups logical CPUs into physical cores and, if there are enough, gives
the API and PostgreSQL their own physical cores, using one hardware thread of each. The core that
holds the lowest-numbered CPU is left for the OS and the checker.

Prints shell assignments for .stack.env on stdout and a human-readable summary on stderr.

    python3 scripts/cpu_layout.py --mode auto < topology.txt
"""

import argparse
import sys
from collections import defaultdict


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("auto", "on", "off"), default="auto")
    args = parser.parse_args()

    cores = defaultdict(list)
    for line in sys.stdin:
        parts = line.split()
        if len(parts) == 3 and all(p.lstrip("-").isdigit() for p in parts):
            cpu, package, core = map(int, parts)
            cores[(package, core)].append(cpu)
    physical = sorted((sorted(cpus) for cpus in cores.values()), key=lambda cpus: cpus[0])
    logical = sum(len(c) for c in physical)
    say = lambda msg: print(msg, file=sys.stderr)
    say(f"CPU topology seen by containers: {logical} logical CPUs on {len(physical)} physical cores")

    def unpinned(reason):
        say(f"CPU pinning: OFF ({reason})")
        print("PIN_MODE=unpinned")
        print("COMPOSE_FILE=compose.yaml")

    if args.mode == "off":
        unpinned("requested with --pin off")
        return 0

    needed = 2  # API, PostgreSQL
    reserved, available = physical[:1], physical[1:]
    if len(available) < needed:
        reason = f"need {needed + 1} physical cores (1 for the OS and checker, 1 API, 1 PostgreSQL), found {len(physical)}"
        if args.mode == "on":
            say(f"error: CPU pinning requested but impossible: {reason}")
            return 1
        unpinned(reason + "; expect a lower on-time rate, see README.md, \"CPU placement and priority\"")
        return 0

    first_thread = lambda core: core[0]
    api = first_thread(available[0])
    postgres = first_thread(available[1])
    spare = [cpu for core in reserved + available[needed:] for cpu in core]
    say("CPU pinning: ON (one physical core each; the second hardware thread of each pinned core stays unused by the stack)")
    say(f"  API        -> CPU {api}")
    say(f"  PostgreSQL -> CPU {postgres}")
    say(f"  left for the OS and checker: CPUs {','.join(map(str, spare))}")
    print("PIN_MODE=pinned")
    print("COMPOSE_FILE=compose.yaml:compose.pinned.yaml")
    print(f"API_CPUSET={api}")
    print(f"POSTGRES_CPUSET={postgres}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
