# PostgreSQL pipelining: Blood, Juniper and async-graphql

[Runner](pipelines.py) · [Raw samples](pipelines.csv) · [Blood fixture](postgres/main.blood) · [Rust fixture](rust/src/main.rs)

## Results · 25 December 2026

Median **µs per operation** from query text to checked JSON, including
PostgreSQL and excluding HTTP. Lower is better. Five rounds, 120 samples,
48,000 timed operations and 4,584,150 SQL executions including warmup and
reference operations. Each engine used CPU 13, four database connections
and the same warm PostgreSQL 17.12 cluster on CPUs 0–3 (AMD Ryzen AI MAX+
395, Linux x86-64). Blood 0.0.19 and the Rust fixtures ran release builds.
Juniper 0.18.0 and async-graphql 7.2.1 used current-thread Tokio with
`tokio-postgres` 0.7.19 and `deadpool-postgres` 0.15.0.

| Authors | Strategy | Blood | Juniper | async-graphql |
|---:|---|---:|---:|---:|
| 10 | Direct | 1,156.27 | 1,012.07 | **945.88** |
| 10 | Pipeline, depth 1 | 1,180.40 | 999.20 | **930.39** |
| 10 | Pipeline, depth 8 | **282.52** | 957.17 | 897.53 |
| 10 | Loader | **83.63** | 572.69 | 1,213.55 |
| 100 | Direct | 1,161.13 | 1,011.87 | **947.68** |
| 100 | Pipeline, depth 1 | 1,170.96 | 993.29 | **926.24** |
| 100 | Pipeline, depth 8 | **282.91** | 960.27 | 899.59 |
| 100 | Loader | **147.21** | 653.76 | 1,312.45 |

For ten authors, Blood's depth-eight results ranged from 281.89 to
287.18 µs. Its median process context switches per operation fell from
219.1 for direct reads to 51.0. The Rust engines each averaged about one
context switch per operation at depth eight. All three still submitted 101
statements. These measurements cover the specific drivers and scheduling
choices below; database distance and a different query mix can change the
ranking.

## What the comparison measures

Each engine runs `{posts{title author{name}}}` for the same indexed page of
100 posts by either ten or 100 authors. The runner creates one temporary
PostgreSQL cluster with the [same seed](postgres/seed.sql) as the
[four-server comparison](postgres.md). It shuffles the order of engines
and strategies within each round and runs one process at a time. It checks
that the previous reader disconnected before starting the next sample.

- **Direct:** one posts query followed by 100 individual parameterized
  author lookups. Blood uses a worker per connection. Rust checks out a
  connection per query from `deadpool-postgres`.
- **Pipeline, depth 1:** the pipeline path allows one outstanding author
  lookup per connection. This isolates changes in the driver and pool
  code from the effect of raising the depth.
- **Pipeline, depth 8:** up to eight outstanding author lookups per
  connection. Every lookup still executes separately. Blood takes available
  jobs from its queue without waiting for a group to fill, then submits them
  through `pg.Conn.run_pipeline` with one `Sync` per group. Rust holds the
  pool leases, assigns lookups round-robin and uses a semaphore per client.
  Concurrent query futures use `tokio-postgres`'s automatic pipelining.
  The Rust fixture checks that the requested depth was reached during the
  reference operation. The drivers differ in how they flush data and handle
  synchronization. A depth of eight does not guarantee eight queries per
  socket write.
- **Loader:** the existing request-local loaders deduplicate and fetch
  authors using `ANY($1::text[])`. The runner checks for one author query
  in these single-operation samples. async-graphql uses its default 1 ms
  dispatch delay.

Every operation must return the expected ordered JSON. The engine compares
each response with a reference result, which the runner checks independently.
PostgreSQL's `pg_stat_statements` verifies aggregate calls and rows. The
direct and pipeline paths each require 101 SQL executions per operation;
the loader requires two. The pipeline experiment is limited to this fixed
read-only query, one operation at a time. It does not enable pipelining in
the GraphQL library or HTTP listener. A failed statement can abort later
statements in a Blood pipeline; this fixture treats missing results as a
failed run. Independent error recovery and concurrent request isolation
would need separate testing before production use.

## Reproduce

Use Linux, Python 3.10+, `taskset`, Blood 0.0.19, Clang, Rust/Cargo and
PostgreSQL 17 with `pg_stat_statements`. Run as an unprivileged user from
the checkout root. Adjust the CPU assignments to suit your host.

```sh
python3 -B benchmarks/pipelines.py --check
python3 -B benchmarks/pipelines.py --rounds 5 --pool 4 --authors 10 100 \
  --cpu 13 --db-cpus 0-3 --out local-pipelines.csv
python3 -B benchmarks/pipelines.py --report local-pipelines.csv
```

On NixOS, prefix the first two commands with
`nix shell nixpkgs#postgresql_17 nixpkgs#cargo nixpkgs#rustc nixpkgs#gcc -c`.
Use a fresh output filename. The report works with Python alone. CI checks
the published CSV for complete rounds, valid timings and SQL totals.

`elapsed_ns` covers 400 timed operations per sample. Process CPU times
(`user_us`, `system_us`) and context switches (`voluntary`, `involuntary`)
include startup and shutdown, divided by 501 operations: one reference, 100
warmups and 400 timed. `db_us` sums PostgreSQL statement execution time per
operation over all connections; those times can overlap. SQL counters also
include reference and warmup operations.

## Earlier experiment

The [24 December pilot](pipeline-pilot.csv) used the same workload with ten
authors. On CPU 13 with four database connections, Blood went from
1,156.65 µs direct to 280.49 µs at depth eight. async-graphql took
947.02 µs direct. Only Blood used pipelining in that experiment.
The pilot also explored one connection (`--pool 1`) and a wider CPU
allocation (`--cpu 12-15`). The saved runner extends that design with
pipeline controls for both Rust engines. In the pilot CSV `pipe1` and
`pipe8` identify Blood; `us` is elapsed time per timed operation.
