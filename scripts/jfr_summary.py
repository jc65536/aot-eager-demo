"""Summarize JFR sidecar recordings (compose.jfr.yaml) of load-test runs, per load phase.

    python3 scripts/jfr_summary.py profiles/jit-study/<timestamp>        # every run in a study
    python3 scripts/jfr_summary.py profiles/jit-study/<timestamp>/full-1 # one run

A run directory holds the sidecar's output (recording.jfr, codelist-start.txt, codelist-stop.txt)
and check/ (scripts/check.sh output, including check/report/report.json). Runs are grouped by name
without the trailing "-<round>". Prints Markdown; also writes <run>/summary.json for each run.

Windows are relative to the start of the load schedule (startedAtUnix in the check report):
"before" is from JFR's start to the load, then the first second of the first burst, the rest of it,
the cooldown, the second burst, and the remainder of the schedule.

CPU comes from the sidecar's cpu.txt (each thread's schedstat CPU time every 100 ms), not from JFR:
jdk.ThreadCPULoad leaves out the JIT compiler threads and the VM thread. Thread IDs are named from
the jcmd Thread.print snapshots (threads-start.txt, threads-stop.txt). Shares are of the API's 1 CPU.
"""

import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import statistics
import subprocess
import sys

JDK_IMAGE = "eclipse-temurin:27-jdk"
EVENTS = "jdk.Compilation,jdk.Deoptimization,jdk.GarbageCollection,jdk.ClassLoad,jdk.SafepointBegin"
BIN = 0.1  # timeline resolution, seconds
TIMELINE = (-1.0, 13.0)  # seconds from the load start
TIERS = (1, 2, 3, 4)
TIER_NAMES = {0: "native", 1: "C1 (no profiling)", 2: "C1 (light profiling)", 3: "C1 (full profiling)", 4: "C2"}
LATENCY_BIN, LATENCY_BINS = 0.1, 350  # ack latency histogram: 0.1 ms bins, up to the 35 ms deadline
CPU_GROUPS = ("requests", "C2 compiler", "C1 compiler", "GC and VM thread", "Tomcat I/O", "DB writer", "JFR", "other")


def windows(phases):
    """(name, start, end) in seconds from the load start."""
    bounds, start = [], 0.0
    for phase in phases:
        bounds.append((start, start + phase["seconds"], phase["targetRequestsPerSecond"]))
        start += phase["seconds"]
    peak = max(rate for _, _, rate in bounds)
    bursts = [(lo, hi) for lo, hi, rate in bounds if rate == peak]
    (b1, b1end), (b2, b2end) = bursts[0], bursts[1]
    return [("before load", float("-inf"), 0.0),
            ("burst 1, first 1 s", b1, b1 + 1),
            ("burst 1, rest", b1 + 1, b1end),
            ("cooldown", b1end, b2),
            ("burst 2", b2, b2end),
            ("rest of load", b2end, start)]


def burst1_latency(submissions, lo, hi):
    """Ack latency of the requests scheduled in burst 1 (from lo to hi seconds after the load start).

    The checker gives up on a request at 35 ms, so latencies above that aren't known: those requests are
    counted by outcome instead. "late": the 202 arrived after the deadline; "timedOut": no response by
    the deadline; "skipped": the sender never sent it (its workers were all busy); "error": anything else.
    """
    hist, acked = [0] * LATENCY_BINS, []
    missed = Counter()
    for sub in submissions:
        if not lo <= sub["scheduledMs"] / 1000 < hi:
            continue
        if sub["status"] == 202:
            acked.append(sub["elapsedMs"])
            hist[min(int(sub["elapsedMs"] / LATENCY_BIN), LATENCY_BINS - 1)] += 1
        elif sub.get("skipped"):
            missed["skipped"] += 1
        elif sub.get("lateStatus") == 202:
            missed["late"] += 1
        elif sub.get("deadlineExceeded"):
            missed["timedOut"] += 1
        else:
            missed["error"] += 1
    total = len(acked) + sum(missed.values())
    acked.sort()
    def pct(q):
        # Over all requests: a percentile that falls among the misses is only known to be over 35 ms.
        k = int(q * total)
        return acked[k] if k < len(acked) else None
    return {"total": total, "binMs": LATENCY_BIN, "hist": hist, "missed": dict(missed),
            "percentiles": {f"p{round(q * 100, 1):g}": pct(q) for q in (0.5, 0.9, 0.99, 0.999)}}


def seconds(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def duration_ms(text):
    # ISO-8601 durations as printed by `jfr print --json`, e.g. "PT0.00005125S", "PT1.5S", "PT2M3S".
    text = text.removeprefix("PT")
    total, number = 0.0, ""
    for ch in text:
        if ch.isdigit() or ch in ".-":
            number += ch
        else:
            total += float(number) * {"H": 3600, "M": 60, "S": 1}[ch]
            number = ""
    return total * 1000


def cpu_group(thread):
    if thread.startswith("ForkJoinPool-1-worker"):
        return "requests"  # carrier threads of the virtual threads that serve requests
    if thread.startswith("C2 CompilerThread"):
        return "C2 compiler"
    if thread.startswith("C1 CompilerThread"):
        return "C1 compiler"
    if thread in ("VM Thread", "VM Periodic Task Thread") or "GC" in thread:
        return "GC and VM thread"  # Serial GC runs its collections in the VM thread
    if thread.startswith("http-nio-"):
        return "Tomcat I/O"
    if thread.startswith("ingest-writer") or thread.startswith("HikariPool"):
        return "DB writer"
    if thread.startswith("JFR ") or thread == "Attach Listener":
        return "JFR"
    return "other"


def thread_names(*paths):
    names = {}
    for path in paths:
        if not Path(path).exists():
            continue
        for line in Path(path).read_text().splitlines():
            if line.startswith('"') and " nid=" in line:
                names[int(line.split(" nid=", 1)[1].split()[0], 0)] = line[1:line.index('"', 1)]
    return names


def cpu_samples(path):
    """[(t0, t1, {tid: cpu seconds in (t0, t1]})] from the sidecar's cpu.txt."""
    intervals, prev_t, prev, cur_t, cur = [], None, {}, None, {}
    def close():
        if prev_t is not None and cur_t is not None:
            intervals.append((prev_t, cur_t, {tid: (ns - prev[tid]) / 1e9 for tid, ns in cur.items()
                                              if tid in prev and ns >= prev[tid]}))
    for line in Path(path).read_text().splitlines():
        if line.startswith("T "):
            close()
            if cur_t is not None:
                prev_t, prev = cur_t, cur
            cur_t, cur = float(line[2:]), {}
        elif line:
            tid, ns = line.split()
            cur[int(tid)] = int(ns)
    close()
    return intervals


def codelist(path):
    """Methods with code in use, by tier (state 0 = in use)."""
    counts = Counter()
    if not Path(path).exists():
        return counts
    for line in Path(path).read_text().splitlines():
        parts = line.split(" ", 3)
        if len(parts) == 4 and parts[1].isdigit() and parts[2] == "0":
            counts[int(parts[1])] += 1
    return counts


def start_tiers(path):
    """Highest tier with code in use at the snapshot, per method (Class::name, ignoring signatures)."""
    tiers = {}
    for line in Path(path).read_text().splitlines():
        parts = line.split(" ", 3)
        if len(parts) == 4 and parts[1].isdigit() and parts[2] == "0":
            cls, _, name = parts[3].split("(", 1)[0].rpartition(".")
            key = f"{cls}::{name}"
            tiers[key] = max(tiers.get(key, 0), int(parts[1]))
    return tiers


def jfr_events(recording):
    if not recording.exists():
        return []  # the JVM died before the sidecar could stop the recording
    out = subprocess.run(["docker", "run", "--rm", "-v", f"{recording.parent.resolve()}:/r", "--entrypoint", "jfr",
                          JDK_IMAGE, "print", "--json", "--events", EVENTS, f"/r/{recording.name}"],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)["recording"]["events"]


def summarize_run(run):
    report = json.loads((run / "check" / "report" / "report.json").read_text())
    load = report.get("checks", {}).get("mixedHealthy")
    if not load or "startedAtUnix" not in load:
        return {"run": run.name, "error": report.get("error", "no load results in the check report")}
    origin = load["startedAtUnix"]
    wins = windows(load["phases"])

    def window_of(t):
        rel = t - origin
        for name, lo, hi in wins:
            if lo <= rel < hi:
                return name
        return None

    stats = {name: {"compiles": Counter(), "compileMs": Counter(), "jfrCompiles": 0, "osr": 0,
                    "deopts": Counter(), "classLoads": 0, "gcCount": 0, "gcMs": 0.0, "gcMaxMs": 0.0,
                    "safepoints": 0, "cpu": Counter(), "seconds": 0.0,
                    "requests": 0, "onTime": 0, "c2Methods": Counter(), "c2FromTier": Counter()}
             for name, _, _ in wins}
    nbins = round((TIMELINE[1] - TIMELINE[0]) / BIN)
    timeline = {"requests": [0] * nbins, "onTime": [0] * nbins, "cpu": {g: [0.0] * nbins for g in CPU_GROUPS},
                "compileMs": [0.0] * nbins}
    def bin_of(t):
        i = int((t - origin - TIMELINE[0]) / BIN + 1e-6)  # epsilon: a request at exactly 0 s goes in bin 0
        return i if 0 <= i < nbins else None

    # Requests the sender skipped (all its workers busy, or it fell behind the schedule) have no
    # scheduledMs; place them at the previous request's time, in file order. They count as misses.
    last_ms = 0.0
    for sub in sorted(load["submissions"], key=lambda x: x["line"]):
        last_ms = sub.setdefault("scheduledMs", last_ms)
    for sub in load["submissions"]:
        t = origin + sub["scheduledMs"] / 1000
        name = window_of(t)
        if name:
            stats[name]["requests"] += 1
            stats[name]["onTime"] += sub["status"] == 202
        if (i := bin_of(t)) is not None:
            timeline["requests"][i] += 1
            timeline["onTime"][i] += sub["status"] == 202

    names = thread_names(run / "threads-start.txt", run / "threads-stop.txt")
    # Sampling intervals are only roughly 100 ms, so spread each one over the bins and windows it
    # overlaps, in proportion to the overlap.
    cuts = sorted({origin + TIMELINE[0] + k * BIN for k in range(nbins + 1)}
                  | {origin + edge for _, lo, hi in wins for edge in (lo, hi) if abs(edge) != float("inf")})
    for t0, t1, deltas in cpu_samples(run / "cpu.txt"):
        if t1 <= t0:
            continue
        edges = [t0] + [c for c in cuts if t0 < c < t1] + [t1]
        group_cpu = Counter()
        for tid, cpu in deltas.items():
            group_cpu[cpu_group(names.get(tid, "?"))] += cpu
        for a, b in zip(edges, edges[1:]):
            frac, mid = (b - a) / (t1 - t0), (a + b) / 2
            name, i = window_of(mid), bin_of(mid)
            for group, cpu in group_cpu.items():
                if name:
                    stats[name]["cpu"][group] += cpu * frac
                if i is not None:
                    timeline["cpu"][group][i] += cpu * frac
            if name:
                stats[name]["seconds"] += b - a

    tier_at_start = start_tiers(run / "codelist-start.txt")
    jfr_start = None
    for event in jfr_events(run / "recording.jfr"):
        v = event["values"]
        t = seconds(v["startTime"])
        jfr_start = t if jfr_start is None else min(jfr_start, t)
        name = window_of(t)
        if name is None:
            continue
        s = stats[name]
        kind = event["type"]
        if kind == "jdk.Compilation" and v["succeded"]:
            method = v["method"]["type"]["name"].replace("/", ".") + "::" + v["method"]["name"]
            if method.startswith("jdk.jfr."):
                s["jfrCompiles"] += 1
                continue
            s["compiles"][v["compileLevel"]] += 1
            s["compileMs"][v["compileLevel"]] += duration_ms(v["duration"])
            s["osr"] += v["isOsr"]
            if v["compileLevel"] == 4:
                s["c2Methods"][method] += duration_ms(v["duration"])
                s["c2FromTier"][str(tier_at_start.get(method, "none"))] += 1
            if (i := bin_of(t)) is not None:
                timeline["compileMs"][i] += duration_ms(v["duration"])
        elif kind == "jdk.Deoptimization":
            s["deopts"][v["reason"]] += 1
        elif kind == "jdk.ClassLoad":
            s["classLoads"] += 1
        elif kind == "jdk.GarbageCollection":
            pause = duration_ms(v["sumOfPauses"])
            s["gcCount"] += 1
            s["gcMs"] += pause
            s["gcMaxMs"] = max(s["gcMaxMs"], pause)
        elif kind == "jdk.SafepointBegin":
            s["safepoints"] += 1

    for s in stats.values():
        s["c2Methods"] = s["c2Methods"].most_common(15)
    config = (run / "config.txt").read_text() if (run / "config.txt").exists() else ""
    died = next((line for line in config.splitlines() if line.startswith("API died")), None)
    summary = {"run": run.name, "died": died, "hasRecording": (run / "recording.jfr").exists(), "onTime": round(100 * sum(x["status"] == 202 for x in load["submissions"])
                                                 / len(load["submissions"]), 3),
               "jfrStartBeforeLoad": round(origin - jfr_start, 1) if jfr_start else None,
               "codeAtStart": codelist(run / "codelist-start.txt"),
               "codeAtStop": codelist(run / "codelist-stop.txt"),
               "burst1Latency": burst1_latency(load["submissions"], wins[1][1], wins[2][2]),
               "windows": stats, "timeline": timeline}
    (run / "summary.json").write_text(json.dumps(summary, indent=1, default=dict) + "\n")
    return summary


def mean(values):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else float("nan")


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def report(groups):
    out = []
    names = list(groups)
    wins = [name for name in next(iter(groups.values()))[0]["windows"]]

    out.append("## On-time acks\n")
    rows = []
    for g in names:
        for r in groups[g]:
            w = r["windows"]
            pct = lambda n: f"{100 * w[n]['onTime'] / w[n]['requests']:.1f}%" if w[n]["requests"] else "-"
            note = "API died: " + r["died"].split(": ", 2)[-1] if r.get("died") else ""
            rows.append([r["run"], f"{r['onTime']:.2f}%"] + [pct(n) for n in wins[1:]] + [note])
    out.append(table(["Run", "Whole load"] + wins[1:] + ["Note"], rows))

    out.append("\n## Ack latency in burst 1, per run\n")
    out.append("Over all requests scheduled in burst 1. The checker gives up at 35 ms, so a percentile that falls "
               "among the misses shows as > 35. Missed: late (202 after 35 ms) / timed out (no response) / "
               "skipped (never sent) / error.\n\n")
    rows = []
    for g in names:
        for r in groups[g]:
            lat = r["burst1Latency"]
            m = lat["missed"]
            ms = lambda v: f"{v:.1f} ms" if v is not None else "> 35"
            rows.append([r["run"], lat["total"]] + [ms(v) for v in lat["percentiles"].values()]
                        + [" / ".join(str(m.get(k, 0)) for k in ("late", "timedOut", "skipped", "error"))])
    out.append(table(["Run", "Requests", "p50", "p90", "p99", "p99.9", "Missed (late / timed out / skipped / error)"],
                     rows))

    out.append("\n## Compiled methods in use when the load starts (and after the check), by tier\n")
    rows = []
    for g in names:
        start = {t: mean([r["codeAtStart"].get(t, 0) for r in groups[g]]) for t in range(5)}
        stop = {t: mean([r["codeAtStop"].get(t, 0) for r in groups[g] if r["hasRecording"]]) for t in range(5)}
        rows.append([g] + [f"{start[t]:.0f} → {stop[t]:.0f}" for t in TIERS])
    out.append(table(["Configuration"] + [f"Tier {t}: {TIER_NAMES[t]}" for t in TIERS], rows))

    rec = {g: [r for r in groups[g] if r["hasRecording"]] for g in names}
    out.append("\nThe tables below use JFR recordings, which are lost when the JVM dies; runs with a recording: "
               + ", ".join(f"{g} {len(rec[g])}/{len(groups[g])}" for g in names) + ".\n")
    out.append("\n## JIT compilations per window (mean per run), by tier\n")
    out.append("Excludes JFR's own methods. Cells: tier 1 / 2 / 3 / 4 (C2) compilations; total compile time.\n\n")
    rows = []
    for g in [g for g in names if rec[g]]:
        for n in wins:
            c = {t: mean([r["windows"][n]["compiles"].get(t, 0) for r in rec[g]]) for t in TIERS}
            ms = mean([sum(r["windows"][n]["compileMs"].values()) for r in rec[g]])
            deopt = mean([sum(r["windows"][n]["deopts"].values()) for r in rec[g]])
            cls = mean([r["windows"][n]["classLoads"] for r in rec[g]])
            rows.append([g, n, " / ".join(f"{c[t]:.0f}" for t in TIERS), f"{ms:.0f} ms", f"{deopt:.0f}", f"{cls:.0f}"])
    out.append(table(["Configuration", "Window", "Compilations (T1/T2/T3/T4)", "Compile time", "Deopts",
                      "Classes loaded"], rows))

    out.append("\n## CPU use per window (mean per run), as a share of the API's 1 CPU\n")
    rows = []
    for g in names:
        for n in wins[1:]:
            secs = mean([r["windows"][n]["seconds"] for r in groups[g]])
            cells = [f"{100 * mean([r['windows'][n]['cpu'].get(k, 0) for r in groups[g]]) / secs:.0f}%"
                     if secs else "-" for k in CPU_GROUPS]
            total = 100 * mean([sum(r["windows"][n]["cpu"].values()) for r in groups[g]]) / secs if secs else 0
            rows.append([g, n, f"{total:.0f}%"] + cells)
    out.append(table(["Configuration", "Window", "Total"] + list(CPU_GROUPS), rows))

    out.append("\n## The first 2 s of burst 1, per 100 ms (mean per run)\n")
    out.append("On time: share of requests scheduled in the bin that were acknowledged within 35 ms. CPU: share of "
               "the API's 1 CPU in the bin. Compile time: wall time of compilations that started in the bin.\n\n")
    first = round(-TIMELINE[0] / BIN) - 2
    rows = []
    for g in names:
        for i in range(first, first + 22):
            t = TIMELINE[0] + i * BIN
            req = sum(r["timeline"]["requests"][i] for r in groups[g])
            ok = sum(r["timeline"]["onTime"][i] for r in groups[g])
            cpu = {k: 100 * mean([r["timeline"]["cpu"][k][i] for r in groups[g]]) / BIN for k in CPU_GROUPS}
            rows.append([g, f"{t:+.1f} s", f"{100 * ok / req:.0f}%" if req else "-", f"{sum(cpu.values()):.0f}%",
                         f"{cpu['requests']:.0f}%", f"{cpu['C2 compiler']:.0f}%", f"{cpu['C1 compiler']:.0f}%",
                         f"{cpu['GC and VM thread']:.0f}%",
                         f"{mean([r['timeline']['compileMs'][i] for r in groups[g]]):.0f} ms"])
    out.append(table(["Configuration", "Bin start", "On time", "CPU total", "requests", "C2", "C1", "GC/VM",
                      "Compile time"], rows))

    out.append("\n## Garbage collection per window (mean per run)\n")
    rows = []
    for g in [g for g in names if rec[g]]:
        for n in wins[1:]:
            rows.append([g, n, f"{mean([r['windows'][n]['gcCount'] for r in rec[g]]):.1f}",
                         f"{mean([r['windows'][n]['gcMs'] for r in rec[g]]):.0f} ms",
                         f"{max(r['windows'][n]['gcMaxMs'] for r in rec[g]):.0f} ms"])
    out.append(table(["Configuration", "Window", "Collections", "Total pause", "Longest pause (any run)"], rows))

    out.append("\n## Deoptimization reasons during the bursts (all runs)\n")
    rows = []
    for g in [g for g in names if rec[g]]:
        reasons = Counter()
        for r in rec[g]:
            for n in wins[1:5]:
                reasons.update(r["windows"][n]["deopts"])
        rows.append([g, ", ".join(f"{k} {v}" for k, v in reasons.most_common(6)) or "none"])
    out.append(table(["Configuration", "Reasons (count)"], rows))

    out.append("\n## C2 compilations in burst 1, by the method's tier when the load started (mean per run)\n")
    out.append("\"none\": the method had no compiled code (interpreted only). Methods are matched by class and name, "
               "ignoring signatures.\n\n")
    rows = []
    for g in [g for g in names if rec[g]]:
        start = Counter()
        for r in rec[g]:
            for n in wins[1:3]:
                start.update(r["windows"][n]["c2FromTier"])
        k = len(rec[g])
        rows.append([g] + [f"{start.get(t, 0) / k:.0f}" for t in ("none", "1", "2", "3", "4")])
    out.append(table(["Configuration", "Interpreted", "Tier 1", "Tier 2", "Tier 3", "Tier 4 (recompiled)"], rows))

    out.append("\n## Methods with the most C2 compile time in the first second of burst 1 (all runs)\n")
    for g in [g for g in names if rec[g]]:
        total = Counter()
        for r in rec[g]:
            for method, ms in r["windows"][wins[1]]["c2Methods"]:
                total[method] += ms
        out.append(f"\n**{g}:** " + ("; ".join(f"`{m}` {ms:.0f} ms" for m, ms in total.most_common(8)) or "none") + "\n")
    return "\n".join(out)


def main():
    target = Path(sys.argv[1])
    runs = [target] if (target / "cpu.txt").exists() else sorted(
        p for p in target.iterdir() if (p / "cpu.txt").exists())
    groups, failed = defaultdict(list), []
    for run in runs:
        summary = summarize_run(run)
        if "error" in summary:
            failed.append(summary)
        else:
            groups[run.name.rsplit("-", 1)[0] if run.name[-1].isdigit() else run.name].append(summary)
    print(f"# JIT study: {target}\n")
    for f in failed:
        print(f"- {f['run']}: no load results ({f['error']})")
    if groups:
        print(report(groups))


if __name__ == "__main__":
    main()
