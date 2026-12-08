#!/usr/bin/env bash
# Turns the API's use of its AOT cache on or off without rebuilding the image or retraining:
#   scripts/aot.sh off      # restart the API ignoring the cache (AOT_MODE=off)
#   scripts/aot.sh on       # restart the API using the cache again (AOT_MODE=auto)
#   scripts/aot.sh          # show the current setting
#
# The choice is recorded in .stack.env, so the other scripts keep it. scripts/start.sh rewrites
# .stack.env and so turns the cache back on; scripts/train.sh always verifies its new cache with it on.
# Only the API container is recreated (from the existing image), and it waits for the warm-up again.
source "$(dirname "$0")/lib.sh"
load_stack_env

case "${1:-}" in
    on) mode=auto ;;
    off) mode=off ;;
    "") echo "AOT cache: $([[ "${AOT_MODE:-auto}" == off ]] && echo off || echo on) (AOT_MODE=${AOT_MODE:-auto})"; exit 0 ;;
    *) die "usage: scripts/aot.sh [on|off]" ;;
esac
require_tools

touch "$STACK_ENV"
grep -v '^AOT_MODE=' "$STACK_ENV" > "$STACK_ENV.tmp" || true
echo "AOT_MODE=$mode" >> "$STACK_ENV.tmp"
mv "$STACK_ENV.tmp" "$STACK_ENV"
export AOT_MODE=$mode

log "Recreating the API with AOT_MODE=$mode (no rebuild; waits for warm-up)"
stack up -d --no-build --wait api

# No grep -q: exiting at the first match would SIGPIPE `logs`, which fails the pipeline under pipefail.
if [[ $mode == off ]]; then
    stack logs api | grep 'AOT cache disabled' > /dev/null || die "the API didn't report the cache as disabled"
    log "AOT cache off"
else
    stack logs api | grep 'Using AOT cache' > /dev/null \
        || die "the API started without its AOT cache (no cache in the image, or it doesn't match the jars); run scripts/train.sh"
    log "AOT cache on"
fi
