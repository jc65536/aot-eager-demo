"""Load for profiling runs: the checker's load-test schedule, with a configurable burst rate.

Sends the checker's own generated traffic (harness.generate/send) on its five-phase schedule and
prints the share of acknowledgments within 35 ms.
"""

import argparse
import os
import random
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

# harness.py lives at the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import harness  # noqa: E402


def summary(records, label):
    on_time = sum(1 for r in records if r.get("status") == 202 and r.get("elapsedMs", 1e9) <= 35)
    elapsed = sorted(r["elapsedMs"] for r in records if "elapsedMs" in r) or [0]
    q = lambda p: elapsed[min(len(elapsed) - 1, int(p * len(elapsed)))]
    print(f"{label}: {len(records)} submissions, {100 * on_time / max(1, len(records)):.1f}% 202 within 35 ms, "
          f"p50 {q(.5)} ms, p95 {q(.95)} ms, p99 {q(.99)} ms")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--burst", type=int, default=2000, help="requests/second in the 10 s burst phase")
    args = parser.parse_args()

    url = harness.backend_events_url(None, {**harness.read_env(), **os.environ})
    phases = ((1, 3), (100, 5), (args.burst, 10), (100, 5), (1, 3))
    count = sum(rate * seconds for rate, seconds in phases)
    path = Path(tempfile.mkdtemp()) / "load.ndjson"
    with path.open("w") as output:
        harness.generate(count, random.randrange(2**32), 0, output=output,
                         id_prefix=f"profile-{uuid4().hex[:8]}-", hot_events=4)
    records = []
    harness.send(path, url, 256, 5, phases, records.append)
    summary(records, "all phases")
    summary([r for r in records if 8000 <= r.get("scheduledMs", 0) < 18000], f"burst ({args.burst}/s)")


if __name__ == "__main__":
    main()
