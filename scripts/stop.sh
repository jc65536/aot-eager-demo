#!/usr/bin/env bash
# Stops the stack's containers, keeping the containers, the database data and the AOT caches.
# Start again with `scripts/start.sh --no-train` (same build) or `scripts/start.sh` (after changes).
source "$(dirname "$0")/lib.sh"
require_tools
load_stack_env
stack stop
log "Stopped. Database data and AOT caches are kept."
