"""Entry point: run the load and correctness checks against the events API."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPException
import json
import os
import platform
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlencode
from uuid import uuid4

import harness


ROOT = Path(__file__).resolve().parent
REVIEW_REQUIRED = [
    "Confirm the API and database run with their resource limits (1 CPU / 1 GiB and 1 CPU / 2 GiB).",
    "Check whether the API started with its AOT cache and finished its startup warm-up.",
]


def configuration(env_path=None, environ=None):
    values = harness.read_env(env_path)
    values.update(os.environ if environ is None else environ)
    return harness.backend_events_url(env_path, values)


def wait_for_backend(url, wait=30):
    connect, path = harness.http_endpoint(url, 1)
    path += ("&" if "?" in path else "?") + urlencode({"eventId": f"readiness-{uuid4().hex}"})
    deadline = time.monotonic() + wait
    while True:
        try:
            with closing(connect()) as connection:
                connection.request("GET", path)
                with connection.getresponse() as response:
                    response.read()
                    if response.status == 404:
                        return
        except (OSError, HTTPException):
            pass
        if time.monotonic() >= deadline:
            raise ValueError("Backend not ready: start the API and check BACKEND_BASE_URL. "
                             "GET /events for an unknown ID must return 404.")
        time.sleep(0.1)


def isolated_fixture(directory, run_id):
    """Fresh IDs permit reruns without deleting any application data."""
    lines = []
    for line in (ROOT / "fixture.ndjson").read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            lines.append(line)  # Preserve the deliberately malformed request.
        else:
            event["eventId"] = f"{run_id}-{event['eventId']}"
            lines.append(json.dumps(event))
    path = directory / "fixture.ndjson"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def check(url, directory, seed=None):
    report = {"passed": False, "checks": {}}
    try:
        wait_for_backend(url)
        run_id = uuid4().hex
        fixture = isolated_fixture(directory, run_id)
        print("Running API and load checks…", flush=True)
        report = harness.test_suite(url, fixture=fixture, id_prefix=f"{run_id}-", seed=seed)
        report["passed"] = all(item["passed"] for item in report["checks"].values())
    except (OSError, HTTPException, ValueError, KeyError) as error:
        report["passed"] = False
        report["error"] = str(error)
    return report


def doctor():
    """Read-only setup checks. Never start or stop application services."""
    checks = {}
    checks["Python 3.10 or later"] = {"passed": sys.version_info >= (3, 10),
                                     "version": platform.python_version()}
    for name, command in (
        ("Docker daemon reachable", ["docker", "info", "--format", "{{.ServerVersion}}"]),
        ("Docker Compose available", ["docker", "compose", "version"]),
        ("Compose configuration valid", ["docker", "compose", "-f", str(ROOT / "compose.yaml"), "config", "--quiet"]),
    ):
        try:
            completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=10)
            checks[name] = {"passed": completed.returncode == 0}
            if completed.returncode:
                checks[name]["error"] = completed.stderr.strip() or f"Exited with {completed.returncode}"
        except (OSError, subprocess.TimeoutExpired) as error:
            checks[name] = {"passed": False, "error": str(error)}
    try:
        url = configuration()
        wait_for_backend(url, wait=0)
        checks["Configuration and API readiness"] = {"passed": True}
    except (OSError, ValueError) as error:
        checks["Configuration and API readiness"] = {"passed": False, "error": str(error)}
    return {"passed": all(item["passed"] for item in checks.values()), "checks": checks}


def main():
    parser = argparse.ArgumentParser(description="Run API and load checks.")
    parser.add_argument("--seed", type=int, help="reproduce load payloads from a report's top-level seed")
    parser.add_argument("--doctor", action="store_true", help="check local setup without submitting events")
    args = parser.parse_args()
    if args.doctor:
        report = doctor()
        harness.print_check_results(report, stream=sys.stdout)
        print("Setup checks do not verify resource limits.")
        return 0 if report["passed"] else 1
    try:
        url = configuration()
    except (OSError, ValueError) as error:
        parser.error(str(error))
    run_name = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8]
    directory = ROOT / "check-results" / run_name
    directory.mkdir(parents=True)
    report = check(url, directory, args.seed)
    report["reviewRequired"] = REVIEW_REQUIRED
    report["checkerEnvironment"] = {"python": platform.python_version(), "platform": platform.platform(),
                                    "logicalCpus": os.cpu_count()}
    (directory / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    harness.print_check_results(report, stream=sys.stdout)
    print(f"Results: {directory / 'report.json'}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
