#!/usr/bin/env bash
# Prints the CPU layout the stack would use on this Docker host, without changing anything.
#
#   scripts/cpu-layout.sh                 # auto: pin if there are enough physical cores
#   scripts/cpu-layout.sh --pin off       # never pin
#   scripts/cpu-layout.sh --pin on        # pin, or fail if there aren't enough cores
#   scripts/cpu-layout.sh --env           # print only the .stack.env assignments (used by start.sh)
#
# The topology is read inside a throwaway container, so it reflects the CPUs Docker can actually
# assign (on Docker Desktop, the Docker VM's virtual CPUs).
source "$(dirname "$0")/lib.sh"

mode=auto
env_only=0
while (( $# )); do
    case "$1" in
        --pin) mode="${2:?--pin needs auto, on or off}"; shift 2 ;;
        --env) env_only=1; shift ;;
        -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
        *) die "unknown argument: $1" ;;
    esac
done
require_tools

# Logical CPUs available to containers, with their package and core ids.
topology=$(docker run --rm --entrypoint sh postgres:17 -c '
    cpus=$(cat /sys/fs/cgroup/cpuset.cpus.effective 2>/dev/null || cat /sys/devices/system/cpu/online)
    for range in $(echo "$cpus" | tr "," " "); do
        start=${range%-*}; end=${range#*-}
        i=$start
        while [ "$i" -le "$end" ]; do
            t=/sys/devices/system/cpu/cpu$i/topology
            echo "$i $(cat $t/physical_package_id 2>/dev/null || echo 0) $(cat $t/core_id 2>/dev/null || echo $i)"
            i=$((i + 1))
        done
    done')

if (( env_only )); then
    python3 scripts/cpu_layout.py --mode "$mode" <<< "$topology"
else
    python3 scripts/cpu_layout.py --mode "$mode" <<< "$topology" > /dev/null
fi
