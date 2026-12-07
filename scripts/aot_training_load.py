"""AOT training traffic: one load burst that exercises the request paths at least --min-calls times each.

HotSpot's optimizing compiler and the method profiles recorded for -XX:+AOTCompileEagerly need
roughly 10,000 invocations of a hot method, so this sends a fixed workload as fast as the app accepts
it, instead of following the checker's timed schedule (which skips requests when the sender falls
behind). There is no 35 ms acknowledgment deadline; each request waits for its response.

- POSTs: the checker's own payload generator (mixed sizes, four hot events, reordered retries).
- GETs: concurrent lookups alternating between hot events (cache hits plus merging new rows) and
  distinct events (cache misses).
- Over capacity: after the burst, a few seconds with 300 waiting connections plus 100 that give up
  after 35 ms and reconnect, so the paths the API only runs when it falls behind (more request
  processors than Tomcat caches, connection churn, abandoned requests, large batches) are trained
  too. Bounded so it can't run the API out of memory; see over_capacity().

Exits non-zero if fewer than --min-calls POSTs got 202 or fewer than --min-calls GETs got 200, so a
cache is never trained on too little traffic. Uses harness.py for payload generation.
"""

import argparse
from collections import Counter
from http.client import HTTPConnection, HTTPException
import itertools
import json
import os
import random
import sys
from pathlib import Path
import threading
import time
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

# harness.py lives at the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import harness  # noqa: E402

TIMEOUT = 5


def connect(url):
    endpoint = urlsplit(url)
    return HTTPConnection(endpoint.hostname, endpoint.port or 80, timeout=TIMEOUT), endpoint.path


def request(connection, method, path, body=None):
    """Returns the HTTP status, or the error type name; reconnects on the next call after an error."""
    try:
        headers = {"Content-Type": "application/json"} if body is not None else {}
        connection.request(method, path, body=body, headers=headers)
        with connection.getresponse() as response:
            response.read()
            return response.status
    except (HTTPException, OSError) as error:
        connection.close()
        return type(error).__name__


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-calls", type=int, default=10_000)
    parser.add_argument("--post-workers", type=int, default=64)
    parser.add_argument("--get-workers", type=int, default=16)
    parser.add_argument("--overload-seconds", type=float, default=4,
                        help="length of the over-capacity phase after the burst; 0 skips it")
    parser.add_argument("--overload-patient", type=int, default=300,
                        help="over-capacity connections that wait for every response (bounded in-flight)")
    parser.add_argument("--overload-impatient", type=int, default=100,
                        help="over-capacity connections that give up after --overload-timeout-ms and reconnect")
    parser.add_argument("--overload-timeout-ms", type=float, default=35)
    parser.add_argument("--overload-max-abandoned", type=int, default=2_000,
                        help="total requests the impatient connections may abandon, which bounds server memory")
    args = parser.parse_args()

    url = harness.backend_events_url(None, {**harness.read_env(), **os.environ})
    seed = random.randrange(2**32)
    # 10% headroom so a few errors still leave --min-calls accepted appends.
    buffer = _GeneratedLines()
    prefix = f"aot-training-{uuid4().hex[:8]}-"
    harness.generate(int(args.min_calls * 1.1), seed, output=buffer, id_prefix=prefix, hot_events=4)
    lines = buffer.lines
    hot_ids = sorted({json.loads(line)["eventId"] for line in lines if "-hot-" in line})
    sent_ids = []  # distinct (non-hot) events already accepted, for cache-miss lookups

    posts, gets = Counter(), Counter()
    lock = threading.Lock()
    work = iter(lines)
    posts_done = threading.Event()

    def post_worker():
        connection, path = connect(url)
        while True:
            with lock:
                line = next(work, None)
            if line is None:
                return
            status = request(connection, "POST", path, line.encode())
            with lock:
                posts[status] += 1
                if status == 202 and "-load-" in line:
                    sent_ids.append(json.loads(line)["eventId"])

    def get_worker(offset):
        connection, path = connect(url)
        for i in itertools.count(offset):
            with lock:
                # Keep looking up until both bursts are done; give up if lookups keep failing.
                if posts_done.is_set() and gets[200] >= args.min_calls:
                    return
                if sum(gets.values()) >= 3 * args.min_calls:
                    return
                event_id = hot_ids[i % len(hot_ids)] if i % 2 or not sent_ids else random.choice(sent_ids)
            status = request(connection, "GET", f"{path}?{urlencode({'eventId': event_id})}")
            with lock:
                gets[status] += 1

    started = time.monotonic()
    post_threads = [threading.Thread(target=post_worker) for _ in range(args.post_workers)]
    get_threads = [threading.Thread(target=get_worker, args=(i,)) for i in range(args.get_workers)]
    for thread in post_threads + get_threads:
        thread.start()
    for thread in post_threads:
        thread.join()
    posts_done.set()
    for thread in get_threads:
        thread.join()
    elapsed = time.monotonic() - started

    print(f"Training burst: {sum(posts.values())} POSTs {dict(posts)}, "
          f"{sum(gets.values())} GETs {dict(gets)} in {elapsed:.1f} s")
    if posts[202] < args.min_calls or gets[200] < args.min_calls:
        print(f"Not enough training traffic: need {args.min_calls} POSTs with 202 and GETs with 200.",
              file=sys.stderr)
        return 1

    if args.overload_seconds > 0 and not over_capacity(url, args, seed, prefix):
        return 1
    return 0


def over_capacity(url, args, seed, prefix):
    """Briefly drives the API past what it can serve, then checks it's still healthy.

    The burst above never has more than --post-workers + --get-workers requests in flight, so it
    never exercises what happens when the API falls behind: Tomcat needing more request processors
    than its cache holds (creating and registering new ones), many connections opened and closed,
    clients giving up mid-request, and large group-commit batches. Without training, those paths
    are first compiled during the checker's burst. This phase runs them, with two bounds so it can't
    exhaust the API's heap: patient connections wait for every response (at most
    --overload-patient in flight), and impatient connections, which close after
    --overload-timeout-ms like the checker's sender, may abandon at most --overload-max-abandoned
    requests in total.
    """
    buffer = _GeneratedLines()
    # Enough appends for the phase; each one is new (its own appendId), half on the hot events.
    harness.generate(20_000, seed + 1, output=buffer, id_prefix=prefix + "over-", hot_events=4)
    work = iter(buffer.lines)
    lock = threading.Lock()
    patient, impatient = Counter(), Counter()
    abandoned = [0]
    end = time.monotonic() + args.overload_seconds
    endpoint = urlsplit(url)

    def next_line():
        with lock:
            return next(work, None)

    def patient_worker():
        connection, path = connect(url)
        while time.monotonic() < end:
            line = next_line()
            if line is None:
                return
            status = request(connection, "POST", path, line.encode())
            with lock:
                patient[status] += 1

    def impatient_worker():
        timeout = args.overload_timeout_ms / 1000
        connection = HTTPConnection(endpoint.hostname, endpoint.port or 80, timeout=timeout)
        while time.monotonic() < end:
            with lock:
                if abandoned[0] >= args.overload_max_abandoned:
                    return
            line = next_line()
            if line is None:
                return
            status = request(connection, "POST", endpoint.path, line.encode())
            with lock:
                impatient[status] += 1
                if not isinstance(status, int):
                    abandoned[0] += 1  # timed out: connection closed with the request still on the server

    threads = ([threading.Thread(target=patient_worker) for _ in range(args.overload_patient)]
               + [threading.Thread(target=impatient_worker) for _ in range(args.overload_impatient)])
    started = time.monotonic()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    print(f"Over-capacity phase: {sum(patient.values())} patient POSTs {dict(patient)}, "
          f"{sum(impatient.values())} impatient POSTs {dict(impatient)} ({abandoned[0]} abandoned) "
          f"in {time.monotonic() - started:.1f} s")

    # The API must come through it: a crash would lose the training data written on exit.
    health = f"{endpoint.scheme}://{endpoint.netloc}/actuator/health"
    for _ in range(60):
        connection = HTTPConnection(endpoint.hostname, endpoint.port or 80, timeout=TIMEOUT)
        if request(connection, "GET", urlsplit(health).path) == 200:
            return True
        time.sleep(0.5)
    print("The API didn't come back healthy after the over-capacity phase.", file=sys.stderr)
    return False


class _GeneratedLines:
    """File-like sink for harness.generate."""

    def __init__(self):
        self.lines = []

    def write(self, text):
        if text.strip():
            self.lines.append(text.strip())


if __name__ == "__main__":
    sys.exit(main())
