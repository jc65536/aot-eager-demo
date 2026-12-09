"""Load and correctness checks for the events API: sender, lookup verification, and reporting."""

import json
import math
import os
import random
import re
import sys
from tempfile import TemporaryDirectory
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from itertools import islice
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from uuid import uuid4


DEFAULT_ACK_TIMEOUT = 0.035
LOAD_SUCCESS_PER_MILLE = 950

# The load test's profile: (requests per second, seconds) for each phase, sent in order. Edit this to
# change the load; see README "Load test profile". Phases at the highest rate are bursts, during which
# the checker also verifies that lookups keep working. The default fires the first burst at once, with
# no lead-in: given time to warm up gently, the JIT hides whether the AOT cache or the warm-up is
# missing. The bursts are short so the cold start isn't diluted by seconds of warm traffic; the second
# one shows whether the API fully recovers from the first.
LOAD_PROFILE = (
    (4000, 4),  # burst 1
    (100, 5),   # cooldown
    (4000, 4),  # burst 2
    (100, 5),   # reduce
    (1, 3),     # finish
)

FUNCTIONAL_HTTP_TIMEOUT = 5
DEFAULT_LOOKUP_DELAY = 1.0
DEFAULT_FIXTURE_STATUSES = (202, 202, 400, 202, 202)
TEST_RECOVERY_WAIT = 30
LOAD_RECOVERY_WAIT = 120
MAX_PAYLOAD_ITEMS = 256


CHECK_LABELS = {
    "fixture": "Example requests, validation, and retries",
    "mixedHealthy": "Mixed payloads and hot-event appends",
    "validation": "Input boundaries and exact event IDs",
    "concurrentIds": "Concurrent retries",
    "concurrentAppends": "Concurrent appends to one event",
}


def check_failure_details(result):
    if result.get("passed"):
        return []
    details = []
    if result.get("error"):
        details.append(result["error"])
    for failure in result.get("failures", [])[:5]:
        details.append(failure)
    if isinstance(result.get("lookupDuringLoad"), dict) and not result["lookupDuringLoad"]["passed"]:
        details.append("Lookup during ingestion failed; see lookupDuringLoad samples")
    if result.get("settlement", {}).get("passed") is False:
        details.append("Some append acknowledgments remain unresolved after retries; exact aggregate verification was not possible")
    deadline_ms = result.get("ackTimeoutMs", DEFAULT_ACK_TIMEOUT * 1000)
    failures = {"deadlineExceeded": f"requests exceeded the {deadline_ms:g} ms deadline",
                "skipped": "requests were not sent", "transportError": "connection errors"}
    for outcome, count in result.get("outcomes", {}).items():
        if count and outcome != "202":
            details.append(f"{count} {failures.get(outcome, 'responses with status ' + outcome)}")
    if result.get("statusesMatch") is False:
        actual = [item.get("status") for item in result.get("submissions", [])]
        details.append(f"Expected statuses {result.get('expectedStatuses', '202')}; received {actual}")
    if "outcomes" not in result:
        late = sum(bool(item.get("deadlineExceeded")) for item in result.get("submissions", []))
        if late:
            details.append(f"{late} requests exceeded the acknowledgment deadline")
    outcomes = result.get("stored", {}).get("outcomes", {})
    problems = [f"{count} {outcome}" for outcome, count in outcomes.items()
                if outcome != "matched" and count]
    if problems:
        details.append(f"API lookup: {', '.join(problems)}")
    if isinstance(result.get("fixture"), dict) and not result["fixture"].get("passed"):
        fixture = result["fixture"]
        if fixture.get("unknownIdStatus") != 404:
            details.append(f"Unknown event ID returned {fixture.get('unknownIdStatus')}; expected 404")
    return details or ["See this check in the JSON report for request-level details"]


def print_check_results(report, stream=None):
    stream = sys.stderr if stream is None else stream
    color = getattr(stream, "isatty", lambda: False)() and "NO_COLOR" not in os.environ
    checks = dict(report.get("checks", {}))
    if report.get("error"):
        checks["Checker setup or execution"] = {"passed": False, "error": report["error"]}
    if not checks:
        checks["Checker execution"] = {"passed": False, "error": "No test results were produced"}
    passed = 0
    for name, result in checks.items():
        success = bool(result.get("passed"))
        passed += int(success)
        status = "PASS" if success else "FAIL"
        if color:
            status = f"\033[{32 if success else 31}m{status}\033[0m"
        print(f"{status}  {CHECK_LABELS.get(name, name)}", file=stream)
        if "ackSla" in result:
            sla = result["ackSla"]
            print(f"      SLA: {sla['achievedSuccessPercent']:.5f}% on-time 202 "
                  f"(target {sla.get('comparison', '>=')} {sla['requiredSuccessPercent']:g}%); "
                  f"{sla['badRequests']}/{sla['scheduledRequests']} bad requests, "
                  f"{sla['allowedBadRequests']} allowed", file=stream)
        for detail in check_failure_details(result):
            print(f"      {detail}", file=stream)
    print(f"Checks: {passed} passed, {len(checks) - passed} failed", file=stream)
    for limitation in report.get("reviewRequired", []):
        print(f"REVIEW  {limitation}", file=stream)


def read_env(env_path=None):
    """Read configuration as data, without shell execution or variable expansion."""
    env_path = Path(__file__).with_name(".env") if env_path is None else Path(env_path)
    values = {}
    if env_path.exists():
        for number, line in enumerate(env_path.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            key, separator, value = line.partition("=")
            if not separator or not key.strip():
                raise ValueError(f"{env_path.name}:{number}: expected NAME=value")
            value = value.strip()
            if value.startswith(("'", '"')):
                quote = value[0]
                value, closing_quote, tail = value[1:].partition(quote)
                if not closing_quote or (tail.strip() and not tail.strip().startswith("#")):
                    raise ValueError(f"{env_path.name}:{number}: invalid quoted value")
            else:
                value = value.split(" #", 1)[0].rstrip()
            values[key.strip()] = value
    return values


def backend_events_url(env_path=None, environ=None):
    environ = os.environ if environ is None else environ
    base_url = environ.get("BACKEND_BASE_URL")
    if base_url is None:
        base_url = read_env(env_path).get("BACKEND_BASE_URL", "http://127.0.0.1:8080")
    base_url = base_url.strip()
    try:
        endpoint = urlsplit(base_url)
        valid = (endpoint.scheme in ("http", "https") and endpoint.hostname
                 and not endpoint.query and not endpoint.fragment
                 and not any(char.isspace() for char in base_url))
        endpoint.port  # Validate the optional port before starting any requests.
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("BACKEND_BASE_URL must be an HTTP or HTTPS base URL without a query or fragment")
    return base_url.rstrip("/") + "/events"


def valid_event(event, max_items=MAX_PAYLOAD_ITEMS):
    if not isinstance(event, dict):
        return False
    event_id = event.get("eventId")
    payload = event.get("payload")
    return (isinstance(event_id, str) and 1 <= len(event_id) <= 256 and "\0" not in event_id
            and isinstance(payload, list) and 1 <= len(payload)
            and (max_items is None or len(payload) <= max_items)
            and all(type(value) in (int, float) and -(2**31) <= value < 2**31
                    and value == int(value) for value in payload))


def valid_append(event):
    return (valid_event(event) and isinstance(event.get("appendId"), str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", event["appendId"]) is not None)


class ExpectedEvents(dict):
    """Aggregate lookup expectations plus the distinct appends behind them."""
    def __init__(self):
        super().__init__()
        self.appends = {}

    def add(self, event):
        key = (event["eventId"], event["appendId"])
        payload = sorted(event["payload"])
        if key in self.appends:
            if self.appends[key] != payload:
                raise ValueError("an append ID was reused with different readings")
            return
        self.appends[key] = payload
        self.setdefault(key[0], []).extend(payload)


def is_json(content_type):
    return content_type.partition(";")[0].strip().lower() == "application/json"


def reject_json_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


def generate(count, seed, payload_items=0, output=None, id_prefix="", hot_events=0):
    rng = random.Random(seed)
    for index in range(1, count + 1):
        size = payload_items or (4, 16, 64, 128, 256)[(index - 1) % 5]
        payload = [rng.randint(-10_000, 10_000) for _ in range(size - 1)]
        payload.append(payload[0] if payload else 0)
        rng.shuffle(payload)
        event_id = (f"{id_prefix}hot-{seed}-{(index // 2) % hot_events}"
                    if hot_events and index % 2 == 0 else f"{id_prefix}load-{seed}-{index}")
        append_id = f"sample-{index}"
        print(json.dumps({"eventId": event_id, "appendId": append_id, "payload": payload}), file=output)
        if index % 20 == 0:
            if index % 40 == 0:
                rng.shuffle(payload)
            print(json.dumps({"payload": payload, "eventId": event_id, "appendId": append_id}), file=output)


def send_profile(pool, submit, lines, workers, phases, on_profile_start=None):
    request_count = sum(rate * seconds for rate, seconds, *_ in phases)
    workload = list(islice(lines, request_count))
    if len(workload) < request_count:
        raise ValueError(f"traffic profile needs {request_count} input lines, found {len(workload)}")

    slots = threading.BoundedSemaphore(workers)
    pending = []
    events = iter(workload)
    origin = time.monotonic()
    if on_profile_start is not None:
        on_profile_start(origin)
    phase_start = origin
    for phase, spec in enumerate(phases, 1):
        rate, seconds = spec[:2]
        for index in range(rate * seconds):
            item = next(events)
            line_number = item[0]
            scheduled = phase_start + index / rate
            delay = scheduled - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            if time.monotonic() >= phase_start + seconds:
                pending.append((phase, {"line": line_number, "status": None,
                                        "skipped": "sender missed the phase window"}))
            elif slots.acquire(blocking=False):
                future = pool.submit(submit, item, origin, scheduled)
                future.add_done_callback(lambda _: slots.release())
                pending.append((phase, future))
            else:
                pending.append((phase, {"line": line_number, "status": None,
                                        "skipped": "all sender workers busy"}))
        phase_start += seconds

    # Finish timing every request before aggregating the profile. Walking newest
    # first waits for the still-active tail immediately; reporting thousands of
    # completed requests here can otherwise starve that tail of the Python GIL.
    for _, item in reversed(pending):
        if not isinstance(item, dict):
            item.result()

    for phase, item in pending:
        result = item if isinstance(item, dict) else item.result()
        yield {"phase": phase, **result}


def http_endpoint(url, timeout):
    endpoint = urlsplit(url)
    if endpoint.scheme not in ("http", "https") or not endpoint.hostname:
        raise ValueError("--url must be a full HTTP or HTTPS endpoint")
    connection_type = HTTPSConnection if endpoint.scheme == "https" else HTTPConnection
    path = endpoint.path or "/"
    if endpoint.query:
        path += "?" + endpoint.query
    return partial(connection_type, endpoint.hostname, endpoint.port, timeout=timeout), path


def print_record(result):
    print(json.dumps(result))


def prepare_submission(number, line):
    """Preserve the wire body, extracting reporting metadata before timed load."""
    event_id = None
    append_id = None
    try:
        event = json.loads(line)
        if isinstance(event, dict):
            event_id = event.get("eventId")
            append_id = event.get("appendId")
    except ValueError:
        pass  # Malformed fixture lines must still be sent unchanged.
    return number, line.encode("utf-8"), event_id, append_id


def timing_summary(values):
    ordered = sorted(values)
    if not ordered:
        return {"count": 0}
    return {"count": len(ordered), **{
        name: ordered[math.ceil(len(ordered) * fraction) - 1]
        for name, fraction in (("p50", .5), ("p95", .95), ("p99", .99), ("p99.9", .999), ("max", 1))}}


def acknowledgment_sla(outcomes, required_per_mille=LOAD_SUCCESS_PER_MILLE):
    """Count every scheduled submission, including errors and sender skips."""
    if not 0 < required_per_mille < 1000:
        raise ValueError("strict success threshold must be between 1 and 999 per mille")
    total = sum(outcomes.values())
    good = outcomes.get("202", 0)
    bad = total - good
    allowed = max(0, (total * (1000 - required_per_mille) - 1) // 1000)
    return {"requiredSuccessPercent": required_per_mille / 10,
            "comparison": ">",
            "achievedSuccessPercent": round(100 * good / total, 5) if total else 0,
            "scheduledRequests": total, "onTime202": good, "badRequests": bad,
            "allowedBadRequests": allowed, "remainingErrorBudget": allowed - bad,
            "passed": bool(total) and good * 1000 > total * required_per_mille}


def observed_acceptance(record):
    # A late 202 consumes the latency budget but still promises durable storage.
    return (record.get("status") == 202 or record.get("lateStatus") == 202
            or record.get("settlement", {}).get("status") == 202)


def send(input_path, url, workers, timeout, phases=(), record=print_record,
         ack_timeout=DEFAULT_ACK_TIMEOUT,
         capture_summary=None, on_profile_start=None, success_per_mille=None):
    request_timeout = min(timeout, ack_timeout)
    connect, path = http_endpoint(url, request_timeout)
    worker = threading.local()
    connections = []
    connection_lock = threading.Lock()

    def submit(item, origin=None, scheduled=None):
        line_number, body, event_id, append_id = item
        if not hasattr(worker, "connection"):
            worker.connection = connect()
            with connection_lock:
                connections.append(worker.connection)
        connection = worker.connection
        result = {"line": line_number, "eventId": event_id, "appendId": append_id, "status": None}
        started = time.monotonic()
        if origin is not None:
            result["startedMs"] = round((started - origin) * 1000, 2)
            result["scheduledMs"] = round((scheduled - origin) * 1000, 2)
            result["startDelayMs"] = round(max(0, started - scheduled) * 1000, 2)
        deadline_limits_socket = ack_timeout <= timeout
        try:
            if connection.sock is not None:
                connection.sock.settimeout(request_timeout)
            connection.request("POST", path, body=body,
                               headers={"Content-Type": "application/json"})
            written = time.monotonic() - started
            result["requestWrittenMs"] = round(written * 1000, 2)
            remaining = ack_timeout - written
            if remaining <= 0:
                raise TimeoutError("ingestion response deadline exceeded")
            deadline_limits_socket = remaining <= timeout
            if connection.sock is not None:
                connection.sock.settimeout(min(timeout, remaining))
            with connection.getresponse() as response:
                result["responseHeadersMs"] = round((time.monotonic() - started) * 1000, 2)
                response.read()
                result["status"] = response.status
        except (HTTPException, OSError) as error:
            connection.close()
            result["error"] = str(error)
            if isinstance(error, TimeoutError) and deadline_limits_socket:
                result["deadlineExceeded"] = True
        elapsed = time.monotonic() - started
        if elapsed > ack_timeout or result.get("deadlineExceeded"):
            if result["status"] is not None:
                result["lateStatus"] = result["status"]
            result["status"] = None
            result["deadlineExceeded"] = True
            connection.close()
        result["elapsedMs"] = round(elapsed * 1000, 2)
        return result

    started = time.monotonic()
    outcomes = Counter()
    phase_counts = [Counter() for _ in phases]
    accepted_ids = set()
    elapsed_samples = []
    start_delays = []
    skip_reasons = Counter()
    try:
        with input_path.open(encoding="utf-8") as input_file, ThreadPoolExecutor(max_workers=workers) as pool:
            lines = (prepare_submission(number, line.rstrip("\r\n"))
                     for number, line in enumerate(input_file, 1) if line.strip())
            results = (send_profile(pool, submit, lines, workers, phases, on_profile_start)
                       if phases else pool.map(submit, lines))
            for result in results:
                record(result)
                status = result["status"]
                if "skipped" in result:
                    outcome = "skipped"
                    skip_reasons[result["skipped"]] += 1
                elif result.get("deadlineExceeded"):
                    outcome = "deadlineExceeded"
                else:
                    outcome = str(status) if status is not None else "transportError"
                outcomes[outcome] += 1
                if "elapsedMs" in result:
                    elapsed_samples.append(result["elapsedMs"])
                if "startDelayMs" in result:
                    start_delays.append(result["startDelayMs"])
                if phases:
                    phase_counts[result["phase"] - 1][outcome] += 1
                if observed_acceptance(result) and isinstance(result.get("eventId"), str):
                    accepted_ids.add(result["eventId"])
    finally:
        for connection in connections:
            connection.close()


    summary = {"outcomes": dict(outcomes), "uniqueAcceptedIds": len(accepted_ids),
               "ackTimeoutMs": round(ack_timeout * 1000, 2),
               "requestElapsedMs": timing_summary(elapsed_samples),
               "senderStartDelayMs": timing_summary(start_delays),
               "skipsByReason": dict(skip_reasons),
               "elapsedSeconds": round(time.monotonic() - started, 3)}
    if phases:
        summary["phases"] = [
            {"targetRequestsPerSecond": spec[0], "seconds": spec[1],
             "outcomes": dict(counts)}
            for spec, counts in zip(phases, phase_counts)
        ]
    if success_per_mille is not None:
        summary["ackSla"] = acknowledgment_sla(outcomes, success_per_mille)
    if capture_summary is None:
        print(json.dumps(summary), file=sys.stderr)
    else:
        capture_summary.update(summary)
    return (summary["ackSla"]["passed"] if success_per_mille is not None
            else all(status == "202" for status in outcomes) and bool(outcomes))


def accepted_events(input_path, records):
    accepted = {record["line"]: record["eventId"] for record in records
                if observed_acceptance(record)}
    if not accepted:
        raise ValueError("the sender log contains no successful submissions")
    expected = ExpectedEvents()
    with input_path.open(encoding="utf-8") as input_file:
        for number, line in enumerate(input_file, 1):
            if number not in accepted:
                continue
            event = json.loads(line, parse_constant=reject_json_constant)
            if not valid_append(event) or event["eventId"] != accepted.pop(number):
                raise ValueError(f"invalid accepted append or mismatched sender log on line {number}")
            expected.add(event)
    if accepted:
        raise ValueError("sender log refers to lines missing from the input")
    for payload in expected.values():
        payload.sort()
    return expected


def verify_endpoint(url, timeout, expected, wait=0):
    connect, path = http_endpoint(url, timeout)
    prefix = path + ("&" if "?" in path else "?")
    counts = Counter()
    examples = []
    connection = connect()
    deadline = time.monotonic() + wait if wait else None

    def limit_timeout(sock=None):
        if deadline is None:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("verification window elapsed")
        # HTTPConnection uses its timeout when opening or reopening a socket;
        # an existing keep-alive socket must be updated separately.
        connection.timeout = min(timeout, remaining)
        sock = sock if sock is not None else getattr(connection, "sock", None)
        if sock is not None:
            sock.settimeout(connection.timeout)

    def lookup(event_id, payload):
        try:
            limit_timeout()
            connection.request("GET", prefix + urlencode({"eventId": event_id}))
            response_socket = getattr(connection, "sock", None)
            limit_timeout(response_socket)
            with connection.getresponse() as response:
                status = response.status
                content_type = response.getheader("Content-Type", "")
                limit_timeout(response_socket)
                body = response.read()
        except (HTTPException, OSError):
            connection.close()
            if deadline is not None and time.monotonic() >= deadline:
                return "verificationTimeout"
            return "transportError"
        if deadline is not None and time.monotonic() >= deadline:
            return "verificationTimeout"
        if status == 404:
            return "missing"
        if status != 200:
            return f"http{status}"
        if not is_json(content_type):
            return "wrongContentType"
        try:
            event = json.loads(body, parse_constant=reject_json_constant)
        except ValueError:
            return "mismatch"
        if not valid_event(event, max_items=None) or event["eventId"] != event_id:
            return "mismatch"
        if event["payload"] != payload:
            actual, wanted = Counter(event["payload"]), Counter(payload)
            return "incomplete" if actual < wanted else "mismatch"
        return "matched"

    try:
        for event_id, payload in expected.items():
            result = lookup(event_id, payload)
            while result in ("missing", "incomplete", "transportError", "http502", "http503", "http504") and deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(0.1, remaining))
                if time.monotonic() >= deadline:
                    break
                result = lookup(event_id, payload)
            counts[result] += 1
            if result != "matched" and len(examples) < 10:
                examples.append({"eventId": event_id, "result": result})
    finally:
        connection.close()
    return {"outcomes": dict(counts), "examples": examples}


def verify_events(expected, url, timeout, wait=0, lookup_delay=DEFAULT_LOOKUP_DELAY):
    """Check every expected event's accumulated, sorted result through the API's GET /events."""
    for payload in expected.values():
        payload.sort()
    time.sleep(lookup_delay)
    return {"stored": verify_endpoint(url, timeout, expected, wait=wait)}


def fixture_checks(url, timeout):
    connect, path = http_endpoint(url, timeout)
    unknown = f"unknown-{uuid4().hex}"
    query = "&" if "?" in path else "?"
    with closing(connect()) as connection:
        connection.request("GET", path + query + urlencode({"eventId": unknown}))
        with connection.getresponse() as response:
            unknown_status = response.status
            response.read()
    return {"passed": unknown_status == 404, "unknownIdStatus": unknown_status}


def run_report(input_path, url, timeout, recovery_wait, expected_statuses,
               default_fixture=False, ack_timeout=DEFAULT_ACK_TIMEOUT,
               lookup_delay=DEFAULT_LOOKUP_DELAY, capture_summary=None):
    records = []
    # Space out the shipped fixture so a request cannot rely on another arrival
    # before its acknowledgment deadline.
    phases = ((1, len(DEFAULT_FIXTURE_STATUSES)),) if default_fixture else ()
    send(input_path, url, 1, timeout, phases, record=records.append, ack_timeout=ack_timeout,
         capture_summary=capture_summary)
    statuses = [record["status"] for record in records]
    statuses_match = (statuses == expected_statuses if expected_statuses is not None
                      else all(status == 202 for status in statuses))
    summary = {"submissions": records, "statusesMatch": statuses_match}
    if expected_statuses is not None:
        summary["expectedStatuses"] = expected_statuses
    if expected_statuses and statuses_match and not any(status == 202 for status in statuses):
        return {"passed": True, "acceptedIds": 0, **summary}
    try:
        expected = accepted_events(input_path, records)
    except (ValueError, KeyError, TypeError) as error:
        summary["error"] = str(error)
        passed = False
    else:
        checks = verify_events(expected, url, timeout, recovery_wait, lookup_delay)
        summary.update(acceptedIds=len(expected), **checks)
        passed = statuses_match and all(
            result["outcomes"].get("matched", 0) == len(expected) for result in checks.values())
        if default_fixture and passed:
            try:
                summary["fixture"] = fixture_checks(url, timeout)
            except (HTTPException, OSError, ValueError, TypeError, AttributeError) as error:
                summary["fixture"] = {"passed": False, "error": str(error)}
            passed = summary["fixture"]["passed"]
    return {"passed": passed, **summary}


def contract_request(url, method="POST", event=None, query=None, barrier=None,
                     ack_timeout=FUNCTIONAL_HTTP_TIMEOUT):
    """One measured request; a barrier releases concurrent callers before I/O."""
    budget = ack_timeout if method == "POST" else 5
    connect, path = http_endpoint(url, budget)
    if query is not None:
        path += ("&" if "?" in path else "?") + query
    body = json.dumps(event).encode("utf-8") if method == "POST" else None
    result = {"status": None}
    with closing(connect()) as connection:
        if barrier is not None:
            try:
                barrier.wait(timeout=10)
            except threading.BrokenBarrierError:
                return {"status": None, "error": "Concurrent sender could not release all requests", "elapsedMs": 0}
        started = time.monotonic()
        try:
            connection.request(method, path, body=body, headers={"Content-Type": "application/json"})
            written = time.monotonic() - started
            result["requestWrittenMs"] = round(written * 1000, 2)
            remaining = budget - written
            if remaining <= 0:
                raise TimeoutError("request deadline exceeded")
            if connection.sock is not None:
                connection.sock.settimeout(remaining)
            with connection.getresponse() as response:
                result["responseHeadersMs"] = round((time.monotonic() - started) * 1000, 2)
                response.read()
                result["status"] = response.status
        except (OSError, HTTPException) as error:
            result["error"] = str(error)
            if isinstance(error, TimeoutError):
                result["deadlineExceeded"] = True
        elapsed = time.monotonic() - started
    result["elapsedMs"] = round(elapsed * 1000, 2)
    if elapsed > budget or result.get("deadlineExceeded"):
        result.update(lateStatus=result["status"], status=None, deadlineExceeded=True)
    return result


def validation_report(url, recovery_wait=TEST_RECOVERY_WAIT):
    prefix = f"validation-{uuid4().hex}-"
    base = {"eventId": prefix + "numbers", "payload": [2.0, -2147483648, 2147483647, 2]}
    long_id = prefix + "😀" * (256 - len(prefix))
    # A one-code-point ID cannot carry a run prefix. Use a large private-use range
    # and check that it is unused, so repeated checks retain the lower-bound case.
    outcomes = Counter()
    for _ in range(20):
        short_id = chr(random.SystemRandom().randrange(0xF0000, 0xFFFFE))
        unused = contract_request(url, "GET", query=urlencode({"eventId": short_id}))
        if unused["status"] == 404:
            break
        outcomes[unused["status"] or unused.get("error", "no response")] += 1
    else:
        raise ValueError(f"Could not find an unused one-code-point ID after 20 lookups: {dict(outcomes)}")
    cases = [("integer-valued decimals and integer bounds", base, 202),
             ("reordered retry ignores additional properties", {**base, "payload": list(reversed(base["payload"])), "extra": {"ignored": True}}, 202),
             ("one-code-point ID and one reading", {"eventId": short_id, "payload": [0]}, 202),
             ("256 Unicode code points", {"eventId": long_id, "payload": [3, 1]}, 202),
             ("maximum payload length", {"eventId": prefix + "maximum", "payload": list(range(MAX_PAYLOAD_ITEMS, 0, -1))}, 202)]
    for index, suffix in enumerate(("Case", "case", "é", "e\u0301", "space + / ? & = # %")):
        cases.append(("exact ID " + suffix, {"eventId": prefix + suffix, "payload": [index, -index]}, 202))
    invalid = [("null body", None), ("array body", []), ("string body", "event"),
               ("missing ID", {"payload": [1]}), ("missing payload", {"eventId": prefix + "missing"})]
    for name, value in (("empty ID", ""), ("null ID", None), ("numeric ID", 7),
                        ("NUL in ID", prefix + "\0"), ("257-code-point ID", long_id + "x")):
        invalid.append((name, {"eventId": value, "payload": [1]}))
    for name, value in (("empty payload", []), ("null payload", None), ("non-array payload", 1),
                        ("boolean reading", [True]), ("fractional reading", [1.5]),
                        ("upper overflow", [2147483648]), ("lower overflow", [-2147483649]),
                        ("string reading", ["2"]), ("null reading", [None]),
                        ("nested reading", [[1]]), ("oversized payload", [0] * (MAX_PAYLOAD_ITEMS + 1))):
        invalid.append((name, {"eventId": prefix + name, "payload": value}))
    cases.extend((name, event, 400) for name, event in invalid)
    for _, event, _ in cases:
        if isinstance(event, dict):
            event.setdefault("appendId", "initial")
    for name, append_id in (("empty append ID", ""), ("null append ID", None),
                            ("invalid append ID", "a b"), ("oversized append ID", "a" * 65)):
        cases.append((name, {**base, "appendId": append_id}, 400))
    cases.append(("missing append ID", {"eventId": prefix + "missing-append", "payload": [1]}, 400))
    report = {"passed": False, "submissions": [], "failures": []}
    expected = ExpectedEvents()
    for name, event, status in cases:
        result = contract_request(url, event=event)
        report["submissions"].append({"case": name, "expectedStatus": status, **result})
        if result["status"] != status:
            report["failures"].append(f"{name}: expected {status}, received {result['status']}")
        if status == 202:
            expected.add(event)
    for name, query, status in (("missing lookup ID", "", 400), ("empty lookup ID", "eventId=", 400),
                                ("repeated lookup ID", urlencode([("eventId", base["eventId"])] * 2), 400),
                                ("unknown lookup ID", urlencode({"eventId": prefix + "unknown"}), 404)):
        result = contract_request(url, "GET", query=query)
        report["submissions"].append({"case": name, "expectedStatus": status, **result})
        if result["status"] != status:
            report["failures"].append(f"{name}: expected {status}, received {result['status']}")
    # Verify all intended valid events, not just successful responses: a faulty
    # status must not hide a replaced value or an incomplete boundary case.
    report.update(verify_events(expected, url, 5, recovery_wait))
    report["passed"] = not report["failures"] and all(
        report[key]["outcomes"].get("matched", 0) == len(expected) for key in ("stored",))
    return report


def concurrent_id_report(url, rounds=4, recovery_wait=TEST_RECOVERY_WAIT):
    report = {"passed": True, "rounds": [], "failures": []}
    for round_number in range(rounds):
        event_id = f"retry-{uuid4().hex}"
        payloads = [[3, -1, 3], [3, 3, -1]] * 6
        expected = {event_id: [-1, 3, 3]}
        gate = threading.Barrier(len(payloads))
        with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
            futures = [pool.submit(contract_request, url, event={"eventId": event_id, "appendId": "initial", "payload": values},
                                   barrier=gate) for values in payloads]
            responses = [future.result() for future in futures]
        item = {"eventId": event_id, "submissions": [
            {"payload": values, **response} for values, response in zip(payloads, responses)]}
        item.update(verify_events(expected, url, 5, recovery_wait))
        # Repeat after completion: retries must preserve the same logical result.
        again = [contract_request(url, event={"eventId": event_id, "appendId": "initial", "payload": values})
                 for values in payloads[:2]]
        item["retriesAfterCompletion"] = again
        item["afterRetries"] = verify_events(expected, url, 5, recovery_wait)
        item["passed"] = all(r["status"] == 202 for r in responses + again) and all(
            item[key]["outcomes"].get("matched", 0) == 1 for key in ("stored",)) and all(
            v["outcomes"].get("matched", 0) == 1 for v in item["afterRetries"].values())
        if not item["passed"]:
            report["failures"].append(f"Retry round {round_number + 1}: acknowledgment or stored result failed")
        report["rounds"].append(item)
        report["passed"] &= item["passed"]
    return report


def concurrent_append_report(url, recovery_wait=TEST_RECOVERY_WAIT):
    event_id = f"appends-{uuid4().hex}"
    events = [{"eventId": event_id, "appendId": f"part-{i}",
               "payload": [i, -i, i, 0] * 8} for i in range(12)]
    submissions = events + [{**event, "payload": list(reversed(event["payload"]))} for event in events]
    gate = threading.Barrier(len(submissions))
    with ThreadPoolExecutor(max_workers=len(submissions)) as pool:
        replies = list(pool.map(lambda event: contract_request(url, event=event, barrier=gate), submissions))
    expected = ExpectedEvents()
    for event in events:
        expected.add(event)
    verified = verify_events(expected, url, 5, recovery_wait)
    # A new append after the first result is ready must extend, not replace it.
    extra = {"eventId": event_id, "appendId": "after-ready", "payload": [5, -5, 5]}
    later = contract_request(url, event=extra)
    expected.add(extra)
    after = verify_events(expected, url, 5, recovery_wait)
    return {"passed": all(item["status"] == 202 for item in replies + [later])
            and all(v["outcomes"].get("matched") == 1 for v in [*verified.values(), *after.values()]),
            "submissions": replies + [later], **verified, "afterAppend": after}


def send_with_readback(input_path, url, phases, submissions, summary, expected):
    """Poll an already-ready event during ingestion, including the bursts (the highest-rate phases)."""
    stop = threading.Event()
    samples = []
    origin = time.monotonic()

    def profile_started(started):
        nonlocal origin
        origin = started
        # Wall-clock start of the schedule, to line it up with the API's own logs.
        summary["startedAtUnix"] = round(time.time() - (time.monotonic() - started), 3)

    def read_loop():
        while not stop.wait(0.25):
            started = time.monotonic()
            result = verify_endpoint(url, 5, expected)
            samples.append({"startedMonotonic": started,
                            "finishedMonotonic": time.monotonic(), **result})

    with ThreadPoolExecutor(max_workers=1) as pool:
        reader = pool.submit(read_loop)
        try:
            on_time = send(input_path, url, 256, 5, phases, submissions.append,
                           capture_summary=summary,
                           on_profile_start=profile_started, success_per_mille=LOAD_SUCCESS_PER_MILLE)
        finally:
            stop.set()
        reader.result()  # Propagate worker failures; never silently lose the probe.
    for sample in samples:
        sample["startedSeconds"] = round(sample.pop("startedMonotonic") - origin, 3)
        sample["finishedSeconds"] = round(sample.pop("finishedMonotonic") - origin, 3)
    peak = max(spec[0] for spec in phases)
    bursts, start = [], 0
    for spec in phases:
        if spec[0] == peak:
            bursts.append((start, start + spec[1]))
        start += spec[1]
    burst_samples = [s for s in samples if any(lo <= s["startedSeconds"] < hi for lo, hi in bursts)]
    lookup_passed = bool(burst_samples) and all(
        sample["outcomes"] == {"matched": len(expected)} for sample in samples)
    summary["lookupDuringLoad"] = {"passed": lookup_passed, "samples": samples,
                                   "burstSamples": len(burst_samples)}
    return on_time and lookup_passed


def settle_appends(input_path, url, submissions, wait=TEST_RECOVERY_WAIT):
    """Resolve ambiguous accepts by retrying the same append after measurement."""
    unresolved = {item["line"]: item for item in submissions if not observed_acceptance(item)}
    if not unresolved:
        return {"passed": True, "retried": 0, "acknowledged": 0}
    events = []
    with input_path.open(encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            if number in unresolved:
                events.append((unresolved[number], json.loads(line)))
    deadline = time.monotonic() + wait

    def retry(pair):
        item, event = pair
        item["eventId"] = event["eventId"]
        item["appendId"] = event["appendId"]
        result = {"status": None, "error": "settlement window elapsed"}
        attempts = 0
        while (remaining := deadline - time.monotonic()) > 0:
            attempts += 1
            result = contract_request(url, event=event, ack_timeout=min(FUNCTIONAL_HTTP_TIMEOUT, remaining))
            if result["status"] == 202:
                break
            time.sleep(max(0, min(0.05, deadline - time.monotonic())))
        item["settlementAttempts"] = attempts
        # Preserve original measured outcomes and timings.
        item["settlement"] = result
        return result["status"] == 202

    with ThreadPoolExecutor(max_workers=16) as pool:
        accepted = sum(pool.map(retry, events))
    return {"passed": accepted == len(unresolved), "retried": len(unresolved),
            "acknowledged": accepted}


def test_suite(url, fixture=None, id_prefix="", seed=None):
    timeout = 5
    seed = random.SystemRandom().randrange(2**32) if seed is None else seed
    rng = random.Random(seed)
    fixture = Path(__file__).with_name("fixture.ndjson") if fixture is None else Path(fixture)
    checks = {}
    checks["fixture"] = run_report(fixture, url, timeout, TEST_RECOVERY_WAIT,
                                   list(DEFAULT_FIXTURE_STATUSES), default_fixture=True, capture_summary={},
                                   ack_timeout=FUNCTIONAL_HTTP_TIMEOUT)

    # An event whose result is complete before the load starts; the load test keeps reading it back.
    probe = {"eventId": f"{id_prefix}probe-{uuid4().hex}", "appendId": "initial", "payload": [7, -3, 7, 0]}
    if contract_request(url, event=probe)["status"] != 202:
        raise ValueError("the read-back probe event was not accepted")
    read_probe = {probe["eventId"]: sorted(probe["payload"])}
    if verify_events(read_probe, url, timeout, TEST_RECOVERY_WAIT)["stored"]["outcomes"].get("matched") != 1:
        raise ValueError("the read-back probe event could not be looked up")

    with TemporaryDirectory() as directory:
        input_path = Path(directory) / "events.ndjson"
        for name, phases, readings in (("mixedHealthy", LOAD_PROFILE, 0),):
            profile_seed = rng.randrange(2**32)
            count = sum(rate * seconds for rate, seconds, *_ in phases)
            with input_path.open("w", encoding="utf-8") as output:
                generate(count, profile_seed, readings, output=output, id_prefix=id_prefix, hot_events=4)
            submissions = []
            summary = {"seed": profile_seed}
            on_time = send_with_readback(input_path, url, phases, submissions, summary, read_probe)
            summary["passed"] = False
            summary["submissions"] = submissions
            checks[name] = summary
            summary["settlement"] = settle_appends(input_path, url, submissions, wait=LOAD_RECOVERY_WAIT)
            summary["failedSubmissions"] = [
                submission for submission in submissions if submission["status"] != 202
            ][:10]
            if summary["settlement"]["passed"]:
                expected = accepted_events(input_path, submissions)
                summary.update(expectedEvents=len(expected), expectedAppends=len(expected.appends))
                verified = verify_events(expected, url, timeout, LOAD_RECOVERY_WAIT)
                summary.update(verified)
                summary["passed"] = on_time and summary["settlement"]["passed"] and all(
                    result["outcomes"].get("matched") == len(expected) for result in verified.values())

    # The checks after the load can fail outright, e.g. if the API died under it; record that per check
    # instead of discarding the load results.
    for name, run_check in (("validation", validation_report), ("concurrentIds", concurrent_id_report),
                            ("concurrentAppends", concurrent_append_report)):
        try:
            checks[name] = run_check(url)
        except (OSError, HTTPException, ValueError, KeyError) as error:
            checks[name] = {"passed": False, "error": str(error)}
    return {"passed": all(check["passed"] for check in checks.values()), "seed": seed, "checks": checks}


if __name__ == "__main__":
    print("Run python3 check.py (or make check) for the complete check suite.", file=sys.stderr)
    sys.exit(2)
