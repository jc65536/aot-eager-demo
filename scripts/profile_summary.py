"""Summarizes async-profiler collapsed stacks: top self frames and the share of samples under key frames.

    python3 scripts/profile_summary.py profiles/<run>/prof-api-1.collapsed [--top 15]
"""

import argparse
from collections import Counter

# Each sample is attributed to the innermost frame (closest to the leaf) that matches one of these, so
# work done inside a filter or framework wrapper counts toward the component actually doing it.
BUCKETS = [
    ("JIT compiler", ("C2Compiler", "C1Compiler", "CompileBroker")),
    ("GC", ("G1", "SerialHeap", "GenCollect", "ParallelScavenge", "ZDriver", "GCTaskThread", "VM_GC")),
    ("Micrometer HTTP metrics", ("ServerHttpObservationFilter", "micrometer")),
    ("Jackson", ("com/fasterxml/jackson", "com.fasterxml.jackson")),
    ("JDBC / Postgres driver", ("org/postgresql", "org.postgresql", "com/zaxxer", "com.zaxxer")),
    ("App code", ("com/example/events", "com.example.events")),
    ("Spring MVC / servlet", ("springframework/web", "springframework.web", "jakarta/servlet", "jakarta.servlet")),
    ("Tomcat / network I/O", ("org/apache/tomcat", "org.apache.tomcat", "org/apache/coyote", "org.apache.coyote",
                              "sun/nio", "sun.nio", "epoll", "tcp_", "sock_")),
    # Carrier-thread scheduling, timed parks (DelayScheduler) and the clock reads they make.
    ("Virtual-thread scheduling / timers", ("ForkJoinPool", "ForkJoinWorkerThread", "DelayScheduler",
                                            "VirtualThread", "Continuation", "thaw", "freeze",
                                            "javaTimeNanos", "javaTimeMillis", "Unsafe.park")),
]


def _bucket(frames):
    for frame in reversed(frames):
        for name, needles in BUCKETS:
            if any(needle in frame for needle in needles):
                return name
    return "Other"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("collapsed")
    parser.add_argument("--top", type=int, default=15)
    args = parser.parse_args()

    total = 0
    self_frames = Counter()
    buckets = Counter()
    for line in open(args.collapsed):
        stack, _, count = line.rstrip("\n").rpartition(" ")
        if not stack:
            continue
        n = int(count)
        total += n
        frames = stack.split(";")
        self_frames[frames[-1]] += n
        buckets[_bucket(frames)] += n
    print(f"{args.collapsed}: {total} samples")
    print("  by area (innermost matching frame):")
    for name, n in buckets.most_common():
        print(f"    {100 * n / total:5.1f}%  {name}")
    print(f"  top {args.top} self frames:")
    for frame, n in self_frames.most_common(args.top):
        print(f"    {100 * n / total:5.1f}%  {frame[:110]}")


if __name__ == "__main__":
    main()
