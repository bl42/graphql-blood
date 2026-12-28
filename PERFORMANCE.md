# Performance

## Four GraphQL servers on the same PostgreSQL feed · 27 December 2026

At 64 concurrent HTTP clients, graphql-blood served **17,780 requests/s**
with **4.24 ms p99 latency** and **9.9 MiB peak RSS**. That was **5.2×** the throughput of
async-graphql, the next fastest server in this run. Blood reached about
the same throughput at 16 clients, where its p99 was 1.11 ms.

Each server ran separately on one application CPU with four PostgreSQL
connections. Clients rotated through 500 pages of 100 posts. Every five
requests included one page of titles, three pages with ten recurring authors
each, and one with 100 distinct authors. All four servers used request-local
DataLoader batching.

| Server | Path | Requests/s, range | Requests/s, median | p50 | p95 | p99 | Peak RSS |
|---|---|---:|---:|---:|---:|---:|---:|
| graphql-blood · Blood 0.0.23 | HTTP | 17,662–17,942 | 17,780 | 3.95 ms | 4.14 ms | 4.24 ms | 9.9 MiB |
| async-graphql 7.2.1 | HTTP | 3,146–3,534 | 3,426 | 20.77 ms | 24.83 ms | 27.04 ms | 29.1 MiB |
| Juniper 0.18.0 | HTTP | 1,584–1,780 | 1,670 | 45.40 ms | 48.26 ms | 50.23 ms | 34.6 MiB |
| Apollo Server 6.0.1 | HTTP | 694–733 | 719 | 90.62 ms | 123.98 ms | 130.35 ms | 250.5 MiB |
| graphql-blood | nginx HTTPS | 16,717–16,865 | 16,789 | 4.17 ms | 4.36 ms | 4.50 ms | 10.1 MiB |
| async-graphql | nginx HTTPS | 2,986–3,489 | 3,305 | 21.45 ms | 25.10 ms | 27.28 ms | 29.0 MiB |
| Juniper | nginx HTTPS | 1,422–1,776 | 1,597 | 47.27 ms | 50.39 ms | 55.50 ms | 34.6 MiB |
| Apollo Server | nginx HTTPS | 683–723 | 717 | 91.12 ms | 126.79 ms | 131.41 ms | 253.8 MiB |

Each row covers six rounds with 64 clients on a shared Linux host.
The client measured the time within which 50%, 95% and 99% of requests
completed in each round. The table shows the median of each percentile
across rounds. Peak RSS is the median of the six application processes'
peak resident memory, including startup and warmup. It excludes PostgreSQL,
the load generator and nginx. nginx used a separate CPU.

The results include HTTP, GraphQL execution, driver and pool behavior, SQL
and JSON encoding. With its default batching delay, async-graphql averaged
2.10 author queries per nested HTTP request at 64 clients. The other servers
issued one each. Blood also reset its database session after every read.
These differences limit how much of the gap can be attributed to GraphQL execution.

[All client counts and reproduction](benchmarks/proxy.md#four-server-comparison) ·
[First run](benchmarks/features-memory.csv) · [Repeat](benchmarks/features-repeat.csv) ·
[In-memory engines without HTTP](#in-memory-graphql-engines--24-december-2026)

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

The [26 December transport comparison](benchmarks/proxy.md#mounted-server) covers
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

The [worker and reactor comparison](docs/realtime.md#worker-and-reactor-comparison) measures WebSocket, multipart and SSE delivery with the same server binary. The ordinary HTTP comparisons above predate resumable typed streams. [Three in-process comparisons](benchmarks/realtime.md#typed-streams) found unchanged allocations with streams disabled. Median execution time varied from 3.89% faster to 3.44% slower across workloads and builds.

## Streaming over HTTP

The table below predates listener sharding. Blood HTTP closed each streamed
connection, while the other servers could reuse sockets. See the
[matched fresh-connection results](#sse-with-and-without-connection-reuse)
for the effect on short subscriptions.

Four concurrent clients on loopback. Each SSE operation returns two events;
each multipart operation streams a three-item list. Rates count **completed
operations**. Latencies include the final frame. Medians across four runs:

| Transport | Executor | Operations/s | p50 ms | p95 ms | p99 ms | Peak RSS MiB |
|---|---|---:|---:|---:|---:|---:|
| SSE | graphql-blood | 11,609 | 0.289 | 0.507 | 0.662 | 4.26 |
| SSE | async-graphql | 34,363 | 0.072 | 0.188 | 0.306 | 6.37 |
| SSE | Juniper | 39,349 | 0.068 | 0.151 | 0.275 | 5.89 |
| SSE | GraphQL.js | 5,163 | 0.594 | 1.374 | 1.779 | 94.58 |
| Multipart | graphql-blood | 11,186 | 0.308 | 0.565 | 0.686 | 4.24 |
| Multipart | Apollo Server | 3,812 | 0.730 | 2.004 | 3.488 | 132.00 |

The Rust servers led SSE throughput. Blood used the least peak memory and
led multipart throughput. Apollo Server has no native SSE endpoint; the
GraphQL.js row uses a separate adapter. The pinned Rust versions lack
the tested multipart operation. [Method and reproduction](benchmarks/realtime.md#cross-server-streaming)
· [Final series shown above](benchmarks/stream-comparison-final.csv) · [First](benchmarks/stream-comparison.csv) · [Repeat](benchmarks/stream-comparison-repeat.csv)

### SSE with and without connection reuse

Four clients, eight server CPUs. The first two columns count complete
two-event subscriptions per second. The last two measure 4,096 ordered
events per subscription with a keep-alive client. The client observed
**zero** socket reuse for Blood and **100%** reuse for Rust and GraphQL.js
after warmup. Fresh connections narrow the short-subscription gap considerably.

| Executor | Default /s | Fresh TCP /s | Sustained events/s | Sustained peak MiB |
|---|---:|---:|---:|---:|
| Blood `9fed6f5` | 14,293 | 15,260 | 238,182 | 8.14 |
| Blood, one listener | 14,161 | 15,380 | 245,555 | 8.10 |
| Blood, eight listeners | 13,797 | 14,646 | 693,330 | 12.63 |
| async-graphql | 35,021 | 15,052 | 726,405 | 6.38 |
| Juniper | 34,279 | 15,016 | 737,505 | 5.76 |
| GraphQL.js | 6,219 | 4,449 | 139,407 | 154.45 |

Eight listeners increased sustained throughput 2.82× over one listener,
at a cost of 4.53 MiB peak RSS. The example buffers the finite input in
`Stream.from_values`; the Rust engines iterate a range. Short subscriptions
did best with one listener. This is an end-to-end comparison on one host.
[One-CPU controls and reproduction](benchmarks/realtime.md#connection-reuse-and-reactor-scaling)
· [All samples, latency percentiles and RSS](benchmarks/stream-scaling.csv)

With a warm plan cache, [heap allocations during SSE delivery](benchmarks/realtime.md#allocations-during-sse-delivery)
fell from 45 to 17 for the first event and from seven to five for the second.
These counts cover the GraphQL pull and framing on the listener thread.

On an established WebSocket, [readiness-based delivery](benchmarks/realtime.md#websocket-readiness)
raised the median from 1,291 to 13,410 subscription events/s. One listener
handled both runs. The ping round across 32 clients fell from 2.285 to 0.520 ms.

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
