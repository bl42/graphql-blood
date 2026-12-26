# Four GraphQL servers on one PostgreSQL database

[Raw samples](postgres.csv) · [Runner](postgres.py) · [Seed](postgres/seed.sql) · [In-memory benchmarks](four.md)

The [follow-up pipelining comparison](pipelines.md) measures Blood and both
Rust servers with up to eight outstanding author reads per connection.

## Configured reactor and p99

Two PostgreSQL 18.7 runs used 100 posts by ten authors, four connections,
and one dedicated, prewarmed HTTP connection per client. Each cell gives
**requests/s (p99 ms)**, medians of three one-second samples. The first row
comes from [the timer run](postgres-reactor.csv) at `c364d10`. The remaining
rows come from [the wakeup run](postgres-wake.csv) at `d585198`. The two
runs were separate; small differences can be noise.

| DataLoader | 1 client | 16 clients | 64 clients |
|---|---:|---:|---:|
| Blood configured, timer | 234 (4.509) | 3,769 (5.302) | 12,263 (10.348) |
| Blood configured, wakeups | 8,654 (0.173) | 18,738 (1.418) | 19,120 (5.519) |
| Blood workers | 8,463 (0.175) | 18,401 (1.303) | 20,093 (3.425) |
| Apollo Server | 1,179 (4.166) | 863 (50.541) | 640 (134.449) |
| Juniper | 1,592 (0.723) | 1,861 (9.253) | 1,532 (46.612) |
| async-graphql | 797 (1.360) | 3,716 (4.947) | 3,016 (30.717) |

The [configured listener](postgres/reactor.blood) parks the posts read
and then the author batch. It uses a validated document cache and an
anonymous identity. Both Blood modes use the same native PostgreSQL
connection tasks, SQL and FIFO. The reactor verifies exactly two statements
per operation, including warmup. A cancelled job drops its reply; a SELECT
already running can finish. These numbers cover the task-backed provider.
The separate `graphql_pg.ReadBatches` adapter uses polled sockets and has
different costs and cancellation behavior.

At one client, signaling the listener removed most of the timer delay.
At 64 clients, Blood workers still had the best p99. Direct reads remained
faster on async-graphql (942 requests/s versus 864 for Blood). The wakeup
run checked 349,327 timed requests and 7,003,105 SQL executions including
warmup. Both archives include all direct cases. Reproduce each at the
corresponding revision using the CPU layout below:

```sh
python3 -B benchmarks/postgres.py --reactor --clients 1 16 64 \
  --authors 10 --rounds 3 --seconds 1 --out local-reactor.csv
python3 -B benchmarks/postgres.py --report local-reactor.csv
```

## Pooled socket adapter

`--sockets` compares three Blood DataLoader implementations on one
application CPU and four PostgreSQL 18.7 connections. The two reactors
use [the same typed service](postgres/reactor.blood), plan cache and
provider interface. The socket version runs with `BLOOD_THREADS=1` and
queues at most 128 batch IDs. Each operation reads 100 posts, then their
distinct authors. The client checks every response byte. PostgreSQL must
report one page read and one author batch per request, including warmup.
The socket provider also verifies one `DISCARD ALL` per read. Connection
tasks can retain prepared statements between requests and do not perform
these resets.

### Configured listener notifications

Both builds used Blood 0.0.23. The [baseline](postgres-before-events.csv)
at `450933e` checked 669,053 timed operations. The [event-driven build](postgres-events.csv)
at `377cd4d` checked 718,894. Together they verified 5,524,260 reads and
1,772,044 resets including warmup. The socket provider registers read and
write interests and wakes queued operations as connections become available.
The task-backed provider publishes completed operation IDs before signalling.

Socket provider medians across three one-second runs per revision:

| Authors | Clients | Requests/s before → after | p99 ms before → after |
|---:|---:|---:|---:|
| 10 | 1 | 7,563 → 7,395 | 0.242 → 0.255 |
| 10 | 16 | 19,307 → 18,873 | 0.944 → 0.991 |
| 10 | 64 | 18,387 → 18,820 | 3.655 → 3.595 |
| 100 | 1 | 4,671 → 4,493 | 0.367 → 0.372 |
| 100 | 16 | 13,111 → 14,775 | 1.543 → 1.274 |
| 100 | 64 | 12,005 → 14,687 | 5.936 → 5.151 |

These grids ran sequentially on a shared host. With 100 authors and 64
clients, socket throughput rose 22.34% and p99 fell 13.23%. The worker
control also gained 6.04% throughput there, and 24.24% with 16 clients.
At one client both reactors and the worker control lost throughput. Machine
load limits attribution. The [wait counts](concurrency.md#configured-listener-wakeups)
measure the polling change directly. Use the `--sockets` command below
at each revision to reproduce the grids.

### Earlier queue measurements

The [first run](postgres-sockets.csv) at `3726ba8` checked 673,048 timed
operations, 2,680,754 reads and 684,350 resets including warmup. At 64
clients the socket provider repeatedly resumed operations still queued
for a connection. The [second run](postgres-admission.csv) at `a0fe148`
sets `max_pending:1` on both reactors. The posts and authors reads already
depend on one another, so that limit preserves the available concurrency.
In that revision the socket provider reported blocked operations to the
listener, which still scanned the queue and checked deadlines on each turn.

The second run checked 725,557 timed operations, 2,888,806 reads and
920,894 resets including warmup. Each cell is median **requests/s (p99 ms)**
across three one-second samples. Only the first row of each group comes
from the earlier run. The second run shared the machine with other checks
on separate physical cores.

| Authors | Provider | 1 client | 16 clients | 64 clients |
|---:|---|---:|---:|---:|
| 10 | Sockets, before | 7,808 (0.235) | 16,518 (1.097) | 9,365 (7.181) |
| 10 | Sockets, skip blocked requests | 7,603 (0.232) | 19,137 (0.968) | 18,643 (3.647) |
| 10 | Task-backed reactor | 8,528 (0.180) | 18,302 (1.469) | 19,159 (5.482) |
| 10 | Workers | 7,944 (0.199) | 18,139 (1.349) | 20,309 (3.361) |
| 100 | Sockets, before | 4,869 (0.315) | 12,005 (1.507) | 7,130 (9.448) |
| 100 | Sockets, skip blocked requests | 4,723 (0.345) | 13,898 (1.349) | 13,332 (5.147) |
| 100 | Task-backed reactor | 5,075 (0.308) | 15,022 (1.701) | 15,259 (6.767) |
| 100 | Workers | 5,050 (0.297) | 15,764 (1.212) | 16,086 (4.314) |

At 64 clients, socket throughput nearly doubled for ten authors. Workers
still led throughput and p99 for both author counts at that load. The
single-client runs saw no throughput gain. Tail latency varied: for 100
authors and 64 clients, socket p99 ranged from 9.227 to 21.082 ms before
and 5.138 to 6.418 ms after. These are short loopback measurements.

Reproduce each run at its revision:

```sh
python3 -B benchmarks/postgres.py --sockets --clients 1 16 64 \
  --authors 10 100 --rounds 3 --seconds 1 --out local-sockets.csv
python3 -B benchmarks/postgres.py --report local-sockets.csv
```

## Original PostgreSQL 17.12 comparison

On 24 December 2026, **Blood led all loader cases and async-graphql led
all direct cases**. The suite checked 422,414 timed operations plus 400,559
warmup and reference operations across 192 samples. PostgreSQL recorded
13,870,883 application SQL executions.

## Engine and database

Median microseconds per operation, including the database round trips. Lower
is better. All four loaders issued one author query per operation in the
10-author engine case.

| Authors and strategy | Blood | Apollo Server | Juniper | async-graphql |
|---|---:|---:|---:|---:|
| 10, direct | 1,148.40 | 1,767.39 | 1,005.24 | **944.39** |
| 10, loader | **82.52** | 664.31 | 550.91 | 1,213.94 |
| 100, direct | 1,148.35 | 1,765.01 | 1,002.25 | **936.98** |
| 100, loader | **151.16** | 742.95 | 637.62 | 1,307.91 |

With ten distinct authors, Blood's loader reduced execution time by a
factor of 13.9. For async-graphql, waiting for the default 1 ms batching
window took longer than overlapping 100 indexed lookups on this local
database. Batching still cut its SQL statement count from 101 to two.

## HTTP

Each cell shows **requests/s (p95 latency in ms)**. Both queries return 100
posts. At 64 clients and ten authors, Blood served 23.2 times as many
requests per second with the loader as with direct reads. Against the next
fastest loader, async-graphql, it served 6.4 times as many.

| Authors | Clients | Strategy | Blood | Apollo Server | Juniper | async-graphql |
|---:|---:|---|---:|---:|---:|---:|
| 10 | 1 | Direct | 834 (1.23) | 490 (2.73) | 976 (1.05) | 1,038 (0.99) |
| 10 | 1 | Loader | 8,690 (0.13) | 1,236 (1.83) | 1,622 (0.64) | 800 (1.29) |
| 10 | 16 | Direct | 875 (19.42) | 354 (70.06) | 967 (18.60) | 1,036 (16.73) |
| 10 | 16 | Loader | 18,423 (1.19) | 1,182 (23.83) | 1,883 (8.93) | 3,825 (4.49) |
| 10 | 64 | Direct | 870 (75.48) | 290 (250.76) | 863 (80.92) | 951 (70.84) |
| 10 | 64 | Loader | 20,169 (3.31) | 643 (131.33) | 1,504 (45.92) | 3,146 (23.04) |
| 100 | 1 | Direct | 836 (1.23) | 500 (2.67) | 975 (1.05) | 1,041 (0.99) |
| 100 | 1 | Loader | 5,378 (0.22) | 1,085 (1.74) | 1,439 (0.73) | 743 (1.44) |
| 100 | 16 | Direct | 876 (19.38) | 357 (64.48) | 972 (17.41) | 1,044 (16.22) |
| 100 | 16 | Loader | 15,886 (1.13) | 1,086 (29.33) | 1,772 (9.59) | 3,307 (5.16) |
| 100 | 64 | Direct | 875 (75.01) | 285 (254.27) | 852 (80.31) | 946 (70.44) |
| 100 | 64 | Loader | 16,501 (4.00) | 591 (137.14) | 1,450 (47.56) | 2,765 (26.56) |

### How many batches reached PostgreSQL?

Blood, Apollo and Juniper averaged one author statement per loader operation
in every sample. async-graphql did the same in process and at one HTTP
client. Its default loader split batches under concurrent HTTP load:

| Authors | Clients | async-graphql author calls/op | Author rows returned/op |
|---:|---:|---:|---:|
| 10 | 16 | 1.99 | 19.86 |
| 10 | 64 | 2.17 | 21.02 |
| 100 | 16 | 1.98 | 100 |
| 100 | 64 | 2.20 | 100 |

For the ten-author case, these batches fetched some authors more than once.
With 100 distinct keys, the same 100 rows arrived in multiple batches.
All four servers returned the same response in both cases.

### Peak server memory

Median peak resident memory in MiB for the ten-author loader. The CSV and
offline report include the other cases. At one client the Rust servers used
less memory than Blood. At 64 clients Blood used the least. Blood caps
active HTTP workers at 16, so some of the 64 requests wait in the queue.

| Clients | Blood | Apollo Server | Juniper | async-graphql |
|---:|---:|---:|---:|---:|
| 1 | 10.4 | 173.6 | 6.2 | 6.9 |
| 16 | 10.4 | 296.4 | 12.7 | 13.1 |
| 64 | 10.9 | 276.4 | 33.3 | 29.1 |

## What each request does

```graphql
{ posts { title author { name } } }
```

Each implementation executes the same prepared, parameterized SQL over
loopback TCP, with a maximum of four PostgreSQL connections per process:

```sql
SELECT title, author_id FROM posts WHERE cohort = $1 ORDER BY position LIMIT 100;
-- Direct: one call for each post.
SELECT id, name FROM authors WHERE id = $1;
-- Loader: one call per group of distinct keys collected by the loader.
SELECT id, name FROM authors WHERE id = ANY($1::text[]);
```

The runner initializes one PostgreSQL 17.12 cluster and seeds it once with
100,000 posts and 10,000 authors. Each of two groups has 50,000 posts. The
first page contains 100 posts by either 10 or 100 distinct authors. Each
request reads the same indexed first page for its group. The tables are
vacuumed and analyzed before testing. The workload favors a warm cache and
doesn't measure disk-bound scans, writes, network-distance effects or varied
page access.

### Isolation and verification

- Exactly one GraphQL process runs at a time. The runner waits for it to exit
  and checks that no benchmark reader remains connected before the next
  sample. Each round shuffles the eight server and resolver combinations with
  a deterministic seed. Each sample uses a fresh process and pool. PostgreSQL
  stays up throughout, with 128 MiB shared buffers.
- The application role has read-only access to the two tables. The runner
  uses a private local socket for administration, loopback with a random
  password for applications, and removes the cluster on normal exit.
  This is a local test setup. Blood's native PostgreSQL authentication is
  pre-alpha and unaudited.
- Every response must match the expected ordered JSON. The engine loops
  compare each result with an initial response that the runner independently
  checks. The HTTP client verifies every response, including warmup, against
  independently constructed JSON.
- `pg_stat_statements` resets before each sample. The runner checks statement
  shapes, call counts and returned rows for the reader role across the entire
  sample, **including warmup**. One posts query returns 100 rows per operation.
  Direct mode requires 100 single-row author queries per operation. Loader
  mode records actual batches and rows, including extra reads when a loader
  dispatches before all sibling keys arrive. SQL ratios are totals divided by
  posts calls across all rounds. These counters are aggregate measurements.

### Implementations

| Server | Driver and execution | Request-local loader |
|---|---|---|
| [Blood 0.0.19](postgres/main.blood) | Native `pg`, four tasks each owning a connection, shared FIFO; `graphql.Async` tickets for direct reads | `dataloader.Load` |
| [Apollo Server 6.0.1](apollo.mjs) | Node 22.24.0, `pg` 8.23.1 pool, default document cache | DataLoader.js 2.2.3 |
| [Juniper 0.18.0](rust/src/main.rs) | `tokio-postgres` 0.7.19, `deadpool-postgres` 0.15.0 | `dataloader` 0.18.0 cached loader, default 10 yields |
| [async-graphql 7.2.1](rust/src/main.rs) | Same Rust driver and pool | Built-in `DataLoader` with `HashMapCache`, default 1 ms dispatch delay |

Blood uses 16 HTTP workers, a 128-request admission bound and
`BLOOD_THREADS=24`. Rust uses Axum and a current-thread Tokio runtime. Apollo
uses its standalone server. All application threads share logical CPU 13.
PostgreSQL uses CPUs 0–3; the Go driver uses CPUs 8–11 on the same AMD Ryzen
AI MAX+ 395 Linux host. Driver costs, pool scheduling, result decoding and
the different concurrency models all contribute to these measurements.

### Timing

Each table uses medians of three rounds. Engine runs have one reference
operation, 100 warmups and either 200 direct or 500 loader operations per
sample. They time one operation at a time, from query text through encoded
JSON verification, including real database calls and excluding HTTP.

HTTP uses closed-loop keep-alive requests, a one-second warmup per sample,
then one second of load plus completion of requests in flight. The driver
rejects new HTTP connections during measurement. Latencies are medians of
per-run nearest-rank percentiles. Peak resident memory is Linux `VmHWM` of
the GraphQL server process, including startup and warmup, excluding PostgreSQL
and the load driver. The CSV uses zero for HTTP-only metrics in engine rows.
Short samples are sensitive to scheduling, clock speeds and garbage collection.

## Reproduce

Run as an unprivileged user with Linux `taskset`, Python 3.10+, Blood 0.0.23,
Clang, Node.js 22, npm, Go, Rust/Cargo and PostgreSQL 17 with
`pg_stat_statements`. The runner creates a temporary cluster and needs no
existing database or credentials. Adjust the CPU lists to fit your machine.

```sh
python3 -B benchmarks/postgres.py --check --clients 0 16
python3 -B benchmarks/postgres.py --pool 4 --rounds 3 --seconds 1 \
  --authors 10 100 --clients 0 1 16 64 \
  --cpu 13 --db-cpus 0-3 --load-cpus 8-11 --out local-postgres.csv
python3 -B benchmarks/postgres.py --report local-postgres.csv
```

On NixOS, prefix the first two commands with
`nix shell nixpkgs#postgresql_17 nixpkgs#cargo nixpkgs#rustc nixpkgs#gcc nixpkgs#go -c`.
Use a new output path for each run. To verify the published measurements
offline, run `python3 -B benchmarks/postgres.py --report benchmarks/postgres.csv`.
