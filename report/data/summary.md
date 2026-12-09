# JIT study: profiles/jit-study/20261208-165254

## On-time acks

| Run | Whole load | burst 1, first 1 s | burst 1, rest | cooldown | burst 2 | rest of load | Note |
|---|---|---|---|---|---|---|---|
| 0-none-1 | 0.01% | 0.1% | 0.0% | 0.0% | 0.0% | 0.0% | API died: Java heap space |
| 0-none-2 | 0.00% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | API died: Java heap space |
| 0-none-3 | 0.00% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | API died: Java heap space |
| 1-aot-1 | 98.52% | 87.8% | 100.0% | 100.0% | 100.0% | 100.0% |  |
| 1-aot-2 | 100.00% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |  |
| 1-aot-3 | 98.69% | 89.2% | 100.0% | 100.0% | 100.0% | 100.0% |  |
| 2-aot-skiptier2-1 | 100.00% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |  |
| 2-aot-skiptier2-2 | 100.00% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |  |
| 2-aot-skiptier2-3 | 96.90% | 99.0% | 100.0% | 100.0% | 93.9% | 100.0% |  |
| 3-warmup-1 | 1.17% | 3.0% | 2.1% | 0.0% | 0.0% | 0.0% |  |
| 3-warmup-2 | 94.68% | 56.1% | 100.0% | 100.0% | 100.0% | 100.0% |  |
| 3-warmup-3 | 94.09% | 51.3% | 100.0% | 100.0% | 100.0% | 100.0% |  |
| 4-aot-warmup-1 | 99.31% | 99.4% | 98.3% | 100.0% | 100.0% | 100.0% |  |
| 4-aot-warmup-2 | 100.00% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |  |
| 4-aot-warmup-3 | 100.00% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |  |
| 5-aot-skiptier2-warmup-1 | 100.00% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |  |
| 5-aot-skiptier2-warmup-2 | 100.00% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |  |
| 5-aot-skiptier2-warmup-3 | 98.14% | 100.0% | 100.0% | 100.0% | 96.2% | 100.0% |  |


## Ack latency in burst 1, per run

Over all requests scheduled in burst 1. The checker gives up at 35 ms, so a percentile that falls among the misses shows as > 35. Missed: late (202 after 35 ms) / timed out (no response) / skipped (never sent) / error.


| Run | Requests | p50 | p90 | p99 | p99.9 | Missed (late / timed out / skipped / error) |
|---|---|---|---|---|---|---|
| 0-none-1 | 16000 | > 35 | > 35 | > 35 | > 35 | 0 / 15103 / 241 / 653 |
| 0-none-2 | 16000 | > 35 | > 35 | > 35 | > 35 | 1 / 15154 / 133 / 712 |
| 0-none-3 | 16000 | > 35 | > 35 | > 35 | > 35 | 0 / 15526 / 0 / 474 |
| 1-aot-1 | 16000 | 2.5 ms | 3.5 ms | > 35 | > 35 | 12 / 475 / 0 / 0 |
| 1-aot-2 | 16000 | 2.5 ms | 3.3 ms | 19.6 ms | 31.1 ms | 0 / 0 / 0 / 0 |
| 1-aot-3 | 16000 | 2.5 ms | 3.5 ms | > 35 | > 35 | 14 / 418 / 0 / 0 |
| 2-aot-skiptier2-1 | 16000 | 1.2 ms | 3.2 ms | 9.6 ms | 24.4 ms | 0 / 0 / 0 / 0 |
| 2-aot-skiptier2-2 | 16000 | 1.0 ms | 3.2 ms | 8.8 ms | 14.9 ms | 0 / 0 / 0 / 0 |
| 2-aot-skiptier2-3 | 16000 | 1.1 ms | 3.2 ms | 22.2 ms | > 35 | 15 / 26 / 0 / 0 |
| 3-warmup-1 | 16000 | > 35 | > 35 | > 35 | > 35 | 454 / 9178 / 5983 / 0 |
| 3-warmup-2 | 16000 | 1.0 ms | > 35 | > 35 | > 35 | 13 / 1743 / 0 / 0 |
| 3-warmup-3 | 16000 | 1.0 ms | > 35 | > 35 | > 35 | 35 / 1913 / 0 / 0 |
| 4-aot-warmup-1 | 16000 | 1.0 ms | 15.6 ms | > 35 | > 35 | 140 / 89 / 0 / 0 |
| 4-aot-warmup-2 | 16000 | 0.8 ms | 1.5 ms | 7.9 ms | 23.8 ms | 0 / 0 / 0 / 0 |
| 4-aot-warmup-3 | 16000 | 0.9 ms | 1.7 ms | 10.5 ms | 21.7 ms | 0 / 0 / 0 / 0 |
| 5-aot-skiptier2-warmup-1 | 16000 | 0.9 ms | 1.7 ms | 5.9 ms | 20.6 ms | 0 / 0 / 0 / 0 |
| 5-aot-skiptier2-warmup-2 | 16000 | 0.9 ms | 1.6 ms | 5.5 ms | 22.0 ms | 0 / 0 / 0 / 0 |
| 5-aot-skiptier2-warmup-3 | 16000 | 0.8 ms | 1.6 ms | 5.7 ms | 15.4 ms | 0 / 0 / 0 / 0 |


## Compiled methods in use when the load starts (and after the check), by tier

| Configuration | Tier 1: C1 (no profiling) | Tier 2: C1 (light profiling) | Tier 3: C1 (full profiling) | Tier 4: C2 |
|---|---|---|---|---|
| 0-none | 547 → nan | 1049 → nan | 1859 → nan | 406 → nan |
| 1-aot | 658 → 731 | 4822 → 4580 | 412 → 606 | 594 → 1280 |
| 2-aot-skiptier2 | 684 → 742 | 4959 → 4865 | 551 → 749 | 1785 → 1931 |
| 3-warmup | 1128 → 1250 | 1726 → 1785 | 2972 → 3084 | 1868 → 2030 |
| 4-aot-warmup | 701 → 759 | 4358 → 4347 | 591 → 788 | 2226 → 2224 |
| 5-aot-skiptier2-warmup | 704 → 759 | 4749 → 4723 | 657 → 840 | 2243 → 2242 |


The tables below use JFR recordings, which are lost when the JVM dies; runs with a recording: 0-none 0/3, 1-aot 3/3, 2-aot-skiptier2 3/3, 3-warmup 3/3, 4-aot-warmup 3/3, 5-aot-skiptier2-warmup 3/3.


## JIT compilations per window (mean per run), by tier

Excludes JFR's own methods. Cells: tier 1 / 2 / 3 / 4 (C2) compilations; total compile time.


| Configuration | Window | Compilations (T1/T2/T3/T4) | Compile time | Deopts | Classes loaded |
|---|---|---|---|---|---|
| 1-aot | before load | 6 / 319 / 28 / 68 | 677 ms | 2 | 19 |
| 1-aot | burst 1, first 1 s | 9 / 60 / 32 / 67 | 1041 ms | 4 | 1 |
| 1-aot | burst 1, rest | 0 / 5 / 17 / 426 | 2193 ms | 1 | 0 |
| 1-aot | cooldown | 0 / 3 / 2 / 2 | 3 ms | 0 | 0 |
| 1-aot | burst 2 | 0 / 2 / 3 / 28 | 218 ms | 0 | 1 |
| 1-aot | rest of load | 0 / 0 / 4 / 6 | 27 ms | 0 | 0 |
| 2-aot-skiptier2 | before load | 0 / 1 / 8 / 11 | 31 ms | 15 | 19 |
| 2-aot-skiptier2 | burst 1, first 1 s | 3 / 25 / 34 / 35 | 1029 ms | 1 | 1 |
| 2-aot-skiptier2 | burst 1, rest | 0 / 0 / 11 / 66 | 575 ms | 5 | 0 |
| 2-aot-skiptier2 | cooldown | 0 / 0 / 2 / 2 | 11 ms | 0 | 0 |
| 2-aot-skiptier2 | burst 2 | 0 / 0 / 1 / 18 | 137 ms | 0 | 1 |
| 2-aot-skiptier2 | rest of load | 4 / 0 / 3 / 4 | 9 ms | 0 | 0 |
| 3-warmup | before load | 10 / 0 / 21 / 19 | 80 ms | 19 | 5 |
| 3-warmup | burst 1, first 1 s | 36 / 78 / 86 / 62 | 1110 ms | 17 | 1 |
| 3-warmup | burst 1, rest | 2 / 0 / 4 / 39 | 854 ms | 0 | 0 |
| 3-warmup | cooldown | 2 / 1 / 18 / 5 | 1639 ms | 218 | 0 |
| 3-warmup | burst 2 | 1 / 1 / 4 / 7 | 1883 ms | 229 | 0 |
| 3-warmup | rest of load | 5 / 0 / 8 / 17 | 9150 ms | 6 | 0 |
| 4-aot-warmup | before load | 0 / 3 / 8 / 10 | 12 ms | 11 | 5 |
| 4-aot-warmup | burst 1, first 1 s | 1 / 3 / 11 / 7 | 137 ms | 0 | 0 |
| 4-aot-warmup | burst 1, rest | 0 / 0 / 4 / 9 | 64 ms | 1 | 0 |
| 4-aot-warmup | cooldown | 1 / 0 / 4 / 2 | 4 ms | 1 | 0 |
| 4-aot-warmup | burst 2 | 2 / 0 / 7 / 3 | 50 ms | 2 | 0 |
| 4-aot-warmup | rest of load | 3 / 0 / 6 / 1 | 6 ms | 0 | 0 |
| 5-aot-skiptier2-warmup | before load | 0 / 0 / 4 / 9 | 9 ms | 8 | 6 |
| 5-aot-skiptier2-warmup | burst 1, first 1 s | 0 / 0 / 12 / 7 | 168 ms | 0 | 0 |
| 5-aot-skiptier2-warmup | burst 1, rest | 0 / 0 / 2 / 2 | 6 ms | 0 | 0 |
| 5-aot-skiptier2-warmup | cooldown | 0 / 1 / 0 / 0 | 0 ms | 0 | 0 |
| 5-aot-skiptier2-warmup | burst 2 | 0 / 0 / 4 / 2 | 16 ms | 0 | 0 |
| 5-aot-skiptier2-warmup | rest of load | 5 / 0 / 6 / 0 | 3 ms | 2 | 0 |


## CPU use per window (mean per run), as a share of the API's 1 CPU

| Configuration | Window | Total | requests | C2 compiler | C1 compiler | GC and VM thread | Tomcat I/O | DB writer | JFR | other |
|---|---|---|---|---|---|---|---|---|---|---|
| 0-none | burst 1, first 1 s | 96% | 27% | 24% | 24% | 0% | 11% | 9% | 0% | 1% |
| 0-none | burst 1, rest | 100% | 10% | 12% | 5% | 64% | 4% | 3% | 0% | 1% |
| 0-none | cooldown | 98% | 0% | 2% | 0% | 95% | 0% | 0% | 0% | 0% |
| 0-none | burst 2 | 0% | - | - | - | - | - | - | - | - |
| 0-none | rest of load | 0% | - | - | - | - | - | - | - | - |
| 1-aot | burst 1, first 1 s | 98% | 23% | 63% | 3% | 0% | 4% | 5% | 0% | 1% |
| 1-aot | burst 1, rest | 84% | 17% | 56% | 0% | 0% | 4% | 6% | 0% | 1% |
| 1-aot | cooldown | 2% | 1% | 0% | 0% | 0% | 0% | 1% | 0% | 0% |
| 1-aot | burst 2 | 43% | 20% | 4% | 0% | 0% | 7% | 10% | 0% | 2% |
| 1-aot | rest of load | 2% | 1% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| 2-aot-skiptier2 | burst 1, first 1 s | 97% | 17% | 69% | 1% | 0% | 3% | 5% | 0% | 1% |
| 2-aot-skiptier2 | burst 1, rest | 53% | 20% | 15% | 0% | 0% | 6% | 10% | 0% | 2% |
| 2-aot-skiptier2 | cooldown | 3% | 1% | 0% | 0% | 0% | 0% | 1% | 0% | 0% |
| 2-aot-skiptier2 | burst 2 | 45% | 22% | 2% | 0% | 0% | 8% | 10% | 0% | 2% |
| 2-aot-skiptier2 | rest of load | 2% | 1% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| 3-warmup | burst 1, first 1 s | 92% | 29% | 39% | 7% | 1% | 9% | 5% | 0% | 2% |
| 3-warmup | burst 1, rest | 51% | 17% | 18% | 0% | 0% | 7% | 7% | 0% | 2% |
| 3-warmup | cooldown | 9% | 3% | 3% | 0% | 0% | 1% | 1% | 0% | 0% |
| 3-warmup | burst 2 | 31% | 15% | 2% | 0% | 0% | 5% | 7% | 0% | 2% |
| 3-warmup | rest of load | 5% | 2% | 1% | 0% | 0% | 1% | 1% | 0% | 0% |
| 4-aot-warmup | burst 1, first 1 s | 51% | 21% | 11% | 0% | 0% | 7% | 9% | 0% | 2% |
| 4-aot-warmup | burst 1, rest | 43% | 21% | 2% | 0% | 0% | 8% | 10% | 0% | 2% |
| 4-aot-warmup | cooldown | 2% | 1% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| 4-aot-warmup | burst 2 | 42% | 20% | 1% | 0% | 0% | 8% | 10% | 0% | 2% |
| 4-aot-warmup | rest of load | 2% | 1% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| 5-aot-skiptier2-warmup | burst 1, first 1 s | 50% | 19% | 13% | 0% | 0% | 6% | 9% | 0% | 2% |
| 5-aot-skiptier2-warmup | burst 1, rest | 41% | 20% | 0% | 0% | 0% | 7% | 11% | 0% | 2% |
| 5-aot-skiptier2-warmup | cooldown | 2% | 1% | 0% | 0% | 0% | 0% | 1% | 0% | 0% |
| 5-aot-skiptier2-warmup | burst 2 | 43% | 21% | 0% | 0% | 0% | 8% | 10% | 0% | 2% |
| 5-aot-skiptier2-warmup | rest of load | 2% | 1% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |


## The first 2 s of burst 1, per 100 ms (mean per run)

On time: share of requests scheduled in the bin that were acknowledged within 35 ms. CPU: share of the API's 1 CPU in the bin. Compile time: wall time of compilations that started in the bin.


| Configuration | Bin start | On time | CPU total | requests | C2 | C1 | GC/VM | Compile time |
|---|---|---|---|---|---|---|---|---|
| 0-none | -0.2 s | - | 0% | 0% | 0% | 0% | 0% | 0 ms |
| 0-none | -0.1 s | - | 26% | 6% | 4% | 7% | 0% | 0 ms |
| 0-none | +0.0 s | 0% | 69% | 17% | 12% | 20% | 0% | 0 ms |
| 0-none | +0.1 s | 0% | 92% | 24% | 19% | 25% | 0% | 0 ms |
| 0-none | +0.2 s | 0% | 98% | 27% | 24% | 24% | 0% | 0 ms |
| 0-none | +0.3 s | 0% | 100% | 29% | 27% | 24% | 0% | 0 ms |
| 0-none | +0.4 s | 0% | 100% | 27% | 29% | 24% | 0% | 0 ms |
| 0-none | +0.5 s | 0% | 100% | 29% | 28% | 24% | 0% | 0 ms |
| 0-none | +0.6 s | 0% | 100% | 30% | 28% | 24% | 0% | 0 ms |
| 0-none | +0.7 s | 0% | 100% | 29% | 25% | 25% | 0% | 0 ms |
| 0-none | +0.8 s | 0% | 99% | 27% | 26% | 25% | 0% | 0 ms |
| 0-none | +0.9 s | 0% | 100% | 27% | 26% | 26% | 0% | 0 ms |
| 0-none | +1.0 s | 0% | 101% | 23% | 22% | 22% | 14% | 0 ms |
| 0-none | +1.1 s | 0% | 99% | 22% | 23% | 20% | 14% | 0 ms |
| 0-none | +1.2 s | 0% | 100% | 26% | 27% | 22% | 3% | 0 ms |
| 0-none | +1.3 s | 0% | 100% | 24% | 25% | 18% | 16% | 0 ms |
| 0-none | +1.4 s | 0% | 100% | 24% | 25% | 16% | 21% | 0 ms |
| 0-none | +1.5 s | 0% | 100% | 27% | 27% | 16% | 10% | 0 ms |
| 0-none | +1.6 s | 0% | 100% | 26% | 28% | 16% | 8% | 0 ms |
| 0-none | +1.7 s | 0% | 101% | 21% | 24% | 8% | 30% | 0 ms |
| 0-none | +1.8 s | 0% | 100% | 8% | 10% | 1% | 74% | 0 ms |
| 0-none | +1.9 s | 0% | 99% | 30% | 29% | 6% | 11% | 0 ms |
| 1-aot | -0.2 s | - | 0% | 0% | 0% | 0% | 0% | 0 ms |
| 1-aot | -0.1 s | - | 14% | 4% | 3% | 3% | 0% | 0 ms |
| 1-aot | +0.0 s | 36% | 84% | 26% | 30% | 14% | 0% | 179 ms |
| 1-aot | +0.1 s | 87% | 99% | 30% | 50% | 5% | 0% | 67 ms |
| 1-aot | +0.2 s | 100% | 100% | 24% | 64% | 1% | 0% | 96 ms |
| 1-aot | +0.3 s | 100% | 100% | 23% | 65% | 2% | 0% | 99 ms |
| 1-aot | +0.4 s | 100% | 100% | 23% | 65% | 2% | 0% | 105 ms |
| 1-aot | +0.5 s | 100% | 100% | 22% | 67% | 1% | 0% | 107 ms |
| 1-aot | +0.6 s | 100% | 100% | 20% | 70% | 1% | 0% | 86 ms |
| 1-aot | +0.7 s | 100% | 100% | 20% | 71% | 0% | 0% | 117 ms |
| 1-aot | +0.8 s | 100% | 100% | 20% | 72% | 0% | 0% | 120 ms |
| 1-aot | +0.9 s | 100% | 100% | 19% | 73% | 0% | 0% | 66 ms |
| 1-aot | +1.0 s | 100% | 100% | 18% | 73% | 0% | 0% | 133 ms |
| 1-aot | +1.1 s | 100% | 100% | 18% | 74% | 0% | 0% | 71 ms |
| 1-aot | +1.2 s | 100% | 100% | 18% | 72% | 0% | 1% | 96 ms |
| 1-aot | +1.3 s | 100% | 99% | 17% | 72% | 0% | 1% | 98 ms |
| 1-aot | +1.4 s | 100% | 96% | 17% | 68% | 0% | 2% | 109 ms |
| 1-aot | +1.5 s | 100% | 95% | 18% | 68% | 0% | 0% | 96 ms |
| 1-aot | +1.6 s | 100% | 95% | 20% | 65% | 0% | 0% | 100 ms |
| 1-aot | +1.7 s | 100% | 100% | 17% | 72% | 1% | 1% | 106 ms |
| 1-aot | +1.8 s | 100% | 100% | 16% | 75% | 1% | 0% | 116 ms |
| 1-aot | +1.9 s | 100% | 100% | 15% | 76% | 1% | 0% | 100 ms |
| 2-aot-skiptier2 | -0.2 s | - | 0% | 0% | 0% | 0% | 0% | 0 ms |
| 2-aot-skiptier2 | -0.1 s | - | 23% | 7% | 8% | 3% | 0% | 0 ms |
| 2-aot-skiptier2 | +0.0 s | 97% | 77% | 19% | 40% | 7% | 0% | 229 ms |
| 2-aot-skiptier2 | +0.1 s | 100% | 97% | 20% | 63% | 3% | 0% | 3 ms |
| 2-aot-skiptier2 | +0.2 s | 100% | 100% | 18% | 71% | 1% | 0% | 143 ms |
| 2-aot-skiptier2 | +0.3 s | 100% | 97% | 19% | 69% | 1% | 0% | 54 ms |
| 2-aot-skiptier2 | +0.4 s | 100% | 98% | 18% | 71% | 1% | 0% | 117 ms |
| 2-aot-skiptier2 | +0.5 s | 100% | 100% | 17% | 75% | 1% | 0% | 96 ms |
| 2-aot-skiptier2 | +0.6 s | 100% | 100% | 16% | 76% | 0% | 0% | 114 ms |
| 2-aot-skiptier2 | +0.7 s | 100% | 100% | 17% | 75% | 0% | 0% | 68 ms |
| 2-aot-skiptier2 | +0.8 s | 100% | 100% | 15% | 77% | 0% | 0% | 146 ms |
| 2-aot-skiptier2 | +0.9 s | 100% | 100% | 15% | 77% | 0% | 0% | 58 ms |
| 2-aot-skiptier2 | +1.0 s | 100% | 100% | 15% | 77% | 0% | 0% | 96 ms |
| 2-aot-skiptier2 | +1.1 s | 100% | 96% | 16% | 71% | 0% | 0% | 94 ms |
| 2-aot-skiptier2 | +1.2 s | 100% | 76% | 19% | 43% | 0% | 0% | 47 ms |
| 2-aot-skiptier2 | +1.3 s | 100% | 51% | 21% | 10% | 0% | 0% | 8 ms |
| 2-aot-skiptier2 | +1.4 s | 100% | 59% | 19% | 21% | 0% | 0% | 34 ms |
| 2-aot-skiptier2 | +1.5 s | 100% | 53% | 21% | 11% | 1% | 0% | 10 ms |
| 2-aot-skiptier2 | +1.6 s | 100% | 47% | 22% | 3% | 0% | 0% | 2 ms |
| 2-aot-skiptier2 | +1.7 s | 100% | 53% | 20% | 13% | 0% | 0% | 21 ms |
| 2-aot-skiptier2 | +1.8 s | 100% | 46% | 20% | 4% | 0% | 0% | 0 ms |
| 2-aot-skiptier2 | +1.9 s | 100% | 44% | 20% | 2% | 0% | 1% | 0 ms |
| 3-warmup | -0.2 s | - | 0% | 0% | 0% | 0% | 0% | 0 ms |
| 3-warmup | -0.1 s | - | 17% | 5% | 4% | 5% | 0% | 0 ms |
| 3-warmup | +0.0 s | 3% | 84% | 23% | 23% | 23% | 0% | 199 ms |
| 3-warmup | +0.1 s | 1% | 100% | 31% | 31% | 20% | 0% | 147 ms |
| 3-warmup | +0.2 s | 0% | 98% | 34% | 33% | 15% | 0% | 145 ms |
| 3-warmup | +0.3 s | 0% | 98% | 37% | 34% | 9% | 2% | 147 ms |
| 3-warmup | +0.4 s | 22% | 100% | 38% | 39% | 3% | 3% | 275 ms |
| 3-warmup | +0.5 s | 66% | 100% | 26% | 56% | 1% | 3% | 64 ms |
| 3-warmup | +0.6 s | 67% | 98% | 25% | 61% | 0% | 0% | 37 ms |
| 3-warmup | +0.7 s | 69% | 91% | 25% | 53% | 0% | 0% | 35 ms |
| 3-warmup | +0.8 s | 72% | 80% | 27% | 35% | 0% | 0% | 32 ms |
| 3-warmup | +0.9 s | 36% | 74% | 27% | 28% | 0% | 0% | 29 ms |
| 3-warmup | +1.0 s | 100% | 71% | 23% | 29% | 0% | 0% | 39 ms |
| 3-warmup | +1.1 s | 100% | 74% | 22% | 34% | 0% | 0% | 62 ms |
| 3-warmup | +1.2 s | 93% | 92% | 20% | 58% | 0% | 0% | 80 ms |
| 3-warmup | +1.3 s | 72% | 72% | 22% | 32% | 0% | 0% | 64 ms |
| 3-warmup | +1.4 s | 70% | 89% | 20% | 55% | 0% | 0% | 80 ms |
| 3-warmup | +1.5 s | 68% | 79% | 23% | 38% | 0% | 0% | 64 ms |
| 3-warmup | +1.6 s | 67% | 63% | 27% | 16% | 0% | 1% | 72 ms |
| 3-warmup | +1.7 s | 70% | 77% | 22% | 35% | 0% | 2% | 35 ms |
| 3-warmup | +1.8 s | 71% | 74% | 22% | 34% | 0% | 0% | 33 ms |
| 3-warmup | +1.9 s | 67% | 48% | 15% | 18% | 0% | 0% | 31 ms |
| 4-aot-warmup | -0.2 s | - | 0% | 0% | 0% | 0% | 0% | 0 ms |
| 4-aot-warmup | -0.1 s | - | 11% | 5% | 1% | 2% | 0% | 0 ms |
| 4-aot-warmup | +0.0 s | 100% | 48% | 19% | 10% | 2% | 0% | 11 ms |
| 4-aot-warmup | +0.1 s | 100% | 78% | 16% | 50% | 1% | 0% | 97 ms |
| 4-aot-warmup | +0.2 s | 100% | 62% | 18% | 28% | 0% | 0% | 0 ms |
| 4-aot-warmup | +0.3 s | 100% | 48% | 20% | 9% | 0% | 0% | 26 ms |
| 4-aot-warmup | +0.4 s | 100% | 47% | 21% | 6% | 0% | 0% | 0 ms |
| 4-aot-warmup | +0.5 s | 100% | 43% | 22% | 0% | 0% | 0% | 0 ms |
| 4-aot-warmup | +0.6 s | 100% | 46% | 24% | 1% | 0% | 0% | 0 ms |
| 4-aot-warmup | +0.7 s | 100% | 48% | 24% | 1% | 0% | 0% | 3 ms |
| 4-aot-warmup | +0.8 s | 100% | 46% | 25% | 0% | 0% | 0% | 0 ms |
| 4-aot-warmup | +0.9 s | 98% | 46% | 24% | 1% | 0% | 0% | 0 ms |
| 4-aot-warmup | +1.0 s | 97% | 52% | 23% | 8% | 0% | 0% | 13 ms |
| 4-aot-warmup | +1.1 s | 94% | 50% | 25% | 2% | 0% | 0% | 3 ms |
| 4-aot-warmup | +1.2 s | 94% | 55% | 25% | 8% | 0% | 0% | 8 ms |
| 4-aot-warmup | +1.3 s | 99% | 50% | 25% | 1% | 0% | 0% | 3 ms |
| 4-aot-warmup | +1.4 s | 99% | 48% | 24% | 1% | 0% | 0% | 1 ms |
| 4-aot-warmup | +1.5 s | 100% | 44% | 22% | 0% | 0% | 0% | 0 ms |
| 4-aot-warmup | +1.6 s | 100% | 42% | 22% | 0% | 0% | 0% | 0 ms |
| 4-aot-warmup | +1.7 s | 100% | 42% | 21% | 0% | 0% | 0% | 0 ms |
| 4-aot-warmup | +1.8 s | 100% | 41% | 21% | 0% | 0% | 0% | 0 ms |
| 4-aot-warmup | +1.9 s | 100% | 41% | 20% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | -0.2 s | - | 0% | 0% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | -0.1 s | - | 15% | 5% | 1% | 2% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | +0.0 s | 100% | 51% | 18% | 17% | 2% | 0% | 12 ms |
| 5-aot-skiptier2-warmup | +0.1 s | 100% | 83% | 16% | 56% | 1% | 0% | 128 ms |
| 5-aot-skiptier2-warmup | +0.2 s | 100% | 71% | 18% | 40% | 0% | 0% | 2 ms |
| 5-aot-skiptier2-warmup | +0.3 s | 100% | 52% | 20% | 14% | 0% | 0% | 25 ms |
| 5-aot-skiptier2-warmup | +0.4 s | 100% | 42% | 21% | 2% | 0% | 0% | 1 ms |
| 5-aot-skiptier2-warmup | +0.5 s | 100% | 41% | 21% | 0% | 1% | 0% | 1 ms |
| 5-aot-skiptier2-warmup | +0.6 s | 100% | 41% | 21% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | +0.7 s | 100% | 41% | 21% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | +0.8 s | 100% | 40% | 20% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | +0.9 s | 100% | 40% | 20% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | +1.0 s | 100% | 41% | 20% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | +1.1 s | 100% | 41% | 20% | 1% | 0% | 0% | 1 ms |
| 5-aot-skiptier2-warmup | +1.2 s | 100% | 42% | 20% | 1% | 0% | 0% | 2 ms |
| 5-aot-skiptier2-warmup | +1.3 s | 100% | 41% | 20% | 1% | 0% | 0% | 1 ms |
| 5-aot-skiptier2-warmup | +1.4 s | 100% | 41% | 21% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | +1.5 s | 100% | 41% | 20% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | +1.6 s | 100% | 42% | 21% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | +1.7 s | 100% | 41% | 20% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | +1.8 s | 100% | 40% | 20% | 0% | 0% | 0% | 0 ms |
| 5-aot-skiptier2-warmup | +1.9 s | 100% | 40% | 20% | 0% | 0% | 0% | 0 ms |


## Garbage collection per window (mean per run)

| Configuration | Window | Collections | Total pause | Longest pause (any run) |
|---|---|---|---|---|
| 1-aot | burst 1, first 1 s | 0.0 | 0 ms | 0 ms |
| 1-aot | burst 1, rest | 1.7 | 7 ms | 5 ms |
| 1-aot | cooldown | 0.3 | 1 ms | 4 ms |
| 1-aot | burst 2 | 1.0 | 1 ms | 1 ms |
| 1-aot | rest of load | 0.3 | 0 ms | 1 ms |
| 2-aot-skiptier2 | burst 1, first 1 s | 0.0 | 0 ms | 0 ms |
| 2-aot-skiptier2 | burst 1, rest | 1.0 | 4 ms | 4 ms |
| 2-aot-skiptier2 | cooldown | 0.0 | 0 ms | 0 ms |
| 2-aot-skiptier2 | burst 2 | 2.0 | 4 ms | 3 ms |
| 2-aot-skiptier2 | rest of load | 0.0 | 0 ms | 0 ms |
| 3-warmup | burst 1, first 1 s | 1.0 | 10 ms | 16 ms |
| 3-warmup | burst 1, rest | 1.0 | 5 ms | 7 ms |
| 3-warmup | cooldown | 0.3 | 347 ms | 1041 ms |
| 3-warmup | burst 2 | 1.7 | 407 ms | 1215 ms |
| 3-warmup | rest of load | 0.0 | 0 ms | 0 ms |
| 4-aot-warmup | burst 1, first 1 s | 0.0 | 0 ms | 0 ms |
| 4-aot-warmup | burst 1, rest | 1.0 | 3 ms | 3 ms |
| 4-aot-warmup | cooldown | 0.0 | 0 ms | 0 ms |
| 4-aot-warmup | burst 2 | 2.0 | 4 ms | 3 ms |
| 4-aot-warmup | rest of load | 0.0 | 0 ms | 0 ms |
| 5-aot-skiptier2-warmup | burst 1, first 1 s | 0.0 | 0 ms | 0 ms |
| 5-aot-skiptier2-warmup | burst 1, rest | 1.0 | 3 ms | 3 ms |
| 5-aot-skiptier2-warmup | cooldown | 0.0 | 0 ms | 0 ms |
| 5-aot-skiptier2-warmup | burst 2 | 2.0 | 4 ms | 2 ms |
| 5-aot-skiptier2-warmup | rest of load | 0.0 | 0 ms | 0 ms |


## Deoptimization reasons during the bursts (all runs)

| Configuration | Reasons (count) |
|---|---|
| 1-aot | class_check 12, profile_predicate 4, uninitialized 1 |
| 2-aot-skiptier2 | profile_predicate 12, unstable_if 6 |
| 3-warmup | unstable_if 1372, bimorphic 12, null_check 6, speculate_class_check 4, range_check 1 |
| 4-aot-warmup | unstable_if 9 |
| 5-aot-skiptier2-warmup | unstable_if 1 |


## C2 compilations in burst 1, by the method's tier when the load started (mean per run)

"none": the method had no compiled code (interpreted only). Methods are matched by class and name, ignoring signatures.


| Configuration | Interpreted | Tier 1 | Tier 2 | Tier 3 | Tier 4 (recompiled) |
|---|---|---|---|---|---|
| 1-aot | 86 | 0 | 405 | 0 | 2 |
| 2-aot-skiptier2 | 35 | 0 | 54 | 0 | 11 |
| 3-warmup | 17 | 0 | 7 | 52 | 26 |
| 4-aot-warmup | 2 | 0 | 7 | 2 | 4 |
| 5-aot-skiptier2-warmup | 2 | 0 | 4 | 0 | 3 |


## Methods with the most C2 compile time in the first second of burst 1 (all runs)


**1-aot:** `com.fasterxml.jackson.databind.deser.std.BaseNodeDeserializer::_deserializeContainerNoRecursion` 480 ms; `java.util.DualPivotQuicksort::mixedInsertionSort` 267 ms; `org.apache.coyote.http11.Http11Processor::prepareRequest` 181 ms; `org.apache.catalina.connector.CoyoteAdapter::postParseRequest` 177 ms; `org.apache.coyote.http11.Http11InputBuffer::parseRequestLine` 149 ms; `com.example.events.service.AppendValidator::parseAppend` 129 ms; `com.example.events.repository.PgArrays::setTextArray` 121 ms; `org.apache.coyote.http11.Http11InputBuffer::parseHeader` 110 ms


**2-aot-skiptier2:** `com.example.events.repository.PgArrays::setTextArray` 452 ms; `org.springframework.jdbc.core.JdbcTemplate::execute` 422 ms; `org.springframework.web.filter.RequestContextFilter::doFilterInternal` 326 ms; `org.apache.coyote.AbstractProtocol$ConnectionHandler::process` 254 ms; `org.apache.tomcat.util.net.NioEndpoint$Poller::run` 177 ms; `org.apache.coyote.http11.Http11Processor::service` 175 ms; `org.apache.catalina.connector.CoyoteAdapter::postParseRequest` 168 ms; `com.example.events.service.AppendValidator::parseAppend` 106 ms


**3-warmup:** `com.example.events.service.AppendValidator::parseAppend` 886 ms; `com.fasterxml.jackson.databind.deser.std.BaseNodeDeserializer::_deserializeContainerNoRecursion` 262 ms; `com.fasterxml.jackson.core.json.UTF8StreamJsonParser::_nextTokenNotInObject` 207 ms; `org.apache.catalina.connector.CoyoteAdapter::service` 171 ms; `org.apache.coyote.AbstractProtocol$ConnectionHandler::release` 87 ms; `org.apache.catalina.core.ApplicationFilterFactory::createFilterChain` 68 ms; `com.fasterxml.jackson.core.json.UTF8StreamJsonParser::nextFieldName` 55 ms; `com.fasterxml.jackson.core.json.UTF8StreamJsonParser::_parseName` 46 ms


**4-aot-warmup:** `com.example.events.service.AppendValidator::parseAppend` 291 ms; `com.fasterxml.jackson.core.json.UTF8StreamJsonParser::nextFieldName` 78 ms; `com.fasterxml.jackson.databind.node.ObjectNode::get` 5 ms; `java.util.concurrent.ForkJoinPool::schedule` 5 ms; `java.lang.VirtualThread::schedule` 3 ms; `com.fasterxml.jackson.databind.node.ArrayNode::get` 3 ms; `com.fasterxml.jackson.databind.ObjectMapper::createDeserializationContext` 3 ms; `java.util.concurrent.DelayScheduler$ScheduledForkJoinTask::cancel` 2 ms


**5-aot-skiptier2-warmup:** `com.example.events.service.AppendValidator::parseAppend` 383 ms; `com.fasterxml.jackson.core.json.UTF8StreamJsonParser::nextFieldName` 76 ms; `com.fasterxml.jackson.databind.ObjectMapper::createDeserializationContext` 11 ms; `com.fasterxml.jackson.databind.ObjectMapper::constructType` 8 ms; `com.example.events.service.IngestBatcher::lambda$write$0` 3 ms; `com.fasterxml.jackson.databind.node.ArrayNode::size` 1 ms; `com.fasterxml.jackson.core.json.UTF8StreamJsonParser::_closeInput` 1 ms

