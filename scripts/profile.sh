#!/usr/bin/env bash
# Profiles CPU and heap allocations in the API container under the load-test schedule, and writes a
# CPU flamegraph and a memory flamegraph.
#
# Runs an isolated stack (Compose project "prof", its own database volume and ports) with
# compose.profile.yaml: the real 1 CPU for the API (PROFILE_CPUS to change) and async-profiler mounted in. Once the API has
# warmed up and is healthy, it attaches async-profiler to the JVM for DURATION seconds while
# scripts/profile_load.py drives the checker's load schedule. Each recording becomes, in profiles/<timestamp>/:
#   <container>-cpu.html    CPU samples
#   <container>-alloc.html  heap allocations, sampled every ALLOC_INTERVAL bytes allocated (by bytes)
#   <container>-live.html   with LIVE=1 instead of -alloc: only sampled objects still alive when the
#                           recording stops, i.e. what is holding heap at that point
# plus a .collapsed file for each (input to scripts/profile_summary.py) and the raw .jfr.
#
#   scripts/profile.sh              # 2,000 req/s burst, 32 s recording
#   BURST=1500 scripts/profile.sh   # other burst rate; KEEP=1 leaves the stack running afterwards
#
# Uses the CPU layout recorded by scripts/start.sh (.stack.env). The profiling stack is pinned to the
# same CPUs as the regular stack, so stop the regular stack's load (it can stay idle) while profiling.
source "$(dirname "$0")/lib.sh"
require_tools
load_stack_env

AP_VERSION=4.0
AP_DIR=tools/async-profiler
DURATION="${DURATION:-32}"
BURST="${BURST:-2000}"
# Sampling settings. At 1 ms CPU sampling plus 512 KB allocation sampling, profiling doubled the
# API's CPU cost on its single CPU (14.3 vs 7.0 CPU-s for the same burst) and pushed it into
# overload, so the defaults are coarser.
CPU_INTERVAL="${CPU_INTERVAL:-10ms}"
ALLOC_INTERVAL="${ALLOC_INTERVAL:-4m}"
MEM_KIND=alloc
MEM_ARGS=(--alloc "$ALLOC_INTERVAL")
if [[ "${LIVE:-0}" == 1 ]]; then
    MEM_KIND=live
    MEM_ARGS+=(--live)
fi
OUT="profiles/$(date +%Y%m%d-%H%M%S)"
export IMAGE_TAG=prof API_PORT="${API_PORT:-18080}" POSTGRES_PORT="${POSTGRES_PORT:-15432}"
export BACKEND_BASE_URL="http://127.0.0.1:$API_PORT"
STACK=(env "COMPOSE_FILE=$COMPOSE_FILE:compose.profile.yaml" docker compose -p prof --profile postgres)

if [[ ! -x "$AP_DIR/bin/asprof" ]]; then
    echo "==> Downloading async-profiler $AP_VERSION"
    mkdir -p "$AP_DIR"
    curl -fsSL "https://github.com/async-profiler/async-profiler/releases/download/v$AP_VERSION/async-profiler-$AP_VERSION-linux-x64.tar.gz" \
        | tar -xz --strip-components=1 -C "$AP_DIR"
fi
mkdir -p "$OUT"
chmod 777 "$OUT"

echo "==> Starting the profiling stack (${PROFILE_CPUS:-1} CPU for the API); waits for warm-up"
"${STACK[@]}" up -d --build --wait

mapfile -t CONTAINERS < <("${STACK[@]}" ps --format '{{.Name}}' api)
# perf_events give the most accurate CPU samples (with kernel frames); ctimer works without them.
EVENT=cpu
if ! docker exec "${CONTAINERS[0]}" /opt/async-profiler/bin/asprof check -e cpu 1 > /dev/null 2>&1; then
    EVENT=ctimer
fi
echo "==> Profiling ${CONTAINERS[*]} for $DURATION s (CPU: $EVENT every $CPU_INTERVAL, memory: $MEM_KIND" \
    "every $ALLOC_INTERVAL) under a $BURST req/s burst"
# Per-second cgroup CPU accounting for every container, Postgres included, read from the host:
# usage, and how often and how long each was throttled (out of CPU quota for the rest of a period).
mapfile -t ALL_CONTAINERS < <("${STACK[@]}" ps --format '{{.Name}}')
CGROUPS=()
for c in "${ALL_CONTAINERS[@]}"; do
    CGROUPS+=("$c=/sys/fs/cgroup/system.slice/docker-$(docker inspect -f '{{.Id}}' "$c").scope/cpu.stat")
done
(
    while true; do
        now=$(date +%s.%N)
        for entry in "${CGROUPS[@]}"; do
            name=${entry%%=*}
            awk -v t="$now" -v c="$name" '{v[$1] = $2} END {print t, c, v["usage_usec"], v["nr_periods"], v["nr_throttled"], v["throttled_usec"]}' "${entry#*=}" 2>/dev/null
        done
        sleep 1
    done
) > "$OUT/cpustat.txt" &
sampler=$!
trap 'kill "$sampler" 2>/dev/null || true' EXIT

pids=()
for c in "${CONTAINERS[@]}"; do
    docker exec "$c" /opt/async-profiler/bin/asprof -e "$EVENT" -i "$CPU_INTERVAL" "${MEM_ARGS[@]}" -d "$DURATION" -o jfr \
        -f "/profiles/${OUT#profiles/}/$c.jfr" 1 > "$OUT/$c.asprof.log" 2>&1 &
    pids+=($!)
done
sleep 1
python3 scripts/profile_load.py --burst "$BURST" | tee "$OUT/load.txt"
for pid in "${pids[@]}"; do wait "$pid" || true; done
kill "$sampler" 2>/dev/null || true
python3 scripts/profile_throttling.py "$OUT/cpustat.txt" | tee "$OUT/throttling.txt"

echo "==> Writing flamegraphs to $OUT"
for c in "${CONTAINERS[@]}"; do
    if [[ -s "$OUT/$c.jfr" ]]; then
        "$AP_DIR/bin/jfrconv" --cpu --title "$c CPU ($EVENT, $BURST req/s burst)" "$OUT/$c.jfr" "$OUT/$c-cpu.html"
        "$AP_DIR/bin/jfrconv" --cpu -o collapsed "$OUT/$c.jfr" "$OUT/$c-cpu.collapsed"
        "$AP_DIR/bin/jfrconv" "--$MEM_KIND" --total --title "$c heap $MEM_KIND, bytes ($BURST req/s burst)" \
            "$OUT/$c.jfr" "$OUT/$c-$MEM_KIND.html"
        "$AP_DIR/bin/jfrconv" "--$MEM_KIND" --total -o collapsed "$OUT/$c.jfr" "$OUT/$c-$MEM_KIND.collapsed"
        echo "    $OUT/$c-cpu.html  $OUT/$c-$MEM_KIND.html"
    else
        echo "    $c: no recording (see $OUT/$c.asprof.log)" >&2
    fi
done
for c in "${CONTAINERS[@]}"; do
    docker inspect -f "$c exited={{.State.Status}} exit={{.State.ExitCode}}" "$c" | grep -v 'exited=running' || true
done

if [[ "${KEEP:-0}" != 1 ]]; then
    echo "==> Removing the profiling stack and its database volume"
    "${STACK[@]}" down --volumes > /dev/null 2>&1
fi
