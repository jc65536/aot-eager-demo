#!/usr/bin/env bash
# Removes the stack's containers AND its database volume (all stored events), for a run from an
# empty database. Keeps the images, the AOT caches and everything under evaluations/ and
# check-results/. Requires --yes, since the database data can't be recovered.
#
#   scripts/reset.sh --yes && scripts/start.sh
source "$(dirname "$0")/lib.sh"
[[ "${1:-}" == "--yes" ]] || die "this deletes the demo database data; rerun with --yes to confirm"
require_tools
load_stack_env
stack down --volumes --remove-orphans
log "Containers and database volume removed. Start again with scripts/start.sh."
