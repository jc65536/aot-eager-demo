package com.example.events.warmup;

import java.lang.management.CompilationMXBean;
import java.lang.management.ManagementFactory;
import java.time.Duration;

/**
 * Runs warm-up rounds until the JIT compiler goes quiet, so the service starts serving with its hot paths
 * already compiled. The AOT cache supplies classes and method profiles, but not compiled code: C2 still
 * compiles each hot method once it runs, and without warm-up that happens during the first real traffic.
 *
 * <p>Quiet means two consecutive rounds each spent at most {@code quietFraction} of their wall time in
 * JIT compilation (the JVM's accumulated compilation time, summed over compiler threads). Compilation is
 * asynchronous, so a round's compiles may finish during the next one; requiring two quiet rounds covers
 * that.
 */
public final class JitWarmup {
    /**
     * @param round how long each round of warm-up work runs
     * @param max give up waiting for quiet after this long
     * @param minRounds rounds to run even if the JIT is quiet from the start
     * @param quietFraction compile time per round, as a fraction of the round's wall time, that counts as quiet
     */
    public record Settings(Duration round, Duration max, int minRounds, double quietFraction) {}

    /**
     * @param calls warm-up operations performed (requests)
     * @param settled whether the JIT went quiet before {@code max}
     * @param lastRoundCompileMillis compile time added during the final round
     */
    public record Result(int rounds, long calls, long elapsedMillis, long compileMillis, long lastRoundCompileMillis,
            boolean settled) {
        @Override
        public String toString() {
            return (settled ? "JIT settled" : "JIT still compiling at the time limit") + " after " + rounds
                    + " rounds, " + calls + " calls, " + elapsedMillis + " ms; " + compileMillis
                    + " ms of compilation (" + lastRoundCompileMillis + " ms in the last round)";
        }
    }

    /** One round of warm-up work; runs for about {@code length} and returns the number of operations done. */
    @FunctionalInterface
    public interface Round {
        long run(Duration length) throws Exception;
    }

    private JitWarmup() {}

    public static Result run(Settings settings, Round round) throws Exception {
        CompilationMXBean jit = ManagementFactory.getCompilationMXBean();
        boolean timed = jit != null && jit.isCompilationTimeMonitoringSupported();
        long start = System.nanoTime();
        long deadline = start + settings.max().toNanos();
        long compileStart = timed ? jit.getTotalCompilationTime() : 0;
        long calls = 0;
        int rounds = 0;
        int quietRounds = 0;
        long lastCompile;
        boolean settled;
        while (true) {
            long roundStart = System.nanoTime();
            long compileBefore = timed ? jit.getTotalCompilationTime() : 0;
            calls += round.run(settings.round());
            rounds++;
            long wallMillis = Math.max(1, (System.nanoTime() - roundStart) / 1_000_000);
            lastCompile = timed ? jit.getTotalCompilationTime() - compileBefore : 0;
            quietRounds = lastCompile <= settings.quietFraction() * wallMillis ? quietRounds + 1 : 0;
            if (rounds >= settings.minRounds() && quietRounds >= 2) {
                settled = true;
                break;
            }
            if (System.nanoTime() >= deadline) {
                settled = false;
                break;
            }
        }
        long compiled = timed ? jit.getTotalCompilationTime() - compileStart : 0;
        return new Result(rounds, calls, (System.nanoTime() - start) / 1_000_000, compiled, lastCompile, settled);
    }
}
