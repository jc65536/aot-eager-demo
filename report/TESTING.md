# Testing the stack

This guide covers building the stack, starting it and running the checker against it. You can do that on one machine (the default) or with the API and the database on separate machines. The design and the measurements behind it are in [README.md](README.md). Build and configuration details are in [../README.md](../README.md).

**What a successful run looks like:**

```
Checks: 5 passed, 0 failed
```

The load-test line reports the on-time rate, for example `SLA: 99.91907% on-time 202 (target > 95%); 17/21006 bad requests, 1050 allowed`. In the measured runs (8-core / 16-thread Linux laptop, pinned layout), load-test latency was p50 5.7 ms, p95 13.0 ms and p99 20.1 ms.

---

## 1. One machine (recommended)

### Requirements

| | |
|---|---|
| OS | Linux with Docker Engine (recommended). Docker Desktop on macOS or Windows works, with caveats: CPU numbers then refer to the Docker VM's virtual CPUs, and per-container throttling data isn't available. |
| CPU | **3 physical cores or more** to pin: one each for the API and PostgreSQL, plus one for the OS and checker. Smaller hosts run unpinned; see [CPU pinning](#2-cpu-pinning). |
| Memory | 4 GiB free (limits add up to 3 GiB: API 1, PostgreSQL 2). |
| Software | Docker with the Compose plugin (`docker compose`, supporting `up --wait`), Python 3.10+, Make, `curl`. No JDK or Gradle needed. |
| Network | Internet access for the first build (base images, Gradle dependencies). |
| Ports | 8080 (API) and 5432 (PostgreSQL) on `127.0.0.1`. Free them first. |

### Run it

From the repository root:

```sh
scripts/start.sh     # ~5-7 min the first time, ~3-4 min after
scripts/check.sh     # ~2-3 min
```

`scripts/start.sh` ends with the stack status. `scripts/check.sh` ends with the checker's verdict, a CPU and throttling summary per container, and the folder where everything was saved.

### What `scripts/start.sh` does

| Step | What happens | Takes |
|---|---|---|
| 1. Preflight | Checks Docker, Compose and Python. Creates the checker's `.env` from `.env.example` if missing (`BACKEND_BASE_URL=http://127.0.0.1:8080`). | seconds |
| 2. CPU layout | `scripts/cpu-layout.sh` reads the CPU topology Docker exposes and chooses whether and where to pin each container. The choice is written to `.stack.env`, which every other script reads. | seconds |
| 3. Build + training run | `scripts/train.sh` builds the image, then starts PostgreSQL and the API in AOT record mode. It sends ~11,000 training POSTs and ~10,000 GETs, plus a short over-capacity phase. | 1-2 min (+ build) |
| 4. AOT cache | Stops the API so the JVM writes its training data, deletes the training rows, and creates the AOT cache. | ~30 s |
| 5. Start for real | Rebuilds the image with the cache and starts PostgreSQL and the API. The API warms itself up (up to 90 s) and reports healthy only afterwards. The script waits for that. | ~2 min |
| 6. Verify | Fails if the API didn't start with its AOT cache. Prints `scripts/status.sh`: limits, CPU placement, AOT use and warm-up result. | seconds |

Expected end of the output (pinned):

```
CPU layout: pinned
CONTAINER                  STATE      CPUS      CPUSET         MEMORY     HEALTH
aot-eager-demo-api-1       running    1         2              1024 MiB   healthy
aot-eager-demo-postgres-1  running    1         4              2048 MiB   healthy

AOT cache and warm-up (from the container logs):
  api-1: Using AOT cache /app/aot/app.aot
  api-1: Warm-up done, serving traffic: JIT settled after ... rounds, ... calls ...
API health: UP at http://127.0.0.1:8080
```

### What `scripts/check.sh` does

1. **Preflight:** every service is healthy. It also warns if another load generator is running.
2. **`make doctor`, then `make check`.**
3. **Sampling while the checker runs,** once a second for every container: CPU used, how often and how long it was throttled (cgroup `cpu.stat`), and memory (`docker stats`).
4. **Saving** to `evaluations/<timestamp>-check/` (or the directory you pass):

| File | Contents |
|---|---|
| `check.txt`, `doctor.txt` | Checker output |
| `report/` | The checker's `report.json` (also kept under `check-results/`) |
| `throttling.txt` | CPU used and time throttled per container, whole run and burst, plus the API second by second during the burst |
| `cpustat.txt`, `dockerstats.txt` | Raw per-second samples |
| `containers.txt` | Each container's limits, CPU placement and end state (exit code, OOM-killed) |
| `<container>.log` | Every container's log, including the warm-up result |
| `layout.env`, `commit.txt` | The CPU layout and the git commit that was tested |

### What to look at

| Metric | Where | Measured run |
|---|---|---|
| All checks pass | `check.txt` | `Checks: 5 passed, 0 failed` |
| On-time `202`s in the load test | `check.txt` (SLA line) | 99.92% (target > 95%) |
| Load-test latency | `report/report.json`, `checks.mixedHealthy.requestElapsedMs` | p50 5.7 ms, p95 13.0 ms, p99 20.1 ms |
| API never throttled | `throttling.txt` | API `0 ms throttled` during the burst |
| Memory stays flat, no OOM | `dockerstats.txt`, `containers.txt` | API 405–429 MiB; all containers `oom_killed=false` |
| API started warm | `<api container>.log` | `Using AOT cache` and `Warm-up done` before the check |

### Repeat, reset, stop

```sh
scripts/check.sh                          # run again (fresh event IDs each run)
scripts/reset.sh --yes && scripts/start.sh  # run from an empty database (deletes stored events)
scripts/status.sh                         # what's running
scripts/stop.sh                           # stop; containers, data and the cache are kept
scripts/start.sh --no-train               # start again without retraining (same build only)
```

Retrain (`scripts/start.sh`) after any code change, because an AOT cache only matches the exact jars it was trained on. With a stale cache, the API still starts, but it logs a warning and loses the cache's benefit.

---

## 2. CPU pinning

### Mechanism

Each container has three separate CPU controls:

| Control | Set in | Effect |
|---|---|---|
| `cpus: 1.0` | `compose.yaml` (API), `compose.db.yaml` (PostgreSQL) | **The limit.** CFS quota: at most 1 CPU-second per second, enforced per 100 ms period. Always applied. |
| `cpuset` | `compose.pinned.yaml` | **Placement.** Which logical CPU(s) the container may run on. |
| `cpu_shares: 262144` | `compose.pinned.yaml` | **Priority.** Highest CPU weight (cgroup v2 `cpu.weight` 10000) when CPUs are contended. |

Pinning changes no limit. It only decides where each container's CPU time runs.

### Why it matters

- **A container that uses up its quota early in a 100 ms period is frozen for the rest of it.** Requests that arrive during the freeze miss 35 ms.
- **Unpinned, the API's threads spread over all cores.** They run at a lower clock, and when other load on the host delays them, they catch up in parallel and run out of quota sooner.
- **Pinned to one CPU, the API can never exceed its quota,** so it's never throttled.
- **Measured on the same build, with other CPU-heavy containers on the host:**

| `make check` load test | Pinned | Unpinned |
|---|---|---|
| On-time `202`s | **99.92%** | 17.2% |
| p95 | 13.0 ms | 148.9 ms |
| API throttled during the burst | 0 ms | 7.8 s |

### How the layout is chosen (`scripts/cpu-layout.sh`)

1. **Read the topology inside a throwaway container** (`postgres:17`): the CPUs containers may use, and each one's package and core id. On Docker Desktop that's the Docker VM's virtual CPUs.
2. **Group logical CPUs into physical cores.** It handles both numbering styles: siblings adjacent (core *k* = CPUs 2*k*, 2*k*+1) or split (core *k* = CPUs *k*, *k*+*N*).
3. **Reserve the core holding the lowest-numbered CPU** for the OS and the checker.
4. **Give the next cores to the API and PostgreSQL,** using one hardware thread of each. The second thread stays unused by the stack. That needs 3 physical cores.
5. **Fall back to unpinned if there are too few cores**, with a warning (`--pin auto`, the default); `--pin on` fails instead.

Preview it without starting anything:

```sh
scripts/cpu-layout.sh               # what start.sh would choose
scripts/cpu-layout.sh --pin off     # explicitly unpinned
```

On an 8-core host with adjacent siblings it prints:

```
CPU topology seen by containers: 16 logical CPUs on 8 physical cores
CPU pinning: ON (one physical core each; the second hardware thread of each pinned core stays unused by the stack)
  API        -> CPU 2
  PostgreSQL -> CPU 4
  left for the OS and checker: CPUs 0,1,6,7,8,9,10,11,12,13,14,15
```

Notes:
- **`compose.db.yaml` holds the database limits.** The overlay adds placement and priority to its `postgres` service, and its 1 CPU / 2 GiB limits still come from that file.
- **To set CPUs by hand,** write `PIN_MODE=pinned`, `COMPOSE_FILE=compose.yaml:compose.pinned.yaml`, `API_CPUSET` and `POSTGRES_CPUSET` into `.stack.env`, then run `scripts/train.sh`.
- **On a host with fewer than 3 physical cores,** the stack runs unpinned and the load test may miss the 95% target, especially with other load on the host.

---

## 3. API and database on separate machines

On separate machines, the API gets its own VM's CPUs, which provides the same isolation as pinning. The procedure is to build and train the image once on a Linux machine, ship it, then run the container with the same limits.

```mermaid
flowchart LR
    subgraph H0["Host A: database + checker"]
        DB[("PostgreSQL<br/>compose.db.yaml<br/>127.0.0.1:5432")]
        CHK["make check"]
    end
    subgraph H1["Host B"]
        API["events-api<br/>--cpus=1 --memory=1g<br/>:8080"]
    end
    CHK -->|"POST/GET /events :8080"| API
    API -->|"JDBC via tunnel or forward to :5432"| DB
```

### Machine choice

- **Use dedicated-vCPU instances, not burstable or shared-core types.** On burstable types the CPU is throttled once credits run out, which looks exactly like the throttling pinning prevents.
- **Give the API host 2 vCPUs** and limit the container to 1 (`--cpus=1`), so the OS and Docker don't compete with it.
- **Keep both hosts in one zone.** Network round trips count toward the 35 ms target.
- **Database host:** 2+ vCPUs and 4 GiB. Run the checker there too. That's the simplest setup, since `make doctor` expects Docker and the Compose files.

### 3.1 Build and train the image (once, on any Linux machine with Docker)

```sh
scripts/start.sh      # builds, trains the AOT cache into the image, verifies it
scripts/stop.sh
docker save events-api:local | gzip > events-api.tar.gz
```

Copy `events-api.tar.gz` to the API host and run `gunzip -c events-api.tar.gz | docker load`. Or tag and push the image to a registry you control.

**The AOT cache is inside the image,** and the image checks its cache against its jars at startup, so it works on any host that runs the same image. Look for `Using AOT cache /app/aot/app.aot` in the container's log. If the JVM can't use the cache on a different CPU model, the API still runs and warms up, just without the cache.

### 3.2 Database (host A)

```sh
docker compose -f compose.db.yaml up -d --wait postgres
```

The file publishes PostgreSQL on `127.0.0.1:5432` only. To reach it from the API host, use one of:

- **SSH tunnel** (encrypted; recommended). Run this on the API host:
  ```sh
  ssh -fN -L 5432:127.0.0.1:5432 user@host-a
  ```
  The API container then uses `--network host` and `DB_URL=jdbc:postgresql://127.0.0.1:5432/events`.
- **TCP forward on host A,** only inside a private network or VPC where port 15432 is firewalled to the API host:
  ```sh
  docker run -d --name db-forward --network host alpine/socat tcp-listen:15432,fork,reuseaddr tcp:127.0.0.1:5432
  ```
  The API container then uses `DB_URL=jdbc:postgresql://<host-a>:15432/events`.

The API creates its tables at startup, so there's nothing to initialize.

### 3.3 API (host B)

```sh
docker run -d --name api --network host \
  --cpus=1 --memory=1g --memory-swap=1g \
  -e DB_URL=jdbc:postgresql://127.0.0.1:5432/events -e DB_USER=events -e DB_PASSWORD=events \
  events-api:local
```

With `--network host`, the API listens on port 8080 on all of host B's interfaces. Allow 8080 from host A only. It reports healthy after its warm-up (up to 90 s); until then, `/events` answers `503`:

```sh
until curl -fsS http://<host-b>:8080/actuator/health; do sleep 5; done
```

### 3.4 Run the checker (host A)

```sh
printf 'BACKEND_BASE_URL=http://<host-b>:8080\n' > .env
make doctor
make check
```

For a run from an empty database, stop the API container, then run `docker compose -f compose.db.yaml --profile '*' down --volumes` and start again from 3.2.

### 3.5 Verify the limits

On the API host:

```sh
docker inspect api --format '{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.HostConfig.MemorySwap}}'
# 1000000000 1073741824 1073741824
```

---

## 4. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `scripts/start.sh` says pinning is OFF | Fewer than 3 physical cores visible to Docker. Use a larger host or separate machines. Expect a lower on-time rate unpinned. |
| `Bind for 127.0.0.1:8080 failed` | Something else uses the port. Stop it, or set `API_PORT` / `POSTGRES_PORT` and the checker's `BACKEND_BASE_URL` to match. |
| The API logs `WARNING: the AOT cache was trained on a different build` | The code changed since training. Run `scripts/start.sh` to retrain. |
| `make check` fails "Mixed payloads…" with a low SLA | Check `throttling.txt`: API throttling means CPU contention (unpinned, burstable VM, other load on the host). Also check that nothing else ran during the test, and that the API started with its AOT cache and finished warm-up. |
| `make check` fails a lookup with `verificationTimeout` | The API didn't return the complete result within the window. Check the API log for database errors or `503`s. |
| No throttling data in `scripts/check.sh` output | The host can't read container cgroups (Docker Desktop, or a non-standard cgroup layout). The check itself is unaffected. |
