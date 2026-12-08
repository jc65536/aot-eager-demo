#!/usr/bin/env bash
# Shows the running stack: CPU layout, each container's limits and CPU placement, health, whether the
# API uses its AOT cache, and its startup warm-up result. Read-only.
source "$(dirname "$0")/lib.sh"
load_stack_env

echo "CPU layout: ${PIN_MODE:-unpinned (no .stack.env; started without scripts/start.sh)}"
echo "Compose files: $COMPOSE_FILE"
echo
printf '%-26s %-10s %-9s %-14s %-10s %s\n' CONTAINER STATE CPUS CPUSET MEMORY HEALTH
for c in $(stack ps -a --format '{{.Name}}'); do
    docker inspect -f '{{.Name}} {{.State.Status}} {{.HostConfig.NanoCpus}} {{.HostConfig.CpusetCpus}} {{.HostConfig.Memory}} {{if .State.Health}}{{.State.Health.Status}}{{else}}-{{end}}' "$c" \
        | awk '{ name=substr($1, 2); cpus=($3 > 0) ? $3 / 1e9 : "unlimited"; set=($4 == "") ? "any" : $4;
                 mem=($5 > 0) ? sprintf("%d MiB", $5 / 1048576) : "unlimited";
                 printf "%-26s %-10s %-9s %-14s %-10s %s\n", name, $2, cpus, set, mem, $6 }'
done
echo
echo "AOT cache and warm-up (from the container logs):"
stack logs api 2>/dev/null \
    | grep -E 'Using AOT cache|WARNING: the AOT cache|AOT cache disabled|Extra CPU load|Warm-up done' \
    | sed -E 's/^([a-z0-9-]+) +\| ([0-9T:.Z-]+ +INFO .* : )?/  \1: /' \
    | cut -c1-170 || true
echo
if curl -fsS -o /dev/null "http://127.0.0.1:${API_PORT:-8080}/actuator/health" 2>/dev/null; then
    echo "API health: UP at http://127.0.0.1:${API_PORT:-8080}"
else
    echo "API health: not UP yet at http://127.0.0.1:${API_PORT:-8080} (warm-up takes up to 90 s after start)"
fi
