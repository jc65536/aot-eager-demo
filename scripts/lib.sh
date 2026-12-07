# Shared helpers, sourced by the scripts in this directory. Not meant to be run directly.
#
# Every script runs from the repository root, and every `docker compose` call uses the Compose files
# chosen by scripts/start.sh, recorded in .stack.env: compose.yaml alone, or compose.yaml plus
# compose.pinned.yaml when the host has enough physical cores to give each container its own.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
STACK_ENV="$ROOT/.stack.env"

log() { printf '==> %s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

# Loads the CPU layout and Compose file list that start.sh recorded (exported, so docker compose
# and child processes see them). Without .stack.env, the stack is plain compose.yaml, unpinned.
load_stack_env() {
    if [[ -f "$STACK_ENV" ]]; then
        set -a
        # shellcheck disable=SC1090
        source "$STACK_ENV"
        set +a
    fi
    export COMPOSE_FILE="${COMPOSE_FILE:-compose.yaml}"
}

# docker compose for this stack (the Java services are in the postgres profile, like the database).
stack() { docker compose --profile postgres "$@"; }

# Host path of a container's cgroup v2 cpu.stat, for both the systemd and cgroupfs Docker drivers.
# Prints nothing if it can't be found (e.g. Docker Desktop, where cgroups live inside a VM).
cpu_stat_path() {
    local id
    id=$(docker inspect -f '{{.Id}}' "$1")
    local candidate
    for candidate in "/sys/fs/cgroup/system.slice/docker-$id.scope/cpu.stat" "/sys/fs/cgroup/docker/$id/cpu.stat"; do
        if [[ -r "$candidate" ]]; then
            echo "$candidate"
            return
        fi
    done
}

require_tools() {
    command -v docker > /dev/null || die "docker is not installed"
    docker info > /dev/null 2>&1 || die "the Docker daemon isn't reachable (docker info failed)"
    docker compose version > /dev/null 2>&1 || die "the Docker Compose plugin is missing (docker compose version failed)"
    command -v python3 > /dev/null || die "python3 is required (for the checker and the training load)"
}
