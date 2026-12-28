# GraphQL benchmarks

**[Four servers on the v0.2.0 workloads](../PERFORMANCE.md)** covers the PostgreSQL feed over HTTP and nginx HTTPS, in-memory queries, SSE and multipart responses. [Reproduce the runs](blood-025/README.md#four-server-comparison).

**[Blood 0.0.25 upgrade](blood-025/README.md)** compares this checkout with v0.1.0 on Blood 0.0.23 across ordinary execution, PostgreSQL, SSE, multipart and WebSockets.

**[Application-owned HTTP server](mount.md)** measures CPU per request and throughput across the HTTP mount change. [Mounted PostgreSQL feed](proxy.md#mounted-server) covers direct HTTP, nginx and native HTTPS.

**[A paginated feed behind nginx](proxy.md)** compares Blood, Apollo Server, Juniper and async-graphql with mixed PostgreSQL queries over direct HTTP and verified HTTPS.

**[Native HTTPS](proxy.md#native-https)** compares the same Blood application on direct HTTP, nginx and Blood TLS 1.3.

**[Blood 0.0.23](blood-023/README.md)** covers worker-pool memory, compiler output and paired ordinary execution with the configured reactor disabled.

**[Configured listener wakeups](concurrency.md#configured-listener-wakeups)** measures kernel waits while idle and while an upstream HTTP request stalls.

**[Concurrency and saturation](concurrency.md)** covers a fixed worker pool, single and sharded native Blood listeners, single- and multithreaded Tokio comparisons, typed readiness selection, dependent reads and ordinary execution.

**[Realtime, workers and Federation 2](realtime.md)** covers the six optional features, checks ordinary execution against the previous revision and links the [raw timing samples](realtime.csv).

**[PostgreSQL pipelining: Blood and Rust](pipelines.md)** compares direct queries, two pipeline depths and request-local loaders on Blood, Juniper and async-graphql. [Run the comparison](pipelines.py) or [inspect the samples](pipelines.csv).

**[PostgreSQL results and reproduction](postgres.md)** compare the same four servers against one seeded database, in process and with 1, 16 and 64 HTTP clients. The [runner](postgres.py) starts each server separately and checks the SQL counts recorded by PostgreSQL.

**[Four-server results and reproduction](four.md)** compare Blood, Apollo Server, Juniper and async-graphql in process and over HTTP, with direct lookups and request-local loaders. The engine suite also measures GraphQL.js on its own. The historical two-server HTTP runs below remain reproducible with `run.py` and `report.py`.

This benchmark asks two questions: how much work can each server do when a lookup is cheap, and when does batching justify its overhead? It measures the complete HTTP path on one machine. The [raw CSV](results.csv) and [summary script](report.py) accompany the [main README](../README.md#performance).

## Concurrent query roots

Run `BLOOD_THREADS=4 blood run --release concurrent.main` from the repository root. The [native example](../examples/concurrent/main.blood) rotates three configurations across 12 rounds and checks all 18,468 responses. Each delayed round times one request per configuration; each in-memory round averages 512 requests per configuration. Medians from a local run on 24 December 2026:

| Three root fields | Serial runner | Width 2 | Width 3 |
| --- | ---: | ---: | ---: |
| Simulated waits of 20, 40 and 30 ms | 90.27 ms | 70.24 ms | 40.18 ms |
| In-memory values | 1.13 µs | 5.00 µs | 5.10 µs |

These are in-process `Handler.run` times. The delayed case uses `std.tasks.sleep`; actual latency depends on the backend and connection pool. At width two, the third field starts after both earlier fields finish. Scheduling and separate worker frames cost more than the three in-memory reads. [Configuration and serial fallbacks](../docs/plugins.md#concurrent-query-roots).

## Results · 23 December 2026

All 28,186,544 timed requests across 168 samples returned the expected result. The client opened no new connections during measurement. Its busiest sample used 2.94 of seven assigned logical CPUs on average. Each row below uses 16 clients unless stated otherwise.

With 100 posts and ten distinct authors, the direct servers were faster than their loader variants in all seven in-memory rounds. Adding 25 µs of simulated work per call reversed that result in all seven rounds. In that case the loaders reduced p95 latency from 62.868 to 12.098 ms for Apollo and from 43.058 to 0.899 ms for Blood. The greeting does no lookups; the Apollo loader variant still constructs its request-local loader.

### Requests per second

| Query | Apollo | Blood | Apollo + DataLoader.js | Blood + DataLoader |
| --- | ---: | ---: | ---: | ---: |
| Greeting | 29,880 | 265,245 **(+787.7%)** | 30,012 | 261,072 **(+769.9%)** |
| 1 post, 1 author | 27,079 | 213,344 **(+687.8%)** | 17,837 | 192,660 **(+980.1%)** |
| 100 posts, 10 authors | 6,088 | 66,829 **(+997.7%)** | 2,462 | 37,834 **(+1,436.5%)** |
| 100 posts, 100 authors | 6,092 | 66,741 **(+995.5%)** | 2,563 | 31,279 **(+1,120.5%)** |
| 100 posts, 10 authors, 25 µs/call | 358 | 396 **(+10.5%)** | 2,333 | 19,598 **(+739.9%)** |
| 100 posts, 10 authors, 1 client | 5,778 | 32,989 **(+470.9%)** | 2,566 | 23,669 **(+822.2%)** |

Percentages compare each Blood result with the Apollo configuration immediately to its left: `(Blood − Apollo) / Apollo × 100`, using unrounded median requests per second.

### p50 latency (ms)

| Query | Apollo | Blood | Apollo + DataLoader.js | Blood + DataLoader |
| --- | ---: | ---: | ---: | ---: |
| Greeting | 0.484 | 0.056 | 0.480 | 0.057 |
| 1 post, 1 author | 0.519 | 0.070 | 0.613 | 0.078 |
| 100 posts, 10 authors | 2.497 | 0.232 | 5.480 | 0.419 |
| 100 posts, 100 authors | 2.454 | 0.232 | 5.243 | 0.508 |
| 100 posts, 10 authors, 25 µs/call | 40.996 | 42.880 | 5.813 | 0.814 |
| 100 posts, 10 authors, 1 client | 0.163 | 0.029 | 0.278 | 0.041 |

### p95 latency (ms)

| Query | Apollo | Blood | Apollo + DataLoader.js | Blood + DataLoader |
| --- | ---: | ---: | ---: | ---: |
| Greeting | 0.956 | 0.087 | 0.951 | 0.089 |
| 1 post, 1 author | 1.064 | 0.103 | 2.978 | 0.108 |
| 100 posts, 10 authors | 2.924 | 0.347 | 11.700 | 0.516 |
| 100 posts, 100 authors | 4.711 | 0.350 | 11.063 | 0.600 |
| 100 posts, 10 authors, 25 µs/call | 62.868 | 43.058 | 12.098 | 0.899 |
| 100 posts, 10 authors, 1 client | 0.273 | 0.036 | 1.086 | 0.048 |

### Requests per second, minimum–maximum

| Query | Apollo | Blood | Apollo + DataLoader.js | Blood + DataLoader |
| --- | ---: | ---: | ---: | ---: |
| Greeting | 29,648–30,339 | 262,904–266,135 | 29,734–30,160 | 257,839–261,858 |
| 1 post, 1 author | 26,763–27,169 | 210,157–213,653 | 14,891–18,647 | 190,605–193,204 |
| 100 posts, 10 authors | 6,061–6,135 | 66,638–67,024 | 2,304–2,532 | 37,785–37,932 |
| 100 posts, 100 authors | 6,040–6,137 | 66,215–66,884 | 2,412–2,626 | 31,185–31,321 |
| 100 posts, 10 authors, 25 µs/call | 344–368 | 396–396 | 2,164–2,372 | 19,323–19,622 |
| 100 posts, 10 authors, 1 client | 5,642–5,844 | 32,791–33,041 | 2,406–2,688 | 23,549–23,704 |

## What ran

| Server | Direct author resolver | With a request-local loader |
| --- | --- | --- |
| [Apollo Server 6.0.1](apollo.mjs) | Synchronously construct one author per post | Create [DataLoader.js 2.2.3](https://github.com/graphql/dataloader) in `context`, call `load(id)` per post and resolve one batch in key order |
| [graphql-blood](native/main.blood) | Synchronously construct one author per post | Return `dataloader.Load<Author>` and resolve the collected keys into `dataloader.Row` values using the [public package](../dataloader/README.md) |

Both use their normal standalone listeners, build schemas at startup and materialize posts per request. Apollo runs in production mode with its default document cache and plugins. Blood uses `@derive(graphql.Api)` and `serve` from [9c5a64c](https://github.com/bl42/graphql-blood/tree/9c5a64cac0c9dbe78a6d8d002bbe94a0c53d94ca). The experimental compiler on the design branch plays no part in these numbers. Neither server caches responses. Differences include the HTTP library, defaults, GraphQL executor, data structures, runtime and JSON serialization.

The greeting sends `{hello}`. Every other case sends the same query:

```graphql
{ posts { title author { name } } }
```

Each fixture generates names from string keys. For example, post 11 in the ten-author case has title `Post 11` and author `Name user-1`. The result is deterministic and ordered.

| Case | Posts | Distinct authors | Calls / keys, direct | Calls / keys, loader | Clients |
| --- | ---: | ---: | ---: | ---: | ---: |
| `hello` | 0 | 0 | 0 / 0 | 0 / 0 | 16 |
| `single` | 1 | 1 | 1 / 1 | 1 / 1 | 16 |
| `repeated` | 100 | 10 | 100 / 100 | 1 / 10 | 16 |
| `unique` | 100 | 100 | 100 / 100 | 1 / 100 | 16 |
| `work` | 100 | 10 | 100 / 100 | 1 / 10 | 16 |
| `serial` | 100 | 10 | 100 / 100 | 1 / 10 | 1 |

Only `work` adds a **simulated 25 µs synchronous cost per repository call**. Each server checks a monotonic clock in a busy loop, once per single read or once per batch. This models a fixed cost of about 2.5 ms per direct request versus 0.025 ms per batched request, plus work per returned key. A real database has its own query costs, connection pool and potential for overlapping I/O. These results cannot predict its latency.

## Measurement

- **Machine:** AMD Ryzen AI MAX+ 395, Linux 6.18.67 x86-64, performance governor. All servers used logical CPU 13 with `taskset`. The Go driver used CPUs 8–12 and 14–15, excluding the server's SMT sibling. Only one server was under load at a time. The host was shared and frequency scaling was enabled.
- **Versions:** Blood 0.0.19 release build with `BLOOD_THREADS=1`, Node.js 22.24.0 with `NODE_ENV=production`, GraphQL.js 17.1.0, npm 10.9.9, Go 1.27.4 and Python 3.14.10. [npm lockfile](package-lock.json) · [Blood lockfile](../package.lock).
- **Traffic:** HTTP/1.1 keep-alive POST to `127.0.0.1` with `Content-Type` and `Accept` set to `application/json`. One operation per request. The [driver](client.go) uses a closed loop: each client starts its next request after checking the previous response. Connections, schema compilation and process startup warm up before timing. No TLS, compression, external service, disk reads for author data or HTTP request arrays.
- **Correctness:** Before timing, the [runner](run.py) starts each fixture with tracing, checks two consecutive responses and verifies the sequence of fetch sizes separately for each request. `fetches` and `keys` in the CSV come from these checks. Timed processes disable tracing. The driver rejects non-200 responses, redirects, read errors, timeouts and any discrepancy in the expected compact JSON after trimming surrounding whitespace.
- **Sampling:** Seven rounds per workload, with the four configurations shuffled each round using seed `20261223` plus the workload index. Each configuration stays alive across rounds for that workload. Warmup lasts three seconds per configuration in round one and one second in later rounds. Each sample admits requests for three seconds, then finishes outstanding responses. Throughput is completed responses divided by actual elapsed time including that final drain.
- **Statistics:** The headline rate is the median of seven rates. Ratios divide the unrounded medians. Each latency measures client request construction through response verification, including queueing at this concurrency. The tables report the median of the seven per-run nearest-rank percentiles. A closed-loop client slows down when the server slows down, so these percentiles describe this test load only. `new_connections` counts client dials after warmup; `client_cpu_ns` measures aggregate driver CPU time.

## Reproduce

Recalculate the tables from the published measurements with Python alone:

```sh
python3 -B benchmarks/report.py benchmarks/results.csv
```

For a new run, use Linux with `taskset`, Blood 0.0.25 and its Clang toolchain, Node 22.18+ on the 22.x line or Node 24, npm, Go and Python 3.10+. The runner builds in a temporary directory and installs the locked JavaScript dependencies there. Pick separate available cores with `lscpu -e=CPU,CORE`. The published run used:

```sh
python3 -B benchmarks/run.py --cpu 13 --load-cpus 8-12,14-15 --rounds 7 --seconds 3 --out local.csv
python3 -B benchmarks/report.py local.csv
```

Allow about 13 minutes. The output file must be new. Use `--check` for the response and repository checks alone, or `--cases repeated work` for just the two matching ten-author fixtures. On NixOS, `nix shell nixpkgs#go -c python3 -B benchmarks/run.py ...` can supply Go.

## Typed execution allocations

Use Blood and Python to profile the same fixture in process, without HTTP or simulated backend delays:

```sh
python3 -B benchmarks/allocations.py
python3 -B benchmarks/allocations.py --posts 1000 --authors 50
python3 -B benchmarks/allocations.py --query '{posts{title first:author{name} second:author{name}}}'
python3 -B benchmarks/allocations.py --sites loader
```

The default query selects `title` and `author { name }` for 100 posts and ten authors. `direct` and `loader` use the typed executor with caching off. `cache` runs direct resolvers with a one-entry document cache. Each mode builds the schema and executes one warmup request, then checks 500 responses against the first one. `--rounds` changes the repetition count. `--sites` runs `blood profile --alloc` for a single mode and includes startup and warmup in its totals.

The per-operation counters cover the resolver fixture, planning, execution and serialization. Allocated bytes measure allocation volume, not peak resident memory. `std.perf.buffer_copies()` counts runtime buffer copies; a zero count still allows inline value copies and writing the response. Use the HTTP benchmark separately to measure throughput.

## Document cache

`--cache` runs direct and loader resolvers with `graphql.Production` and `graphql.TypedServer`, each with and without `graphql.DocumentCache.Memory(128)`. Each server receives one repeated query per workload, so timing measures a warm cache. The two-request preflight still requires fresh repository reads on each request. The report compares median throughput with caching off and on separately for each resolver type.

Two extra cases are available by name. `variable` sends a greeting with a Boolean variable controlling `@include`, so the executor must rebuild the selection. `envelope` adds unused variables and extensions to the same greeting (16,458 bytes total) to measure request handling with a larger payload. Neither changes the default six cases.

```sh
python3 -B benchmarks/run.py --cache --cases hello variable envelope repeated unique --out cache.csv
python3 -B benchmarks/report.py cache.csv
```

## Disconnect detection

`--disconnect` runs direct and loader resolvers through `graphql.Production` and `graphql.TypedServer`, each with default settings and with `graphql.Cancellation.OnDisconnect([.Query])`. The report compares each pair separately and also accepts older direct-only CSVs. Like `--cache`, it needs Blood, Go, Python and `taskset`.

```sh
python3 -B benchmarks/run.py --disconnect --cases hello repeated work --out disconnect.csv
python3 -B benchmarks/report.py disconnect.csv
```

The comparison measures throughput while clients remain connected. It includes the listener choice: the default can use io_uring on Linux, while disconnect detection uses Blood's poll reactor. `hello` generally finishes before the first socket probe. `repeated` exercises 100 direct reads or one ten-key batch. In `work` the direct path normally lasts long enough for multiple probes. The [socket tests](../scripts/disconnect.py) separately exercise clients leaving during execution.

## Execution budgets

`--budget` compares the same direct resolvers, listener and production preset with [execution budgets](../docs/plugins.md#execution-budgets) off and on. The [fixture](native/main.blood) enables all five limits: 500 resolver calls, 1,000 list items, 100 loader keys, 1,000,000 response bytes and 500 ms. Direct resolvers use no loader keys. `repeated` measures 100 cheap author calls; `work` adds 25 µs to each call.

```sh
python3 -B benchmarks/run.py --budget --cases hello repeated work --out budget.csv
python3 -B benchmarks/report.py budget.csv
```

## Diagnostics

From the repository root, run `python3 -B benchmarks/diagnostics.py --cpus 4,5 --out timings.csv` with two available CPUs and a fresh output path. The release fixture rotates through 30 measured rounds of 512 requests per configuration, after warmup. Each request checks the same 100-post, 10-author result. The one-in-100 case samples six times per round because each handler starts at ticket zero.

`both` creates OpenTelemetry spans and enqueues Studio traces on the request thread. `buffered` measures only collection and handoff. `worker` moves both exporters to a scoped worker. The benchmark checks queue delivery after each round. It times the caller, excludes shutdown and HTTP transmission, and writes console output to a temporary file. It measures a synthetic in-memory repository. Network capacity, queue saturation and collector costs need separate sizing.
