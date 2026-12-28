# Blood 0.0.25 upgrade

Compared graphql-blood `v0.1.0` (`a74e58d`, Blood 0.0.23) with `5dcc7ac`
(Blood 0.0.25). Both used release builds with Clang 21 on the same Linux
host. Each pair alternated which version ran first. The comparison includes
the compiler, its standard library, the locked packages and the GraphQL
changes needed to compile with them. Times and rates are medians.

The upgrade shipped in [v0.2.0](https://github.com/bl42/graphql-blood/releases/tag/v0.2.0).
Ordinary execution improved in both runs and PostgreSQL improved in the isolated run. Streaming
results were mixed: short requests slowed slightly and eight-listener SSE
p99 increased by 1.57 ms. Keep monitoring these workloads.

## Ordinary execution

The [native driver](../compare_native.py) used the same `--ordinary-only`
fixture for both versions on CPU 6. The [24 pairs per case](native.csv) covered
6,432,000 operations with checked JSON and backend read counts.

| Case | 0.0.23 ns/op | 0.0.25 ns/op | Change |
|---|---:|---:|---:|
| Greeting | 480.8 | 421.4 | −12.36% |
| Titles | 4,149.5 | 4,109.0 | −0.98% |
| Repeated authors, direct | 7,410.7 | 7,182.2 | −3.08% |
| Repeated authors, DataLoader | 7,866.6 | 7,625.9 | −3.06% |
| Unique authors, DataLoader | 10,826.1 | 10,561.5 | −2.44% |

Allocations and allocated bytes matched for every case, with zero buffer
copies. The ordinary executable shrank from 853,008 to 842,656 bytes.
The [repeat](native-repeat.csv) reproduced both executable hashes and
showed 1.46–13.35% lower median times on 0.0.25. The direct and DataLoader
runners had different normalized LLVM definitions across compiler versions.
Neither build emitted named GraphQL streaming methods.

To repeat from the repository root with a full Git history, put Blood
0.0.25 on `PATH` and set `BLOOD_023` to the 0.0.23 executable:

```sh
python3 -B benchmarks/compare_native.py v0.1.0 5dcc7ac --base-blood "$BLOOD_023" \
  --ordinary-only --inspect-runners --cpu 6 --rounds 24 --csv local-native.csv
python3 -B benchmarks/stream_allocations.py --base-blood "$BLOOD_023" > local-allocations.csv
```

## PostgreSQL and streaming

Six pairs per case. Latencies include the complete request. For 4,096-event
SSE they cover the entire subscription. Memory is server peak RSS.

| Workload | Blood | Rate/s | p50 / p95 / p99 ms | MiB |
|---|---|---:|---:|---:|
| PostgreSQL requests | 0.0.23 | 19,646 | 3.186 / 3.509 / 3.624 | 9.29 |
| | 0.0.25 | 20,759 | 3.051 / 3.267 / 3.373 | 9.00 |
| Two-event SSE subscriptions | 0.0.23 | 10,539 | 0.319 / 0.648 / 0.806 | 4.32 |
| | 0.0.25 | 10,422 | 0.316 / 0.655 / 0.810 | 4.14 |
| Multipart queries | 0.0.23 | 12,965 | 0.287 / 0.384 / 0.575 | 4.33 |
| | 0.0.25 | 12,844 | 0.288 / 0.386 / 0.563 | 4.15 |
| SSE events, one listener | 0.0.23 | 241,275 | 71.377 / 77.135 / 79.020 | 8.25 |
| | 0.0.25 | 250,839 | 69.354 / 75.957 / 78.974 | 7.91 |
| SSE events, eight listeners | 0.0.23 | 662,446 | 19.977 / 36.037 / 42.337 | 13.93 |
| | 0.0.25 | 667,791 | 19.932 / 34.024 / 43.911 | 13.19 |

The table uses separate runs of the [database](postgres-repeat.csv) and
[streaming](streams-repeat.csv) workloads. In the [first database run](postgres.csv)
throughput varied from 3,868 to 19,618 requests/s while the [first streaming
run](streams.csv) ran concurrently on separate CPUs. The repeat changed
CPU placement and increased sample length. Compare versions within a run.

- [PostgreSQL driver](../postgres.py): `blood-sockets-loader`, 64 HTTP
  clients, four connections, 100 posts and ten distinct authors. PostgreSQL
  18.7 verified two reads and two session resets per request. After a one
  second warmup, the first run measured two seconds on CPU 15, clients
  10–11 and database 12–14. The repeat measured four seconds on CPU 6,
  clients 8–11 and database 0–3. The newer build led all six repeat pairs.
- [Stream driver](../streams.mjs): `SERVERS=blood ROUNDS=1 BLOOD_THREADS=32
  SERVER_CPUS=0-7`, four clients, fresh driver and server per sample.
  Use `EVENTS=2 SHARDS=1` for SSE and multipart, then `EVENTS=4096` with
  `SHARDS=1` and `SHARDS=8`. The first run used CPUs 8–9 and 4,000 short
  or 32 long operations. The repeat used CPUs 8–11 and 12,000 or 96.
  Short SSE and multipart rates were about 1% lower on repeat. Blood
  0.0.25 still closes each HTTP pull connection.
- [SSE allocation probe](allocations.csv): after one warmup, all 32 requests
  on each build used 17 allocations (8,896 bytes) for the first event and
  five (2,984 bytes) for the second, including SSE framing.
- [WebSocket samples](websocket.csv): the [live client](../../scripts/realtime.mjs)
  ran with `TRIALS=2000 NESTED_TRIALS=800 CHURN=10 BLOOD_THREADS=16
  BLOOD_RT_LOCKDEP=1` on CPUs 0–7. Event throughput was essentially flat
  (16,296 to 16,288/s). Nested queries rose from 7,286 to 7,332.5/s.
  Median time for a ping round across 32 connections rose from 0.505 to
  0.535 ms. Peak RSS through this phase fell from 4,810 to 4,628 KiB.

Run `python3 -B benchmarks/concurrency.py` from the repository root to
verify the archived rounds, operation counts and SQL accounting offline.

## Four-server comparison

The [28 December results](../../PERFORMANCE.md) use [graphql-blood v0.2.0](https://github.com/bl42/graphql-blood/commit/e27812c7fc34b0d015c934a80b66d8ad66cf26d2)
with Blood 0.0.25, async-graphql 7.2.1, Juniper 0.18.0 and Apollo Server
6.0.1. The shared Linux host used an AMD Ryzen AI MAX+ 395, Clang 21,
Rust 1.99.1, Node 22.24.0, Go 1.27.4, PostgreSQL 18.7 and nginx 1.30.8.
Each suite ran one timed server at a time. The in-memory suites and the
PostgreSQL benchmarks overlapped on separate physical cores. The streaming
measurements ran separately.

### PostgreSQL and in-memory queries

From the repository root, with the [database prerequisites](../proxy.md#reproduce):

```sh
python3 -B benchmarks/proxy.py --out feed.csv
python3 -B benchmarks/proxy.py --out feed-repeat.csv
python3 -B benchmarks/proxy.py --report feed.csv feed-repeat.csv
python3 -B benchmarks/engines.py --cpu 14 --rounds 5 --out engines.csv
python3 -B benchmarks/run.py --four --cases hello repeated unique work \
  --rounds 3 --seconds 1 --cpu 6 --load-cpus 4,7,12 --out http.csv
```

- [Feed](feed.csv) and [repeat](feed-repeat.csv): two independent clusters,
  each seeded with the same data. The [driver](../proxy.py) checks the
  JSON, request mix, connection reuse, SQL statements, row counts and
  Blood's session resets. The [workload](../proxy.md#workload) rotates
  through 500 pages. The application uses CPU 13, PostgreSQL 0–3, nginx 5
  and the client 8–11. Each run uses the same seeded shuffle of servers
  and transports across three rounds at 1, 16 and 64 clients.
- [In-process engines](engines.csv): five timed loops on CPU 14 with a
  separate GraphQL.js 17.1.0 control. [HTTP](http.csv): three rounds with
  16 clients on CPUs 4, 7 and 12 and the application on CPU 6. See the
  [fixture descriptions](../four.md#n1-what-the-loaders-changed) for batching
  policy, request checks and the simulated CPU workload.

The in-memory HTTP driver checked 3,505,554 timed responses across 96 samples
with no reconnects during measurement. These are median requests per second.
The greeting never fetches authors, even with the loader installed.

| Query | graphql-blood | Juniper | async-graphql | Apollo Server |
|---|---:|---:|---:|---:|
| Greeting | 139,832 | 123,432 | 110,007 | 29,941 |
| Greeting with loader installed | 148,435 | 117,824 | 116,118 | 29,571 |
| 100 posts, ten authors | 71,720 | 6,477 | 9,541 | 6,157 |
| Same with DataLoader | 62,126 | 2,205 | 5,439 | 2,077 |
| 100 posts, 100 authors | 71,955 | 6,556 | 8,989 | 6,153 |
| Same with DataLoader | 60,171 | 2,058 | 4,123 | 2,122 |
| Ten authors, 25 µs per read | 396 | 375 | 381 | 343 |
| Same with DataLoader | 26,596 | 1,976 | 4,960 | 2,033 |

Run `python3 -B benchmarks/report.py benchmarks/blood-025/http.csv` for p50
and p95. This driver records neither p99 nor memory; the PostgreSQL feed
records both. Use `python3 -B benchmarks/engines.py --report benchmarks/blood-025/engines.csv`
for the in-process results, including simulated waits.

### Streaming

The [short comparison](stream-comparison.csv) repeats the [SSE and
multipart setup](../realtime.md#cross-server-streaming) with four clients
and four rotated rounds. The [scaling comparison](stream-scaling.csv)
separates the client from the server and records socket reuse. `baseline`
is v0.1.0 on Blood 0.0.23 with one listener. `blood` is v0.2.0 using
one listener on CPU 0 or eight on CPUs 0–7. `single` runs v0.2.0 with
one listener on CPUs 0–7. Both releases use the same event sequences.

The short comparison checked 48,000 operations. The scaling comparison
checked 353,408 subscriptions and 6,471,168 ordered events. Across the
four eight-CPU samples, each Blood configuration reused zero sockets for
16,000 short subscriptions. The Rust and GraphQL.js adapters reused all
16,000 with keep-alive enabled. [Upstream issue](https://github.com/anomalyco/blood/issues/10755).

For sustained streams, p50, p95 and p99 cover **all 4,096 events** in a
subscription. Four rounds with 32 timed subscriptions per server per round
give coarse tail estimates. The eight-listener Blood samples ranged from
558,940 to 736,256 events/s. The table reports medians on eight server CPUs.

| Server | Events/s | p50 ms | p95 ms | p99 ms | Peak RSS MiB |
|---|---:|---:|---:|---:|---:|
| graphql-blood v0.1.0, one listener | 247,583 | 71.457 | 77.304 | 77.369 | 8.14 |
| graphql-blood v0.2.0, one listener | 241,193 | 70.474 | 73.921 | 73.984 | 7.81 |
| graphql-blood v0.2.0, eight listeners | 716,943 | 18.875 | 35.112 | 36.477 | 12.53 |
| async-graphql | 752,660 | 18.253 | 28.204 | 31.683 | 6.31 |
| Juniper | 690,463 | 15.825 | 32.051 | 36.801 | 5.78 |
| GraphQL.js SSE adapter | 144,773 | 108.991 | 119.753 | 121.570 | 147.73 |

Build the v0.1.0 realtime example with Blood 0.0.23 in a separate checkout
as `/tmp/realtime-010`. Then, in the v0.2.0 checkout with Blood 0.0.25:

```sh
npm ci --prefix benchmarks --ignore-scripts
cargo build --manifest-path benchmarks/rust/Cargo.toml --locked --release --bin streams
blood build realtime.main --release -o /tmp/realtime-020
export NODE_ENV=production ROUNDS=4 CLIENTS=4
BLOOD_THREADS=8 TOKIO_WORKER_THREADS=8 TRIALS=2000 taskset -c 0-7 \
  node benchmarks/streams.mjs /tmp/realtime-020 benchmarks/rust/target/release/streams
```

For the scaling run, use the [same CPU and connection matrix](../realtime.md#connection-reuse-and-reactor-scaling)
with `/tmp/realtime-020` as the candidate and `/tmp/realtime-010` as
the short baseline. For the sustained baseline, pass an executable wrapper
that runs `exec /tmp/realtime-010 "$1" series 1`. Keep one header when
combining the six CSV outputs. Validate the archived data offline with
`python3 -B benchmarks/concurrency.py`.
