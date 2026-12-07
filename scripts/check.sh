#!/usr/bin/env bash
# Runs the checker (`make doctor`, then `make check`) against the running stack, while
# sampling every container's CPU use, CPU throttling and memory once a second. Saves everything to
# evaluations/<timestamp>-check/ (or the directory given), then prints a summary.
#
#   scripts/check.sh                       # results in evaluations/<timestamp>-check/
#   scripts/check.sh evaluations/my-run    # results in a directory of your choice
#
# Saved: check.txt (checker output), report/ (the checker's report.json), throttling.txt (CPU used
# and time throttled per container), cpustat.txt and dockerstats.txt (raw per-second samples),
# containers.txt (limits, CPU placement, end state), <container>.log, layout.env, commit.txt.
source "$(dirname "$0")/lib.sh"
require_tools
load_stack_env

out="${1:-evaluations/$(date +%Y%m%d-%H%M%S)-check}"
mkdir -p "$out"

log "Preflight"
api=$(stack ps --format '{{.Name}}' api)
[[ -n "$api" ]] || die "the stack isn't running; start it with scripts/start.sh"
for c in $(stack ps --format '{{.Name}}'); do
    health=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$c")
    [[ "$health" == healthy || "$health" == none ]] || die "$c is $health; wait for warm-up (scripts/status.sh) or restart with scripts/start.sh"
done
others=$(pgrep -fa 'check[.]py|aot_training_load[.]py|profile_load[.]py' | grep -v pgrep || true)
[[ -z "$others" ]] || warn "another load generator is running; results will be distorted:"$'\n'"$others"

{ git log --oneline -1 2>/dev/null || true; } > "$out/commit.txt"
cp "$STACK_ENV" "$out/layout.env" 2>/dev/null || echo "PIN_MODE=unpinned (no .stack.env)" > "$out/layout.env"
: > "$out/containers.txt"
samples=()
for c in $(stack ps --format '{{.Name}}'); do
    docker inspect -f '{{.Name}} cpus={{.HostConfig.NanoCpus}} cpuset={{.HostConfig.CpusetCpus}} cpu_shares={{.HostConfig.CpuShares}} memory={{.HostConfig.Memory}} memswap={{.HostConfig.MemorySwap}}' "$c" >> "$out/containers.txt"
    path=$(cpu_stat_path "$c")
    [[ -n "$path" ]] && samples+=("$c=$path")
done
(( ${#samples[@]} )) || warn "can't read container cgroups from this host (e.g. Docker Desktop): no throttling data"

stop_file="$out/.stop"
rm -f "$stop_file"
( while [[ ! -f "$stop_file" ]]; do
    now=$(date +%s.%N)
    for entry in "${samples[@]}"; do
        awk -v t="$now" -v c="${entry%%=*}" '{v[$1]=$2} END {print t, c, v["usage_usec"], v["nr_periods"], v["nr_throttled"], v["throttled_usec"]}' "${entry#*=}" 2>/dev/null
    done
    sleep 1
  done ) > "$out/cpustat.txt" &
( while [[ ! -f "$stop_file" ]]; do
    echo "$(date +%T) $(docker stats --no-stream --format '{{.Name}}={{.CPUPerc}}/{{.MemUsage}}' $(stack ps -q) 2>/dev/null | tr '\n' ' ')"
    sleep 1
  done ) > "$out/dockerstats.txt" &
trap 'touch "$stop_file"' EXIT

log "make doctor"
NO_COLOR=1 make doctor | tee "$out/doctor.txt"
log "make check (about 2-3 minutes)"
set +e
NO_COLOR=1 make check 2>&1 | tee "$out/check.txt"
status=${PIPESTATUS[0]}
set -e
touch "$stop_file"
sleep 2
rm -f "$stop_file"

for c in $(stack ps -a --format '{{.Name}}'); do
    docker logs "$c" > "$out/$c.log" 2>&1 || true
    docker inspect -f '{{.Name}} end state: {{.State.Status}} exit={{.State.ExitCode}} oom_killed={{.State.OOMKilled}}' "$c" >> "$out/containers.txt"
done
latest=$(ls -td check-results/*/ 2>/dev/null | head -1)
[[ -n "$latest" ]] && cp -a "$latest" "$out/report"
if [[ -s "$out/cpustat.txt" ]]; then
    python3 scripts/profile_throttling.py "$out/cpustat.txt" > "$out/throttling.txt"
    log "CPU use and throttling per container (whole run / burst):"
    grep -vE '^   CPU' "$out/throttling.txt" | grep -v '^per second' || true
fi
log "Results saved in $out (make check exit status $status)"
exit "$status"
