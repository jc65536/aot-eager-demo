#!/usr/bin/env bash
# JFR sidecar (compose.jfr.yaml). Runs in the API's PID namespace, where the JVM is PID 1, and
# reaches the JVM's filesystem through /proc/1/root.
#   On start:   snapshot the compiled methods and the threads, start JFR, and sample every JVM
#               thread's CPU time every 100 ms (JFR's jdk.ThreadCPULoad leaves out the JIT compiler
#               threads and the VM thread, which are exactly the ones this study needs).
#   On SIGTERM (docker compose stop jfr): stop sampling, snapshot again, stop JFR, copy the
#               recording out.
set -euo pipefail
out=/out/$(date -u +%Y%m%d-%H%M%S)
mkdir -p "$out"
root=/proc/1/root

until jcmd 1 VM.version > /dev/null 2>&1; do sleep 1; done
cp /jfr/jit.jfc "$root/tmp/jfr-jit.jfc"
jcmd 1 Compiler.codelist > "$out/codelist-start.txt"
jcmd 1 Thread.print > "$out/threads-start.txt"
jcmd 1 JFR.start name=sidecar settings=/tmp/jfr-jit.jfc filename=/tmp/sidecar.jfr > /dev/null
date -u +%s.%N > "$out/started"

# cpu.txt: "T <unix time>" then one "<tid> <cpu ns>" line per thread (schedstat's first field: time
# on CPU in ns). Bash builtins only, so sampling forks nothing.
(
    while :; do
        echo "T $EPOCHREALTIME"
        for task in /proc/1/task/*; do
            read -r ns _ < "$task/schedstat" 2> /dev/null && echo "${task##*/} $ns"
        done
        sleep 0.1
    done
) > "$out/cpu.txt" &
sampler=$!
echo "Recording to profiles/jfr/${out#/out/}"

# Saves whatever it can: if the JVM has died (e.g. out of memory), jcmd fails and the recording is
# lost, but cpu.txt and the start snapshots are kept.
stop() {
    set +e
    kill "$sampler" 2> /dev/null
    date -u +%s.%N > "$out/stopped"
    if jcmd 1 VM.version > /dev/null 2>&1; then
        jcmd 1 Compiler.codelist > "$out/codelist-stop.txt"
        jcmd 1 Thread.print > "$out/threads-stop.txt"
        jcmd 1 JFR.stop name=sidecar > /dev/null && cp "$root/tmp/sidecar.jfr" "$out/recording.jfr"
        rm -f "$root/tmp/sidecar.jfr" "$root/tmp/jfr-jit.jfc"
    else
        echo "The JVM is gone; kept the CPU samples and the start snapshots, no recording"
    fi
    echo "Saved profiles/jfr/${out#/out/}"
    exit 0
}
trap stop TERM INT
sleep infinity &
wait $!
