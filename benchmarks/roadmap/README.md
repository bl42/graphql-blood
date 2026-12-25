# Execution, delivery and database benchmarks · 25 December 2026

The library revision measured here is [e9e8930](https://github.com/bl42/graphql-blood/commit/e9e893066fe712f113af9f2d204179a53702479d). Run `python3 -B benchmarks/roadmap.py` from the repository root to validate the archived comparisons and print all medians, HTTP p95s, peak application memory during database tests and SQL counts. The report runs offline with the Python standard library. CI checks the measurements for completeness and consistency; timing is not a pass/fail gate.

## In-process execution

Median microseconds per operation, five rounds, 367,000 checked operations. Lower is faster. [Raw samples](engines.csv)

| Query | Blood | GraphQL.js | Apollo Server | Juniper | async-graphql |
|---|---:|---:|---:|---:|---:|
| Greeting | 0.85 | 58.09 | 10.66 | 1.43 | 2.55 |
| 100 titles | 4.53 | 126.44 | 79.82 | 66.56 | 49.52 |
| 10 authors, direct | 7.74 | 144.89 | 164.07 | 150.09 | 99.92 |
| 10 authors, loader | 8.27 | 456.52 | 422.54 | 475.30 | 1,152.12 |
| 100 authors, direct | 11.04 | 209.68 | 208.28 | 188.29 | 97.70 |
| 100 authors, loader | 11.20 | 442.52 | 385.92 | 482.80 | 1,178.66 |
| 25 µs per call, direct | 2,513.94 | 2,823.81 | 2,735.93 | 2,677.59 | 2,625.24 |
| 25 µs per call, loader | 33.25 | 525.68 | 466.21 | 479.20 | 1,156.63 |
| 5 ms wait per call, direct | 5,178.86 | 5,876.97 | 5,776.90 | 6,546.39 | 6,369.88 |
| 5 ms wait per call, loader | 5,192.73 | 5,839.93 | 5,792.78 | 6,843.39 | 7,348.27 |

The nested query returns 100 posts. Direct execution issues 100 author calls. The loader makes one call for 10 or 100 unique keys. It adds bookkeeping for cheap lookups. With 25 µs of fixed CPU work per call it cut Blood's time from 2.51 ms to 33.25 µs. With overlapping waits, fewer calls made little difference to a single operation's elapsed time.

## In-memory HTTP

Median requests/s with 16 clients, three rounds. The [main run](http.csv) checked 2,632,147 responses. The repeated-author direct query had a median p95 of 0.417 ms on Blood, 3.063 ms on Apollo, 2.727 ms on Juniper and 1.882 ms on async-graphql.

| Query | Blood | Apollo Server | Juniper | async-graphql |
|---|---:|---:|---:|---:|
| Greeting | 100,278 | 23,954 | 76,892 | 80,337 |
| 10 authors, direct | 67,033 | 5,968 | 5,959 | 8,552 |
| 10 authors, loader | 63,999 | 2,081 | 2,063 | 5,208 |
| 100 authors, direct | 67,396 | 6,123 | 6,139 | 8,837 |
| 100 authors, loader | 54,302 | 2,360 | 2,109 | 3,954 |
| 25 µs per call, direct | 396 | 346 | 373 | 382 |
| 25 µs per call, loader | 24,445 | 2,189 | 2,037 | 4,707 |

The greeting varied substantially: Blood ranged from 74,133 to 102,738 requests/s. A [separate repeat](hello.csv) kept the same server CPU and moved the load generator from two CPUs to four after the other benchmark suites finished. Across 3,505,993 checked responses, the direct medians were 249,237 for Blood, 30,436 for Apollo, 165,254 for Juniper and 141,674 for async-graphql. Both client placement and host load changed. Treat the rates as end-to-end measurements under those conditions.

## HTTP with overlapping 5 ms waits

Median requests/s across three rounds and 48,628 checked responses. These waits simulate backend latency. The standard Blood listener processes synchronous work on its event loop. With 16 simultaneous clients the worker listener reached 3,089 requests/s with 5.33 ms p95, compared with 196 requests/s and 88.98 ms p95 on the standard listener. The single-client results show the small cost of handing off each request. [Raw samples](workers.csv)

| Clients and strategy | Blood standard | Blood 16 workers | Apollo Server | Juniper | async-graphql |
|---|---:|---:|---:|---:|---:|
| 1, direct | 193.4 | 192.6 | 165.4 | 152.3 | 154.8 |
| 1, loader | 192.6 | 192.1 | 162.7 | 145.4 | 134.0 |
| 16, direct | 195.6 | 3,088.5 | 747.3 | 1,671.1 | 1,867.5 |
| 16, loader | 195.0 | 3,015.7 | 956.6 | 1,085.1 | 1,591.9 |

## PostgreSQL

The [four-server run](postgres.csv) checked 167,557 timed operations and 5,404,561 SQL executions including warmup. In process, with ten authors, Blood took 1,161.70 µs for direct reads and 79.07 µs with a loader. The HTTP results below show median requests/s with **p95 latency in milliseconds** in parentheses, over three rounds with 16 clients.

| Authors and strategy | Blood | Apollo Server | Juniper | async-graphql |
|---|---:|---:|---:|---:|
| 10, direct | 917 (21.50) | 313 (72.70) | 851 (26.16) | 1,035 (19.46) |
| 10, loader | 17,656 (1.32) | 950 (30.98) | 1,720 (11.01) | 3,426 (5.85) |
| 100, direct | 1,133 (17.28) | 354 (67.20) | 1,158 (16.75) | 1,077 (15.94) |
| 100, loader | 14,423 (1.45) | 815 (31.64) | 1,782 (9.58) | 3,363 (5.54) |

Blood led the loader cases. For direct reads, async-graphql led with 10 authors and Juniper led with 100. The ten-author loader used 10.6 MiB median peak application RSS for Blood, 219.9 for Apollo, 12.6 for Juniper and 13.4 for async-graphql. All loaders averaged one author statement per request except async-graphql, which averaged 1.89 with ten authors and 1.69 with 100.

The [separate native pipeline comparison](pipelines.csv) checked 28,800 timed operations and 2,750,490 SQL executions including warmup. Median µs per operation, three rounds, **without HTTP**:

| Authors | Strategy | Blood | Juniper | async-graphql |
|---:|---|---:|---:|---:|
| 10 | Direct | 1,163.23 | 1,024.16 | 955.91 |
| 10 | Depth 1 | 1,181.61 | 1,004.88 | 941.02 |
| 10 | Depth 8 | 286.64 | 956.34 | 898.63 |
| 10 | Loader | 80.77 | 576.37 | 1,222.41 |
| 100 | Direct | 1,176.29 | 1,019.44 | 951.78 |
| 100 | Depth 1 | 1,184.96 | 1,004.02 | 936.31 |
| 100 | Depth 8 | 283.85 | 960.37 | 900.89 |
| 100 | Loader | 146.17 | 663.13 | 1,309.10 |

## Ordinary queries and compiled operations

Each column compares two release builds on the **same logical CPU** against `f99a9f5`. Lower is faster. The first two runs exposed a regression with the new features disabled. The final two runs include the execution changes made during review. We measured 32 rounds per pair, reversing the order every round. Each run covers 8,576,000 timed operations from query text to checked JSON.

| Query | [Initial, CPU 31](native.csv) | [Initial, CPU 15](repeat.csv) | [Final, CPU 15](optimized.csv) | [Final, CPU 28](replication.csv) |
|---|---:|---:|---:|---:|
| Greeting | +5.12% | +4.46% | −0.73% | −2.68% |
| 100 titles | +9.34% | +14.71% | −5.34% | −5.27% |
| 100 posts, 10 authors, direct | +3.74% | +3.78% | −3.52% | −3.50% |
| 100 posts, 10 authors, loader | +2.79% | +2.66% | −3.31% | −3.10% |
| 100 posts, 100 authors, loader | +2.60% | +2.47% | −2.60% | −2.23% |

The executor now writes text into response slots as it creates them. A single text field can reuse a completed parent slot when there are no siblings or later patches. Parsing and validation skip absent arguments and directives. The ordinary path creates no backend watchers, compiled plans or streaming workers. All five final medians improved on both CPUs. CPU frequency, binary layout and other work on the host can affect small differences. These results cannot establish zero overhead on every workload.

The allocation profile over 2,000 operations matched the baseline for the 5,210-byte response: direct **18 allocations / 61,040 bytes / 0 buffer copies**, loader **30 / 66,968 / 0**, warm document cache **14 / 54,864 / 3**.

The [variable-binding benchmark](../plans.blood) ran 320,000 operations, alternating direct and compiled execution across eight rounds. Each operation changes a string and checks the response for both aliases. The median fell from **1,608.4 to 909.3 ns/op** (43.46% less time). Compilation happens once outside the timer. Operations with variable-dependent selection merging have a [different execution path](../../docs/compiled.md). [Raw timings](plans.csv)

## What was measured

Linux x86-64, AMD Ryzen AI MAX+ 395, Blood 0.0.19, Node 22.24.0, PostgreSQL 17.12, Rust 1.99.1, Go 1.27.4. Each comparison pins the application to one logical CPU. Only one implementation receives measured traffic at a time within each suite. Independent suites and verification jobs ran on the same host. All data is local, with warm caches. Production latency and capacity depend on network distance, backend limits, hardware, and query mix.

* The [engine runner](../engines.py) checks exact JSON and verifies backend calls on two consecutive operations before timing. Blood uses uncached typed execution. Apollo Server 6.0.1 retains its default document cache. GraphQL.js 17.1.0 also runs independently. Juniper 0.18.0 and async-graphql 7.2.1 use current-thread Tokio. Loader state is per operation. The async-graphql loader has its default 1 ms batching delay. See [fixture details](../four.md).
* The [HTTP client](../client.go) checks response status and bytes over loopback with persistent connections. The [runner](../run.py) randomizes order per round. After warmup, each sample lasts one second. The 5 ms wait case overlaps independent reads within an operation. The worker listener allows up to 16 operations to make progress while a synchronous resolver waits.
* The [database runner](../postgres.py) creates a private cluster, seeds 100,000 posts and 10,000 authors, and checks SQL calls and returned rows with `pg_stat_statements`, including warmup. Each server uses four database connections. A loader may split its reads under concurrency; the report retains the observed counts.
* The [matched pipeline runner](../pipelines.py) compares the three native implementations with one operation at a time. Blood groups reads behind one PostgreSQL `Sync`; the Rust drivers overlap queries on each connection. Direct and pipeline strategies issue 101 statements; a loader issues two. This fixture has its [own connection pool](../pipelines.md). The [library adapter](../../docs/backend.md) is measured separately.

## Integration and review

* [Backend cancellation](../../scripts/backend.py): a 75 ms deadline or simulated peer loss closed a stalled HTTP response in 100–101 ms and interrupted a three-second PostgreSQL sleep in about 80 ms. The data connection remained usable. The ordered schedule checked 10,000 reads at depths 1, 8 and 32 in 94.6, 22.9 and 16.0 ms. It also checked a shared deadline across chunks and recovery after an aborted statement.
* [Delivery](../../scripts/realtime.mjs): Apollo Client read 4,000 multipart payloads at 4,963/s, checked against GraphQL.js. Tests cover weighted `Accept`, early initial delivery, cancellation, the shared connection limit and overload. With 96 file descriptors available, all 250 saturation cycles recovered after 2,000 abrupt disconnects. RSS rose from 5,416 to 5,472 KiB, and open descriptors fell from 17 to 7. This finite run cannot rule out longer-term leaks.
* [Federation](../../docs/federation.md): Apollo Gateway composed two generated subgraphs and checked 500 cross-service operations at 820/s. Direct HTTP reads returned 50,000 checked entities at 148,547/s. The matching SDL run reached 1,103 operations/s and 175,907 entities/s. These are single client-inclusive runs. The external consumer suite includes invalid key, parameter, external field and loader declarations.
* [Conformance](../../scripts/validation.sh): 1,079 executable documents, 363 schemas, 1,260 execution cases, 174 introspection and SDL round trips, and 14 subscription requests. Five documented differences between the specification and reference implementation; zero unexpected mismatches.

## Reproduce

Use the checkout containing this report, with full Git history, a non-root Linux account, `taskset`, Python 3.12+, Blood and Clang, Node and npm, Go, Cargo and Rust, and PostgreSQL 17 tools including `pg_stat_statements`. See the [setup instructions](../four.md) and [database details](../postgres.md). The output files must be new. The commands use the recorded CPU numbers; adjust them for your machine and keep client, application and database CPU sets separate. The ordinary comparison builds both Git revisions with the same [fixture](../native/main.blood). The other commands build the current checkout.

```sh
out=$(mktemp -d)
python3 -B benchmarks/compare_native.py f99a9f5 72fff2f --cpu 31 --rounds 32 --csv "$out/native.csv"
python3 -B benchmarks/compare_native.py f99a9f5 72fff2f --cpu 15 --rounds 32 --csv "$out/repeat.csv"
python3 -B benchmarks/compare_native.py f99a9f5 e9e8930 --cpu 15 --rounds 32 --csv "$out/optimized.csv"
python3 -B benchmarks/compare_native.py f99a9f5 e9e8930 --cpu 28 --rounds 32 --csv "$out/replication.csv"
python3 -B benchmarks/allocations.py --rounds 2000
python3 -B benchmarks/roadmap.py --plans "$out/plans.csv" --cpu 14
python3 -B benchmarks/engines.py --rounds 5 --cpu 7 --out "$out/engines.csv"
python3 -B benchmarks/run.py --four --cases hello repeated unique work --rounds 3 --seconds 1 --cpu 14 --load-cpus 4-5 --out "$out/http.csv"
python3 -B benchmarks/run.py --four --cases hello --rounds 3 --seconds 1 --cpu 14 --load-cpus 8-11 --out "$out/hello.csv"
python3 -B benchmarks/run.py --workers --cases io io-one --rounds 3 --seconds 1 --cpu 7 --load-cpus 1-3 --out "$out/workers.csv"
python3 -B benchmarks/postgres.py --rounds 3 --clients 0 16 --authors 10 100 --cpu 12 --db-cpus 6,15 --load-cpus 8-11 --out "$out/postgres.csv"
python3 -B benchmarks/pipelines.py --rounds 3 --cpu 13 --db-cpus 0-3 --out "$out/pipelines.csv"
python3 -B benchmarks/roadmap.py --report "$out"
```

The archive verifier expects the recorded CPU numbers for revision comparisons. For other CPU assignments use the summaries printed by each runner. The [CI workflow](../../.github/workflows/test.yml) gives the build commands and dependencies for the integration drivers. For the longer realtime run use `BLOOD_THREADS=16 CHURN=250 TRIALS=2000` and a 96-descriptor limit; for both federation runs use `TRIALS=500`.
