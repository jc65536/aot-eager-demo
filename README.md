# Eager compilation on a constrained service

This is a demo of eager JIT compilation on a Java service with a hard CPU budget. It's a single Spring Boot API limited to **1 CPU and 1 GiB**, backed by one PostgreSQL instance limited to **1 CPU and 2 GiB**. It has to take two 4-second bursts of **4,000 requests/second**, the first with no ramp-up, and acknowledge **more than 95% of all requests within 35 ms**.

On one CPU, the JIT compiler competes with request handling for the same quota. If a cold JVM takes the burst, it spends the burst compiling, falls behind, and fails the latency target. With neither optimization, almost no requests were acknowledged in time, and the API ran out of heap during the load in every measured run. The demo shows how to move that work out of the burst:

- **A trained AOT cache** (Java 27; JEP 483/514/515). A training run records loaded classes and method profiles, and the image starts with `-XX:AOTCache=… -XX:+AOTCompileEagerly`.
- **A startup warm-up.** The API sends itself realistic traffic until the JIT goes quiet, and only then reports healthy.
- **CPU placement.** Pinning the API to one physical core means its threads can never overrun the 1-CPU quota.

Why the AOT cache and the warm-up matter, measured per JIT tier and per thread, is in [report/README.md](report/README.md).

**Short version:**

```sh
scripts/start.sh    # choose CPU layout, build, train the AOT cache, start, wait for warm-up (~4 min)
scripts/check.sh    # make doctor + make check, with CPU/throttling/memory sampling saved to evaluations/
```

**Profiling.** `scripts/check.sh` only samples each container's CPU and memory once a second. To see inside the API, use one of these:

- **JIT compilations and CPU per thread, during a real check.** A JFR sidecar attaches to the running API, so the API starts exactly as usual, with its AOT cache. Run it once the stack is up and healthy:

  ```sh
  set -a; . ./.stack.env; set +a
  export COMPOSE_FILE=$COMPOSE_FILE:compose.jfr.yaml
  docker compose --profile postgres up -d jfr
  docker compose --profile postgres logs jfr           # prints "Recording to profiles/jfr/<timestamp>"
  scripts/check.sh profiles/jfr/<timestamp>/check      # the load test, saved next to the recording
  docker compose --profile postgres stop jfr           # stops JFR and saves the recording
  python3 scripts/jfr_summary.py profiles/jfr/<timestamp>
  ```

  The summary cuts the run into load windows: on-time acks, burst-1 ack latency, compilations per JIT tier, CPU per thread group (requests, C2, C1, GC, Tomcat I/O, database writer), GC pauses and deoptimizations. `recording.jfr` opens in JDK Mission Control for anything else. [compose.jfr.yaml](compose.jfr.yaml) explains why JFR can't simply be started with the JVM.
- **Compare startup configurations.** `scripts/jit-study.sh` does the above for each combination of AOT cache, warm-up and `SkipTier2IfPossible` with eager class init, several runs each. That's how [report/README.md](report/README.md) was made.
- **Where request CPU and allocations go.** `scripts/profile.sh` records the API with async-profiler under load, in a separate stack, and writes CPU and allocation flamegraphs. See [Profiling](#profiling).

## The service

The API accepts sensor samples and serves each event's accumulated, sorted samples.

| Request | Response |
| --- | --- |
| `POST /events` with one JSON append, as defined by [event.schema.json](event.schema.json): `{"eventId":"event-123","appendId":"sample-1","payload":[10,2,-3,2]}` | `202` once the append is durably committed to PostgreSQL, including for retries. `400` for an invalid body. |
| `GET /events?eventId=event-123` | `200` with [lookup.schema.json](lookup.schema.json): `{"eventId":"event-123","payload":[-3,2,2,10]}`. `404` for an unknown event; `400` for a missing, empty or repeated `eventId`. |

Contract details:

- `eventId`: 1–256 Unicode code points, excluding NUL. `appendId`: 1–64 ASCII letters, digits, `_` or `-`, scoped to its event. `payload`: 1–256 signed 32-bit integers. Integer-valued decimals such as `2.0` are valid; booleans and fractions are not.
- `(eventId, appendId)` identifies one append. A retry sends the same pair and readings, possibly reordered, and must not contribute twice. Concurrent appends must not overwrite each other.
- A lookup returns every committed append's samples, sorted ascending, with each append counted once.

## Prerequisites

- Docker with the Compose plugin (`docker compose`, supporting `up --wait`)
- Python 3.10+ and Make, for the checker (standard library only; no `pip install`)

You don't need a host JDK or Gradle. The image build compiles the API with `gradle:9.8.1-jdk27` and runs it on `eclipse-temurin:27-jre`. To build or test on the host instead, run `gradle test bootJar` from the root (Gradle 9, any JDK 27+).

## Layout

| Path | Purpose |
| --- | --- |
| `api/` | The Java API: `POST /events` and `GET /events`, the schema, and the startup warm-up. |
| `compose.db.yaml` | PostgreSQL 17 with its 1 CPU / 2 GiB limits. |
| `compose.yaml` | Includes `compose.db.yaml` and adds the `api` service with its 1 CPU / 1 GiB limits. No CPU placement. |
| `compose.pinned.yaml` | Overlay with CPU placement and priority (`cpuset`, `cpu_shares`); applied by `scripts/start.sh` when the host has enough cores (see [CPU placement](#cpu-placement-and-priority)). |
| `compose.aot-train.yaml` | Overlay for the training run: record mode, 2 GiB of container memory (the heap stays at the API's 616 MiB) so the JVM has native memory left to write its training data on exit, and a bind mount of `api/src/main/resources/aot` at `/aot`. |
| `compose.profile.yaml` | Overlay for profiling runs (`scripts/profile.sh`). |
| `compose.jfr.yaml`, `jfr/` | Overlay with a JFR sidecar that records the running API's JIT compilations, deoptimizations, GC and per-thread CPU without changing how it starts (used by `scripts/jit-study.sh`). |
| `Dockerfile` | Gradle build, then a runtime image that runs the extracted jar layout and adds the AOT cache, if present, as its last layer. |
| `entrypoint.sh` | Starts the JVM. Uses the AOT cache when the image contains one that matches its jars and JVM (`AOT_MODE=auto`), or ignores it (`AOT_MODE=off`); also handles the training modes. |
| `check.py`, `harness.py`, `Makefile` | The checker: `make doctor` and `make check`. |
| `fixture.ndjson` | Example requests used by the checker, including a retry. Line 3 is deliberately malformed. |
| `scripts/` | Orchestration (`start.sh`, `check.sh`, `status.sh`, `stop.sh`, `reset.sh`, `cpu-layout.sh`, `aot.sh`), AOT training (`train.sh`, `aot_training_load.py`) profiling (`profile.sh`, `profile_load.py`, `profile_summary.py`, `profile_throttling.py`) and the JIT study (`jit-study.sh`, `jfr_summary.py`). |
| `report/` | JIT study report: what each startup optimization changes in compilation and CPU, and its figures (`plots.py`). |

## Build and start

```sh
scripts/start.sh                # auto: pin CPUs if the host has enough physical cores
scripts/start.sh --pin off      # never pin
scripts/start.sh --no-train     # skip AOT training (only if the cache matches the current build)
scripts/status.sh               # limits, CPU placement, AOT cache use, warm-up result
```

`scripts/start.sh`:

1. Checks Docker, Compose and Python, and creates the checker's `.env` from `.env.example` if missing.
2. Chooses the CPU layout (`scripts/cpu-layout.sh`) and records it in `.stack.env`. Every other script reads that file, so they all use the same Compose files.
3. Runs `scripts/train.sh`: builds the `events-api:local` image, trains its AOT cache, and starts PostgreSQL and the API.
4. Waits until the API passes its health check, which happens only after its startup warm-up.
5. Prints `scripts/status.sh`.

The first run takes about 5–7 minutes (image downloads, Gradle build), and later runs about 3–4 minutes. Rerun it after any code change, because a cache only matches the build it was trained on.

Plain `docker compose` commands need `--profile postgres`, because the database and the API are both in that profile. `docker compose --profile postgres up -d --build --wait` still works, but it starts the stack unpinned and without retraining the cache.

## AOT cache

The JVM's AOT cache (Java 27; JEP 483/514/515) stores the API's loaded and linked classes, plus method profiles from a training run, in `api/src/main/resources/aot/app.aot`. With `-XX:+AOTCompileEagerly`, the JIT compiles the profiled hot methods at startup instead of waiting for them to get hot under load.

A cache belongs to exactly one build. The JVM records each classpath jar's size and modification time in the cache and won't use it with jars that differ. Every build writes new jar files, so **every build needs a new training run**. `scripts/start.sh` (or `scripts/train.sh` alone) does that.

### Build and train

`scripts/train.sh`:

1. Deletes any previous cache and its stamp in `api/src/main/resources/aot/`.
2. Builds the image and starts the API (plus the database) in record mode (`AOT_MODE=record`, via `compose.aot-train.yaml`), with the cache directory bind-mounted at `/aot`.
3. Runs `aot_training_load.py`, one load burst that exercises the API's request paths at least 10,000 times each. HotSpot fully optimizes a method only after about 10,000 calls, and the recorded profiles are only mature at that point.
   - **POSTs:** the checker's own payload generator, with mixed sizes, four hot events and reordered retries.
   - **GETs:** concurrent lookups, alternating hot events (cache hits plus merging new rows) and distinct events (cache misses).
   - **Pacing:** requests go out as fast as the API accepts them, with no 35 ms deadline. Unlike the checker's timed schedule, nothing is skipped when the API falls behind.
   - **Over capacity:** after the burst, a 4 s phase drives the API past what it can serve, so the paths it only runs when it falls behind get trained too:
     - **Pressure:** 300 connections wait for every response, so about 300 requests are in flight. That's more than Tomcat's processor cache of 200, so Tomcat creates and registers extra request processors. Batches grow large.
     - **Disconnects:** 100 more connections give up after 35 ms and reconnect, as the checker's sender does, so requests are abandoned mid-flight and connections churn.
     - **Bounds:** at most about 300 patient requests can be in flight at once, and the impatient connections stop after abandoning 2,000 requests. In the measured run the API held at most 509 connections and 1,200 abandoned requests, at about 530 MiB of its 1 GiB.
     - **Health check:** the script fails if the API isn't healthy afterwards.
   - **Minimums:** the script stops without creating a cache unless at least 10,000 POSTs got `202` and at least 10,000 GETs got `200`.
4. Stops the API. On exit, the JVM writes its training data to `/aot/app.aotconf`. The training container gets 2 GiB instead of 1 GiB, with the heap pinned to the API's 616 MiB. At 1 GiB, the JDK 27 JVM ran out of container memory while writing this file and was killed. The script then deletes the training appends (event IDs starting with `aot-training-`) from the database.
5. Runs a one-off container (`AOT_MODE=create`) that builds `app.aot` from the training data. It also writes `app.aot.stamp`, recording the size and modification time of every classpath jar, then deletes `app.aotconf`.
6. Rebuilds the image with the cache and starts the stack. This build reuses the trained image's jar layers from Docker's build cache, so the jars match. The script fails unless the API started with its cache.

The whole script takes about 2 minutes (the burst itself about 40 s) and leaves no data behind.

### How the cache is used

The `Dockerfile` copies the cache in through a separate build context (`additional_contexts: aot` in `compose.yaml`), as the image's last layer, so adding a cache doesn't rebuild the jar. At startup, `entrypoint.sh` compares the image's jars with `app.aot.stamp`. If they match, it prints `Using AOT cache /app/aot/app.aot` and starts the JVM with:

```
-XX:AOTCache=/app/aot/app.aot -XX:+UnlockExperimentalVMOptions -XX:+AOTCompileEagerly
```

The stamp also records the JVM's exact runtime version (`JAVA_RUNTIME_VERSION` from `$JAVA_HOME/release`), because the JVM silently rejects a cache created by a different JVM build, and the floating `eclipse-temurin:27-jre` tag can move.

If they don't match, the cache is from another build, and the API starts without it after printing:

```
WARNING: the AOT cache was trained on a different build of the jars or JVM; starting without it (no JIT warmup). Run scripts/start.sh (or scripts/train.sh) to retrain.
```

The API still works without the cache, but it loses the warmup. This happens if you build with plain `docker compose … up --build` after changing any Java source, with `--no-cache`, or after Docker's build cache is pruned. Check before a measured run:

```sh
docker compose --profile postgres logs api | grep -E 'Using AOT cache|WARNING: the AOT cache'
```

To confirm the cache is used, start a one-off container that refuses to run without it:

```sh
docker compose --profile postgres run --rm -e 'JAVA_OPTS=-XX:AOTMode=on -Xlog:aot' api
# "Opened AOT cache /app/aot/app.aot" and a normal Spring startup mean it loaded; Ctrl-C to stop.
```

### Turning the cache on and off

You can turn the cache off and on again without rebuilding the image or retraining. The cache stays in the image; `AOT_MODE=off` only tells `entrypoint.sh` to start the JVM without it.

```sh
scripts/aot.sh off   # recreate the API ignoring the cache; logs "AOT cache disabled (AOT_MODE=off)"
scripts/aot.sh on    # recreate the API using the cache again; fails if the image has no matching cache
scripts/aot.sh       # show the current setting
```

The choice is recorded in `.stack.env`, so `scripts/check.sh`, `scripts/status.sh` and the other scripts keep it. `scripts/start.sh` rewrites `.stack.env`, which turns the cache back on, and `scripts/train.sh` always starts with the cache on to verify it. With plain Compose, set it per command: `AOT_MODE=off docker compose --profile postgres up -d --no-build --wait api`. The warm-up is separate and stays on either way.

The cache isn't committed (`.gitignore`), because it's tied to the image it was trained on and is about 70 MB.

## Startup warm-up

The AOT cache supplies classes and method profiles, but no compiled code: the JIT still compiles each hot method once it runs. Without warm-up, that compilation lands on the first real traffic. On the 1-CPU API, C2 then takes about 60% of the CPU for the first 3 s of the burst ([report/README.md](report/README.md)). The requests keep up on the machine below, with little margin, but a slower machine has less. So the API warms itself up at startup and reports healthy only afterwards:

- **Traffic:** once Tomcat is listening, the API sends itself HTTP traffic over loopback that resembles the load test. That means payloads of 4–256 readings, four hot events plus distinct ones, reordered retries, lookups, and a few `400` and `404` cases. It runs in 1 s rounds until the JIT is quiet (two rounds in a row with under 5% of the round spent compiling) or for at most 90 s.
- **Isolation:** warm-up requests carry a random per-boot token header, honored only from loopback and only while warming. Their appends and lookups use the unlogged `appends_warmup` table. The table is truncated before and after warm-up, and the lookup cache is cleared afterwards. Whether a request counts as warm-up traffic is fixed when it's admitted. A warm-up append still queued when warm-up ends therefore can't land in the real table.
- **Real traffic during warm-up** gets `503` with `Retry-After: 1`, and the health check reports `OUT_OF_SERVICE`.
- **Garbage collection:** after cleaning up, the API calls `System.gc()` once, before it reports healthy. Warm-up leaves tens of thousands of requests' worth of garbage in the heap. Without this collection, the first burst could start on a nearly full heap and take a long stop-the-world collection. It takes about 50 ms, and the log reports it as `post-warm-up GC took … ms`.

- **Without warm-up traffic** (`API_WARMUP_ENABLED=false`), the gate still stays closed until the JIT has been quiet for two 1 s rounds; the API just waits instead of sending itself traffic. So the compiles queued at startup, such as the AOT cache's eager compiles, finish before real traffic arrives.
- **Eager class initialization** (`API_EAGER_CLASSES=true`, for experiments): first, the API initializes every class the JVM loaded from the AOT cache, read from the JVM's own class-loading log for that run. The cache loads and links classes at startup but doesn't initialize them, and the JVM queues a trained method's eager compile only once all the classes it depended on in training are initialized. On this build, it initializes about 8,750 classes in about 0.5 s. With `-XX:+SkipTier2IfPossible` (through `JAVA_EXTRA_OPTS`), those eager compiles go straight to C2. [report/README.md](report/README.md) measures the effect.

The health check allows a 120 s start period for this. The API logs the outcome, for example:

```
Warm-up done, serving traffic: JIT settled after 32 rounds, 38109 calls, 32283 ms; 29808 ms of compilation (1 ms in the last round); post-warm-up GC took 52 ms
```

Warm-up settings are under `api.warmup.*`: `enabled`, `round`, `max`, `min-rounds`, `quiet-fraction`, `concurrency` and `eager-classes`.

## Profiling

This section covers flamegraphs with async-profiler. For JIT compilations and CPU per thread during a real check, use the JFR sidecar described at the [top](#eager-compilation-on-a-constrained-service).

`scripts/profile.sh` sends its own load: a gentle lead-in, then a single 10 s burst at 2,000 req/s by default, not the checker's two bursts at 4,000 req/s. Its flamegraphs show where steady request handling spends CPU and memory, not how the API starts.

```sh
scripts/profile.sh           # 2,000 req/s burst; BURST=1500 for another rate, KEEP=1 to leave the stack up
LIVE=1 scripts/profile.sh    # memory as live objects (what still holds heap) instead of all allocations
python3 scripts/profile_summary.py profiles/<run>/<container>-cpu.collapsed   # text summary of any profile
```

`scripts/profile.sh` starts a separate stack, so the regular one isn't touched. It uses the CPU layout recorded in `.stack.env`, so it runs on the same pinned CPUs as the regular stack. Keep the regular stack idle while profiling.

- **Isolation:** Compose project `prof`, its own database volume, API on `18080`, Postgres on `15432`, images tagged `prof`.
- **Overlay:** `compose.profile.yaml` keeps the real limit of **1 CPU** for the API and its CPU pinning (`PROFILE_CPUS=2` raises the limit for a diagnostic run). It mounts async-profiler (downloaded to `tools/` on first use) and `profiles/`, and enables `-XX:+DebugNonSafepoints` for accurate inlined frames.
- **Throttling:** while recording, it samples each container's cgroup `cpu.stat` (Postgres included) once a second from the host and writes `cpustat.txt`. It then summarizes CPU used and time spent throttled per container, overall and during the burst, in `throttling.txt` (`scripts/profile_throttling.py`).
- **Recording:** once the API has warmed up and is healthy, async-profiler records it for 32 s while `scripts/profile_load.py` sends the checker's load schedule (generated with `harness.py`). The JVM records CPU samples every 10 ms (`CPU_INTERVAL`) and heap allocations every 4 MB (`ALLOC_INTERVAL`). CPU samples use perf events when available and `ctimer` otherwise. Finer settings (1 ms, 512 KB) doubled the API's CPU cost on its single CPU and overloaded it.
- **Output** in `profiles/<timestamp>/`: `-cpu.html` and `-alloc.html` flamegraphs (`-live.html` with `LIVE=1`), the matching `.collapsed` stacks and the raw `.jfr`, plus `load.txt` with the run's ack latencies.
- **Cleanup:** the stack and its database volume are removed afterwards unless `KEEP=1`.

`scripts/profile_summary.py` attributes each sample to the innermost frame belonging to a known component (Tomcat and network I/O, Spring MVC, Micrometer, Jackson, JDBC, app code, JIT, GC, virtual-thread scheduling) and lists the top leaf frames.

## Resource limits

| Service | CPU | Memory / swap | Source |
| --- | --- | --- | --- |
| `postgres` | 1 | 2 GiB / 2 GiB | `compose.db.yaml` |
| `api` | 1 | 1 GiB / 1 GiB | `compose.yaml` |

### CPU placement and priority

Three separate controls apply to each container:

| Control | Where | What it does |
| --- | --- | --- |
| `cpus: 1.0` | `compose.yaml`, `compose.db.yaml` | The limit: the CFS quota, at most 1 CPU-second per second. Always applied. |
| `cpuset: "N"` | `compose.pinned.yaml` | Placement: which logical CPU(s) the container may run on. |
| `cpu_shares: 262144` | `compose.pinned.yaml` | Priority: the highest CPU weight (cgroup v2 `cpu.weight` 10000) when CPUs are contended. |

Pinning doesn't change any limit; it only decides where each container's CPU time runs. It matters because of how the quota works: a container that uses up its 1 CPU-second within a 100 ms period is frozen for the rest of that period, and every request that arrives then misses 35 ms. Unpinned, the API's threads spread over all cores, run at a lower clock, and catch up in parallel when other load delays them, so they overrun the quota. Measured on the same build with other CPU-heavy containers on the host: **99.92% of acks within 35 ms pinned, 17.2% unpinned** (API throttled for 7.8 s during the burst unpinned, 0 ms pinned). Pinned to a single CPU, the API can never exceed its quota, so it is never throttled.

`scripts/cpu-layout.sh` chooses the CPUs (run it on its own to preview):

- It reads the topology inside a throwaway container, so it sees the CPUs Docker can assign (on Docker Desktop, the Docker VM's virtual CPUs). It groups logical CPUs into physical cores.
- It leaves the core holding the lowest-numbered CPU for the OS and the checker. It then gives the API and PostgreSQL their own physical cores, using one hardware thread of each. That needs 3 physical cores.
- With fewer cores, `--pin auto` (the default) runs unpinned and says so; `--pin on` fails instead.
- It writes `PIN_MODE`, `COMPOSE_FILE`, `API_CPUSET` and `POSTGRES_CPUSET` to `.stack.env`.

On an 8-core host whose physical core *k* is logical CPUs 2*k* and 2*k*+1, it puts the API on CPU 2 (core 1) and PostgreSQL on CPU 4 (core 2).

In the API container, the JVM heap is fixed at 60% of the container's memory: it starts at that size and can't grow past it (`-XX:InitialRAMPercentage=60 -XX:MaxRAMPercentage=60`). The rest is left for non-heap memory. Starting at full size matters: by default the JVM starts with about 16 MB of heap (1/64 of memory). The first load burst after a restart is then spent in back-to-back collections while the heap grows. In testing, only about 1% of acks came back within 35 ms that way, against 45% with the heap fixed.

Verify the limits and placement with `scripts/status.sh`, or directly:

```sh
docker inspect aot-eager-demo-api-1 \
  --format '{{.Name}} {{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} cpuset={{.HostConfig.CpusetCpus}}'
# expected: 1000000000 1073741824 1073741824, plus the chosen cpuset (empty when unpinned)
```

## Configuration

The API reads these from the `environment` block in `compose.yaml`:

| Variable | Value |
| --- | --- |
| `DB_URL` | `jdbc:postgresql://postgres:5432/events` |
| `DB_USER` / `DB_PASSWORD` | `events` / `events` |
| `AOT_MODE` | `auto` (use the AOT cache) or `off`; see [Turning the cache on and off](#turning-the-cache-on-and-off) |
| `EXTRA_CPU_LOAD` | `0`; microseconds of synthetic CPU work per request, see [Extra CPU load per request](#extra-cpu-load-per-request) |
| `API_WARMUP_ENABLED` | `true`; `false` skips the warm-up traffic (the API still waits for the JIT to go quiet before serving) |
| `API_EAGER_CLASSES` | `false`; `true` initializes the classes loaded from the AOT cache before serving, see [Startup warm-up](#startup-warm-up) |
| `JAVA_EXTRA_OPTS` | empty; extra JVM options when serving, e.g. `-XX:+UnlockDiagnosticVMOptions -XX:+SkipTier2IfPossible` |

The API is published at `127.0.0.1:8080`.

Compose variables for running a second stack next to the first:

| Variable | Default | Effect |
| --- | --- | --- |
| `API_PORT` | `8080` | Host port for the API. |
| `POSTGRES_PORT` | `5432` | Host port for the database (from `compose.db.yaml`). |
| `IMAGE_TAG` | `local` | Image tag, so a second stack doesn't overwrite the first stack's images. |

For example, run `IMAGE_TAG=alt API_PORT=18080 POSTGRES_PORT=15432 docker compose -p alt --profile postgres up -d --build --wait`, then `BACKEND_BASE_URL=http://127.0.0.1:18080 python3 check.py`.

The checker's `.env` is separate from these settings. It needs:

```dotenv
BACKEND_BASE_URL=http://127.0.0.1:8080
```

Exported environment variables override `.env`.

## Run the checks

```sh
scripts/check.sh                     # make doctor + make check, sampled, saved to evaluations/<timestamp>-check/
make doctor && make check            # the checker alone
```

`make doctor` (or `python3 check.py --doctor`) checks Python, Docker, the Compose configuration, the checker's configuration and API readiness. It doesn't submit events or start containers.

`make check` runs the load test and correctness checks below. It prints **PASS** or **FAIL** for each, and saves the full report in a new directory under `check-results/`. Any failed check makes it exit unsuccessfully. Redirected output is plain text; `NO_COLOR=1` also disables colors. Each run uses fresh event IDs, so you can rerun it without deleting stored events.

`scripts/check.sh` first checks that every service is healthy and warns if another load generator is running. While the checker runs, it samples every container's CPU use, throttling and memory. Afterwards it saves the output, the checker's report, the samples, a throttling summary and every container's log.

### Load test

The checker sends **33,003 submissions**, including retries, with 4, 16, 64, 128 or 256 readings per append. About half the submissions target **four frequently updated event IDs**; the rest target distinct event IDs. Individual requests stay small while accumulated results grow.

The default profile starts with a burst, with no lead-in, and repeats it after a cooldown (see [Load test profile](#load-test-profile) to change it):

| Phase | Duration | Requests/second |
| --- | --- | ---: |
| Burst 1 | 4 seconds | 4,000 |
| Cooldown | 5 seconds | 100 |
| Burst 2 | 4 seconds | 4,000 |
| Reduce | 5 seconds | 100 |
| Finish | 3 seconds | 1 |

**More than 95% of scheduled submissions must receive `202` within 35 ms** (exactly 95% does not meet the target). Elapsed time is measured from when the checker starts sending a request. Late responses, non-`202` responses, connection failures and requests the sender skips all count against the **strictly less than 5% error allowance**. For 33,003 submissions, the budget allows 1,650 bad requests. The report shows the achieved percentage, bad-request count and remaining budget, plus latency percentiles (p50, p95, p99, p99.9, max) for request elapsed time and sender start delay.

During the load test, the checker also repeatedly looks up an event completed beforehand. Those lookups must return `200` with the unchanged result, including during the bursts.

Afterwards, the checker retries submissions whose acceptance is uncertain, using the same append IDs and samples, within a shared window of up to 120 seconds. These retries don't change the SLA score. It then verifies every event's accumulated lookup result, with a shared retry window of up to 120 seconds.

Load values are generated with fresh random seeds. Run `python3 check.py --seed NUMBER` to reproduce the values and request rates from a report; event IDs remain fresh.

### Load test profile

The load profile is the `LOAD_PROFILE` list near the top of [harness.py](harness.py): one `(requests per second, seconds)` pair per phase, sent in order. The submission count and the error budget follow from it.

```python
LOAD_PROFILE = (
    (4000, 4),  # burst 1
    (100, 5),   # cooldown
    (4000, 4),  # burst 2
    (100, 5),   # reduce
    (1, 3),     # finish
)
```

Phases at the highest rate are bursts. The checker also requires lookups of an existing event to keep working during them, so keep at least one burst 1 second or longer. Some examples:

```python
# The original profile: a gentle 8 s lead-in, then a 2,000 req/s burst.
LOAD_PROFILE = ((1, 3), (100, 5), (2000, 10), (100, 5), (1, 3))

# A smaller machine: the same shape at 2,500 req/s.
LOAD_PROFILE = ((2500, 4), (100, 5), (2500, 4), (100, 5), (1, 3))

# One burst only.
LOAD_PROFILE = ((4000, 4), (100, 5), (1, 3))
```

**These rates were tuned on one machine:** a MacBook Pro (Mac16,6) with an Apple M4 Max (16 cores: 12 performance, 4 efficiency) and 64 GB, running Docker Desktop with 16 CPUs and 8 GB for its VM. The API runs JDK 27 (Temurin 27.0.1.1) with Serial GC, under its usual 1 CPU / 1 GiB limit. The CPU limit caps how much CPU the API gets, not how fast that CPU is, so the same profile is much harder on a slower or busier machine.

The default was chosen so that the optimizations visibly matter. With a lead-in or a lower burst, the JIT has time to compile the hot paths before the burst, and every configuration passes. On the machine above, with the default profile, [report/README.md](report/README.md) measured three runs per configuration, each from a freshly started JVM:

| Configuration | On time (3 runs) |
| --- | --- |
| AOT cache and warm-up (the normal setup) | 99.31%, 100%, 100% |
| AOT cache only (`API_WARMUP_ENABLED=false`) | 98.52%, 100%, 98.69% |
| Warm-up only (`scripts/aot.sh off`) | 1.17%, 94.68%, 94.09% (fail) |
| Neither | 0.01%, 0%, 0%: out of heap every run |

Nearly all misses fall in the first second of the first burst, while the JIT is still compiling. By the second burst, the JIT has compiled the hot paths, so that burst mostly checks that the API recovers. Without the AOT cache, the start varies a lot from run to run: one warm-up-only run never recovered. The report also measures `SkipTier2IfPossible` with eager class initialization, and breaks each configuration down by JIT compilations per tier and CPU per thread.

Results vary from run to run, so compare configurations over several runs, each from a fresh start. The database also grows with every run; `scripts/reset.sh --yes && scripts/start.sh` empties it.

**Why Serial GC:** with G1, the JVM's default since JDK 26, even the full setup failed this profile in all three runs (41–79% on time). Under G1's default 200 ms pause target, the young collections during the bursts took about 110 ms, over three times the 35 ms ack timeout. With `-XX:MaxGCPauseMillis=20`, pauses stayed at or under 32 ms, but on-time acks dropped to 39%. On one CPU, G1's concurrent GC work and costlier per-request bookkeeping compete with the requests themselves.

To find the right rate for your machine:

1. Start the stack with everything on (`scripts/start.sh`) and run `scripts/check.sh`.
2. If the full setup fails, lower the burst rate. If it passes with a wide margin, raise it. Change it in steps of about 500 req/s.
3. Settle on the highest rate at which the full setup passes reliably (run it two or three times, restarting the API in between so each run starts from a cold JVM: `docker compose --profile postgres restart api`).
4. Check that turning an optimization off costs on-time acks at that rate: `scripts/aot.sh off`, run `scripts/check.sh`, then `scripts/aot.sh on`.
5. If the sender's start delay in the report grows past a few milliseconds, the machine running the checker is the limit, not the API. Lower the rate, or run the checker on another machine.

### Extra CPU load per request

To see what happens when the API falls behind, without a slower machine, set `EXTRA_CPU_LOAD` to a number of microseconds. Every `/events` request, POST or GET, then spins on the CPU for that long before doing its real work. Warm-up requests do too. Unset or `0` (the default) turns it off.

```sh
EXTRA_CPU_LOAD=50 docker compose --profile postgres up -d --no-build --wait api   # 50 µs per request
scripts/check.sh
docker compose --profile postgres up -d --no-build --wait api                      # back to 0
```

Or add `EXTRA_CPU_LOAD=50` to `.stack.env`, which the scripts read (`scripts/start.sh` rewrites that file). The value is read at startup, so changing it only recreates the API container: no rebuild, no retrain. The API logs `Extra CPU load: 50 µs per /events request` when it's on, and `scripts/status.sh` shows that line.

Each microsecond per request costs the burst rate times that much CPU: at 4,000 req/s, 50 µs is 0.2 CPU, a fifth of the API's quota. The spin is timed by the wall clock. Request threads are virtual threads, which aren't preempted, so on the pinned single-CPU API the spin really does use that much CPU; a thread frozen by CFS throttling mid-spin uses less.

When the extra work takes away the API's headroom, falling behind doesn't just cost on-time acks. Requests whose client gave up at 35 ms stay in the API until they commit or reach the 1 s commit timeout, because Tomcat with virtual threads accepts every request. That's how the API with neither optimization dies under the default profile: the waiting requests fill the heap 5–8 s into the load (see [report/README.md](report/README.md)). Watch for that before raising the value far.

### Correctness checks

These have no percentage allowance. They use a 5-second HTTP timeout and allow up to 30 seconds for each lookup to become correct.

| Check | What the checker does and expects |
| --- | --- |
| Example requests | Sends the five lines in `fixture.ndjson` at one request per second. Expects `202, 202, 400, 202, 202`, the correct lookups, and `404` for an unknown ID. |
| Input validation | Tests the ID and payload limits, including numeric boundaries, integer-valued decimals, Unicode IDs and malformed inputs. Valid submissions get `202`; invalid bodies and lookup parameters get `400`. |
| Concurrent retries | Sends 12 copies of the same append together, including reordered readings, for four event IDs. Every response must be `202`, and each append must contribute its samples only once. Repeats retries after the result is ready. |
| Concurrent appends | Sends 12 distinct appends plus retries concurrently to one event and verifies the accumulated result. Then it adds another append and verifies that it extends the result. |

## Logs, stop, reset

```sh
scripts/status.sh                                 # what's running, limits, placement, AOT, warm-up
docker compose --profile postgres logs -f api     # follow the API's logs
scripts/stop.sh                                   # stop everything; containers, data and the cache are kept
scripts/reset.sh --yes                            # remove containers and the database volume (all stored events)
```

Plain `docker compose` commands use `compose.yaml` only. To act on a pinned stack directly, export the recorded layout first: `set -a; source .stack.env; set +a`.
