#!/usr/bin/env bash
# Builds the API, trains a JVM AOT cache (classes + method profiles) for it on realistic traffic, then
# starts the stack using it. Normally run by scripts/start.sh, which first chooses the CPU layout; on
# its own it uses the layout recorded in .stack.env (unpinned if there is none).
#
# The cache is written to api/src/main/resources/aot/app.aot via a bind mount. The JVM rejects a
# cache whose jars differ (size or modification time) from the ones it was trained on, so a cache
# belongs to exactly one build: rerun this after every code change.
source "$(dirname "$0")/lib.sh"
require_tools
load_stack_env

AOT_DIR=api/src/main/resources/aot
# The training overlay goes on top of whichever files the layout uses (compose.yaml, plus
# compose.pinned.yaml when pinned).
TRAIN=(env "COMPOSE_FILE=$COMPOSE_FILE:compose.aot-train.yaml" docker compose --profile postgres)
export BACKEND_BASE_URL="${BACKEND_BASE_URL:-http://127.0.0.1:${API_PORT:-8080}}"

log "Removing any previous AOT cache"
rm -f "$AOT_DIR/app.aot" "$AOT_DIR/app.aot.stamp" "$AOT_DIR/app.aotconf"

log "Building the image and starting the API in AOT record mode"
# Warm-up runs first (up to 90 s).
"${TRAIN[@]}" up -d --build --wait api

log "Driving one training load burst plus a bounded over-capacity phase"
if ! python3 scripts/aot_training_load.py; then
    warn "Training traffic fell short; stopping without creating a cache."
    "${TRAIN[@]}" stop api
    exit 1
fi

log "Stopping the API so the JVM writes its training data"
"${TRAIN[@]}" stop api
[[ -f "$AOT_DIR/app.aotconf" ]] || die "No training data at $AOT_DIR/app.aotconf; check: docker compose logs api"

log "Deleting the training appends"
"${TRAIN[@]}" exec -T postgres psql -U events -d events -c \
    "DELETE FROM appends WHERE event_id LIKE 'aot-training-%'"

log "Creating the AOT cache"
"${TRAIN[@]}" run --rm --no-deps -e AOT_MODE=create api

log "Rebuilding and starting the stack with the AOT cache (waits for warm-up)"
# Reuses the trained image's jar layers from the build cache; only the cache layer is new.
# --remove-orphans removes containers of services no longer defined.
# AOT_MODE=auto so the check below verifies the new cache even if scripts/aot.sh turned it off.
AOT_MODE=auto stack up -d --build --wait --remove-orphans
# No grep -q: exiting at the first match would SIGPIPE `logs`, which fails the pipeline under pipefail.
if ! stack logs api | grep 'Using AOT cache' > /dev/null; then
    die "The API started without its AOT cache (its jars don't match the trained build). Check: docker compose --profile postgres logs api"
fi
log "$(du -h "$AOT_DIR/app.aot" | cut -f1) AOT cache in use by the API"
