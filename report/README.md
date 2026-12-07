# Eager compilation on a constrained service: design and performance report

This report covers the Java API in this repository: how it's structured, how performance was measured, and each design change from the first implementation to the version that meets the load target. Every number comes from a measured run on the development machine (8-core / 16-thread laptop CPU, Docker, PostgreSQL 17, Java 25).

> **About the measurements.** They were taken on an earlier version of this stack. That version also ran four CPU-bound background containers, each limited to 1 CPU, on their own cores. Those containers aren't part of this repository. The API, the database and the load test are the same. Where the background load matters, mainly for CPU pinning, the tables say so.

## Result

| | First implementation | Final build |
|---|---|---|
| Load test | aborted: the API ran out of heap in the 2,000 req/s burst | **passes** |
| Load test: `202` within 35 ms | — (crashed) | **99.92%** (17 of 21,006 bad, 1,050 allowed) |
| Repeated runs | — | **5 of 5 pass**, 98.70–99.96% on time ([details](#repeated-checks)) |
| Load test latency p50 / p95 / p99 | — | **5.7 / 13.0 / 20.1 ms** |
| API CPU throttling during the burst | throttled in 39% of 100 ms periods (with background load) | **0 ms** |
| API memory during the check | grew to the 1 GiB limit, then crashed | **flat at 405–429 MiB** |
| First burst after a restart | 0.2% on time (cold JIT) | **98.2%** (AOT cache + warm-up) |

Eager compilation fixed the cold start: an AOT cache trained on realistic and overload traffic, plus a startup warm-up. The decisive change under load was giving the API its own physical core. The same build without CPU pinning gets **17.2%** on time.

---

## 1. System design

### Components

```mermaid
flowchart LR
    subgraph SIM["Checker (make check)"]
        SENS["Sensors<br/>POST /events<br/>up to 2,000 req/s, gives up at 35 ms"]
        DASH["Dashboard<br/>GET /events?eventId="]
    end

    subgraph API["API container (1 CPU, 1 GiB, pinned to core 1)"]
        T["Tomcat NIO<br/>virtual threads"]
        S["EventsServlet<br/>validate + sort"]
        B["IngestBatcher<br/>one writer thread,<br/>group commit"]
        L["Lookup cache<br/>(Caffeine, seq watermark)"]
        T --> S --> B
        S --> L
    end

    subgraph DB["PostgreSQL (1 CPU, 2 GiB, pinned to core 2)"]
        TBL[("appends<br/>one row per append")]
    end

    SENS -->|POST /events| T
    DASH -->|GET /events| T
    B -->|"INSERT … ON CONFLICT DO NOTHING<br/>(one transaction per batch)"| TBL
    L -->|"SELECT rows with seq > cached"| TBL
```

| Component | Responsibility | Key design points |
|---|---|---|
| **API** (one instance) | `POST /events` (validate, store durably, `202`), `GET /events` (sorted accumulated result) | Plain servlet on Tomcat with virtual threads. A single writer thread batches appends into one `INSERT` per transaction, and `202` is sent only after `COMMIT`. Lookups keep a per-event cache and read only rows newer than the cache. Trained AOT cache plus startup warm-up. |
| **PostgreSQL** (one instance) | Permanent storage of every append | One row per append, keyed by `(event_id, append_id)`. Retries are `ON CONFLICT DO NOTHING`, so they never write twice. |

### Request flow

```mermaid
sequenceDiagram
    autonumber
    participant C as Sensor (checker)
    participant A as API servlet (virtual thread)
    participant Q as IngestBatcher queue
    participant WR as Writer thread
    participant P as PostgreSQL

    C->>A: POST /events (eventId, appendId, payload)
    A->>A: read body (exact Content-Length), parse, validate, sort
    A->>Q: enqueue append + future
    WR->>Q: take every queued append (up to 500)
    WR->>P: INSERT … SELECT FROM unnest(…) ON CONFLICT DO NOTHING, then COMMIT
    WR-->>A: complete futures
    A-->>C: 202 (median 5.7 ms)
```

The batch size adjusts itself: everything that arrives while one commit is in progress goes into the next. At 2,000 req/s, batches hold about 2 rows. After a stall they grow to a few hundred, and the writer catches up within a second.

### CPU placement

Each container keeps its limit (1 CPU for the API, 1 CPU for the database). Pinning only decides *where* that CPU time runs, so the containers don't share a physical core with each other or with other load.

```mermaid
flowchart LR
    subgraph HOST["Host: 8 physical cores (core k = logical CPUs 2k, 2k+1)"]
        C0["core 0<br/>OS + checker"]
        C1["core 1<br/>API (CPU 2)"]
        C2["core 2<br/>PostgreSQL (CPU 4)"]
        C3["cores 3–7<br/>other load"]
    end
```

---

## 2. Methodology

### What we cared about

| Metric | Why it matters | How it was measured |
|---|---|---|
| **% of `202` within 35 ms** during the load test | The target is strictly above 95%. Errors, late responses and skipped requests all count against the 5% allowance. | `make check`. For quick iterations, a burst-only probe that sends the checker's own traffic schedule with a configurable burst rate, using `harness.generate` and `send` unchanged. |
| **Correctness checks** | No allowance: validation, retries, concurrent appends, exact lookup results. | `make check` |
| **Latency percentiles** (p50 / p95 / p99) | Explain the on-time %. The tail is what fails it. | Checker report (`requestElapsedMs`) and the probe. |
| **CPU per request** | Capacity: at ~0.7 ms per request, one CPU caps at ~1,400 req/s. | cgroup `cpu.stat` `usage_usec` ÷ requests. |
| **CPU throttling** | A container that uses up its quota is frozen for the rest of the 100 ms period. Requests arriving then miss 35 ms. | cgroup `cpu.stat` (`nr_throttled`, `throttled_usec`) sampled every second from the host. Summarized by `scripts/profile_throttling.py`. |
| **Where CPU goes** | Which component to optimize. | async-profiler CPU sampling (perf events), flamegraphs, attribution by component (`scripts/profile_summary.py`). Early runs used JFR. |
| **Memory: footprint, allocation rate, GC** | The first versions crashed with `OutOfMemoryError`. | `docker stats` (resident memory), async-profiler allocation sampling, JFR heap summaries after GC. |
| **Requests held in the API** | Abandoned requests pile up when the API falls behind. | API container sockets per state (`/proc/net/tcp`): `CLOSE_WAIT` = client gave up, API still holds the request. |
| **JIT activity** | Cold-start latency. | `CompilationMXBean` compile time, `-XX:+PrintCompilation`, deoptimization logs. |

### How runs were kept comparable

- **Isolated stacks.** Experiments ran in separate Compose projects with their own database and ports (`-p prof`, `-p jitstudy`, …), never against the stack being measured.
- **One load test at a time.** Before each run, a check that no other load generator was running. Overlapping runs made results swing from ~1% to ~99% on time, so those results were thrown away.
- **Warm vs cold reported separately.** The first burst after a restart and later bursts behave very differently.
- **Profiler overhead accounted for.** At 1 ms CPU and 512 KB allocation sampling, async-profiler doubled the API's CPU (14.3 vs 7.0 CPU-s for the same burst) and overloaded it. Profiles now use 10 ms / 4 MB sampling. They're still only used for *where* CPU and memory go, never for latency.

### Caveats

- Everything ran on one laptop, so noise is real. Most comparisons rest on a few runs, not statistics.
- The checker shares the machine with the stack under test.
- Some measurements ran with the background load stopped, to isolate the API. The table for each iteration says which.

---

## 3. Design iterations

```mermaid
flowchart TB
    I0["0. Baseline:<br/>Spring MVC + Jackson"] --> I4["4. Fixed initial heap"]
    I4 --> I5["5. Ack timeout 4 s → 1 s"]
    I5 --> I6["6. Plain servlet instead of Spring MVC"]
    I6 --> I7["7. CPU pinning"]
    I7 --> I8["8. Exact-size body read"]
    I8 --> PASS(["make check: 98.70–99.96% on time in 5 runs"])

    subgraph AOT["Eager compilation track"]
        direction TB
        I1["1. AOT cache training"] --> I2["2. Over-capacity phase<br/>in AOT training"]
        I2 --> I3["3. Startup JIT warm-up"]
    end
    I0 --> I1
    I3 --> PASS
```

### Highlights

| What | Change | Measured effect |
|---|---|---|
| **Cold start: AOT cache + startup warm-up** ([1](#1-aot-cache-training-java-25-jep-483514515)–[3](#3-startup-jit-warm-up)) | Trained AOT cache, plus self-generated traffic until the JIT goes quiet | First burst after start: **0.2% → 98.2%** on time. Without the AOT cache, the warmed-up API still collapsed |
| **CPU pinning was the decisive change under load** ([7](#7-cpu-pinning)) | The API on its own physical core; limits unchanged | Same build: **17.2% → 99.92%** on time, API throttling **7.8 s → 0 ms** |
| **Why unpinned fails** ([7](#7-cpu-pinning)) | Measured with `perf` and per-thread scheduler stats | Spread over all cores, the API runs at a lower clock (**1.93 vs 2.60 GHz**, +43% CPU per request). Background load makes its threads wait for CPUs (**14×**), so they catch up in parallel and overrun the 1-CPU quota |
| **Fixed initial heap** ([4](#4-fixed-initial-heap)) | Initial heap = max heap | Cold first burst **1.2% → 44.7%**, warm **85% → 98.8%** |
| **Leaner request path** ([6](#6-plain-servlet-instead-of-spring-mvc), [8](#8-exact-size-request-body-read)) | Plain servlet instead of Spring MVC; exact-size body read | **−14%** CPU per request; body-read garbage **19 KB → 0.8 KB** per POST |
| **Falling behind is what crashes** ([5](#5-ack-timeout-4-s--1-s)) | Ack timeout 4 s → 1 s; no admission limit, since `503`s count against the budget | Up to **6,730** abandoned requests held → `OutOfMemoryError`. Fixed by keeping up, not by shedding |

Lessons from measuring:
- **Average CPU hides throttling.** The API averaged well under 1 CPU while being frozen for seconds. Only the per-period cgroup counters showed it.
- **Profilers distort a 1-CPU service.** At 1 ms sampling, async-profiler doubled the API's CPU and overloaded it. Profiles were used only to see *where* CPU goes, never for latency.
- **Scope the flamegraph correctly.** Jackson looked like 60% of `append`, but it was ~3% of the API's CPU.
- **Run-to-run noise is large.** One configuration ranged from 1% to 99% on time across runs, so results here rest on repeated runs where it mattered.

### 0. Baseline

**Design.**
- One Spring Boot container, with Spring MVC controllers and Jackson.
- A single writer thread with group commit, giving the `202` after a durable commit.

**Problems found:**
1. **The API ran out of heap in the burst.** Heap went from ~20 MB to the 595 MB limit within about 10 s, then `OutOfMemoryError`.
2. **The cause was the API's CPU, not the database.**
   - The API sat at ~100% CPU while Postgres used 25–45%.
   - Once the API fell behind, requests the client had already abandoned (at 35 ms) kept waiting up to the 4 s ack timeout.
   - Thousands of them, each with a virtual thread and Tomcat buffers, filled the heap.
3. **The first burst after a restart was far worse than later ones.** A cold API got 10% on time even at 500 req/s, against 73% for a later burst at 1,000 req/s.

| Run | Result |
|---|---|
| `make check` | aborted: the API ran out of heap in the 2,000 req/s burst |
| Probe, warm 2,000 req/s burst | 69.7% on time, p50 8.9 ms, API at ~98% CPU |
| Probe, 1,000 req/s, warm | 73% on time |

### 1. AOT cache training (Java 25 JEP 483/514/515)

**Problem.** The JIT compiler was compiling the request path during the first burst, on the same single CPU that had to serve it.

**Change.**
- The training script (now `scripts/train.sh`) builds the image and records a training run (10,000+ POSTs and GETs).
- It then creates a JVM AOT cache, which the image loads at startup (`-XX:AOTCache`, `-XX:+AOTCompileEagerly`).
- The cache only matches the exact jars it was trained on, so it gets retrained after every build.

**Result.** It helped less than expected. The AOT cache stores loaded classes and method *profiles*, not compiled code, so the C2 compiler still compiles each hot method on first use. On a cold API that's still the first burst. Doubling the training to 20,000 calls changed nothing measurable, so that change was reverted.

### 2. Over-capacity phase in AOT training

*Added last, after the body-read fix; placed here because it extends AOT training.*

**Problem.**
- The JIT investigation found that compilation during a burst only happens when the API is overloaded.
- Neither training nor startup warm-up (iteration 3) ran those paths. Tomcat's processor cache holds 200, and training never had more than 80 requests in flight.

**Change.** After the main training burst, a 4 s phase runs:
- **300 patient connections**, more than the 200-processor cache.
- **100 impatient ones**, which give up after 35 ms and reconnect, capped at 2,000 abandoned requests.
- It's bounded so it doesn't run the API out of memory: at the peak, 509 connections and 1,200 abandoned requests, ~530 MiB.

**Result.** C1 compilations in a later overload burst fell from 191 to 80. C2 compile time was unchanged (~1.2–1.3 s). The on-time rate at 2,500 req/s was 72.4% against 61.6%, but that's one run each and within noise. This one is inconclusive.

Its lasting value showed up later: the same build collapsed without an AOT cache but survived with one (see [why the AOT cache is still needed with warm-up](#why-the-aot-cache-is-still-needed-with-warm-up)).

### 3. Startup JIT warm-up

**Problem.** The AOT cache doesn't contain compiled code (iteration 1), so the JIT still compiled during the first real burst.

**Change.** The API warms itself up before reporting healthy:
- **It sends itself load-test-like traffic over loopback.** That's mixed payload sizes, hot events, retries, lookups, and `400`/`404` cases.
- **It stops when the JIT goes quiet:** two consecutive 1 s rounds each spend under 5% of the round compiling, capped at 90 s.
- **Warm-up data is isolated.**
  - Requests carry a per-boot token accepted only from loopback.
  - Their rows go to a separate unlogged table.
  - External requests get `503` until warm-up ends.

| 1,000 req/s, first burst after start, background load running | Before | After warm-up |
|---|---|---|
| On time | 0.2% | **98.2%** |
| p50 latency | 35.6 ms | **2.6 ms** |

**Findings:**
- **The API doesn't settle,** even at 90 s and ~25,000 calls. It compiles ~8,300 distinct methods (12,343 compilations), a long tail of C2 work on one CPU.
- **More warm-up repetitions don't fix overload-time compilation.** The code paths that only run when the API is overloaded run zero times during warm-up: >200 open connections, abrupt disconnects, commit-wait timeouts. A healthy burst after warm-up compiles only 51–283 ms.

#### Why the AOT cache is still needed with warm-up

Warm-up covers the JIT for the traffic it sends, and the AOT cache doesn't contain compiled code. So it would be reasonable to expect warm-up alone to be enough. Measured, it isn't. The same build, warmed up the same way, survives the burst only with the AOT cache:

| Run (pinned stack, background load running, startup warm-up on) | AOT cache | Result in the 2,000 req/s bursts |
|---|---|---|
| Processor-cache evaluation baseline | no | **collapsed on the first burst and ran out of heap**, although warm-up had reported the JIT settled |
| Same build | yes | **survived all three bursts** (2,000, 2,000 and 3,000 req/s) |
| Linger experiment baseline, first run (separate session) | no | **collapsed and ran out of heap** at 2,000 req/s |

Likely reason (inference; not measured directly):
- **The cache carries training's profiles,** including those from its over-capacity phase. That phase runs the overload paths (iteration 2) that startup warm-up never reaches: more than 200 requests in flight, Tomcat creating extra processors, clients disconnecting.
- **Without it, those paths start cold at the worst moment.** As soon as a burst pushes the API past its capacity, it has to load, link, profile and compile them at once, on its one CPU.
- **That extra CPU feeds the collapse described in iteration 5.** It slows the API further, abandoned requests pile up, and the heap fills.
- **With the cache, those classes are already loaded and the methods come with recorded profiles.** That's consistent with C1 compilations in an overload burst falling from 191 to 80 after the over-capacity phase was added to training (iteration 2).

Each "no AOT" result is a single run, and these probe bursts vary a lot between runs. Still, both no-AOT runs collapsed the same way, while the trained build survived. So AOT training stays, and the two are complementary: training supplies classes and profiles (including for overload paths), and warm-up turns them into compiled code before the API reports healthy.

### 4. Fixed initial heap

**Problem.**
- In a 1 GiB container the JVM starts with ~16 MB of heap (1/64 of memory).
- The first burst ran back-to-back garbage collections while the heap grew.

**Change.** `-XX:InitialRAMPercentage=60` (= the max) in the image.

| 1,000 req/s burst, no background load | Before | After |
|---|---|---|
| First burst after start | 1.2% on time | **44.7%** |
| Warm burst | 85% | **98.8%** (p50 2.6 ms, p95 5.6 ms) |
| Warm burst at 1,500 req/s | — | **99.0%** |

```mermaid
xychart-beta
    title "Cold first burst at 1,000 req/s: % of 202 within 35 ms"
    x-axis ["Default heap", "Fixed heap", "Fixed heap + warm-up (background load on)"]
    y-axis "% on time" 0 --> 100
    bar [1.2, 44.7, 98.2]
```

With background load running, though, the cold burst was still at 0.6%: the competing CPU load slowed the API down (see iteration 7).

### 5. Ack timeout 4 s → 1 s

**Problem.**
- Under overload, requests in flight ≈ arrival rate × time each request waits for its commit.
- At 2,000 req/s with a 4 s wait, that's up to 8,000 requests held in memory.

**Change.** Commit wait (`ackTimeout`) reduced to 1 s; a request that times out gets `503`.

**Result.**
- The API survived a full 2,000 req/s burst for the first time, but ran out of heap on the second one.
- **Remaining cause:** Tomcat with virtual threads has no limit on accepted requests. Unlike a thread pool, it applies no backpressure.
- **Measured** (later, on the warm-up build, before pinning): during the burst, the API held up to **6,730 requests** whose clients had already given up (`CLOSE_WAIT` sockets), against ~50 actually connected clients.

| Time into the 2,000 req/s burst | Connected | Abandoned but still held |
|---|---|---|
| 1 s | 48 | 108 |
| 5 s | 49 | 3,291 |
| peak | 0 | **6,730** → `OutOfMemoryError` |

An admission limit (`503` beyond a cap) would have stopped the crash. It was rejected because every `503` counts against the same 5% budget. Instead, the fix had to be making the API fast enough not to fall behind.

### 6. Plain servlet instead of Spring MVC

**Problem.**
- With Spring MVC, 15% of API CPU was dispatch, argument resolution and message conversion.
- Micrometer's per-request metrics added ~4%.

**Change.** `/events` served by a plain `HttpServlet`.
- **Removed:** `EventController` and the MVC exception handler.
- **Turned off:** Micrometer HTTP metrics, request-handled events and the form-content filter.
- **Kept:** Spring Boot for wiring, health and warm-up.

| Warm 2,000 req/s, no background load | Spring MVC | Servlet |
|---|---|---|
| CPU per request | 487 µs | **~420 µs (−14%)** |
| Throttled periods | 7% | **3–4%** |
| On time (3 bursts) | 98.6 / 99.5 / 99.0% | **99.2 / 99.9 / 99.8%** |
| p99 | 27.5–35.6 ms | **22.5–32.5 ms** |
| Warm-up | hit the 90 s cap | **settled in 53 s** |

**Jackson was not the bottleneck.** In a flamegraph rooted at `EventController.append`, Jackson looks like ~60%. That's 60% of the controller method, which itself is only ~5% of the API's CPU. In total Jackson cost ~20 µs per request (2–3%), so a faster JSON library (e.g. Fory) could save at most ~3%.

![Callee view rooted at EventController.append](flamegraph-append-callees.png)

### 7. CPU pinning

This was the decisive change under load.

**Problem.** With four CPU-bound containers running on the same host, the API was throttled for seconds at a time during the burst and the load test collapsed, even though its *average* CPU use stayed well below 1 CPU. The same build passed when the background load was stopped.

| Unpinned, 2,000 req/s (Spring MVC build) | No background load | 4 CPU-bound containers |
|---|---|---|
| API CPU for the burst | 11.3 CPU-s | 12.9 CPU-s |
| API throttled periods | 16% | **39%** |
| On time | 82–93% | **5%** |

**Change.**
- The API and PostgreSQL each run on their own physical core (`cpuset`) with the highest CPU weight (`cpu_shares: 262144`).
- The limits are unchanged: 1 CPU for the API, and `compose.db.yaml`'s limits for PostgreSQL.
- `scripts/cpu-layout.sh` picks the cores per host; see [TESTING.md](TESTING.md#2-cpu-pinning).

| `make check`, final build, background load running | Unpinned | Pinned |
|---|---|---|
| On time | 17.2% | **99.92%** |
| p50 / p95 / p99 | 43.9 / 148.9 / 257.0 ms | **5.7 / 13.0 / 20.1 ms** |
| API throttled during the burst | **7.8 s** (21% of periods) | **0 ms** |
| PostgreSQL throttled | 4.2 s | 0 ms |

#### What goes wrong without pinning

We measured the mechanism in a separate experiment on the final build:
- **Same build throughout:** same images, AOT cache and warm-up; only CPU placement and the background load changed between runs.
- **Load:** the checker's own sender, with the burst at 2,000 or 2,400 req/s.
- **What was recorded:** a host-side sampler read, every 10 ms, how long each API thread ran, how long it waited for a CPU and which CPU it ran on (`/proc/<pid>/task/*/schedstat`), plus the container's throttling counters. `perf stat` counted the API container's hardware events.
- **Runs:** one per configuration at 2,000 req/s, and four per configuration at 2,400 req/s.

```mermaid
flowchart LR
    A["API threads spread<br/>over all cores"] --> B["no core stays busy:<br/>clock stays low"]
    B --> C["same work costs<br/>~40% more CPU time"]
    W["background load + Postgres<br/>keep cores busy"] --> D["API threads wait<br/>for a CPU"]
    D --> E["work bunches up,<br/>then runs on several<br/>cores at once"]
    C --> F["1-CPU quota used up<br/>early in a 100 ms period"]
    E --> F
    F --> G["container frozen for<br/>the rest of the period"]
    G --> H["requests miss 35 ms:<br/>reconnects, extra JIT,<br/>more work"]
    H --> F
```

**1. The quota counts CPU time across all cores, per 100 ms period.** `cpus: 1.0` lets the API's threads use 100 ms of CPU time in each 100 ms period, on any number of cores at once. If several threads run in parallel, the 100 ms can be gone within a few tens of milliseconds. The whole container is then frozen until the period ends, and a request arriving during a freeze misses 35 ms. The API's threads are separate by design, and all of them are busy in a burst: request handling (~60% of API CPU), the Tomcat I/O threads (~20%), the batch writer (~15%), plus the JIT and GC.

**2. Spread across cores, the API's work costs more CPU time, mostly because the cores run at a lower clock.** Unpinned, the API's threads switched to a different CPU in 37–58% of 10 ms samples and ran on all 16 logical CPUs. This host's `schedutil` governor sets each core's clock from how busy *that core* has recently been. Spread thin, no core looks busy, so the API keeps running on slowly clocked cores. The quota counts time, not work.

| `perf stat`, per request, 2,000 req/s, no background load | Pinned | Unpinned |
|---|---|---|
| CPU time | **348 µs** | **498 µs** (+43%) |
| CPU cycles | 905 k | 959 k (+6%) |
| Average clock while running | **2.60 GHz** | **1.93 GHz** |
| Instructions per cycle | 0.39 | 0.42 |
| Cache misses | 27.7 k | 31.3 k (+13%) |
| Context switches | 8.5 | 7.0 |
| CPU migrations | 0 | 1.08 |

- **About 85% of the extra time is the lower clock:** 959 k cycles at 2.60 GHz would take ~369 µs. The extra cycles (extra instructions, cache misses) account for the rest.
- **It isn't context switches:** pinned has *more* of them, because the threads take turns on one core.
- **It removes the headroom.** At 2,000 req/s, pinned work needs about 0.70 CPU and unpinned work about 1.0 CPU: the whole quota. Any moment where threads overlap then pushes the API over it.

**3. Background load turns that into a collapse by making the API's threads wait for a CPU.** You might expect busy neighbors to *help*, since they keep cores busy and raise the clock, and they do: 2.21 vs 2.00 GHz. But they also take the CPUs the API's threads want.

| Unpinned, 2,000 req/s, per request | No background load | 4 CPU-bound containers |
|---|---|---|
| Time API threads wait for a CPU, outside throttled periods | **16 µs** | **228 µs** (14×) |
| Throttled | 1.2 s (33 periods) | **8.3 s** (77 periods) |
| On time | 86.5% | **26.3%** |

| Unpinned, 2,400 req/s, 4 runs each | No background load | 4 CPU-bound containers |
|---|---|---|
| On time | 91.5–99.4% (avg 97%) | **21.9–55.6% (avg 38%)** |
| Throttled | 0.18–0.60 s | **3.5–6.7 s** |
| 10 ms ticks with more than one API thread running | 2–5% | **11–14%** |
| API CPU for the burst | 9.0–9.2 CPU-s | 9.9–10.3 CPU-s (+9%) |

- **Without background load,** a waking API thread finds an idle CPU almost immediately.
- **With background load** keeping 4 cores at 100% and PostgreSQL busy, it waits 14× as long. Work bunches up, and when the delayed threads get CPUs, several catch up *at the same time* on different cores. That's the 3× increase in parallel ticks.
- **Parallel catch-up uses up the quota early, and the container freezes.** Requests then miss 35 ms, so the sender drops their connections and reconnects, and the overload paths trigger JIT compilation. The collapsed run executed 31% more instructions per request, which means more throttling, more misses, and a spiral.
- **The background load adds only ~9% to the API's own CPU.** Its damage is the waiting and bunching, not extra CPU.
- **Even without background load there's some risk:** overlaps occasionally still throttle the API (0.2–1.2 s), and one run of four fell below 95%.

#### Why pinning solves it

- **No overlap is possible.** On one CPU, the API's threads take turns, so they can use at most 100 ms of CPU time per 100 ms period, exactly the quota. Throttling is impossible: 0 ms in every pinned run. Pinned threads do wait for the CPU (311 µs per request, about as long as they run), but they only wait in line. That never turns into a parallel burst that overruns the quota.
- **Full clock.** The one core stays busy, so the governor keeps it at full boost: 2.55–2.60 GHz, 295–348 µs per request.
- **No competition from other load.** It runs on other physical cores, so it can't take the API's CPU or share its core.

Pinning only the API (CPU 2), with the background load and PostgreSQL left unpinned, did as well in a 2,000 req/s run: 99.1% on time, 0 ms throttled, 298 µs per request.

**Can the application do this itself?** Only by confining the JVM to one CPU, e.g. `taskset` in the entrypoint choosing a CPU at startup. That is still pinning, just chosen by the application. The other options don't remove the parallel overlap:
- **Capping virtual threads:** they already run on a single carrier thread. The overlap comes from the platform threads running alongside it.
- **Fewer platform threads** (the batch writer on the carrier, fewer JIT threads): reduces the overlap but can't prevent it.
- **A 10 ms quota period** (`cpu_period`): limits each freeze to 10 ms, but doesn't prevent freezes or the lower clock.

Caveats: the 2,000 req/s results are one run per configuration, and runs vary. The 2,400 req/s results are four runs each. The clock effect depends on the host's CPU frequency governor (`schedutil` here).

### 8. Exact-size request body read

**Problem.** After the servlet change, **31% of all API allocations** came from `request.getInputStream().readAllBytes()`.
- **Mechanism:** `InputStream.readNBytes` (JDK 25, `java/io/InputStream.java` line 407) always allocates a `DEFAULT_BUFFER_SIZE` = 16 KiB scratch array, then copies into an exact-size array (line 422).
- **Tomcat doesn't avoid it:** its `CoyoteInputStream` doesn't override these methods.
- **Result:** ~19 KB of garbage per POST for 1–3 KB bodies.

**Change.**
- **With `Content-Length`:** allocate exactly that size and read it fully; a short body gets `400`.
- **Chunked bodies:** read into a growing 4 KB buffer.
- **Memory guard:** bodies over 1 MiB get `400`.

| API allocation | Spring MVC (2 CPU) | Servlet, `readAllBytes` | Servlet, exact read |
|---|---|---|---|
| Body-read garbage per POST | — | 19.0 KB | **0.8 KB** |
| Allocation rate during the profiled burst | 25 MB/s | 42 MB/s | **23 MB/s** |
| GC share of API CPU | 0.4% | 3.8% | **0.8%** |

---

## 4. Final performance characteristics

These numbers come from the pinned stack running `make check` without a profiler. They're run 1 of the [repeated checks](#repeated-checks).

### Repeated checks

The final build, checked five times on the pinned stack (8-core laptop, background load running):
- **Runs 1–2** were the first passing runs.
- **Runs 3–5** were three back-to-back `scripts/check.sh` runs on the same running stack, without restarting or resetting the database between them.

| Run | On-time `202` | Bad (late + skipped) | p50 | p95 | p99 | p99.9 | Max | API throttled | Peak API memory | OOM |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 99.92% | 17 (15 + 2) | 5.7 ms | 13.0 ms | 20.1 ms | 33.2 ms | 58.7 ms | 0 ms | 429 MiB | no |
| 2 | 99.90% | 21 (21 + 0) | 4.8 ms | 12.2 ms | 18.3 ms | 35.0 ms | 53.8 ms | 0 ms | 411 MiB | no |
| 3 | 99.96% | 9 (9 + 0) | 6.5 ms | 15.9 ms | 22.0 ms | 31.7 ms | 40.7 ms | 0 ms | 450 MiB | no |
| 4 | 98.70% | 274 (274 + 0) | 6.8 ms | 19.3 ms | 36.3 ms | 46.2 ms | 58.7 ms | 0 ms | 466 MiB | no |
| 5 | 99.40% | 126 (124 + 2) | 7.0 ms | 16.5 ms | 29.7 ms | 48.4 ms | 64.2 ms | 0 ms | 474 MiB | no |

- **Every run passed.** The worst load test used 274 of the 1,050 allowed bad requests (26% of the budget).
- **The API was never throttled in any run.** The variation sits in the tail: p99 ranged from 18.3 to 36.3 ms. Run 4 had the most late requests and also the most throttling of the background containers, so host-level noise is the likely cause. We didn't establish it.
- **The API's peak memory rose slightly from run to run** (450 → 466 → 474 MiB) without restarts. That's still far below the 1 GiB limit.

### CPU

| Container | Avg CPU during the burst | Peak | Throttled during the burst |
|---|---|---|---|
| API | 0.37 CPUs | 63% | 0 ms |
| PostgreSQL | 0.39 CPUs | 66% | 0 ms |

Where the API's CPU goes, from the profiled run. These are shares of API CPU. The profiler pushes the API toward overload, so latency in that run isn't representative:

| Component | Share of API CPU |
|---|---|
| Tomcat + network I/O (mostly system calls: writes, reads, epoll, close) | 49.6% |
| Virtual-thread scheduling, timers, clock reads | 28.8% |
| JIT compiler | 8.5% |
| Our code | 5.2% |
| Jackson | 4.0% |
| JDBC / Postgres driver | 1.3% |
| Servlet and filters | 0.9% |
| GC | 0.8% |
| Other | 0.7% |

### Memory

| Container | Start | Peak | End |
|---|---|---|---|
| API | 405 MiB | 429 MiB | 425 MiB |
| PostgreSQL | 192 MiB | 204 MiB | 197 MiB |

The API's footprint stays flat at ~430 MiB, well below its 614 MB heap limit, because requests no longer pile up. The heap is reserved at full size from startup, but only the part in use counts toward the footprint. Its remaining allocations are mostly Tomcat:
- **socket buffers for new connections:** 23.5%
- **request and processor buffers:** ~13%
- **Jackson + validation:** ~6%

### Flamegraphs

These are interactive async-profiler HTML files; open them in a browser.

| Run | API CPU | API allocations |
|---|---|---|
| Spring MVC, 2 CPUs, unpinned | [cpu](flamegraphs/1-spring-mvc-2cpu-api-cpu.html) | [alloc](flamegraphs/1-spring-mvc-2cpu-api-alloc.html) |
| Servlet, pinned, before the body-read fix | [cpu](flamegraphs/2-servlet-pinned-api-cpu.html) | [alloc](flamegraphs/2-servlet-pinned-api-alloc.html) |
| Final | [cpu](flamegraphs/3-final-api-cpu.html) | [alloc](flamegraphs/3-final-api-alloc.html) |

---

## 5. Ideas evaluated and rejected

| Idea | Why rejected (evidence) |
|---|---|
| **Admission limit / rate limiting** | Every `503` counts against the same 5% budget as a late `202`. The real fix is keeping up, not shedding. |
| **Deadline-based pruning in the queue** | By the time a request is queued, ~95% of its CPU is already spent. Dropping saves ~40 µs of database time. Hiccups don't back up in the queue, since batches grow to absorb them. Pruned requests fail anyway, and a fixed deadline risks the zero-tolerance correctness checks, whose clients wait 5 s. |
| **Faster JSON library** (Fory JSON) | Jackson costs ~20 µs per request (2–3% of API CPU). The strict validation the checker tests (duplicate keys, trailing tokens, `2.0`/`-0.0`, overflow) would need re-verifying. |
| **Own HTTP server instead of Tomcat** | Tomcat's own Java code is 7.6% of API CPU. 27.9% is socket system calls any server makes. The ~10–15% possible saving isn't worth the protocol-correctness risk. Netty is the fallback if needed. |
| **More AOT training repetitions** | 20,000 vs 10,000 calls made no measurable difference. The gap is untrained code paths, not call counts. Reverted. |
| **`synchronous_commit=off`** | Would cut each commit from ~1 ms to ~0.15 ms, but a crash could lose appends that already got `202`, which breaks durable acceptance. |
| **Linger before committing a batch** | Measured on a separate branch: inconclusive, not merged. |

## 6. Open issues and next steps

1. **CPU pinning is host-specific.** `scripts/cpu-layout.sh` needs 3 physical cores visible to Docker and falls back to unpinned otherwise. On a busy host without pinning, the API may share a core and miss the target.
2. **API warm-up doesn't settle** within 90 s on the current build. The check still passes, but the cause, a long C2 compile tail, should be understood.
3. **Remaining per-request CPU:**
   - the timed commit wait (an untimed wait plus one sweeper thread would remove most of the ~7% timer queue and some clock reads)
   - Tomcat processor/buffer reuse
4. **Re-measure on this stack.** The numbers above were taken with background load running; a set of runs on the API-and-database-only stack would give its own baseline.

---

## Appendix: data and reproduction

| What | Where |
|---|---|
| Build, run and profile instructions | [`README.md`](../README.md) |
| CPU and allocation flamegraphs | [`flamegraphs/`](flamegraphs/) |
| How to run and test the stack | [`TESTING.md`](TESTING.md) |
| Measurement and analysis scripts | [`scripts/`](../scripts/) (`check.sh`, `profile.sh`, `profile_summary.py`, `profile_throttling.py`) |
