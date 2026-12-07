#!/usr/bin/env bash
# Starts the whole stack, ready for `scripts/check.sh` (or `make check`):
#   1. checks the tools and the checker configuration (.env),
#   2. chooses the CPU layout for this Docker host and records it in .stack.env,
#   3. builds the API image, trains its AOT cache and starts PostgreSQL and the API
#      (scripts/train.sh), waiting until the API has finished its startup warm-up,
#   4. prints the stack status (limits, CPU placement, AOT cache use, warm-up results).
#
#   scripts/start.sh                 # pin CPUs if the host has enough physical cores, else unpinned
#   scripts/start.sh --pin off       # never pin
#   scripts/start.sh --pin on        # pin, or fail if the host can't give each container its own core
#   scripts/start.sh --no-train      # skip AOT training (faster; only valid if the caches match the build)
#
# Takes about 5-7 minutes the first time (image downloads and Gradle build), about 3-4 minutes after.
source "$(dirname "$0")/lib.sh"

pin=auto
train=1
while (( $# )); do
    case "$1" in
        --pin) pin="${2:?--pin needs auto, on or off}"; shift 2 ;;
        --no-train) train=0; shift ;;
        -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
        *) die "unknown argument: $1" ;;
    esac
done
require_tools

if [[ ! -f .env ]]; then
    cp .env.example .env
    log "Created .env from .env.example (checker configuration: BACKEND_BASE_URL=http://127.0.0.1:8080)"
fi

log "Choosing the CPU layout (--pin $pin)"
layout=$(scripts/cpu-layout.sh --pin "$pin" --env)
{
    echo "# Written by scripts/start.sh on $(date -Iseconds). Read by the other scripts; delete to reset."
    echo "$layout"
} > "$STACK_ENV"
load_stack_env

if (( train )); then
    scripts/train.sh
else
    log "Starting the stack without retraining the AOT caches (waits for warm-up)"
    stack up -d --build --wait --remove-orphans
fi

scripts/status.sh
log "Ready. Run the checker with: scripts/check.sh"
