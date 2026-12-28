# Blood, Apollo Server, Juniper and async-graphql

For v0.2.0 with Blood 0.0.25, see the [new in-process results](../PERFORMANCE.md#in-memory-graphql-engines--28-december-2026)
and [reproduction instructions](blood-025/README.md#postgresql-and-in-memory-queries).
For real SQL reads with a limited connection pool, see the [PostgreSQL comparison](proxy.md#four-server-comparison).

Local Linux measurements, 24 December 2026. All four resolved the same
`{posts{title author{name}}}` query. Each operation constructed 100 posts
and returned the same ordered JSON. The author source had 10 distinct keys
unless indicated. The greeting and title-only queries isolate execution
without any author reads.

The new execution paths are in [3040535](https://github.com/bl42/graphql-blood/commit/30405359c37c7880d575739c7095f9f1052b6484).
The engine and worker timing runs preceded a guard against resuming abandoned
handles across bounded mutations. All timed operations were queries with
the default pending limit. The final engine fixtures passed the response
and backend checks again after that change.

## Engine: microseconds per operation

Lower is better. Median of five timed loops per case, **367,000 checked
operations**. Each loop starts with query text and ends with encoded JSON
and a comparison to the reference response. Startup, schema construction and
warmup are excluded. [Raw timings](engines.csv) · [Runner](engines.py)

| Query | Blood | GraphQL.js | Apollo Server | Juniper | async-graphql |
|---|---:|---:|---:|---:|---:|
| Greeting | 0.58 | 52.27 | 10.90 | 1.44 | 2.40 |
| 100 titles | 5.02 | 95.15 | 59.54 | 61.18 | 45.43 |
| 10 authors, direct | 8.10 | 143.09 | 162.96 | 135.84 | 88.94 |
| 10 authors, loader | 8.59 | 357.57 | 369.51 | 430.37 | 1,120.05 |
| 100 authors, direct | 8.59 | 147.37 | 147.52 | 138.06 | 88.16 |
| 100 authors, loader | 11.45 | 362.26 | 370.43 | 445.73 | 1,135.89 |
| 25 µs work per call, direct | 2,514.40 | 2,755.23 | 2,688.53 | 2,641.92 | 2,600.15 |
| 25 µs work per call, loader | 33.74 | 454.92 | 387.12 | 454.50 | 1,144.81 |
| 5 ms wait per call, direct | 5,142.66 | 6,117.55 | 5,577.25 | 6,414.79 | 6,342.47 |
| 5 ms wait per call, loader | 5,105.51 | 5,730.03 | 5,868.12 | 6,937.83 | 7,425.45 |

GraphQL.js runs `graphql()` with the same executable schema and resolvers as
Apollo. Apollo's `executeOperation` keeps its default warm document cache.
Blood uses `Execution.Typed` with document caching off. Juniper and
async-graphql use their async request execution APIs on current-thread Tokio.
Each loader is created inside the operation. GraphQL.js is the underlying
engine comparison for Apollo; both JS columns are measured independently.

### Synchronous path before and after

The synchronous `bench.main profile` fixture from `4ab1e3d` ran
against both `4ab1e3d` and `3040535`, alternating execution order for 12 timed
rounds on CPU 4 after one warmup round. Each process checked 140,000 greetings
or 11,500 nested operations, for 10,908,000 timed checks including both builds.
Median wall time per operation (including process startup) increased by
0.01–0.39% for greetings and 2.02–2.61% for 100 posts across direct, loader
and warm document cache modes. Allocations, allocated bytes, buffer copies
and response lengths matched in all six comparisons.

## N+1: what the loaders changed

The initial list fetch is common. For each case, the runner traces two
consecutive operations before timing and requires these additional author reads
on **each** operation. Timed runs disable tracing and verify every response.

| Case | Direct calls / keys | Loader calls / keys |
|---|---:|---:|
| Greeting or titles | 0 / 0 | 0 / 0 |
| 100 posts, 10 authors | 100 / 100 | 1 / 10 |
| 100 posts, 100 authors | 100 / 100 | 1 / 100 |

- [Blood 0.0.19](native/main.blood): generated `dataloader.Load<Author>` with a request-local cache.
- [Apollo Server 6.0.1 and GraphQL.js 17.1.0](apollo.mjs): DataLoader.js 2.2.3 in the request context.
- [Juniper 0.18.0](rust/src/main.rs): `dataloader` 0.18.0 cached loader for Tokio, default 10 yields.
- [async-graphql 7.2.1](rust/src/main.rs): its `DataLoader` with `HashMapCache` and the default 1 ms batching delay. Zero delay split the repeated-author fixture into multiple reads in a preliminary check. The 1 ms delay dominates single-operation results. Its cost overlaps across HTTP clients.

Batching adds overhead when lookups are cheap. With 25 µs of CPU work per
author call, the same Blood query went from 2.51 ms to 33.74 µs. When the
100 direct waits overlap, a loader mainly reduces backend pressure. Adding
queue time or limiting connections would change that tradeoff.

## HTTP: in-memory and fixed CPU work

Median requests/s with 16 clients. Higher is better. The driver checked
4,631,940 responses over 96 samples. [Raw rates and latency data](four.csv)

| Query | Blood inline | Apollo Server | Juniper | async-graphql |
|---|---:|---:|---:|---:|
| Greeting | 252,380 | 29,918 | 157,924 | 141,341 |
| 10 authors, direct | 75,090 | 6,440 | 6,115 | 9,611 |
| 10 authors, loader | 77,908 | 2,116 | 2,094 | 5,468 |
| 100 authors, direct | 80,210 | 6,415 | 6,613 | 9,893 |
| 100 authors, loader | 64,521 | 2,209 | 2,019 | 4,144 |
| 25 µs work per call, direct | 396 | 340 | 376 | 383 |
| 25 µs work per call, loader | 26,843 | 2,112 | 2,045 | 4,967 |

The two Blood configurations are close for ten in-memory authors. With
100 distinct authors the loader has more bookkeeping and direct wins.
The fixed CPU workload spends at least 2.5 ms in 100 direct reads on
every server. One batch pays the simulated fixed cost once.

## HTTP: waiting on a backend

Each cell is **requests/s (p95 ms)**. The 5 ms delay is simulated. There
were 50,148 checked requests in 60 samples. [Raw data](workers.csv)

| Resolver and clients | Blood inline | Blood 16 workers | Apollo Server | Juniper | async-graphql |
|---|---:|---:|---:|---:|---:|
| Direct, 1 | 192 (5.23) | 190 (5.33) | 162 (6.85) | 152 (7.01) | 154 (6.63) |
| Loader, 1 | 192 (5.44) | 191 (5.49) | 163 (7.12) | 144 (7.20) | 134 (7.68) |
| Direct, 16 | 193 (89.39) | 3,097 (5.30) | 751 (38.32) | 1,803 (9.81) | 1,979 (9.18) |
| Loader, 16 | 192 (89.30) | 3,101 (5.30) | 1,330 (20.60) | 971 (22.26) | 1,641 (11.27) |

Blood's direct fixture returns `Async<Author,Read>` containing an ID and a
monotonic due time per read. Completion sleeps only for the remaining time.
The JS fixtures use timers; Rust uses Tokio sleep. Timer resolution and
registration costs differ. No database, network backend or connection pool
was used. These numbers measure scheduling under a fixed wait.

All servers were pinned to one logical CPU. The original Blood fixture waits inline
on the listener, so 16 clients queue behind each other. The optional
[HTTP worker pool](../docs/plugins.md#concurrent-http-requests) variant
uses 16 native HTTP workers, 32 admitted requests and `BLOOD_THREADS=24`
on that same CPU. It calls the generated `execute` on each request. This
uses more threads than the JS and Rust event loops. The test does not
establish scalability to thousands of clients or equal memory usage.

## Reproduce

Use Linux, `taskset`, Python 3, Blood 0.0.25, Clang, Node.js 22 with npm,
Rust/Cargo (tested with rustc 1.99.1), and Go for the HTTP driver.
Rust and JS dependencies are locked. From the repository root:

```sh
python3 -B benchmarks/engines.py --cpu 5 --rounds 5 --out local-core.csv
python3 -B benchmarks/run.py --four --cases hello repeated unique work \
  --rounds 3 --seconds 1 --cpu 13 --load-cpus 8-11 --out local-http.csv
python3 -B benchmarks/run.py --workers --cases io io-one \
  --rounds 3 --seconds 1 --cpu 6 --load-cpus 1-3 --out local-io.csv
python3 -B benchmarks/engines.py --report local-core.csv
python3 -B benchmarks/report.py local-http.csv
python3 -B benchmarks/report.py local-io.csv
```

Change CPU assignments to suit your host. On NixOS, prefix the run commands
with `nix shell nixpkgs#cargo nixpkgs#rustc nixpkgs#gcc nixpkgs#go -c`.
Use `--check` to run just the response and read checks. Output files must be
new. The report commands work offline with Python alone.

Host: AMD Ryzen AI MAX+ 395, Linux x86-64, Node.js 22.24.0. The suite uses
release builds and `NODE_ENV=production`. [Engine cases](engines.py) specify
fixed warmup and timed iteration counts. Within a case the runner shuffles
engine order with a fixed seed and runs all loops in the same warmed process
per engine. The [HTTP runner](run.py) shuffles server order each round.
Apollo uses its standalone server, Rust uses Axum 0.8.9 on Tokio 1.55.0
and Blood uses its native HTTP library. The Rust adapters accept only the
benchmark's fixed query envelope.

The [Go driver](client.go) sends closed-loop HTTP/1.1 keep-alive POSTs over
loopback. Each sample warms for three seconds in round one and one second
thereafter, then measures for one second, finishing in-flight requests.
The tables use median throughput and median per-run nearest-rank p95.
CPU affinity separates load generation from server execution. Different
suites ran on separate cores of the same machine and can share system load.
Short local samples are sensitive to scheduling, CPU clocks and GC.
