# Performance

## Application-owned HTTP server · 26 December 2026

The [shared HTTP server](README.md#one-http-server) lets GraphQL, REST and health checks
use the same listener. With 16 clients, switching to Blood's `http.BoundServer`
and scoped schema storage added **0.40 µs of server CPU per greeting** and
**1.07 µs per DataLoader request** in this loopback run.

| In-memory query | Previous CPU/request | Mounted CPU/request | Change | Mounted requests/s |
|---|---:|---:|---:|---:|
| `{hello}` | 4.40 µs | 4.80 µs | +9.1% | 128,313 |
| 100 posts, ten authors, DataLoader | 12.94 µs | 14.01 µs | +8.2% | 52,928 |

Medians over 12 rounds on one application CPU. A repeat measured **+9.6%**
for greetings (97,916 requests/s) and **+4.4%** for DataLoader (24,586 requests/s).
The two runs checked 11,565,338
timed responses across six configurations. Only GraphQL received traffic.
Host load varied between runs. [Method and controls](benchmarks/mount.md) ·
[First run](benchmarks/mount.csv) · [Repeat](benchmarks/mount-repeat.csv)

[Concurrency and saturation](benchmarks/concurrency.md) covers worker pools,
reactor wakeups, tail latency and ordinary execution with optional features disabled.

## PostgreSQL and other workloads

The [paginated feed comparison](benchmarks/proxy.md) runs Blood, Apollo Server,
Juniper and async-graphql directly and behind the same nginx TLS endpoint.
It mixes title-only pages with nested DataLoader reads from PostgreSQL.
The [mounted server results](benchmarks/proxy.md#mounted-server) cover
direct HTTP, nginx and native HTTPS on the same Blood application.
With 64 clients, the mounted server handled 15,543 requests/s over HTTP,
12,399 through nginx and 12,930 over native HTTPS. Host load varied
considerably, especially with one client.
The earlier HTTP tables below predate the switch to `BoundServer`.

The [PostgreSQL p99 comparison](benchmarks/postgres.md#configured-reactor-and-p99)
uses four connection tasks and one application CPU. With 64 clients reading
100 posts by ten authors, the configured Blood reactor served 19,120
requests/s at 5.519 ms p99. Blood workers served 20,093 at 3.425 ms p99.
The [socket adapter comparison](benchmarks/postgres.md#pooled-socket-adapter)
measures the same queries with a single Blood thread, bounded admission
and a verified session reset after each read.

The [earlier comparison](benchmarks/roadmap/README.md) includes compiled operations, the ordinary query path with optional features disabled, four-server engine and HTTP results, PostgreSQL reads, and instructions for verifying the raw samples.

[Realtime and Federation measurements](benchmarks/realtime.md) include 32 alternating rounds of ordinary query execution with those features disabled, allocation counts and checked loopback results for all six additions.

## PostgreSQL pipelining: Blood and Rust · 25 December 2026

For `{ posts { title author { name } } }` with 100 posts by ten authors,
**async-graphql led direct reads. Blood led with pipelining and DataLoader.**
This fixture uses a benchmark-specific connection pool. Applications can opt
into [bounded PostgreSQL read schedules](docs/backend.md#scheduling-independent-postgresql-reads) explicitly.

Median **µs per operation**, including database calls and checked JSON,
excluding HTTP. Lower is better. Five rounds, four PostgreSQL connections
and one application CPU, with each engine running separately.

| Strategy | SQL calls | Blood | Juniper | async-graphql |
|---|---:|---:|---:|---:|
| Direct reads | 101 | 1,156.27 | 1,012.07 | **945.88** |
| Pipeline, depth 1 | 101 | 1,180.40 | 999.20 | **930.39** |
| Pipeline, depth 8 | 101 | **282.52** | 957.17 | 897.53 |
| DataLoader | 2 | **83.63** | 572.69 | 1,213.55 |

Blood's depth-eight pipeline reduced direct-read time by 76%.
At depth eight, each fixture allows up to eight outstanding reads per connection.
Blood groups statements behind one PostgreSQL `Sync`; the Rust fixtures
use concurrent `tokio-postgres` queries. DataLoader combines author keys
into one lookup, eliminating 99 SQL calls.

```sh
python3 -B benchmarks/pipelines.py --out local-pipelines.csv
python3 -B benchmarks/pipelines.py --report local-pipelines.csv
```

[Setup, CPU selection and 100-author results](benchmarks/pipelines.md) · [Saved comparison](benchmarks/pipelines.py) · [Raw samples](benchmarks/pipelines.csv)

## PostgreSQL over HTTP · 24 December 2026

100 posts by ten authors, 64 HTTP clients and a four-connection database pool.
Each server ran separately against the same warm local database. Blood used
16 HTTP workers. Rates are median requests per second over three runs.

| Metric | Blood | Juniper | async-graphql | Apollo Server |
|---|---:|---:|---:|---:|
| Direct reads, requests/s | 870 | 863 | **951** | 290 |
| DataLoader, requests/s | **20,169** | 1,504 | 3,146 | 643 |
| DataLoader, p95 latency | **3.31 ms** | 45.92 ms | 23.04 ms | 131.33 ms |
| DataLoader, peak server memory | **10.9 MiB** | 33.3 MiB | 29.1 MiB | 276.4 MiB |

[Full PostgreSQL results, SQL counts and reproduction](benchmarks/postgres.md) · [Raw samples](benchmarks/postgres.csv)

## In-memory GraphQL engines · 24 December 2026

Median microseconds per operation from query text through checked JSON, excluding HTTP. Lower is better.

| Query | Blood | Juniper | async-graphql | Apollo Server |
|---|---:|---:|---:|---:|
| Greeting | **0.58** | 1.44 | 2.40 | 10.90 |
| 100 titles | **5.02** | 61.18 | 45.43 | 59.54 |
| 100 posts, ten authors | **8.10** | 135.84 | 88.94 | 162.96 |
| Same query with DataLoader | **8.59** | 430.37 | 1,120.05 | 369.51 |

async-graphql's default 1 ms batching delay dominates its single-operation loader time.
[Full four-server comparison, simulated waits and reproduction](benchmarks/four.md) · [Raw samples](benchmarks/engines.csv)

## Earlier Apollo HTTP comparison

For `{ posts { title author { name } } }` with 100 posts sharing 10 authors in memory, Blood served **11.0×** as many requests per second as Apollo Server with direct resolvers and **15.4×** as many with both servers using DataLoader.

**Median HTTP requests per second** · 7 runs · 16 concurrent clients unless noted · 23 December 2026

| Query | Apollo | Blood | Apollo + DataLoader.js | Blood + DataLoader |
| --- | ---: | ---: | ---: | ---: |
| Greeting | 29,880 | 265,245 **(+787.7%)** | 30,012 | 261,072 **(+769.9%)** |
| 1 post, 1 author | 27,079 | 213,344 **(+687.8%)** | 17,837 | 192,660 **(+980.1%)** |
| 100 posts, 10 authors | 6,088 | 66,829 **(+997.7%)** | 2,462 | 37,834 **(+1,436.5%)** |
| 100 posts, 100 authors | 6,092 | 66,741 **(+995.5%)** | 2,563 | 31,279 **(+1,120.5%)** |
| 100 posts, 10 authors, 25 µs/call | 358 | 396 **(+10.5%)** | 2,333 | 19,598 **(+739.9%)** |
| 100 posts, 10 authors, 1 client | 5,778 | 32,989 **(+470.9%)** | 2,566 | 23,669 **(+822.2%)** |

Percentages show Blood’s throughput gain over the Apollo configuration immediately to its left, using unrounded medians.

**When does batching help?** Direct resolvers won on cheap in-memory lookups. Both loaders turned 100 calls into one batch of 10 keys for the repeated-author query. With **25 µs of simulated synchronous work per call**, batching increased throughput **6.5× on Apollo** and **49.5× on Blood**. That row models fixed overhead; no database was involved.

Both standalone servers ran on the same logical CPU of an AMD Ryzen AI MAX+ 395, one at a time, over loopback HTTP. Apollo Server 6.0.1 used Node.js 22.24.0 and DataLoader.js 2.2.3. The Blood 0.0.19 release build used the public `Load<T>` API. The client checked all 28,186,544 timed responses.

[Latency, ranges and reproduction steps](benchmarks/README.md) · [Raw measurements](benchmarks/results.csv) · [Apollo fixture](benchmarks/apollo.mjs) · [Blood fixture](benchmarks/native/main.blood)
