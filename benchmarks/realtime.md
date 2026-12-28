# Realtime, configured workers and Federation 2

## Typed streams

For WebSocket, multipart and SSE results, see the [transport comparison](../docs/realtime.md#worker-and-reactor-comparison).

Three in-process comparisons used `d57423e` as the baseline. The
[first run](stream-ordinary.csv) used local snapshot `e0156d1` on CPU 31,
before the WebSocket mailbox and manual cursor fixes. The
[repeat](stream-ordinary-repeat.csv) and [full LTO run](stream-ordinary-full.csv)
used local snapshot `c682030` on CPU 29 after both fixes. These hashes
identify disposable test fixtures. All builds omit the realtime listener.
The [driver](compare_native.py) used `--ordinary-only --standalone --rounds 16`
with Blood 0.0.23 and verified JSON and backend reads. The three comparisons
cover 12,864,000 timed operations. Each percentage is the change in median
time against that run's baseline; negative is faster.

| Query | First release | Repeat release | Full LTO | Allocations per operation, all builds |
|---|---:|---:|---:|---:|
| Greeting | −3.89% | +3.44% | −0.18% | 6 |
| 100 titles | −0.90% | +0.60% | −1.39% | 16 |
| 10 repeated authors, direct | +3.44% | +0.02% | −1.12% | 18 |
| 10 repeated authors, loader | −0.97% | +0.42% | +0.24% | 30 |
| 100 unique authors, loader | −3.05% | −0.38% | +0.25% | 48 |

Allocated bytes also matched for all five workloads, with zero buffer
copies. Direct author resolution was slower in all 16 pairs on CPU 31
and in eight pairs on CPU 29. The greeting changed direction between
release runs. In the first comparison the generated `Direct` and `Loaded`
runners differed only in bounds trap location IDs after normalizing hashes.
No GraphQL stream scheduling functions appeared in the ordinary fixture's
LLVM definitions. The timings include changes outside those runners and
do not establish zero overhead. Run `python3 -B benchmarks/concurrency.py`
to verify the archived pairs and print absolute times.

### After plan caching and diagnostics

Three more comparisons against `d57423e` covered another 12,864,000 timed
operations. The [release](stream-ordinary-audit.csv) and
[full LTO](stream-ordinary-audit-full.csv) fixtures used `4788fb9` on CPU
29. The [repeat](stream-ordinary-repeat-audit.csv) used `6bae79f` on CPU
31 after sharing validation reporting between cache hits and misses.

| Query | Release | Full LTO | Repeat release |
|---|---:|---:|---:|
| Greeting | +8.78% | −2.18% | −0.69% |
| 100 titles | +1.94% | −4.57% | +4.71% |
| 10 repeated authors, direct | +1.19% | −0.23% | −3.94% |
| 10 repeated authors, loader | −1.14% | +1.33% | −7.60% |
| 100 unique authors, loader | −3.35% | −1.16% | −14.33% |

Allocation counts and bytes matched again, with zero buffer copies. The
release executable grew from 847,120 to 851,856 bytes. LLVM inspection
of `4788fb9` found no GraphQL stream scheduling definitions. The normalized
`Direct` and `Loaded` runners differed in linkage and bounds-trap source
IDs. The title query was slower in both release comparisons and faster
with full LTO. Treat runtime overhead as unresolved.

### Isolating stream accounting

Snapshot `6c1e3aa` moves the prefix byte counter from `Frame` into the
incremental delivery state or a generated local for materialized streams.
The shared `Frame` definition matches `d57423e`. `--inspect-runners`
found no named GraphQL stream definitions in either ordinary build.
Both `Direct` and `Loaded` had two runner definitions per build. Their
instructions matched after normalizing hashes, linkage and bounds-trap
site IDs. This comparison covers the generated runners, not every callee.

On CPU 29, the [release](stream-ordinary-isolated.csv) repeated-author
loader median rose 13.69% while the [full LTO](stream-ordinary-isolated-full.csv)
median rose 1.49%. In both cases the candidate won 10 of 16 alternating
pairs. The median of the within-pair changes was −1.01% and −3.14%,
respectively. Other work could share the same physical core through SMT.
The [offline verifier](concurrency.py) reports both statistics for each
workload. All five allocation profiles matched, with zero buffer copies.

The [32-round release repeat](stream-ordinary-isolated-repeat.csv) used the
same binaries on CPU 26. The repeated-author loader slowdown did not
reproduce. Across the three final comparisons, 17,152,000 timed operations
returned the expected JSON. Changes in median ns/op versus the baseline:

| Query | Release, CPU 29 | Full LTO, CPU 29 | Release, CPU 26 |
|---|---:|---:|---:|
| Greeting | −0.43% | −19.11% | −2.42% |
| 100 titles | −6.11% | −3.58% | +0.00% |
| 10 repeated authors, direct | −1.72% | −3.67% | −0.77% |
| 10 repeated authors, loader | +13.69% | +1.49% | −0.87% |
| 100 unique authors, loader | −3.80% | −1.78% | −3.38% |

## Cross-server streaming

For graphql-blood v0.2.0 on Blood 0.0.25, see the [updated results](../PERFORMANCE.md#streaming-over-http)
and [reproduction steps](blood-025/README.md#streaming). The measurements
below used Blood 0.0.23.

The [driver](streams.mjs) uses Node's keep-alive HTTP client and four
concurrent requests. Each of four rounds starts fresh processes in rotated
order. Each server warms up with 400 operations after a readiness request,
then serves 2,000 timed operations. Each series of 48,000 timed operations includes
parsing, transport setup and completion. Blood's HTTP runtime closes
the socket after each pull response even with keep-alive enabled. The client
checks every event or patch and terminal frame before reusing a request slot.
Latency runs from the request start to the last response byte. Throughput
includes client checks. Memory is the server's Linux `VmHWM`. The client and
server shared CPUs 16–23 in the [first series](stream-comparison.csv),
20–27 in the [repeat](stream-comparison-repeat.csv) and 0–7 in the
[final series](stream-comparison-final.csv). Both native runtimes had
eight threads. The repeat includes realtime delivery reporting. The final
build confines prefix accounting to stream execution. Other checks on
the shared host could compete for physical cores through SMT. Blood's
first SSE sample was substantially slower in all three series. The first
two series had medians of 15,209 and 14,563 SSE operations/s, and 14,763
and 11,935 multipart operations/s for Blood. Use the final series'
[median table](https://github.com/bl42/graphql-blood/blob/v0.1.0/PERFORMANCE.md#streaming-over-http)
as a local workload comparison; the client, adapters and warmup affect it.

The SSE request `subscription{n:count}` returns 1 then 2. The
[Rust adapter](rust/src/bin/streams.rs) uses Axum with TCP_NODELAY and a
bounded channel around each engine's subscription stream. Apollo Server
has no built-in SSE subscription endpoint, so the [Node adapter](stream-server.mjs)
runs GraphQL.js `subscribe` on the same schema and labels those rows
`graphql-js`. The multipart query `{nums @stream(initialCount:1)}` checks
the prefix, pending ID, remaining values and completion. It uses Apollo
Server's incremental HTTP implementation. Both multipart servers start
from in-memory lists. This measures delivery overhead; it does not measure
database cursor latency or memory savings. The pinned Rust engines lack
this multipart `@stream` path. Blood uses the realtime example's default
reactor mode. The fixtures check the same bearer token on loopback.

From the project root with the pinned Blood toolchain, Node 22, Rust and
the dependencies in `benchmarks/package-lock.json`:

```sh
npm ci --prefix benchmarks --ignore-scripts
cargo build --manifest-path benchmarks/rust/Cargo.toml --locked --release --bin streams
blood build realtime.main --release -o /tmp/realtime
BLOOD_THREADS=8 TOKIO_WORKER_THREADS=8 ROUNDS=4 TRIALS=2000 taskset -c 0-7 \
  node benchmarks/streams.mjs /tmp/realtime benchmarks/rust/target/release/streams
```

### Connection reuse and reactor scaling

The [scaling series](stream-scaling.csv) isolates the server on CPU 0
or CPUs 0–7 and runs the Node driver on CPUs 8–11. It checks 353,408
subscriptions and 6,471,168 ordered events across 132 samples. Four
clients run four rotated rounds. Each short sample measures 4,000
subscriptions after 400 warmups. The sustained test uses 32 subscriptions
of 4,096 events after eight warmups. Latencies cover whole subscriptions.
Sources are immediately ready; this test excludes time waiting for external
publications. Blood buffers the finite input; Rust and JS generate it as
they iterate. Throughput includes client verification.

| One server CPU | Default subscriptions/s | Fresh TCP subscriptions/s | Sustained events/s |
|---|---:|---:|---:|
| Blood `9fed6f5` | 14,157 | 14,523 | 237,629 |
| Blood, one listener | 14,079 | 14,400 | 237,691 |
| async-graphql | 35,427 | 14,525 | 670,597 |
| Juniper | 35,822 | 14,629 | 677,786 |
| GraphQL.js | 4,915 | 3,716 | 134,164 |

The driver records Node's `request.reusedSocket` for every timed request.
Blood 0.0.23 writes `Connection: close` in `exchange_write_pull_head`.
The other servers reused every socket after warmup unless `FRESH=1`.
On [eight CPUs](https://github.com/bl42/graphql-blood/blob/v0.1.0/PERFORMANCE.md#sse-with-and-without-connection-reuse),
`blood` uses eight listeners and `single` runs the same executable with one.
`baseline` always uses one listener. Blood ran with 32 runtime threads to
leave room for listener tasks and eight total workers. Tokio used the
number of CPUs assigned to the server. Both the client and the server
can limit throughput. The last source edit after timing retained timed
checks for application cancellation; the fixture disables that watch.

To reproduce this series, use Blood 0.0.23 and the `v0.1.0` checkout.
Build `/tmp/realtime-base` from `9fed6f5`. For
`/tmp/realtime-series-base` change only `count()` in that checkout to
return `graphql.Stream.from_values<i32>([i.to_i32() for i in 1..=4096])`.
Build the current executables as above, then run:

```sh
export BLOOD_THREADS=32 ROUNDS=4
for n in 1 8; do
  export SHARDS=$n TOKIO_WORKER_THREADS=$n SERVER_CPUS=0
  if [ "$n" = 8 ]; then export SERVER_CPUS=0-7; fi
  for fresh in 0 1; do
    BASELINE=/tmp/realtime-base FRESH=$fresh TRIALS=4000 EVENTS=2 taskset -c 8-11 \
      node benchmarks/streams.mjs /tmp/realtime benchmarks/rust/target/release/streams
  done
  BASELINE=/tmp/realtime-series-base FRESH=0 TRIALS=32 EVENTS=4096 taskset -c 8-11 \
    node benchmarks/streams.mjs /tmp/realtime benchmarks/rust/target/release/streams
done
```

An earlier [cumulative comparison](stream-stages.csv) used CPU 0, four
clients, 16 runtime threads and four rounds in alternating order. Each
stage started a new Node process. Medians were 7,864 subscriptions/s at
baseline, 7,847 after schema reuse, 7,919 after parsing and plan reuse,
7,828 after removing the reactor mailbox allocation and writing SSE
directly, and 7,880 after wiring wakeups. The differences are small and
the driver warmup differs from the scaling series. No consistent short
SSE speedup was established.

### Allocations during SSE delivery

At `v0.1.0`, the allocation probe compared `9fed6f5` and the working tree
in temporary directories. Run `python3 -B benchmarks/stream_allocations.py`
in that checkout with Blood 0.0.23. The [current probe](stream_allocations.py)
compares v0.1.0 with [Blood 0.0.25](blood-025/README.md).
After one warmup, all [32 requests per build](stream-allocations.csv)
gave the same counts. The listener snapshots `std.perf.heap_allocs()` and
`heap_bytes()` around each pull through SSE framing, then appends the
measurements in an SSE comment. The first pull includes source setup and
plan preparation. The second resumes the open subscription. The counters
exclude HTTP routing, initial document parsing for routing, socket writes
and completion.

| Pull | Baseline allocations | Current allocations | Baseline bytes | Current bytes |
|---|---:|---:|---:|---:|
| First event | 45 | 17 | 20,200 | 8,896 |
| Second event | 7 | 5 | 3,152 | 2,984 |

### Ordinary execution with realtime delivery disabled

The [ordinary execution check](stream-ordinary-ready.csv) compared
`9fed6f5` with disposable snapshot `b5b1a7a` over 4,288,000 operations on
CPU 10. Direct and loader runner definitions matched after normalizing
hashes. Neither build emitted named stream methods. All five allocation
profiles matched, with zero buffer copies. Median changes ranged from
−0.33% to +2.57%; the executable grew from 851,856 to 853,008 bytes.

### WebSocket readiness

Four [alternating rounds](stream-websocket.csv) compared `9fed6f5` with
the event-driven example on CPUs 0–7, one listener each. The
[client](../scripts/realtime.mjs) used `BLOOD_THREADS=16 BLOOD_RT_LOCKDEP=1
TRIALS=1000 NESTED_TRIALS=400 CHURN=25`. Medians:

| Measurement | 2 ms tick | Socket and producer readiness |
|---|---:|---:|
| Subscription events/s | 1,291 | 13,410 |
| Nested queries/s (seven payloads each) | 487 | 6,302 |
| Ping round across 32 connections, ms | 2.285 | 0.520 |
| Server peak RSS through WS phase, KiB | 4,872 | 4,802 |

These trials use an established WebSocket and include client verification.
The example retains a 50 ms lifecycle check. Socket reads and writes,
worker replies and paired publishers can all make progress between ticks.

## Ordinary queries with the optional features disabled

Compared `8456e78` (typed subscriptions) and `4a8a575` (all six additions) on an AMD Ryzen AI Max+ 395, Linux CPU 31, Blood 0.0.19 release builds. Both revisions used the same benchmark fixture. The [driver](compare_native.py) alternates which revision runs first, warms each process for one fifth of its timed count, and checks the expected JSON for every sample. [320 samples](realtime.csv) cover 8,576,000 timed operations across the two revisions. Times include query text through JSON encoding in process.

| Workload | Before, ns/op | After, ns/op | Change in median | Faster pairs out of 32 |
| --- | ---: | ---: | ---: | ---: |
| Greeting | 633.5 | 601.4 | −5.06% | 29 |
| 100 titles | 5,574.5 | 5,094.8 | −8.61% | 31 |
| 100 posts, 10 authors, direct | 8,703.0 | 8,414.2 | −3.32% | 32 |
| 100 posts, 10 authors, loader | 9,381.9 | 9,156.1 | −2.41% | 23 |
| 100 posts, 100 authors, loader | 13,026.4 | 12,816.0 | −1.62% | 17 |

No median regression was observed. The unique-author case was close to evenly split across pairs. Timing varies with CPU frequency, code layout and background work. These measurements cannot establish a universal speedup or prove zero overhead. The ordinary runner creates no patch queue, streaming workers or delivery channel.

Allocation profiles were unchanged for the 5,210-byte fixture: direct 18 allocations / 61,040 bytes / zero buffer copies; loader 30 / 66,968 / zero; cached 14 / 54,864 / three.

```sh
python3 -B benchmarks/compare_native.py 8456e78 4a8a575 --rounds 32 --csv /tmp/native-comparison.csv
python3 -B benchmarks/allocations.py --rounds 2000
```

Run from the repository root with both revisions available, Python 3.12+, `taskset` and Blood. The comparison defaults to the last allowed CPU. Supply `--cpu` to select another. The CSV output must be a new path. The allocation command measures the working tree.

## Checked loopback workloads

These are individual local runs with different clients and units. They include client work. Use the [CI steps](../.github/workflows/test.yml) for dependencies, builds and commands with the trial counts below.

| Feature | Checked workload | Observed rate |
| --- | --- | ---: |
| WebSockets | 2,000 short subscriptions, four concurrent | 901 events/s |
| SSE | 2,000 short subscriptions, four concurrent | 8,377 events/s |
| Redis PubSub | 2,000 messages to two native processes | 126,897 deliveries/s |
| Configured workers | 8,000 persisted requests, eight clients and four workers | 11,614 requests/s |
| Incremental SSE | 2,000 queries with two payloads each | 4,500 payloads/s |
| Federation 2 | 1,000 gateway operations against two subgraphs | 1,156 operations/s |
| Federation 2 direct | 1,000 requests of 100 representations | 199,958 entities/s |

The [realtime client](../scripts/realtime.mjs) used `TRIALS=2000`, `BLOOD_THREADS=16`. A ping round across 32 simultaneous connections took 2.55 ms. Peak native process memory was 5,148 KiB after the WebSocket portion and 5,248 KiB after SSE. This earlier build scanned detached peers at 2 ms intervals. GraphQL.js 17.1.0 independently produces the expected `@defer` and `@stream` envelopes for both transports.

The [Redis driver](../scripts/pubsub.py) checks ordering after timing delivery. The [worker driver](../scripts/configured_workers.py) uses `TRIALS=1000`, `BLOOD_THREADS=8`, and checks CORS and distinct variables for every response. The [gateway driver](../scripts/federation.mjs) uses `TRIALS=1000`; startup through composition took 91 ms. It invokes Apollo Server in process with real HTTP requests to the native subgraphs. Fixtures use in-memory application data. Production performance depends on connection lifetime, backend calls, network and deployment limits.

## Review coverage

- [WebSockets and SSE](../docs/realtime.md): authentication, fragmented initialization, connection timeouts, duplicate IDs, oversized inputs and outputs, cancellation of idle sources, worker saturation, recovery, shutdown and protocol errors.
- [Incremental execution](../graphql/incremental_tests.blood): deferred argument errors, late non-null failures, dead parents, nested labels, cancelled delivery, shared loader keys, asynchronous fields, execution limits and indexed errors.
- [Redis](../plugins/redis/pubsub.blood): isolated channels, bounded payloads, ordered cross-process delivery and explicit reconnection. A blocked reader still needs a socket timeout.
- [HTTP workers](../docs/plugins.md#configured-http-workers): shared persisted documents, per-request state and generation-safe disconnects. Blocking calls must finish before workers can join.
- [Federation](../docs/federation.md): SDL discovery, Gateway composition, `@requires`, mixed entity batches, missing rows and invalid representations. Restrict direct subgraph access and enforce authorization in the application.
