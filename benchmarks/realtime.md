# Realtime, configured workers and Federation 2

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

The [realtime client](../scripts/realtime.mjs) uses `TRIALS=2000`, `BLOOD_THREADS=16`. A ping round across 32 simultaneous connections took 2.55 ms. Peak native process memory was 5,148 KiB after the WebSocket portion and 5,248 KiB after SSE. WebSockets scan detached peers at 2 ms intervals, which affects short operations. GraphQL.js 17.1.0 independently produces the expected `@defer` and `@stream` envelopes for both transports.

The [Redis driver](../scripts/pubsub.py) checks ordering after timing delivery. The [worker driver](../scripts/configured_workers.py) uses `TRIALS=1000`, `BLOOD_THREADS=8`, and checks CORS and distinct variables for every response. The [gateway driver](../scripts/federation.mjs) uses `TRIALS=1000`; startup through composition took 91 ms. It invokes Apollo Server in process with real HTTP requests to the native subgraphs. Fixtures use in-memory application data. Production performance depends on connection lifetime, backend calls, network and deployment limits.

## Review coverage

- [WebSockets and SSE](../docs/realtime.md): authentication, fragmented initialization, connection timeouts, duplicate IDs, oversized inputs and outputs, cancellation of idle sources, worker saturation, recovery, shutdown and protocol errors.
- [Incremental execution](../graphql/incremental_tests.blood): deferred argument errors, late non-null failures, dead parents, nested labels, cancelled delivery, shared loader keys, asynchronous fields, execution limits and indexed errors.
- [Redis](../plugins/redis/pubsub.blood): isolated channels, bounded payloads, ordered cross-process delivery and explicit reconnection. A blocked reader still needs a socket timeout.
- [HTTP workers](../docs/plugins.md#configured-http-workers): shared persisted documents, per-request state and generation-safe disconnects. Blocking calls must finish before workers can join.
- [Federation](../docs/federation.md): SDL discovery, Gateway composition, `@requires`, mixed entity batches, missing rows and invalid representations. Restrict direct subgraph access and enforce authorization in the application.
