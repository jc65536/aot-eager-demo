#!/usr/bin/env bash
# Runs the load test with the JFR sidecar (compose.jfr.yaml) attached, for each arm, each run from a
# freshly started JVM, arms interleaved:
#   0-none             no AOT cache, no warm-up traffic
#   1-aot              AOT cache (with -XX:+AOTCompileEagerly), no warm-up traffic
#   2-aot-skiptier2    AOT cache + -XX:+SkipTier2IfPossible + eager class initialization, no warm-up traffic
#   3-warmup           warm-up traffic, no AOT cache
#   4-aot-warmup       AOT cache + warm-up traffic (the normal setup)
#   5-aot-skiptier2-warmup  AOT cache + -XX:+SkipTier2IfPossible + eager class initialization + warm-up traffic
# Every arm reports healthy only once the JIT has gone quiet: with warm-up traffic while sending it,
# without by just waiting (see ApiWarmup). Then summarizes every recording with scripts/jfr_summary.py.
#
#   scripts/jit-study.sh            # 3 rounds of every arm (18 runs, about 55 minutes)
#   scripts/jit-study.sh 1          # 1 round
#   scripts/jit-study.sh 3 5        # 3 rounds of arm 5 only (arms by number)
#   STUDY=profiles/jit-study/<timestamp> scripts/jit-study.sh 3 5   # add the runs to an existing study
#
# Needs the stack from scripts/start.sh (with a trained AOT cache). Results:
#   profiles/jit-study/<timestamp>/<config>-<round>/   JFR output (recording.jfr, codelist-*.txt),
#                                                      check/ (scripts/check.sh output and report)
#   profiles/jit-study/<timestamp>/summary.md          scripts/jfr_summary.py over all runs
# Leaves the API running in its normal configuration.
source "$(dirname "$0")/lib.sh"
require_tools
load_stack_env

rounds="${1:-3}"
arms=("${@:2}")
(( ${#arms[@]} )) || arms=(0 1 2 3 4 5)
study="${STUDY:-profiles/jit-study/$(date +%Y%m%d-%H%M%S)}"
mkdir -p "$study"
export COMPOSE_FILE="$COMPOSE_FILE:compose.jfr.yaml"
api_logs() { stack logs --no-log-prefix api; }

SKIP_TIER2="-XX:+UnlockDiagnosticVMOptions -XX:+SkipTier2IfPossible"

# run <name> <AOT_MODE> <API_WARMUP_ENABLED> <API_EAGER_CLASSES> <JAVA_EXTRA_OPTS>
run() {
    local name=$1 dir="$study/$1"
    export AOT_MODE=$2 API_WARMUP_ENABLED=$3 API_EAGER_CLASSES=$4 JAVA_EXTRA_OPTS=$5
    local aot=$AOT_MODE config="AOT_MODE=$2 API_WARMUP_ENABLED=$3 API_EAGER_CLASSES=$4 JAVA_EXTRA_OPTS=\"$5\""
    log "$name: starting the API ($config)"
    stack up -d --no-build --wait --force-recreate api > /dev/null 2>&1 \
        || die "$name: the API didn't become healthy"
    local logs
    logs=$(api_logs)
    if [[ $aot == auto ]]; then
        grep -q 'Using AOT cache' <<< "$logs" && ! grep -q '\[error\]\[aot\]' <<< "$logs" \
            || die "$name: the API started without its AOT cache; run scripts/train.sh"
    else
        grep -q 'AOT cache disabled' <<< "$logs" || die "$name: the AOT cache wasn't turned off"
    fi
    if [[ $API_EAGER_CLASSES == true ]]; then
        grep -q 'Eager class initialization: ' <<< "$logs" || die "$name: no eager class initialization"
    fi

    stack --profile jfr up -d --no-deps jfr > /dev/null 2>&1
    local i recording=
    for (( i = 0; i < 60; i++ )); do
        recording=$(stack --profile jfr logs --no-log-prefix jfr 2>/dev/null | sed -n 's/^Recording to //p')
        [[ -n $recording ]] && break
        sleep 1
    done
    [[ -n $recording ]] || die "$name: the JFR sidecar didn't start recording"
    # Let JFR's own startup (class loading, compilation) finish before the load.
    sleep 5

    scripts/check.sh "$dir/check" > /dev/null 2>&1 || true
    # If the JVM died under the load, the sidecar (in its PID namespace) died with it: the recording is
    # lost, but cpu.txt and the start snapshots are already on disk.
    local api_state
    api_state=$(docker inspect -f '{{.State.Status}} exit={{.State.ExitCode}}' "$(stack ps -aq api)")
    stack --profile jfr stop jfr > /dev/null 2>&1
    mv "$recording"/* "$dir/" && rmdir "$recording"
    stack --profile jfr rm -f jfr > /dev/null 2>&1
    echo "$config" > "$dir/config.txt"
    grep -h 'Eager class initialization\|Warm-up done' <<< "$logs" | sed 's/.*: \(Eager\|Warm\)/\1/' >> "$dir/config.txt"
    if [[ $api_state != running* ]]; then
        echo "API died during the check ($api_state): $(api_logs | grep -m1 'Terminating due to\|OutOfMemoryError' || true)" \
            | tee -a "$dir/config.txt" >&2
    fi
    log "$name: $(grep -h 'SLA:' "$dir/check/check.txt" | sed 's/^ *//' || echo 'no SLA result (see check/check.txt)')"
}

arm() {
    case $1 in
        0) run "0-none-$2"                   off  false false "" ;;
        1) run "1-aot-$2"                    auto false false "" ;;
        2) run "2-aot-skiptier2-$2"          auto false true  "$SKIP_TIER2" ;;
        3) run "3-warmup-$2"                 off  true  false "" ;;
        4) run "4-aot-warmup-$2"             auto true  false "" ;;
        5) run "5-aot-skiptier2-warmup-$2"   auto true  true  "$SKIP_TIER2" ;;
        *) die "unknown arm: $1" ;;
    esac
}

for (( r = 1; r <= rounds; r++ )); do
    for a in "${arms[@]}"; do arm "$a" "$r"; done
done

log "Restoring the normal API"
unset AOT_MODE API_WARMUP_ENABLED API_EAGER_CLASSES JAVA_EXTRA_OPTS
load_stack_env
COMPOSE_FILE="${COMPOSE_FILE%:compose.jfr.yaml}" stack up -d --no-build --wait --force-recreate api > /dev/null 2>&1
python3 scripts/jfr_summary.py "$study" > "$study/summary.md"
log "Done: $study/summary.md"
