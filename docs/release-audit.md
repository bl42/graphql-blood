# v0.1.0 release audit

**27 December 2026 · Experimental · Blood 0.0.23.** This audit covers the
initial streaming implementation through `9fed6f5` and the realtime changes
in v0.1.0. The local checks used working copies and disposable package
snapshots. Blood's TLS and cryptography remain unaudited.

## Upgrade checklist

- Resolve `graphql` and `dataloader` from the same revision. The
  [package guide](guide.md#use-as-a-package) lists the paths and grants.
  When upgrading from v0.0.1, add `path: "graphql"` to the Git source.
  Regenerate derived services by rebuilding. `graphql.Api` now generates
  `Incremental`; `graphql.ReactorApi` also generates `bind_scalars`.
- Keep the listener in the application. Use `http.BoundServer` and
  [mount `graphql.Routes`](../README.md#one-http-server) for ordinary HTTP.
  For reactor mounts, call `schema.for_reactor()` in the handler scope.
  `HttpSchema.into_schema()` is no longer public: restoring schema data
  without rebinding codecs could silently change validation.
- Custom turn drivers must handle `Progress.Patch {frame,response}` and
  preserve the frame until the next demand. Abandon suspended operations
  on disconnect. Scoped authenticated handlers can compose
  `ReactorHandler.Streams(move pool.readiness())` after their handler.
  `ReactorHandler.Typed` connects generated stream notifications itself.
- For [event-driven realtime delivery](realtime.md#scheduling-and-multiple-listeners),
  pass `turns.readiness()` to `LivePool.new` and scope `LivePlans` to one
  listener, immutable schema and scalar policy. Existing tick-driven
  applications can keep `LivePool.new(config)` and `resume_live`.
- Keep [DataLoader sources](guide.md#automatic-loader-batching) explicit.
  A polled row source borrows the submitted keys for each turn. Start
  backend I/O only on `job.first`; release it on cancellation. Mutation
  roots and subscription events each start a fresh loader cache.
  [Custom loaders](custom-loaders.md#contract) used with lazy lists must
  discard abandoned admissions while preserving already settled slots.
- Install [APQ or an allowlist](plugins.md#automatic-persisted-queries)
  before plan lookup. Use the same `Documents` and `ResponseStore` layers
  for response invalidation. Authorize before response lookup. Scope keys
  to the tenant, viewer permissions and schema revision. Realtime transports
  require their own authentication and admission checks.
- Treat Redis PubSub as ephemeral. For [retained events](realtime.md#retained-events-and-replay),
  persist the last acknowledged ID per consumer and topic, handle duplicate
  delivery, and recover a missing checkpoint from an authoritative snapshot.

## Verification

| Area | Local result |
|---|---|
| Compiler and execution | `blood check` passed, zero lint findings. Release, guarded and unsuppressed ASan each passed 423/423. Lock checking passed 71/71 focused tests after the realtime changes; the variable round-trip property passed 64 seeds. |
| Downstream packages | The [consumer fixture](../scripts/consumer.sh) passed four standalone DataLoader checks and 17 application tests, including scalar variables on hash-only allowlisted requests. It exercised mounted routes, workers, TLS and prebound listeners and verified invalid declarations fail compilation. |
| Language | [Pinned comparison](conformance.md): 1,079 executable documents, 363 schemas, 1,260 execution cases, 174 introspection and SDL round trips each, and 14 subscription requests. Five documented spec/reference differences; zero unexpected mismatches. |
| HTTP | 161 GraphQL.js cases and two introspection round trips. Both listeners matched 29 Apollo HTTP cases and 500 Accept cases each; the reactor also matched four configured cases. The unconfigured example differs on APQ misses and CORS preflight. |
| Persistence and isolation | PostgreSQL 18.7 stopped a million-row cursor after two rows. Cancellation, connection reuse, overload, inbox isolation, TLS and HTTPS passed. Redis 8.12.2 passed shared response invalidation, forced disconnect, explicit resubscription, duplicate replay, acknowledgement advancement and trimming. |
| Federation and telemetry | Apollo Gateway composed and queried both SDL and typed subgraphs, including ordered entities. Apollo's decoder verified five sanitized Studio traces, including a cached selection without fabricated resolver timings. OpenTelemetry checks used local test endpoints. |
| Streaming | [Three initial series](../benchmarks/realtime.md#cross-server-streaming) checked 144,000 completed operations. The [scaling comparison](../benchmarks/realtime.md#connection-reuse-and-reactor-scaling) checked another 353,408 subscriptions and 6,471,168 ordered events. Eight listeners passed [cross-listener publication and shutdown](../scripts/realtime-shards.mjs) under ASan. |

The regression cases cover [APQ registration and immutable manifests](../graphql/server_tests.blood),
[variable defaults and coercion](../graphql/document_cache_tests.blood),
[response privacy and hash-only invalidation](../graphql/response_cache_tests.blood),
[stream cancellation, deadlines and wakeups](../graphql/reactor_stream_tests.blood),
[nested list cleanup](../graphql/stream_tests.blood), [Redis recovery](../scripts/pubsub.py)
and [cached Studio signatures](../scripts/diagnostics.mjs).

Before the readiness changes, the [realtime driver](../scripts/realtime.mjs) ran all three modes with lock
checking, 16 Blood threads, 250 disconnect cycles and one minute of paused
readers per mode. Every round checked ten independent nested queries. All
three modes went from eight to seven descriptors and passed graceful shutdown.

| Mode | Paused-reader rounds | Initial → final RSS (KiB) |
|---|---:|---:|
| Resumable queries and subscriptions | 2,068 | 4,992 → 5,280 |
| Resumable queries, worker subscriptions | 2,055 | 5,456 → 5,512 |
| All workers | 1,352 | 5,728 → 6,140 |

After the readiness changes, all three modes passed another ten seconds
of paused readers each. Live ASan reruns passed for resumable and all-worker delivery.
After 1,400 warmup cycles each, 400 measured cycles exercised 6,400 reactor
disconnects and 3,200 worker disconnects. Both retained seven descriptors
and exited without leak reports.

## Remaining risks

- Blood HTTP 0.0.23 closes the TCP connection after each SSE or multipart
  response. [Short subscription throughput](../PERFORMANCE.md#sse-with-and-without-connection-reuse)
  depends heavily on whether the other servers can reuse connections.
- The [ordinary execution comparisons](../benchmarks/realtime.md#ordinary-execution-with-realtime-delivery-disabled)
  matched allocations and buffer copies. There is no proof of zero runtime overhead. The README's
  PostgreSQL comparison predates typed streaming.
- [Sanitizer history](../COMPATIBILITY.md#sanitizer-results) includes an
  intermittent 112-byte pool exit report and RSS failures with short
  warmups. Longer runs stabilized. The exit report remains unexplained.
- Blood TLS and cryptography remain unaudited. Terminate secure WebSockets
  at a trusted proxy. Keep synchronous Redis I/O off listener threads.
- Federation support covers subgraphs. The gateway owns composition and
  routing. Stream delivery reports count results before socket writes;
  the host owns durable acknowledgements. A slow child can delay the next
  parent window, and a non-cooperative resolver can exceed a deadline.
