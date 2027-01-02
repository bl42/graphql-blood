# Compatibility and verification

For v0.8.0, see the [package upgrade steps](docs/guide.md#use-as-a-package)
and [scalar coercion benchmarks](design/scalar-coercion/performance.md).
Version 0.7.0 added [operation middleware](design/operation-middleware/performance.md).
Version 0.6.1 added [indexed schema validation](benchmarks/validation.md).
Version 0.6.0 added [response names in manual resolvers](docs/guide.md#manual-schemas-and-effects).
Version 0.5.0 introduced [request-specific validation limits](docs/plugins.md#validation-limits).
Version 0.4.0 added [field error extensions](docs/guide.md#field-error-extensions).
The [HTTP batching comparison](docs/apollo-server.md#http-operation-batches) covers v0.3.0.
The [Blood 0.0.25 comparison](benchmarks/blood-025/README.md) covers v0.2.0.
The [v0.1.0 release audit](docs/release-audit.md) covers the previous toolchain.

Core target: [GraphQL September 2026](https://spec.graphql.org/September2026/). This checkout targets [Blood v0.0.25](https://github.com/anomalyco/blood/tree/427981f4d5a53da52eaa1f70b75170bd23c2de46). [Apollo Server 6](https://www.apollographql.com/docs/apollo-server/api/apollo-server) supplies additional API examples. The table includes optional tooling and transport features alongside core language behavior.

| Area | v0.7.0 | Remaining gaps |
| --- | --- | --- |
| Schema | Code-first objects, typed IDs, input objects, enums, interfaces and unions with computed members, SDL parsing and printing, schema and type extensions, [typed interface inheritance](docs/guide.md#typed-unions-and-interfaces) and SDL inheritance, scalar codecs, nested defaults, `@oneOf`, deprecations, custom type-system directives in SDL, [Federation 2 subgraphs](docs/federation.md) | Federation router |
| Documents | Queries, mutations, subscription streams, variables in lists and objects, defaults, descriptions, aliases, block strings, Unicode escapes, fragments, `@skip`, `@include`, executable directive validation, introspection | Experimental fragment arguments |
| Validation | Standalone document validation, schema coordinates, field merging across unreachable fragments, variable compatibility, finite input construction, directive cycles, multiple diagnostics with source locations | Exhaustive diagnostic parity with GraphQL.js |
| Execution | Synchronous and bounded parallel resolution, [compiled operations](docs/compiled.md), scalar conversion, partial data, error paths, non-null propagation, request context, automatic `Load<T>` batching and request caching, explicit parent batches, subscription cleanup, field error masking, [incremental queries](docs/realtime.md#incremental-query-delivery), [typed lazy lists with loader batching](docs/realtime.md#lazy-lists), [resumable queries and subscriptions](docs/realtime.md#resumable-delivery), [interruptible backend reads and PostgreSQL pipelines](docs/backend.md) | Typed loaders inside manual JSON callbacks, per-field plugin hooks |
| Transport | JSON POST, [bounded operation arrays](docs/guide.md#http-operation-batching), preflight-protected GET, operationName and variables, method restrictions, two JSON response media types, [shared HTTP routes](README.md#one-http-server), [native HTTPS or a reverse proxy](docs/reactor.md#native-https), optional CORS, automatic persisted queries, [disconnect cancellation by operation kind](docs/plugins.md#client-disconnects), response policy, graceful shutdown, [WebSocket and distinct-connection SSE](docs/realtime.md), [multipart query delivery](docs/multipart.md) | Native TLS WebSocket upgrades, configurable preflight headers, landing page |
| Operations | In-process execution, [settings and plugin layers](docs/plugins.md), `Cache-Control: no-store` by default, Prometheus counters, [diagnostics](docs/plugins.md#execution-diagnostics) for console, OpenTelemetry and Apollo Studio, [plan reuse](docs/plugins.md#document-cache), [persisted operation allowlists](docs/plugins.md#persisted-operation-allowlist), memory and Redis query stores, [response caching and field hints](docs/plugins.md#response-cache), [Redis replay](docs/realtime.md#retained-events-and-replay) | Full Apollo signature and usage reporting parity, JS plugin compatibility, automatic client acknowledgements |

HTTP validates `extensions` and passes it to the application. Only configured handlers support hash-only requests. Inputs larger than 64 KiB of query text or 1 MiB of expanded argument values are refused. Input syntax permits 16 nested list wrappers. Applications can raise or lower [selection, expanded field and depth limits](docs/plugins.md#validation-limits). Optional [execution budgets](docs/plugins.md#execution-budgets) cap resolver calls, result list items, unique loader keys, encoded response bytes and elapsed execution time. A running resolver can still exhaust resources. Authentication, authorization and request throttling belong to the host application.

## Design notes

The opt-in [operation middleware](docs/plugins.md#operation-middleware) wraps
configured, single-result queries and mutations on typed, manual and federated
executors. Each prepared HTTP batch element runs its own layers. Direct calls,
compiled operations, suspended reactor turns, subscriptions and incremental
delivery retain their existing entry points. A cache hit skips inner layers;
put authorization outside response caching. The application owns transactions.

The development branch supports named spreads and inline fragments with or without a type condition. Interfaces and unions select branches using the concrete object's `__typename`. All operations are checked for field conflicts, fragment references, cycles, and variable declarations. Only the selected operation binds supplied variables. Compatible fields merge recursively in first-included order, including at mutation roots. When runtime dispatch excludes spreads, validation also checks their declared scopes for conflicting fields.

Document validation reports up to 100 distinct errors. Independent invalid selections and operations can appear in one response. Conflicting fields identify both occurrences. Invalid parents can prevent checks of their descendants, so the executor suppresses dependent diagnostics such as unused variables when traversal is incomplete. Syntax, ambiguous definitions, resource limits and runtime variable coercion can stop at the first error. A rejected document never runs a resolver.

`@derive(graphql.Api)` discovers `std.Json` input structs and enum arguments. Derive `graphql.Output` on unit enums and on unions of distinct output structs. [Code-first scalars](docs/guide.md#code-first-scalars) use the domain's JSON codec. Use SDL and a manual `Resolver` for custom field directives.

**Breaking change in v0.3.0:** [typed interfaces](docs/guide.md#typed-unions-and-interfaces) replace v0.2.0's enum field list with `@graphql.interface(Node: Node.Fields, Content: Content.Fields)` on the API service. Nested enums express inheritance. Field traits declare arguments and nullability. The [inheritance tests](graphql/inheritance_tests.blood) cover diamonds, covariant results, concrete dispatch and shared loader keys.

[Code-first subscriptions](docs/guide.md#subscription-streams) use `@graphql.subscription` and `graphql.Stream<T>`. `Api`, `ConcurrentApi` and `ReactorApi` reserve `subscribe` for the generated method. It delivers ordered event responses to a `Subscriber` layer. `ReactorApi` also supports demand-driven events through `resume_live`. `graphql.subscribe` remains a synchronous pull API for manual schemas with an `EventSource` layer. [Realtime transport](docs/realtime.md) is opt-in.

**Breaking change in v0.5.0:** `Settings.validation` defaults to 512 source selections per document, 512 expanded fields per operation and field depth 64. `Production` uses 512, 256 and 20 respectively. Each merged declared parent group expands a named fragment once. Fields inside skipped and unreachable branches count. Adding interface implementations no longer multiplies the expanded field count.

The parser and expanded traversal each stop at 64 structural levels including fragment boundaries. Independent document-wide guards cover planning visits, response shape comparisons and estimated plan weight. These can reject work with 413 even when it fits the application's limits. The planner compares completed declared scopes, shares uniform child selections across implementations and binds concrete defaults and narrower outputs before execution. See the [boundary and interface tests](graphql/validation_limits_tests.blood).

Following GraphQL.js, introspection rejects a third nested selection of `fields`, `interfaces`, `possibleTypes` or `inputFields` along one path. Aliases and fragment boundaries preserve this count. Standard introspection queries can still traverse type wrappers via `ofType`.

[Typed computed fields](docs/typed-fields.md) support private parent data and explicit per-selection batching. This groups resolver inputs within one operation. Version 0.3.0 also supports [opt-in HTTP operation arrays](docs/guide.md#http-operation-batching) on configured servers, mounts and reactors. See the [Apollo comparison](docs/apollo-server.md#http-operation-batches).

**Breaking change:** the application now owns `http.BoundServer`. Generated listener methods and GraphQL binding functions have been removed. Use the [native HTTP mount](README.md#one-http-server) or the [reactor exchange](docs/reactor.md#configured-listener). Blood 0.0.23 cannot store function-valued scalar codecs in the server environment. Scoped runners and `Schema.for_reactor()` reuse validated schema data and reattach generated functions. `Schema.for_http()` rejects codecs. The federation adapter reinstalls the built-in `_Any` codec automatically.

The optional [typed HTTP reactor](docs/reactor.md#typed-http-reactor) serves
GET and POST queries and POST mutations on the host listener. It
retains `Async<T,S>` handles between turns. Its direct `execute` and
configured `Runner` use synchronous completion. The [external consumer
test](scripts/reactor.py) verifies interleaved requests on one thread,
deadline cleanup, method restrictions and ordered mutation subtrees.
The [configured reactor](docs/reactor.md#configured-listener) supports
request-specific identities, persisted queries, validation, error formatting,
diagnostics, lifecycle and response policy. Its [HTTP test](scripts/scoped.py)
checks isolation, targeted resumption, fallback polling, inline and worker routes, shared response headers and graceful shutdown on plain, pre-bound and TLS sockets.
The reactor supports asynchronous built-in and custom DataLoader sources.
[Configured providers](docs/reactor.md#waking-a-configured-operation) can
register socket interests, deadlines and completion IDs. Only unsignalled
operations and failed registrations need the 1 ms fallback. Resumable
queries and subscriptions can suspend while a loader batch is pending.
Direct execution and worker delivery use synchronous source methods.
The [standalone inbox](examples/inbox/README.md) exercises a bearer-token
identity, paginated SQL reads, request-local joins, per-mailbox mutations
and SIGTERM while a read is blocked. The [backend integration](scripts/backend.py)
also checks queued deadlines and disconnects, capacity limits, session
reuse and recovery with live PostgreSQL and HTTP servers. The optional
[verified PostgreSQL transport](docs/backend.md#verified-postgresql-tls)
checks the server's certificate and DNS name. Blood TLS is unaudited.

### Reproduce the configured execution checks

From a committed checkout with Blood 0.0.25, run the following on Linux
with Node, npm, Python, `taskset`, Git, OpenSSL and PostgreSQL development tools
including `pg_stat_statements`. The database checks require a non-root user.
The external consumer scripts resolve dependencies from the local Git commit.

```sh
blood pkg fetch
blood test --engine native --release
blood test --engine native --guard
blood test --engine native --release --asan
bash scripts/consumer.sh
export PATH="$(pg_config --bindir):$PATH"
bash scripts/inbox.sh
blood build backend.main --release --asan -o .blood/backend-asan
BATCH_ABORTS=1000 BATCH_SAMPLES=250 python3 -B scripts/backend.py .blood/backend-asan --batches-only
BATCH_ABORTS=1000 BATCH_SAMPLES=250 python3 -B scripts/backend.py .blood/backend-asan --tls
bash scripts/validation.sh
python3 -B benchmarks/concurrency.py
```

The last command verifies archived samples offline. To measure current
performance, use [the PostgreSQL runner](benchmarks/postgres.md#pooled-socket-adapter)
and [paired ordinary builds](benchmarks/concurrency.md#ordinary-execution).
Run them separately or choose disjoint physical cores, including SMT siblings.

### Sanitizer results

For v0.8.0 on Blood 0.0.25, all 495 tests passed locally in release,
guarded and release AddressSanitizer builds with `BLOOD_RT_LOCKDEP=1`.
The [GraphQL.js comparison](scripts/validation.sh) found zero unexpected
mismatches, including 1,260 execution cases and 174 introspection round trips.
The [scalar tests](graphql/builtin_scalar_tests.blood) cover overlapping
requests, cache isolation, metadata and invalid inputs in HTTP batches.

For v0.7.0 on Blood 0.0.25, all 476 tests passed locally in release,
guarded and release AddressSanitizer builds with `BLOOD_RT_LOCKDEP=1`.
The [GraphQL.js comparison](scripts/validation.sh) found zero unexpected
mismatches. Apollo Gateway composed and queried both the SDL and generated
subgraphs. The [middleware tests](graphql/operation_tests.blood) cover
rollback, cancellation, revoked permissions on cache hits and concurrent
request-local bindings.

For v0.6.1 on Blood 0.0.25, all 462 tests passed locally in release,
guarded and AddressSanitizer builds. The sanitizer run used `BLOOD_RT_LOCKDEP=1`.
The [GraphQL.js comparison](scripts/validation.sh) found zero unexpected
mismatches, including 15 validation error sets with source positions and
174 introspection round trips.

For v0.3.0 on Blood 0.0.25, all 440 tests passed in release, guarded and
unsuppressed AddressSanitizer builds with `BLOOD_RT_LOCKDEP=1`. The
[saturation check](docs/realtime.md#verification) ran on a shared Linux
host with 32 Blood threads, a 30-second warmup and 60 seconds of measurement.
Both runs returned to zero active operations and zero waiting readers every
round. Shutdown drained a finite query with 16 idle subscriptions and eight
unfinished lists still connected.

| Build | Listeners | Warmup rounds | Measured rounds | Idle descriptors | RSS after warmup → end (KiB) | Shutdown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Release | 4 | 2,431 | 4,640 | 15 | 7,936 → 8,040 | 414 ms |
| ASan | 8 | 1,759 | 3,462 | 27 | 504,196 → 506,368 | 458 ms |

An initial worker disconnect run timed out waiting for eight subscriptions.
Delaying a worker after it signalled completion reproduced a window where
the next operation could receive `OVERLOADED`. The worker now returns its
slot before reporting completion or a validation error. The [client test](scripts/realtime.mjs)
keeps seven workers busy and reuses the eighth for 128 successive requests.
The original worker run passed on the fix. With `BLOOD_THREADS=16`,
`TRIALS=2000`, `NESTED_TRIALS=1000`, `CHURN_WARMUP=1400` and `CHURN=400`,
ASan also passed 6,400 measured reactor disconnects and 3,200 worker
disconnects. Both modes held seven descriptors. RSS went from 395,584
to 392,544 KiB for the reactor and 520,716 to 521,348 KiB for workers.

The [PostgreSQL check](docs/backend.md#recovery-under-load) recovered from
100 connection losses under saturation and 30 more over TLS. The
[Redis check](docs/realtime.md#redis-recovery-under-load) lost 100 append
replies, including 50 timeouts, and verified replay without duplicate appends.

For v0.2.0 on Blood 0.0.25, release, guarded and unsuppressed ASan runs each passed
423/423 tests. Lock checking passed 76 focused tests. The eight-listener
ASan check passed, and both live ASan runs kept seven descriptors across
400 measured disconnect cycles per mode after 1,400 warmup cycles.
That covered 6,400 reactor and 3,200 worker disconnects.
See the [toolchain comparison](benchmarks/blood-025/README.md) for timing
and memory measurements.

With Blood 0.0.23 the full suite passed 423/423 with leak detection enabled,
including the [five scheduling cases](graphql/readiness_tests.blood).
[Blood #929](https://github.com/anomalyco/blood/pull/929), first included in
0.0.21, documents that the worker queues intentionally live for the process
lifetime. LeakSanitizer could not see their references inside the mapped
pool page. Native Blood now maps the queues directly from the OS as well.
Their memory still counts toward process memory usage.
The [standalone pool probe](benchmarks/blood-023/README.md#worker-pool-memory)
reproduced reports without GraphQL on 0.0.19. Both versions reached stable
resident memory over two million scopes; 0.0.23 passed the sanitizer runs.

On 0.0.19 the focused suite passed 97/97 at `1e61649`. The full run passed 332/342,
with ten LeakSanitizer failures. On the same two CPUs `e1df7e9` passed
320/330 with the same ten failing tests. The baseline reported 20 allocations
of 73,728 bytes; the candidate reported 22. Symbolizing the candidate
with `llvm-symbolizer` traced all 22 allocations to Blood 0.0.19's
`std.rt.pool_init_slot_with` and `std.rt.pool_start_init_body`. The affected
tests exercise concurrent roots and buffered diagnostics. A diagnostic
rerun suppressing only those two stack names passed 342/342. CI uses no
suppressions. To compare toolchains, use each checkout's matching lockfile
and the same CPU affinity:

```sh
ASAN_SYMBOLIZER_PATH="$(command -v llvm-symbolizer)" BLOOD_NO_VERDICT_CACHE=1 \
  taskset -c 0,1 blood test --engine native --release --asan
```

During stream development, one 0.0.23 run reported a separate 112-byte
allocation in `std.rt.pool_rescue_loop` at process exit in the OTLP
shutdown test. Subsequent unsuppressed runs passed. The pinned runtime
allocates one telemetry snapshot before the rescue loop and frees it when
the thread exits (`std/rt/sync.blood`, `pool_rescue_free_snap`). The standalone
probe again held at 2,532 KiB from 200,000 through 1,900,000 scopes, and
all four ASan probe sizes passed. This is consistent with a pool-lifetime
allocation. The intermittent exit report remains unexplained.

The [realtime client](scripts/realtime.mjs) also checks that sampled RSS
grows by at most 8 MiB during disconnect cycles. With the worker server
under ASan, short warmups exceeded this release-build allowance. A
1,200-cycle diagnostic reached 474,740 KiB at cycle 700 and 472,096 KiB
at cycle 1,200. The server exited cleanly with no leak report; the RSS
assertion still failed. A subsequent ASan run with `TRIALS=2000`,
`NESTED_TRIALS=1000` and `CHURN=25` passed the same assertion, starting
at 563,176 KiB and ending at 565,496 KiB. Use release binaries for
application memory measurements.

In the release audit, both short-warmup ASan runs exited normally but
failed that same RSS check over 1,200 cycles. Reactor RSS rose from 149,112
to 374,016 KiB and worker RSS from 224,012 to 478,844 KiB. The client now
accepts an explicit `CHURN_WARMUP` (default zero) and prints the warmup
peak separately. With `TRIALS=2000 NESTED_TRIALS=1000 CHURN_WARMUP=1400
CHURN=400 BLOOD_THREADS=16 BLOOD_RT_LOCKDEP=1`, the reactor went from
402,960 to 402,672 KiB (peak 403,192) and workers from 523,668 to 522,756
KiB (peak 523,948) during measurement. Both kept seven descriptors and
passed without suppressions. The 8 MiB threshold was unchanged.

After moving prefix accounting out of `Frame`, the same warmed ASan check
passed again. The reactor went from 398,900 to 399,608 KiB (peak 399,908);
workers went from 522,544 to 521,756 KiB (peak 523,064). Both held seven
descriptors over the measured 400 cycles and exited without leak reports.

With [event-driven delivery](docs/realtime.md#scheduling-and-multiple-listeners)
and lock checking enabled, 1,400 warmup cycles and 400 measured cycles
per mode passed again. Reactor RSS went from 396,804 to 397,176 KiB and
worker RSS from 521,780 to 521,648 KiB (peak 522,552). Both kept seven
descriptors and exited without a sanitizer report. The [multi-listener
check](scripts/realtime-shards.mjs) passed under ASan with eight listeners,
24 delayed SSE queries, publication from another request and clean shutdown.
The original single-listener example from `9fed6f5` also built against the
updated library and passed the live transport checks using its 2 ms tick.

### v0.3.0 work in progress: saturation and shutdown

On Blood 0.0.25, the [shard check](docs/realtime.md#verification) filled
64 live lists, verified overload, disconnected 32 readers and replaced
them before publication in every round. Both builds ran on a shared Linux
host with lock checking, 32 runtime threads, a 30-second warmup and a
60-second measurement. The counts below exclude warmup.

| Build | Listeners | Rounds | FDs before → after | RSS KiB before → after |
|---|---:|---:|---:|---:|
| Release | 4 | 5,738 | 15 → 15 | 7,916 → 8,020 |
| Release with ASan | 8 | 4,425 | 27 → 27 | 503,076 → 505,912 |

Both runs ended with zero active operations and zero waiting readers.
The initial ASan run with just one warmup round went from 94,200 to
506,060 KiB. The longer warmup reduced measured growth to 2,836 KiB.
No sanitizer errors were reported. These endpoints cover one minute;
longer deployments still need monitoring.

Separate shutdown checks with one, two, four and eight listeners finished
in 337–357 ms. Sixteen idle SSE subscriptions received `complete`, eight
unfinished live lists received `SHUTTING_DOWN`, and a 300 ms query returned
its result. The [backend test](docs/backend.md#typed-dataloader-providers)
also confirmed that all PostgreSQL reader sessions closed under load over
plain HTTP, with database TLS and with TLS on both connections.

### v0.3.0 work in progress: backend recovery

With Blood 0.0.25, AddressSanitizer and lock checking enabled:

- [PostgreSQL 18.7](docs/backend.md#recovery-under-load) passed 100
  active session failures under saturation followed by 1,000 pooled
  requests. Another 30 rounds passed with HTTPS and PostgreSQL TLS.
  The queued requests retained their database identity checks and the
  replacement sessions reset successfully.
- [Redis 8.12.2](docs/realtime.md#redis-recovery-under-load) retained
  exactly 100 appends despite 50 dropped replies and 50 reply timeouts.
  Each unacknowledged event replayed with its original ID. The uninterrupted
  subscriber received all 1,700 events in order. A separate fan-out run
  verified another 20,000 deliveries across two native subscribers.

### Apollo Server test correspondence

The [Apollo Server 6.0.1 review](docs/apollo-server.md) compares both live listeners across 29 HTTP cases and 500 `Accept` combinations, and records two differences separately. These checks cover a different surface from the native tests below.

The [native field tests](graphql/fields_tests.blood) adapt behaviors from Apollo Server commit `cd0a9644dd180c4b3b5b946a94338d4195be902a`. Run `blood test -k Apollo` without a JS runtime.

| Upstream test group | Blood coverage |
| --- | --- |
| [runQuery: context, variables, operation name and field resolver](https://github.com/apollographql/apollo-server/blob/cd0a9644dd180c4b3b5b946a94338d4195be902a/packages/server/src/__tests__/runQuery.test.ts#L211-L298) | Select the named operation, coerce a variable into a child argument, combine a stored field with a computed child and request context. Blood registers custom fields by coordinate. |
| [executeOperation: parsing, validation, variable errors and context](https://github.com/apollographql/apollo-server/blob/cd0a9644dd180c4b3b5b946a94338d4195be902a/packages/server/src/__tests__/ApolloServer.test.ts#L577-L720) | Check error categories, HTTP 400 on invalid variables, zero resolver effects on rejection, and isolated context through two HTTP requests. |
| [Error details](https://github.com/apollographql/apollo-server/blob/cd0a9644dd180c4b3b5b946a94338d4195be902a/packages/server/src/__tests__/ApolloServer.test.ts#L516-L560) | Check the complete public error, alias/index path and unaffected data. Blood uses explicit domain error projection. |

The comparisons cover observable behavior. JavaScript AST input, `rootValue` callbacks, plugin hooks, debug stacks, compound input objects and source locations are outside this suite.

The [Apollo integration testing guide](https://www.apollographql.com/docs/apollo-server/testing/testing) exercises operations through the request pipeline. Here `execute` returns the wire status and JSON body, so assertions can cover the public result without a socket. HTTP tests additionally use Blood's `http.call_req` to exercise routing and content types. See [Apollo error handling](https://www.apollographql.com/docs/apollo-server/data/errors) for the reference error categories. Error wording, status choices and validation order may differ.

The parser and schema routines have no host effects. `validate_request` checks the document before any mutation resolver runs. `Resolver` is a Blood service, and `Properties` is one possible implementation. Resolvers can depend on `Context` directly. The HTTP handler binds request-specific providers before execution. The effect boundary allows test layers and production layers to share the same execution path. See Blood's [style guide](https://github.com/anomalyco/blood/blob/v0.0.25/docs/style.md), [HTTP package](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/http), `blood guide effects`, `blood guide packages`, and `blood guide testing`.

## Reproduce the checks

`bash scripts/validation.sh` builds a temporary native driver, downloads pinned GraphQL.js and specification sources and compares complete documents against GraphQL.js 17.1. To reuse existing checkouts, supply their absolute paths as the first and second arguments. See the [core verification matrix](docs/conformance.md) for coverage and reference disagreements.

This suite exercises a finite corpus. It does not run every upstream unit test or certify all possible schemas and operations.

[The reference suite](scripts/reference.mjs) runs against the greetings listener on port 4000. CI installs GraphQL.js 17.1.0 in a temporary directory for this comparison. It checks response order, rejection of invalid documents and variables, and reconstruction of the schema from two introspection queries. The server itself runs entirely in Blood.

```sh
blood pkg fetch
blood test --engine native --release
blood test --engine native --guard
blood test --seeds 64
blood check
blood lint graphql/*.blood dataloader/*.blood examples/*/main.blood plugins/*/*.blood
blood build greetings.main -o .blood/greetings
blood build configured.main --release -o .blood/configured
python3 -B scripts/configured.py .blood/configured
bash scripts/consumer.sh
```

The seed sweep runs just the variable round-trip property. Native execution covers HTTP host effects that the VM refuses. `blood lint` without targets also reports advice in upstream HTTP and TLS dependencies. For an end-to-end check, run the [README request](README.md#try-the-example) against the binary.

`bash scripts/consumer.sh` installs the committed checkout in a separate package and runs [real socket tests](scripts/disconnect.py). They close a client during a resolver, check which subsequent fields run, then exercise a fresh connection, HTTP pipelining and `Connection: close`.
