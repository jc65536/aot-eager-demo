# Why the AOT cache and the warm-up matter: a JIT study

This report measures what each startup optimization changes in the API's JIT compilation and CPU use, and why removing one costs on-time acks. It compares six arms on the default load profile: two 4 s bursts at 4,000 req/s, with a 5 s cooldown between them. The API has 1 CPU and a 35 ms ack deadline.

| Arm | AOT cache | `SkipTier2IfPossible` + eager class init | Warm-up traffic |
| --- | :---: | :---: | :---: |
| 0. No optimizations | | | |
| 1. AOT cache | ✓ | | |
| 2. AOT cache + SkipTier2 | ✓ | ✓ | |
| 3. Warm-up only | | | ✓ |
| 4. AOT cache + warm-up (the normal setup) | ✓ | | ✓ |
| 5. AOT cache + SkipTier2 + warm-up | ✓ | ✓ | ✓ |

## Summary

| Arm | On time, 3 runs (SLA: > 95%) | C2 methods when the load starts | C2 compiles in burst 1 | C2 share of the CPU in burst 1's first second | Gate opens after |
| --- | --- | ---: | ---: | ---: | ---: |
| 0. No optimizations | **0.01%, 0%, 0%**: out of heap every run | 406 | (lost) | 24% | 4 s |
| 1. AOT cache | 98.52%, 100%, 98.69% | 594 | 493 | 63% | 5 s |
| 2. AOT cache + SkipTier2 | 100%, 100%, 96.90% | 1,785 | 101 | 69% | 8 s |
| 3. Warm-up only | **1.17%**, **94.68%**, **94.09%**: all fail | 1,868 | 101 | 39% | 24–41 s |
| 4. AOT cache + warm-up | 99.31%, 100%, 100% | 2,226 | 16 | 11% | 29–36 s |
| 5. AOT cache + SkipTier2 + warm-up | 100%, 100%, 98.14% | 2,243 | 9 | 13% | about 25 s |

- **No optimizations (arm 0) doesn't survive the load.** All request code starts in the interpreter. The JIT compilers take about half the CPU, and requests fall behind from the first 100 ms. The API keeps every waiting request in memory, so the heap fills, garbage collection takes 64% and then 95% of the CPU, and the JVM dies with `OutOfMemoryError` 5–8 s into the load.
- **Without the AOT cache (arm 3), warm-up isn't enough.** Warm-up leaves 1,868 methods compiled by C2, but the burst exercises paths warm-up never reached. In the first second, C1 makes about 200 compilations (arm 4: 15), and C2 compiles or recompiles about 60 methods. For 0.4 s almost nothing is on time. One run never recovered: it collapsed into deoptimizations and 1 s GC pauses and ended at 1.17%.
- **Without warm-up (arm 1), the AOT cache keeps the API on time, but the C2 work moves into the burst.** The cache's eager compiles give the request paths C1 code from the start. But C2 compiles about 490 methods during burst 1 and takes about 60% of the CPU for 3 s. Requests need only about 20% of the CPU on this machine, so they keep up after the first 100–200 ms. On a slower machine, that headroom shrinks.
- **SkipTier2 with eager class initialization (arm 2) moves most of that C2 work back before the gate.** It starts the load with three times as much C2 code as arm 1 (1,785 against 594 methods), and burst 1 needs a fifth of the C2 compiles (101 against 493). The cost is 3 s more before the gate opens (8 s against 5 s). Burst 1 still begins with about 1 s of C2 work, mostly on request paths that never ran before traffic. Requests stayed on time through it. Arm 2's one miss, in run 3, was in burst 2 and doesn't look JIT-related (see [Results](#2-on-time-acks)).
- **The normal setup (arm 4) leaves almost nothing to compile.** Burst 1 triggers 16 C2 compiles, and the JIT uses about a tenth of the CPU in its first second.
- **Adding SkipTier2 and eager class init to it (arm 5) mostly shortens startup.** The gate opens after about 25 s instead of 29–36 s, because warm-up settles sooner (24 rounds; arm 4 took 29–36). The load starts with the same C2 code (2,243 against 2,226 methods), and burst 1 needs 9 C2 compiles instead of 16. Burst 1 was on time throughout in all three runs. Run 3 missed some requests in burst 2, with the same signature as arm 2's run 3 miss, which isn't JIT-related.

## Setup

**Machine:**
- MacBook Pro (Mac16,6, Apple M4 Max, 64 GB), running Docker Desktop with 16 CPUs and 8 GB for its VM.
- The API is pinned to one CPU and PostgreSQL to another (`compose.pinned.yaml`).
- The API runs Temurin 27.0.1.1 with Serial GC and a 616 MiB heap, inside its 1 CPU / 1 GiB limits.
- The JVM uses one C1 and one C2 compiler thread, its default for 1 CPU.

**Load:** the checker's default profile (`harness.py`, `LOAD_PROFILE`):

| Phase | Rate | Duration |
| --- | ---: | ---: |
| Burst 1 | 4,000 req/s | 4 s |
| Cooldown | 100 req/s | 5 s |
| Burst 2 | 4,000 req/s | 4 s |
| Reduce | 100 req/s | 5 s |
| Finish | 1 req/s | 3 s |

That's 33,003 requests in total. More than 95% must be acknowledged within 35 ms, which allows 1,650 bad requests.

**Arms:** each arm is a set of environment settings for the API container (`scripts/jit-study.sh`). The image and the AOT cache are the same in every arm.
- **AOT cache:** `AOT_MODE=auto`, which starts the JVM with `-XX:AOTCache=… -XX:+AOTCompileEagerly`. `AOT_MODE=off` starts it without the cache.
- **Warm-up:** `API_WARMUP_ENABLED`. With it, the API sends itself load-test-like traffic until the JIT goes quiet (two 1 s rounds with under 5% of the time spent compiling). Without it, the API waits for the same quiet condition but sends nothing. So in every arm, the compiles queued at startup finish before the gate opens and real traffic arrives.
- **SkipTier2 + eager class init (arms 2 and 5):** `JAVA_EXTRA_OPTS="-XX:+UnlockDiagnosticVMOptions -XX:+SkipTier2IfPossible"` and `API_EAGER_CLASSES=true`. This follows the fulfillment-queries JIT A/B test (T1 arm), with two differences: the API keeps the JVM's default compiler thread count for 1 CPU, and the class list comes from this JVM's own class-loading log rather than a fixed allowlist.

**How eager class init works:**
1. The JVM queues a trained method's eager compile only once every class that method depended on in training is initialized.
2. The AOT cache loads and links its classes at startup but doesn't initialize them.
3. With `API_EAGER_CLASSES=true`, `entrypoint.sh` adds `-Xlog:class+load` to the JVM's options, writing to a file inside the container.
4. Before the gate opens, the API reads that log and initializes every class whose source is the AOT cache (`EagerClassInit`). It skips hidden classes such as lambdas, which can't be looked up by name. No artifact from training is used.
5. On this build, it initializes 8,750 classes in about 0.5 s, with no failures.
6. With `SkipTier2IfPossible`, a trained method whose dependencies are all initialized is compiled straight at C2 (tier 4) instead of C1 tier 2 first.

**Runs:**
- Arms 0–4: 3 rounds, with the arms interleaved: 0, 1, 2, 3, 4, then repeat.
- Arm 5: 3 runs in a row, after the other arms had finished (see [Caveats](#caveats)).
- Every run starts from a freshly started JVM and is measured with `scripts/check.sh`.
- The database isn't reset between runs, so it grows by about 33,000 appends per run.

**Instrumentation:** a JFR sidecar (`compose.jfr.yaml`, `jfr/`) attaches to the running API with `jcmd` after the gate opens. It doesn't use `-XX:StartFlightRecording`: adding JFR at launch changes the JVM's module set, and the JVM then rejects the AOT cache. The sidecar collects:
- **JFR events:** compilations with their tier, deoptimizations, class loading, GC and safepoints.
- **Thread CPU:** every JVM thread's CPU time, sampled every 100 ms from `/proc/<tid>/schedstat`. JFR's own per-thread CPU events leave out the compiler threads and the VM thread, which are the ones this study needs.
- **Compiled-code snapshots:** `jcmd Compiler.codelist` when the recording starts, just before the load, and again after the check. Each lists every compiled method with its tier.

`scripts/jfr_summary.py` cuts all of it into load windows. Its full output for this study is in [data/summary.md](data/summary.md), and each run's settings are in [data/runs.txt](data/runs.txt).

The JIT tiers, for reference:

| Tier | Compiler | Code |
| ---: | --- | --- |
| 0 | — | Interpreter |
| 1 | C1 | No profiling; for trivial methods |
| 2 | C1 | Light profiling |
| 3 | C1 | Full profiling; the slowest compiled code, which collects the profile C2 needs |
| 4 | C2 | Optimized |

## Results

### 1. Burst 1, per 100 ms

One figure per arm, laid out by whether the API sends itself warm-up traffic (columns) and how it starts (rows). In each, the top panel is the API's CPU by thread group, the mean of the 3 runs, and the bottom panel is the share of requests acknowledged within 35 ms, one line per run. All figures share the same axes. The tables below give the same data in numbers.

![Legend](figures/timeline-legend.png)

| | No warm-up traffic | Warm-up traffic |
| --- | --- | --- |
| **No AOT cache** | ![API CPU by thread group and on-time acks around the start of burst 1, arm 0](figures/timeline-0-none.png) | ![API CPU by thread group and on-time acks around the start of burst 1, arm 3](figures/timeline-3-warmup.png) |
| **AOT cache** | ![API CPU by thread group and on-time acks around the start of burst 1, arm 1](figures/timeline-1-aot.png) | ![API CPU by thread group and on-time acks around the start of burst 1, arm 4](figures/timeline-4-aot-warmup.png) |
| **AOT cache + SkipTier2 + eager class init** | ![API CPU by thread group and on-time acks around the start of burst 1, arm 2](figures/timeline-2-aot-skiptier2.png) | ![API CPU by thread group and on-time acks around the start of burst 1, arm 5](figures/timeline-5-aot-skiptier2-warmup.png) |

### 2. On-time acks

| Run | Whole load | Burst 1, first 1 s | Burst 1, rest | Cooldown | Burst 2 | Rest |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0-none-1 | 0.01% | 0.1% | 0.0% | 0.0% | 0.0% | 0.0% |
| 0-none-2 | 0.00% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| 0-none-3 | 0.00% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| 1-aot-1 | 98.52% | 87.8% | 100% | 100% | 100% | 100% |
| 1-aot-2 | 100% | 100% | 100% | 100% | 100% | 100% |
| 1-aot-3 | 98.69% | 89.2% | 100% | 100% | 100% | 100% |
| 2-aot-skiptier2-1 | 100% | 100% | 100% | 100% | 100% | 100% |
| 2-aot-skiptier2-2 | 100% | 100% | 100% | 100% | 100% | 100% |
| 2-aot-skiptier2-3 | 96.90% | 99.0% | 100% | 100% | 93.9% | 100% |
| 3-warmup-1 | 1.17% | 3.0% | 2.1% | 0.0% | 0.0% | 0.0% |
| 3-warmup-2 | 94.68% | 56.1% | 100% | 100% | 100% | 100% |
| 3-warmup-3 | 94.09% | 51.3% | 100% | 100% | 100% | 100% |
| 4-aot-warmup-1 | 99.31% | 99.4% | 98.3% | 100% | 100% | 100% |
| 4-aot-warmup-2 | 100% | 100% | 100% | 100% | 100% | 100% |
| 4-aot-warmup-3 | 100% | 100% | 100% | 100% | 100% | 100% |
| 5-aot-skiptier2-warmup-1 | 100% | 100% | 100% | 100% | 100% | 100% |
| 5-aot-skiptier2-warmup-2 | 100% | 100% | 100% | 100% | 100% | 100% |
| 5-aot-skiptier2-warmup-3 | 98.14% | 100% | 100% | 100% | 96.2% | 100% |

- **Arm 0** died of `OutOfMemoryError: Java heap space` in every run, 5–8 s into the load, at the end of burst 1 or early in the cooldown.
- **Arm 2 run 3 and arm 5 run 3** both dipped in burst 2: 10.1–10.9 s from the load start in arm 2, and 10.7–11.7 s in arm 5, down to 66% on time per 100 ms. Neither came with any compile activity or a GC pause over 3 ms, and the API's CPU stayed at 60–75%, so neither was the JIT. Arm 2's coincided with a PostgreSQL checkpoint, but arm 5's didn't (the last checkpoint had finished about 30 s earlier), so the checkpoint doesn't explain both. The cause is unknown.

### 3. Ack latency in burst 1

Laid out as in section 1. In each figure, the top panel shows how long burst 1's acknowledged requests took, as a share of all 16,000 requests per bin, on log-spaced bins (4 per doubling), one line per run. The checker gives up on a request at 35 ms, so slower latencies aren't known. The bottom panel shows every burst-1 request by outcome.

![Legend](figures/latency-legend.png)

| | No warm-up traffic | Warm-up traffic |
| --- | --- | --- |
| **No AOT cache** | ![Ack latency histogram and outcomes of burst 1's requests, arm 0](figures/latency-0-none.png) | ![Ack latency histogram and outcomes of burst 1's requests, arm 3](figures/latency-3-warmup.png) |
| **AOT cache** | ![Ack latency histogram and outcomes of burst 1's requests, arm 1](figures/latency-1-aot.png) | ![Ack latency histogram and outcomes of burst 1's requests, arm 4](figures/latency-4-aot-warmup.png) |
| **AOT cache + SkipTier2 + eager class init** | ![Ack latency histogram and outcomes of burst 1's requests, arm 2](figures/latency-2-aot-skiptier2.png) | ![Ack latency histogram and outcomes of burst 1's requests, arm 5](figures/latency-5-aot-skiptier2-warmup.png) |

Percentiles are over all burst-1 requests; "> 35" means the percentile falls among the missed requests.

| Run | p50 | p90 | p99 | p99.9 | Missed: timed out / late / never sent / error |
| --- | ---: | ---: | ---: | ---: | --- |
| 0-none-1 | > 35 | > 35 | > 35 | > 35 | 15,103 / 0 / 241 / 653 |
| 0-none-2 | > 35 | > 35 | > 35 | > 35 | 15,154 / 1 / 133 / 712 |
| 0-none-3 | > 35 | > 35 | > 35 | > 35 | 15,526 / 0 / 0 / 474 |
| 1-aot-1 | 2.5 ms | 3.5 ms | > 35 | > 35 | 475 / 12 / 0 / 0 |
| 1-aot-2 | 2.5 ms | 3.3 ms | 19.6 ms | 31.1 ms | none |
| 1-aot-3 | 2.5 ms | 3.5 ms | > 35 | > 35 | 418 / 14 / 0 / 0 |
| 2-aot-skiptier2-1 | 1.2 ms | 3.2 ms | 9.6 ms | 24.4 ms | none |
| 2-aot-skiptier2-2 | 1.0 ms | 3.2 ms | 8.8 ms | 14.9 ms | none |
| 2-aot-skiptier2-3 | 1.1 ms | 3.2 ms | 22.2 ms | > 35 | 26 / 15 / 0 / 0 |
| 3-warmup-1 | > 35 | > 35 | > 35 | > 35 | 9,178 / 454 / 5,983 / 0 |
| 3-warmup-2 | 1.0 ms | > 35 | > 35 | > 35 | 1,743 / 13 / 0 / 0 |
| 3-warmup-3 | 1.0 ms | > 35 | > 35 | > 35 | 1,913 / 35 / 0 / 0 |
| 4-aot-warmup-1 | 1.0 ms | 15.6 ms | > 35 | > 35 | 89 / 140 / 0 / 0 |
| 4-aot-warmup-2 | 0.8 ms | 1.5 ms | 7.9 ms | 23.8 ms | none |
| 4-aot-warmup-3 | 0.9 ms | 1.7 ms | 10.5 ms | 21.7 ms | none |
| 5-aot-skiptier2-warmup-1 | 0.9 ms | 1.7 ms | 5.9 ms | 20.6 ms | none |
| 5-aot-skiptier2-warmup-2 | 0.9 ms | 1.6 ms | 5.5 ms | 22.0 ms | none |
| 5-aot-skiptier2-warmup-3 | 0.8 ms | 1.6 ms | 5.7 ms | 15.4 ms | none |

- **Compiled request code acks in about 0.85 ms.** That's the single peak of arms 4 and 5, and the latency every arm settles at once its JIT work is done.
- **While C2 is busy, a request takes about 2.6 ms instead.** That's the second peak of arms 1, 2 and 3. In arm 1, the median per 250 ms stays at 2.6–2.9 ms for the first 3 s of the burst, while C2 takes about 60% of the CPU. It drops to 0.9 ms as soon as C2 finishes. Arm 2's C2 work ends after about 1.2 s, so fewer of its requests are in that peak. On one CPU, requests share it with the compiler, so they take about three times as long, but still far under 35 ms.
- **The misses come from backlogs, not slow requests.** Very few acks land between 5 and 35 ms in any arm. A request is either served in a few milliseconds or waits behind a queue until the client gives up. Arm 4 run 1 is the exception: its 1 s hiccup around 1 s into the burst spread acks over 5–35 ms, with 140 replies arriving just after the deadline.
- **Arm 5 has the tightest tail:** p99 of 5.5–5.9 ms in every run, against 7.9–10.5 ms in arm 4's two clean runs.
- **Arm 0 acked almost nothing on time;** arm 3 run 1 never sent 37% of its burst-1 requests, because every sender worker was stuck waiting on the API.

### 4. Compiled code when the load starts

Methods with code in use, from `Compiler.codelist` just before the load (mean of 3 runs):

| Arm | Tier 1 | Tier 2 | Tier 3 | Tier 4 (C2) |
| --- | ---: | ---: | ---: | ---: |
| 0. No optimizations | 547 | 1,049 | 1,859 | 406 |
| 1. AOT cache | 658 | 4,822 | 412 | 594 |
| 2. AOT cache + SkipTier2 | 684 | 4,959 | 551 | 1,785 |
| 3. Warm-up only | 1,128 | 1,726 | 2,972 | 1,868 |
| 4. AOT cache + warm-up | 701 | 4,358 | 591 | 2,226 |
| 5. AOT cache + SkipTier2 + warm-up | 704 | 4,749 | 657 | 2,243 |

- **The AOT cache's eager compiles happen at startup, mostly at tier 2.** Every arm with the cache has about 4,400–5,000 tier-2 methods, while the arms without it have about 1,000–1,700. That's request code (Tomcat, Jackson, JDBC, the API's own code) compiled before any traffic, from the training run's profiles.
- **Warm-up without the cache leaves a lot of tier-3 code** (2,972 methods). Those methods were called often enough during warm-up to be compiled with full profiling, but not often enough to reach C2.
- **Eager class init unblocks about 1,200 C2 compiles at startup.** Arm 2 has 1,785 C2 methods against arm 1's 594, with no traffic in either. Its startup spent 5.5 s compiling, against 2.0 s for arm 1.

### 5. JIT compilations during the load

Successful compilations per window, mean per run, tiers 1 / 2 / 3 / 4. JFR's own methods are excluded. Arm 0 has no recording: JFR loses it when the JVM dies, although its CPU samples survive.

| Arm | Burst 1, first 1 s | Burst 1, rest | Cooldown | Burst 2 | C2 compile time, burst 1 |
| --- | --- | --- | --- | --- | ---: |
| 1. AOT cache | 9 / 60 / 32 / 67 | 0 / 5 / 17 / 426 | 0 / 3 / 2 / 2 | 0 / 2 / 3 / 28 | 3.2 s |
| 2. AOT cache + SkipTier2 | 3 / 25 / 34 / 35 | 0 / 0 / 11 / 66 | 0 / 0 / 2 / 2 | 0 / 0 / 1 / 18 | 1.6 s |
| 3. Warm-up only | 36 / 78 / 86 / 62 | 2 / 0 / 4 / 39 | 2 / 1 / 18 / 5 | 1 / 1 / 4 / 7 | 2.0 s |
| 4. AOT cache + warm-up | 1 / 3 / 11 / 7 | 0 / 0 / 4 / 9 | 1 / 0 / 4 / 2 | 2 / 0 / 7 / 3 | 0.2 s |
| 5. AOT cache + SkipTier2 + warm-up | 0 / 0 / 12 / 7 | 0 / 0 / 2 / 2 | 0 / 1 / 0 / 0 | 0 / 0 / 4 / 2 | 0.17 s |

Compile time is the wall time of all compilations in burst 1. On one CPU it overstates the compilers' CPU time; section 6 has the measured CPU.

**What tier each method was at before C2 compiled it in burst 1.** The tier is taken from the snapshot just before the load, and methods are matched by class and name, ignoring signatures:

| Arm | Interpreted | Tier 2 | Tier 3 | Tier 4 (recompiled) |
| --- | ---: | ---: | ---: | ---: |
| 1. AOT cache | 86 | 405 | 0 | 2 |
| 2. AOT cache + SkipTier2 | 35 | 54 | 0 | 11 |
| 3. Warm-up only | 17 | 7 | 52 | 26 |
| 4. AOT cache + warm-up | 2 | 7 | 2 | 4 |
| 5. AOT cache + SkipTier2 + warm-up | 2 | 4 | 0 | 3 |

- **Arm 1:** C2's burst-1 work is mostly promoting the cache's tier-2 code to C2 once the burst makes it hot (405 methods).
- **Arm 2:** SkipTier2 with eager class init did most of that before the gate. What's left in its first second is mostly request-path methods it started at tier 2, many of them despite C2 training (see [What warm-up compiles that SkipTier2 doesn't](#what-warm-up-compiles-that-skiptier2-doesnt)). The methods with the most C2 compile time there are `PgArrays.setTextArray`, `JdbcTemplate.execute`, `RequestContextFilter.doFilterInternal` and Tomcat's connection handling (`ConnectionHandler.process`, `NioEndpoint$Poller.run`).
- **Arm 3:** C2 finishes what warm-up's profiling started (52 methods from tier 3) and recompiles 26 methods whose warm-up-trained C2 code didn't fit the burst. Its first-second C1 work (36 / 78 / 86 compiles at tiers 1, 2 and 3, against 1 / 3 / 11 in arm 4) is code warm-up left uncompiled or at a lower tier.

### 6. CPU during the load

The API's CPU by thread group, as a share of its 1 CPU, mean per run:
- **Requests** are the carrier threads of the request virtual threads.
- **GC and VM** is the VM thread, which runs Serial GC's collections.
- **Other** is Tomcat's I/O threads, the database writer, JFR and the rest.

| Arm | Window | Total | Requests | C2 | C1 | GC and VM | Other |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0. No optimizations | burst 1, first 1 s | 96% | 27% | 24% | 24% | 0% | 21% |
| | burst 1, rest | 100% | 10% | 12% | 5% | 64% | 9% |
| | cooldown, until the JVM died | 98% | 0% | 2% | 0% | 95% | 1% |
| 1. AOT cache | burst 1, first 1 s | 98% | 23% | 63% | 3% | 0% | 10% |
| | burst 1, rest | 84% | 17% | 56% | 0% | 0% | 11% |
| | burst 2 | 43% | 20% | 4% | 0% | 0% | 19% |
| 2. AOT cache + SkipTier2 | burst 1, first 1 s | 97% | 17% | 69% | 1% | 0% | 10% |
| | burst 1, rest | 53% | 20% | 15% | 0% | 0% | 18% |
| | burst 2 | 45% | 22% | 2% | 0% | 0% | 21% |
| 3. Warm-up only | burst 1, first 1 s | 92% | 29% | 39% | 7% | 1% | 16% |
| | burst 1, rest | 51% | 17% | 18% | 0% | 0% | 16% |
| | burst 2 | 31% | 15% | 2% | 0% | 0% | 14% |
| 4. AOT cache + warm-up | burst 1, first 1 s | 51% | 21% | 11% | 0% | 0% | 19% |
| | burst 1, rest | 43% | 21% | 2% | 0% | 0% | 20% |
| | burst 2 | 42% | 20% | 1% | 0% | 0% | 20% |
| 5. AOT cache + SkipTier2 + warm-up | burst 1, first 1 s | 50% | 19% | 13% | 0% | 0% | 17% |
| | burst 1, rest | 41% | 20% | 0% | 0% | 0% | 20% |
| | burst 2 | 43% | 21% | 0% | 0% | 0% | 20% |

**Arm 4 needs about 42% of the CPU to serve a burst once its code is compiled:** about 20% for request threads and 20% for Tomcat I/O and the database writer. That's the baseline every other arm has to fit around its JIT work.

### 7. Garbage collection and deoptimization

- **Arms 1, 2, 4 and 5:** collections during the bursts stayed at or under 5 ms, and there were at most 18 deoptimizations per arm over all bursts and runs.
- **Arm 3 (warm-up only):** its collapsed run (run 1) had 1,041 ms and 1,215 ms GC pauses in the cooldown and burst 2. It also had 1,335 deoptimizations there, nearly all `unstable_if`: C2 code compiled from warm-up profiles kept hitting branches warm-up never took. The two runs that recovered had 16 and 22 deoptimizations, all in burst 1's first second, and almost none after.
- **Arm 0:** no JFR data, because the recording dies with the JVM. Its CPU samples show the VM thread, which runs the collections, at 64% of the CPU for the rest of burst 1 and 95% after it, until the heap ran out.

## Why each arm behaves as it does

**Arm 0: interpreter, a backlog, then out of memory.**
1. Nothing that serves requests is compiled when the burst starts.
2. In the first second, the request threads, C1 and C2 each get about a quarter of the CPU. Interpreted request code needs far more than that, so requests fall behind at once.
3. Nothing pushes back on clients: Tomcat with virtual threads accepts every request. So every request waiting for its turn holds memory, and the clients abandon them at 35 ms but keep sending.
4. From about 1 s in, garbage collection takes over the CPU (64% for the rest of the burst), which leaves even less for requests.
5. The heap runs out 5–8 s in.

**Arm 1: the C2 work happens during the burst, but the requests keep up.**
- The cache's eager compiles give the request paths tier-2 C1 code before any traffic. That code is fast enough, even with no profiling-heavy tier 3 in the way.
- What's left is C2: about 490 compiles during burst 1, taking about 60% of the CPU for 3 s. The request threads get the rest, and on this machine they need only about 20% to keep up.
- So the only misses are in the first 100–200 ms, while the first compiles and the initial connections pile up (36% and 87% on time in the first two 100 ms bins).
- The margin is small. On a machine where a request needs twice the CPU, this arm would fail.

**Arm 2: SkipTier2 and eager class init move most of the C2 work before the gate.**
- Initializing the cached classes lets the JVM queue about 1,200 more trained methods for C2 at startup.
- The cost is 3 s more before the gate opens: 0.5 s for the classes themselves and the rest compiling.
- Burst 1 then needs 101 C2 compiles instead of 493, and C2 is down to 15% of the CPU after the first second.
- **What's left** is why C2 still takes 69% of the first second. Most of it goes to request-path methods that arm 2 started at tier 2, many of which the cache had trained for C2. Later in the burst, lambdas and Spring proxies that can't be compiled before they run take a larger share. Warm-up compiles all of them before the gate; see [What warm-up compiles that SkipTier2 doesn't](#what-warm-up-compiles-that-skiptier2-doesnt).
- It did no harm here: the requests were on time throughout burst 1 in all three runs.

**Arm 3: the burst runs code warm-up didn't compile.** Warm-up sends the API 16 concurrent requests over loopback. The load test sends up to 256 at once, from new connections, at 4,000 req/s. So connection handling, high concurrency and larger database batches only become hot in the burst:
- **At the start of the burst:** C1 makes about 200 compilations in the first second, against 15 in arm 4, and C2 works through 101 compiles in burst 1, 26 of them recompiles. The requests' code is meanwhile slower than in the arms with the cache, so 0.4 s of the burst is lost.
- **In one run of three,** the backlog from those 0.4 s never cleared. Long GC pauses and a deoptimization storm kept the API behind for the rest of the load.

The AOT cache avoids this because its training run included a burst and an over-capacity phase. Those paths therefore have profiles, and the cache's eager compiles cover them at startup.

**Arm 4: warm-up finishes what the cache starts.** Warm-up traffic makes the C2 compiles happen before the gate, from profiles that already match the load. The burst finds 2,226 C2 methods and needs 16 more. Even so, the JIT takes 11% of the CPU in the burst's first second, which is the spike in its figure in section 1.

**Arm 5: with warm-up, SkipTier2 and eager class init mostly save startup time.**
- Eager class init takes about 0.5 s (8,750 classes) and lets the cache's trained methods compile at C2 at startup, so warm-up has less left to do. It settles after 24 rounds, about 24 s, against 29–36 s for arm 4, with 21–22 s of compile time against 27–30 s.
- The load then starts in nearly the same state as arm 4: 2,243 C2 methods against 2,226. The one visible difference is more tier-2 code (4,749 against 4,358), from cached methods that warm-up traffic never made hot.
- Burst 1 needs 9 C2 compiles instead of 16, but the first-second spike is the same size (13% of the CPU for C2, mostly `AppendValidator.parseAppend`, which took 383 ms). Those compiles are for code whose profile only the burst produces, which neither startup step can supply.
- So on this machine, with warm-up already in place, the gain is a shorter startup, not better burst behavior.

## What warm-up compiles that SkipTier2 doesn't

Arm 5 starts the load with 411 methods compiled by C2 that arm 2 has in none of its runs: same cache, same flags, but with warm-up traffic. Of those, 174 are the warm-up's own HTTP client (`jdk.internal.net.http`), which warm-up compiles just by running it. The other 237 serve requests, and they're what arm 2 compiles during burst 1 instead. Of the C2 compile time arm 2 spends on its 15 most expensive methods in burst 1, they account for about 59% in the first second, all of it on methods arm 2 started at tier 2 (groups 1 and 2 below). In the rest of burst 1 they account for about 80%: 34% on tier-2 methods and 45% on methods arm 2 hadn't compiled at all (group 3).

They fall into three groups, by what arm 2 had for them when the load started:

| Group | Methods | Examples |
| --- | ---: | --- |
| Trained for C2, but left at tier 2 (2 of them at tier 3) | 116 | Tomcat: `Http11Processor.service`, `CoyoteAdapter.postParseRequest`, `StandardWrapperValve.invoke`, `AbstractProtocol$ConnectionHandler.process`, `NioEndpoint$Poller.run`. The API: `AppendValidator.parseAppend`, `EventService.accept`, `EventRepository.insertBatch`, `WarmupFilter.doFilterInternal`. Spring and Jackson: `RequestContextFilter.doFilterInternal`, `ObjectMapper.writeValueAsBytes`, `DefaultSerializerProvider.serializeValue` |
| Never compiled by C2 in training | 83 | `EventService.lookup`, `JsonStreamContext.inObject`, `ThreadLocal$ThreadLocalMap.getEntry`, `Instant.<init>` |
| Not compiled at all | 38 | Lambdas and Spring proxies: `EventRepository$$SpringCGLIB$$0.insertBatch` and the lambdas in `EventRepository` and `IngestBatcher`. A few untrained methods: `RequestFacade.<init>`, `QueryExecutorImpl.processResults` |

**1. Trained for C2, but left at tier 2.** The cache records that the training run compiled each of these methods at C2, so SkipTier2 should have compiled them at C2 at startup. Missing class initialization doesn't explain it. In a freshly started arm 2 API, 200 methods were at tier 2 when the gate opened even though they had a C2 training record. Every class that record depended on was already fully initialized.

The likely cause is in the JDK's compilation policy (`compilationPolicy.cpp`, `maybe_compile_early`):
1. A trained method's eager compile is attempted only when a class initialization satisfies one of its compile records' last dependency.
2. A method whose tier-2 record is ready before its C2 record is queued for a tier-2 compile.
3. When the C2 record's last dependency is satisfied later, the policy would move the method to C2. But it skips the request if the method's tier-2 compile is still waiting in the queue, and nothing retries it.
4. From then on, the method reaches C2 only once calls make it hot: real traffic in arm 2, warm-up traffic in arm 5.

At startup the API has one C1 thread with thousands of queued compiles, and eager class init initializes 8,750 classes in about 0.5 s. So a dependency is often satisfied while the method's tier-2 compile is still queued. This is inferred from the source and the snapshot; the skipped requests weren't observed directly (`-XX:+PrintTieredEvents` would show them). If it's right, the fix belongs in the JDK: retry the C2 compile once the queued tier-2 compile finishes.

**2. Never compiled by C2 in training.** The cache only has tier-2 or tier-3 compile records for these methods, or none. Warm-up made them hotter than the training run did, so C2 compiled them before the gate.

**3. Not compiled at all.** Lambdas and Spring's proxy classes are generated at runtime. Eager class init can't look them up by name and skips them, and they only run when a request does. The few ordinary methods here have no training data and never ran before traffic.

**How this was measured:**
- **The methods:** compared the `Compiler.codelist` snapshots taken just before the load in arms 2 and 5. Methods are matched by full signature.
- **The training records:** the cache's training data, printed with `-XX:+UnlockDiagnosticVMOptions -XX:+AOTPrintTrainingInfo`. It lists each method's compile records with their tier and class dependencies.
- **The class states:** `jcmd VM.classes` on a freshly started arm 2 API, from a JDK container sharing its PID namespace, together with `Compiler.codelist`.
- Some dependencies print only as unresolved symbols (`[SYM]`) and were left out. Methods that did reach C2 at startup have them too, so they don't explain the difference.

## Caveats

- **The JFR sidecar costs a little:** arm 4 lost 229 requests in one of three runs, around 1 s into burst 1, which runs without JFR rarely do. JFR is attached after the gate opens, so compilations during startup and warm-up aren't recorded. The `Compiler.codelist` snapshot covers the state they left.
- **Compile counts are per JFR event,** so a method compiled twice counts twice. Matching a burst compile to the method's tier at the start uses class and method name only, so overloads are merged.
- **Arms 2 and 5 combine SkipTier2 and eager class init,** as the T1 arm did. This study doesn't separate the two; an arm with each alone would.
- **One machine, three runs per arm.** Arms 1 and 3 vary a lot from run to run.
- **The database grows across runs** (about 33,000 appends per run, 18 runs), and it isn't reset between arms. Arms 0–4 are interleaved, so growth affects them evenly.
- **Arm 5 was added after the other arms finished,** so it isn't interleaved with them: it ran after all 15 of their runs, against a database with up to about 500,000 more appends than when the study began. Compare it with arm 4 with that in mind.

## Reproducing

```sh
scripts/start.sh                 # build, train the AOT cache, start the stack
scripts/jit-study.sh 3           # 18 runs, about 55 minutes; results in profiles/jit-study/<timestamp>/
STUDY=profiles/jit-study/<timestamp> scripts/jit-study.sh 3 5   # add 3 runs of arm 5 to that study
python3 report/plots.py profiles/jit-study/<timestamp> report/figures/    # needs matplotlib
```

`scripts/jit-study.sh` writes `summary.md` (from `scripts/jfr_summary.py`) next to the runs. Each run's directory holds the JFR recording, the CPU samples, the code snapshots and the checker's full report.
