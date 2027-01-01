# Settings and plugins

The [configured example](../examples/configured/main.blood) runs a typed API on loopback. This command stops it after 30 seconds, then prints Prometheus counters and an OTLP JSON batch:

```sh
blood pkg fetch
blood run configured.main -- 4001 30000
```

The first argument is the port. Omit the duration to keep serving. The example accepts the browser origin `https://app.example` and uses a 128-entry in-memory store unless `GRAPHQL_REDIS_URL` is set. It logs status and duration to stderr. Blood 0.0.25 is experimental; its TLS and crypto libraries are unaudited. Keep these examples local.

## Choose a policy

| Setting | `Development` and ordinary requests | `Production` |
| --- | --- | --- |
| `introspection` | `true` | `false` |
| `validation.max_selections` | 512 | 512 |
| `validation.max_expanded_fields` | 512 | 256 |
| `validation.max_depth` | 64 | 20 |
| `mask_internal_errors` | `false` | `true` |
| `include_stacktrace` | `false` | `false` |

`Production` is a policy preset. The application still owns authentication, authorization, rate limits and deployment security. HTTP never reads settings from a client. `Blog.execute(request)` uses `request.settings` directly. The configured `Handler.run` replaces that value with the installed `Validation` service's decision for this request.

Configured HTTP moves each decoded operation through the built-in handlers. For disposable input, `graphql.Handler.run_owned(move request)` uses the same path. `Handler.run(request)` preserves the caller's input by copying it before document preparation. Existing `Handler` and `HttpHandler` layers that implement only `run` still receive requests. If you also implement `run_owned`, apply the same authorization checks in both methods.

```blood
let policy = graphql.Settings {
    introspection: false, mask_internal_errors: true,
    validation: graphql.ValidationLimits { max_depth: 8, max_expanded_fields: 80 },
}
provide { Blog.Live, Blog.Runner, graphql.Execution.Typed,
          graphql.Plugins, graphql.Settings.Fixed(policy) } {
    let reply = graphql.Handler.run(graphql.Request { query: "{hello}" })
    assert reply.status == 200
}
```

`Execution.Typed` builds the generated schema once per `provide` and can fail with `graphql.SchemaError`. For a manual schema, supply a `graphql.Resolver` and `graphql.Execution.Manual(schema)` instead of the generated service, runner and typed execution layer. The direct APIs `schema.validate(document, policy)` and `graphql.subscribe(move schema, request)` use the same validation rules.

- `graphql.Limits.Strict` caps selections at 512, expanded fields at 100 and field depth at 10. It preserves any tighter settings.
- `graphql.Introspection.Enabled` and `graphql.Introspection.Disabled` override just discovery. Disabling it rejects `__schema` and `__type` during validation across the document, including aliases, fragments and unselected operations. `__typename` remains available.
- Masking replaces `INTERNAL_SERVER_ERROR` field messages with `Internal server error` and hides their frames and [custom extensions](guide.md#field-error-extensions). Locations, paths, partial data and public domain errors survive. Debug mode can include application-supplied `FieldError.stacktrace` strings in `extensions.stacktrace`; there is no native stack capture. Treat other error codes, custom responses and plugin output as public.

## Validation limits

`graphql.ValidationLimits` has three inclusive `u64` limits. Zero permits zero units. The server checks every operation before starting the selected one.

| Limit | What counts | Error when exceeded |
| --- | --- | --- |
| `max_selections` | Fields, named spreads and inline fragments in the whole document. Count each fragment definition's contents once, even if unused. | 400 `GRAPHQL_PARSE_FAILED` |
| `max_expanded_fields` | Field occurrences per operation after following fragments in their declared types. Count aliases, duplicates before merging, skipped fields and all type refinements. | 413 `GRAPHQL_VALIDATION_FAILED` |
| `max_depth` | Longest field path, starting at one for a root field. Fragment boundaries add no field depth. | 400 `GRAPHQL_VALIDATION_FAILED` |

For example, `{a:node{...F ...F} b:node{...F}} fragment F on Node {id}`
has six source selections, four expanded fields and depth two. The two
spreads under `a` share one fragment body. `b` expands it again. A skipped
first spread still counts; a later included use can contribute data.
`{node{next{next{next{id}}}}}` costs five fields even when each `next`
can return any of twenty implementations. [Internal safeguards](../COMPATIBILITY.md#design-notes)
also bound recursion, argument expansion, comparisons and plan size.

Choose the policy from trusted application state. For example, install
this layer alongside `graphql.Production` in the authenticated request
scope. Have the application pass `approved` after checking the caller's
permissions; anonymous callers keep the preset. The layer changes only
validation limits, preserving masking, discovery and execution settings.

```blood
priv layer AccountPolicy(approved: bool, limits: graphql.ValidationLimits): graphql.Validation
    needs { graphql.Validation } {
    fn settings(request: graphql.Request) -> graphql.Settings fails { graphql.ValidationError } {
        let policy = graphql.Validation.settings(request)?
        if approved { policy.validation = limits }
        policy
    }
}
```

For a staging trial, pass `AccountPolicy(approved, limits)` with
`let limits = graphql.ValidationLimits { max_selections: 2048, max_expanded_fields: 4096, max_depth: 20 }`.
Measure validation time, memory and execution cost with your own schema,
operations and variables before deploying larger allowances. Document lookup
precedes `Validation.settings`; a client-supplied operation name or an
automatically registered hash alone cannot establish permission.

## Assemble a server

```blood
priv bundle Application = {
    Blog.Live, Blog.Runner, graphql.Production, graphql.TypedServer,
    graphql.PersistedQueries.Automatic, graphql.Metrics.Prometheus,
}

pub fn main() needs { std.sys.Net, std.sys.Poll, std.sys.Clock }
    fails { graphql.SchemaError, http.RouteConflict, std.sys.IoError } {
    provide { Application, graphql.PersistedQueries.Memory(128),
              graphql.Cors.Allow(["https://app.example"], true) } {
        provide { graphql.AppExchange } {
            let (server,handle) = http.BoundServer.bind(http.ServerConfig {port:4000})?
            defer handle.release()
            server.run()?
        }
    }
}
```

`TypedServer` combines `Execution.Scoped` with `Server`. It installs an `http.App` for `/graphql`. For a mixed app use the [native mount](../README.md#one-http-server) and apply CORS at the app boundary. `Cors.Allow` targets the default `/graphql` path. For manual schemas use `HttpHandler.Manual(move schema)` or bind `Execution.Manual(schema)` inside a request handler. The preset provides `Handler.Configured` and defaults for `Documents`, `Diagnostics` and `Errors`. A custom application can install its own `Validation` alongside `Plugins` instead of using a preset.

`provide` resolves service dependencies. A layer that provides and needs the same service wraps the previous implementation. With `Around("inner"), Around("outer")`, the outer layer receives the request first and the reply last. Blood orders bare wrappers independently of their spelling order. Use parameterized wrappers when order matters. Bundles group bare layers; pass parameters in `provide`.

| Service | Where it runs |
| --- | --- |
| `http.App` | Routing, CORS and preflight. `Cors.Allow(origins, credentials)` accepts explicit origins; a wildcard is ignored with credentials. CORS governs browser access. Authenticate at the application boundary. |
| `HttpHandler` | After media negotiation and envelope decoding. Bind the caller and request-specific services here. |
| `Handler` | Around a decoded operation, including APQ misses and validation failures. |
| `Documents` | Resolve source text before policy evaluation. Remember a verified registration after execution returns 200. |
| `Validation` | Choose settings once or reject with `ValidationError { response }`. |
| `Execution` | Parse, validate, coerce and resolve. |
| `ExecutionScope` | Opt-in middleware around a prepared query or mutation, including cache lookup, rejection and post-execution work. |
| `Errors` | Format the GraphQL response, including early document and policy errors. |
| `ResponsePolicy` | Modify HTTP replies, including decoding and negotiation errors. CORS preflight returns directly from the outer middleware. |
| `Lifecycle` | `AppExchange` installs `Lifecycle.Ticker`, which calls `start` on entry and `stop` on exit. Set `tick_ms:.Some(100)` on the host to check `stopping()` every 100 ms. The default drain timeout is 5,000 ms. The host supplies the stop signal. |

### Operation middleware

`Production.WithMiddleware` runs your layers after validation and variable
binding, before the first resolver. Replace `Production` and the ordinary
executor with this preset and one base: `ExecutionScope.Typed` alongside
the generated runner, `ExecutionScope.Manual(schema)` alongside a resolver,
or `ExecutionScope.Federated(graph)` alongside a resolver and entity provider.
For a typed HTTP server use `Server` in place of `TypedServer`, which
already supplies an executor.

```blood
let counts = graphql.OperationMetrics.new()
defer counts.close()
provide { Blog.Live, Blog.Runner, graphql.Production.WithMiddleware, graphql.ExecutionScope.Typed,
          graphql.ExecutionScope.AllowRoots(["hello"],[]),
          graphql.Metrics.Operations(counts), graphql.DocumentCache.Memory(128) } {
    let reply = graphql.Handler.run(graphql.Request {query:"{hello}"})
    assert reply.status == 200
}
```

The last parameterized scope runs first. Use parameterized layers when
order matters; Blood orders bare wrappers separately. Here metrics include denials. To
cache responses, install `ResponseCache.Scope(scope,hints,identity)` **before**
`AllowRoots` in the list, so permission checks run **before** lookup. Use the
[same stores, hints and identity rules](#response-cache) as `ResponseCache.Typed`.
`AllowRoots(queries,mutations)` checks every declared schema name, including
skipped fragments, against trusted grants. Keep row checks in data access.
`counts.render()` exports `graphql_operations_total` by kind and outcome,
independently of diagnostic sampling. Request metrics still include failures
that occur before middleware runs.

Any package can wrap `graphql.ExecutionScope`. For example:

```blood
pub layer ReadOnly: graphql.ExecutionScope needs { graphql.ExecutionScope } {
    fn run(move op: graphql.Invocation) -> graphql.Completion {
        if op.kind() == .Mutation {
            return op.reject(graphql.OperationError {
                status:403, message:"Writes are disabled", code:"READ_ONLY"
            })
        }
        op.next()
    }
}
```

`op.next()` consumes the invocation. To run code after execution, save
`let done = op.next()` and check `done.outcome()` before returning it.
`op.declared_roots()` includes skipped fields. `op.included_roots()` gives
the merged, ordered writes with aliases and coerced arguments, or fails
before you acquire resources. See the [application quota](services-and-effects.md#check-the-whole-mutation-before-writing)
and [transaction and cache examples](../design/operation-middleware/README.md).

For custom settings, install `Plugins`, your `Validation` provider and
`Execution.WithMiddleware` instead of `Production.WithMiddleware`.

Scopes run once per successfully prepared batch element. Direct execution,
`Compiled`, reactor turns, subscriptions and incremental delivery use their
own entry points. Route protected operations through the configured handler.

### Overlap pending reads

With `@derive(graphql.Api)`, return `graphql.Async<T,S>` when a client can start
a read and give back an owned handle `S`. The GraphQL schema exposes `T`. The
generated executor starts independent query siblings, nested siblings and list
parents before waiting. Ordinary fields and stored projections stay inline.

```blood
@derive(graphql.Api)
priv service Directory {
    @graphql.query
    fn name(id: i32) -> graphql.Async<str,i32>
    fn finish_name(ticket: i32) -> str fails { graphql.FieldError }
}

priv layer Directory.Live: Directory needs { Client } {
    fn name(id: i32) -> graphql.Async<str,i32> {
        if id == 0 { return .Ready("Guest") }
        .Pending(Client.start(id))
    }
    fn finish_name(ticket: i32) -> str fails { graphql.FieldError } {
        Client.wait(ticket)?
    }
}
```

`Client` here stands for an application service. Its `start` must initiate work
and return promptly. Use `.Ready(value)` for immediate results or `.Failed(error)`
for a start failure. Only `.Pending(handle)` needs `finish_name`. Leave that
method unannotated. Use the Blood method name after `finish_`, even for a
renamed GraphQL field. See the [working channel example](../scripts/worker-driver.txt)
and the [timer fixture](../benchmarks/native/main.blood).

- `execute` and the configured runner use this behavior automatically.
  No thread is created per field. The default has no practical pending cap.
  Set `Settings {max_pending:16}` to share 16 pending handles across an
  operation. Zero or one runs starts and waits inline. At capacity, the runner
  waits for one handle and keeps its typed result for its original response
  slot. A start and its finish together consume one resolver call.
- The executor completes in selection order. An early slow result can delay
  the next level of descendants. It does not poll a readiness reactor or
  transform blocking functions into suspendable ones. Keep connection limits
  in the client. Use `dataloader.Load<T>` for batching and deduplication.
- Top-level mutations complete one subtree at a time. Use independent,
  side-effect-free reads outside mutation roots. A null ancestor, expired
  budget or disconnect can leave started handles unconsumed. Handles must be
  safe to drop; the client owns cleanup, deadlines and backend cancellation.
- Schemas containing `Async` use one execution frame even under
  `ConcurrentApi`, keeping the pending limit and loader caches operation-wide.
  The native worker option below remains available for synchronous schemas.

### Concurrent HTTP requests

`http.Exchange.FromApp` executes a request on its I/O loop. A blocking
`finish_…` or loader call there delays other connections. For that workload
use a bounded HTTP worker pool. Provide a `graphql.Worker` layer and install
the request's own resolver dependencies inside `run`:

```blood
priv layer Requests: graphql.Worker {
    fn run(req: http.Request, operation: graphql.Request) -> graphql.Response {
        provide { Blog.Live } { Blog.execute(operation) }
    }
}

pub fn main() needs { std.sys.Net, std.sys.Poll, std.sys.Clock }
    fails { std.sys.IoError, http.RouteConflict, http.WorkerLimitExceeded } {
    provide { std.tasks.PoolTasks, Requests } {
        let pool = http.WorkerPool.new(http.WorkerConfig {
            workers:4, offload:http.OffloadOptions {max_in_flight:32},
        })?
        defer pool.release()
        provide { graphql.Worker.Dispatch("/graphql"), http.SseHub.None } {
            scope {
                let workers = fork { pool.run() }
                defer { pool.close(); workers.join_ok() }
                provide { graphql.EmptyApp, graphql.Worker.Routes("/graphql"),
                          http.WorkerLane.FromPool(pool), http.PipeLane.None, http.Ticker.None } {
                    let (server,handle) = http.BoundServer.bind(http.ServerConfig {port:4000})?
                    defer handle.release()
                    server.run()?
                }
            }
        }
    }
}
```

The worker handles `/graphql` with the usual media, GET and method checks.
Both worker adapters reserve the pool for GraphQL; use inline routes for the
rest of the app. To keep an existing REST worker pool, use the
[reactor exchange](reactor.md#configured-listener). The HTTP pool bounds queued and running requests,
returns 503 on saturation and enforces its own response-size ceiling. Choose
a worker count within `http.WorkerPool.max_workers()` and leave capacity for
any other tasks. Workers occupy native runtime resources while waiting.
Authentication and request-specific policy belong in `run`.

### Configured HTTP workers

Use [`WorkerApp.Routes` and `WorkerApp.Dispatch`](../examples/workers/main.blood) for configured
GET, POST and OPTIONS. Provide `std.tasks.PoolTasks`, `Lifecycle` and a shareable
`WorkerApp`. Inside `handle`, install the same `Production`, `TypedServer`,
CORS and plugin layers as the synchronous listener and call `http.App.handle`.
Bind the principal here. Keep shared state outside `handle`: `QueryStore` now
requires shareable implementations; the memory and Redis layers support this.
The example installs a fresh typed schema per request. For large schemas,
measure setup time separately. The example's stop mutation is for tests only.

`WorkerPeer.OnDisconnect(peer,[.Query])` opts into cancellation at the usual
execution boundaries. The reactor tracks the current request ID per connection
slot; a late close cannot cancel another request on a reused slot. Mutations
continue unless explicitly selected. `Lifecycle` starts and stops once around
the entire pool. Shutdown drains the reactor then joins outstanding handlers.
Blocking backend calls still need timeouts. Pool-level 503s precede app middleware.

`TRIALS=1000 python3 -B scripts/configured_workers.py /path/to/workers` checked
8,000 APQ responses at 9,856 requests/s locally with four workers and eight
Python clients, including JSON checks and CORS. This client-inclusive result
is a smoke benchmark. The script also closes a socket during a resolver and
verifies that the next root does not run.

### Concurrent query roots

When independent root resolvers spend most of their time waiting on backends, the native task pool can overlap those waits. Use a `shareable service` and shareable dependencies. Blood checks that the same application layer can run on multiple threads. Give each request its own authorization context and use a connection pool or other thread-safe client.

```blood
@derive(graphql.ConcurrentApi)
priv shareable service Dashboard {
    @graphql.query
    fn viewer() -> str
    @graphql.query
    fn leagues() -> i32
}

priv layer Dashboard.Live: Dashboard {
    fn viewer() -> str { "Ada" }
    fn leagues() -> i32 { 7 }
}

pub fn main() needs { std.sys.Net, std.sys.Poll, std.sys.Clock }
    fails { graphql.SchemaError, http.RouteConflict, std.sys.IoError } {
    provide { std.tasks.PoolTasks, Dashboard.Live, Dashboard.Concurrent(2),
              graphql.Execution.Scoped, graphql.Production, graphql.Server } {
        provide { graphql.AppExchange } {
            let (server,handle) = http.BoundServer.bind(http.ServerConfig {port:4000})?
            defer handle.release()
            server.run()?
        }
    }
}
```

Use `Execution.Scoped` with `Server` here. The layer reuses validated generated schema metadata and keeps the full schema local to the calling thread. `Dashboard.Runner` and `Dashboard.execute(request)` retain serial execution. The ordinary `@derive(graphql.Api)` requires no task pool.

- Width is a per-operation upper bound. Merged query roots run in document-order groups of up to that width. The pool joins a group before starting the next. Width zero or one, a single selected root, or a single-worker pool uses the serial runner.
- Each worker completes one root subtree with its own typed stores. Nested fields inside that subtree use the existing selection and batching rules. [Top-level mutation fields](https://spec.graphql.org/September2026/#sec-Normal-and-Serial-Execution) finish their entire subtrees in order, including loader dispatch, before the next write.
- The caller serializes one ordered response and records one sampled operation trace. A non-null failure reaching the root stops subsequent groups. Already launched siblings finish; errors follow the serial null-propagation boundary.
- Workers use one elapsed-time origin. The response-byte limit applies to the complete envelope. The runner stays serial for `__schema` or `__type`, queries watched by `Cancellation.OnDisconnect`, and operations where multiple roots select loaders. It also stays serial for finite resolver limits unless all roots are leaves and the limit covers them, and for finite list limits unless all roots are non-list leaves. This preserves request-wide counters, loader deduplication and socket checks.

Keep cheap in-memory resolvers serial. Run `BLOOD_THREADS=4 blood run --release concurrent.main` to [measure the difference](../benchmarks/README.md#concurrent-query-roots) locally. The example verifies each response.

### Execution budgets

A small query such as `{posts{author{name}}}` can still return thousands of posts. Use `Limits.Execution` to cap the work each validated operation can perform:

```blood
let budget = graphql.Budget {
    max_resolver_calls: 500,
    max_list_items: 1000,
    max_loader_keys: 100,
    max_response_bytes: 1_000_000,
    timeout_ms: 500,
}
provide { Blog.Live, Blog.Runner, graphql.Production, graphql.TypedServer,
          graphql.Limits.Execution(budget) } {
    provide { graphql.AppExchange } {
        let (server,handle) = http.BoundServer.bind(http.ServerConfig {port:4000})?
        defer handle.release()
        server.run()?
    }
}
```

These are example values. Both presets leave all five limits off. Omit a field to leave it unlimited; zero permits none of that resource. The layer keeps the smaller of each configured limit and the existing policy. For direct execution or subscriptions, pass `settings: graphql.Settings { budget }` in `graphql.Request`. HTTP clients cannot raise the limits.

| Limit | What counts |
| --- | --- |
| `max_resolver_calls` | Each `Resolver.resolve` dispatch in the manual executor. With typed computed fields, each application field call or loader key decision counts once. An explicit batch resolver costs one call. Stored field projection and replay of a loader decision are free. |
| `max_list_items` | All result list lengths combined, including nested lists, null elements and repeated selections under different aliases. An oversized list stops execution before resolving its children. |
| `max_loader_keys` | Unique misses across generated DataLoaders. A key in two sources costs two. Cache hits and ready values cost zero. A mutation step gets a fresh cache and keeps the remaining operation budget. An interrupted batch is never dispatched. Calls made inside application code are opaque to the executor. |
| `max_response_bytes` | UTF-8 bytes of the executor's JSON body including `data`, errors and punctuation, before custom formatting and HTTP headers. An oversized result is replaced with a complete limit error. That error can exceed a very small cap. This check does not bound allocations inside a resolver or guarantee that earlier work is skipped. |
| `timeout_ms` | Monotonic elapsed time after validation, checked cooperatively during execution and at completion. A synchronous call can finish after the deadline. Set separate timeouts on downstream clients. |

All work in an operation shares one deadline. The executor checks it at root fields (including each mutation step) and response completion. Typed execution also checks after a field has run across its parents and before dispatching a batch. For example, 100 posts can collect 100 author keys with one deadline check before the bulk read. An expired batch never starts.

A group already in progress can finish all its calls after the deadline. Manual execution checks at root boundaries, so a nested subtree can also finish. Use downstream timeouts to bound individual calls. Resource counters and disconnect checks remain independent of the deadline.

When the executor detects an exhausted budget, it stops further dispatch and returns HTTP 200 with `data: null` and `extensions.code: "EXECUTION_LIMIT_EXCEEDED"` on the error. Field failures include the response path and source location. Earlier errors are retained when they fit. Already committed writes remain committed. Use application transactions when a mutation must be atomic.

Each subscription event receives a fresh budget. For [typed subscriptions](guide.md#subscription-streams), the budget starts after the channel yields a value and counts its root completion as one resolver call. Source setup, idle time and `Subscriber.send` are outside this budget. `Subscription.next` counts `EventSource.next` as the root call. For `ResponseStream`, the event budget starts after `SourceStream.read` returns an event. A limit error ends the stream and closes an owned source once.

### Client disconnects

```blood
provide { Blog.Live, Blog.Runner, graphql.Production, graphql.TypedServer,
          graphql.Cancellation.OnDisconnect([.Query]) } {
    let cfg = http.ServerConfig {port:4000}
    provide { graphql.WatchSockets(cfg.max_conns), graphql.WatchedExchange } {
        let (server,handle) = http.BoundServer.bind(move cfg)?
        defer handle.release()
        server.run()?
    }
}
```

The layer takes a list of `graphql.OperationKind` values: `.Query`, `.Mutation`, `.Subscription`. Omitting the layer or passing `[]` leaves cancellation off. A named operation uses the selected operation's kind, including after a persisted-query lookup. Both presets leave cancellation off.

`WatchedExchange` uses Blood's HTTP/1.1 poll reactor when a query or mutation is watched. Disconnects and deadlines share execution boundaries: root fields, typed selection groups, batch dispatch and response completion. A running group can finish across all its parents. For example, a disconnect while collecting keys can let the remaining keys accumulate, but detection before the batch prevents the read. Manual execution can finish the current root subtree.

The listener reserves eight bytes per connection slot (80,000 bytes at Blood's default limit). The first local socket probe can run after one millisecond. Later probes are at least one millisecond apart. Short operations may finish before the first probe. On Linux the first probe opens an epoll descriptor and registers the client socket. Each probe checks readiness with a zero timeout. The handler closes the descriptor when the request ends, even on a keep-alive connection. This sends no heartbeats and adds no round trips to outgoing HTTP or database calls. See the [disconnect benchmark](../benchmarks/README.md#disconnect-detection).

A socket hangup or error counts as a disconnect, including a TCP write half-close. Pipelined data and the `Connection: close` header alone allow execution to continue. Detection is best effort: if a probe fails, work continues. Behind a proxy, only the proxy's connection to this server is visible.

After detecting a disconnect, the handler reports status 499 and `CLIENT_DISCONNECTED` to observers. A running resolver or synchronous backend call can finish. Selecting `.Mutation` can skip later writes and leaves earlier effects intact. Only enable it when the application can handle partial completion.

The built-in HTTP listener serves queries and mutations. For `Blog.subscribe`, provide `Cancellation.Disabled` or a host cancellation layer that watches `.Subscription`. The executor checks before waiting for an event and at execution boundaries. A disconnect cannot interrupt a blocked channel read. Have the producer call `sink.close()` to wake the reader, then release its sink. Returning `false` from `Subscriber.send` stops delivery independently of the disconnect policy.

For manual subscriptions, call `stream.on_disconnect()` on `Subscription` or `ResponseStream` when the host detects a disconnect. With `.Subscription` selected, the stream stops and an owned source closes once. The host still owns cleanup when it keeps a stream alive. Explicit `stream.cancel()` on a `ResponseStream` always closes it.

`Plugins`, `Production` and `Development` provide `Cancellation.Disabled` as the base. When installing `Blog.Runner` or `Execution.Manual` outside these bundles, supply `graphql.Cancellation.Disabled` explicitly. Install the opt-in layer in the same scope as the listener and executor so both use the same connection state. Use one installation per synchronous listener. Direct `Blog.execute` disables disconnect checks.

### Per-request permissions

For a custom `HttpHandler`, use `graphql.Transport` in place of `Server`. Provide shared stores outside the handler. Bind the verified principal and all dependent layers together inside `run`; a later binding cannot change an already-installed handler. This example assumes a host-provided `Sessions` service whose `authenticate` returns an optional viewer.

```blood
priv layer Discovery(admin: bool): graphql.Introspection {
    fn allowed() -> bool { admin }
}

priv layer Endpoint: graphql.HttpHandler needs { Sessions, graphql.Execution, graphql.QueryStore } {
    fn run(req: http.Request, operation: graphql.Request) -> graphql.Response {
        let .Some(viewer) = Sessions.authenticate(req) else {
            return graphql.Response.error(401, "Sign in", "UNAUTHENTICATED")
        }
        provide { graphql.Production, Discovery(viewer.admin), graphql.Introspection.Policy,
                  graphql.PersistedQueries.Automatic } {
            graphql.Handler.run(operation)
        }
    }
}
```

Share `Execution` only when the resolver implementation is independent of the viewer. If it needs request-local context, install the resolver, runner and execution layer in the same request scope as that context. See [the HTTP isolation test](../graphql/server_tests.blood) and [the request context example](guide.md#request-scoped-http).

## Document cache

```blood
provide { Blog.Live, Blog.Runner, graphql.Production, graphql.TypedServer,
          graphql.DocumentCache.Memory(128) } {
    provide { graphql.AppExchange } {
        let (server,handle) = http.BoundServer.bind(http.ServerConfig {port:4000})?
        defer handle.release()
        server.run()?
    }
}
```

Each installation wraps one typed or manual executor and its schema. A successful validation can populate one entry per exact query text, operation name, GET restriction, discovery permission and complete `ValidationLimits` value. Entries expire in insertion order at the configured capacity or an internal 64 MiB weight estimate, whichever comes first. Actual heap use can differ. Zero capacity disables storage. `graphql.DocumentCache.stats()` reports `entries`, `hits` and `misses` for this installation.

Static operations and simple single-operation variable documents reuse the selected plan. Each variable hit binds fresh values and defaults, checks coercion and charges the expansion limit again. Variable documents with directives, spreads, abstract selections, repeated response keys or multiple operations reuse the validated document and rebuild the selection. `stats().plan_hits` counts the subset of hits that can reuse a selection plan.

The handler resolves persisted text and evaluates request policy before lookup. Registering a document through APQ and later sending only its hash can hit the same plan. Each execution starts fresh budgets, cancellation tracking and DataLoaders. A custom executor that implements only `run` keeps its own behavior. On a configured reactor, install `DocumentCache.Reactor(capacity)` after the persisted document layer; each listener has an independent schema identity.

The capacity counts entries, not bytes. Plans can take more space than their source. The cache retains query literals, so use variables for sensitive values. For workloads with little repetition, leave the layer off to avoid copying and storing documents. See the [warm-cache benchmark](../benchmarks/README.md#document-cache).

## Response cache

Caching a response skips resolvers on hits. Authenticate and authorize the
request **before** installing this layer. Only opt in fields that are safe
to reuse for the entire TTL. Use an application-controlled identity that
includes the viewer and their permission version. Version the scope by
schema, tenant, policy and any other inputs such as locale.

```blood
@derive(graphql.Api, graphql.CachePolicy)
pub service Catalogue {
    @graphql.query
    @graphql.cache(max_age:60, personal:false)
    fn categories() -> Vec<str>
    @graphql.query
    @graphql.cache(max_age:10)
    fn favourites() -> Vec<str>
}
```

Install `graphql.ResponseCache.Memory(512)` once around the application
or `graphql_redis.ResponseCache.Redis(store)` using
`graphql_redis.options(url,"catalogue",60)?`. Redis uses a separate key
prefix from APQ and limits its storage TTL to the configured maximum.
Use a trusted Redis instance and protect its contents. The adapter uses a
synchronous connection. Oversized or unavailable entries behave as misses.

With `Catalogue`, `graphql.ResponseStore` and `std.sys.Clock` provided,
bind the executor inside the authenticated scope:

```blood
let hints = Catalogue.cache_hints()
provide { graphql.Production, Catalogue.Runner,
          graphql.ResponseCache.Typed(scope,hints,identity) } {
    graphql.Handler.run(request)
}
```

Every selected coordinate must have a positive hint. Add stored properties
with `hints.push(graphql.CacheHint {field:"Product.title",max_age:30,personal:false})`.
An omitted `personal` defaults to true. One personal field makes the whole
response private and requires a nonblank identity. The shortest TTL wins.
Only entirely public GETs get `Cache-Control: public, max-age=…` with the
remaining lifetime. Use public hints only when the full response is safe
for any caller sharing the URL, including downstream HTTP caches.

The key includes scope, identity for personal data, operation name, query,
variables, extensions, method class and TTL. Validation precedes lookup.
Mutations, errors, introspection, finite execution budgets and bodies over
1 MiB bypass storage. `DocumentCache.Memory` can wrap this executor.
After a write, call `graphql.invalidate_response(schema,request,scope,hints,identity)`
inside the same `Documents` and `ResponseStore` layers (including for hash-only reads)
for each matching read, or advance the scope version to invalidate a group
and isolate in-flight writes. A store deletion cannot recall a browser's
cached response. See [the policy tests](../graphql/response_cache_tests.blood).

## Automatic persisted queries

Send `extensions.persistedQuery` with `version: 1` and `sha256Hash` equal to the lowercase SHA-256 hex digest of the exact UTF-8 query text. Omit `query` on lookup. A miss returns HTTP 200 with `PERSISTED_QUERY_NOT_FOUND`. Retry with the same extension and the full query. A mismatch returns 400. A configured server without the APQ layer returns `PERSISTED_QUERY_NOT_SUPPORTED`.

The store holds only query text. Every hit verifies the digest and runs the current policy, schema, variable coercion and GET restrictions. APQ allows new registrations. Query text can contain sensitive literals. Protect the store and use variables for private values.

- `graphql.PersistedQueries.Memory(capacity)` evicts the oldest registration first. Zero disables storage. Each document is limited to 64 KiB.
- `graphql_redis.options(url, "blog", 300)?` builds a namespaced store with a 300-second expiry. Provide `graphql_redis.PersistedQueries.Redis(store)` in place of memory. Each layer lazily opens one synchronous connection, serializes commands and closes it on exit. If a reused socket breaks, the adapter retries only the Redis command once on a fresh connection. A failed read acts as a miss; a failed write leaves the completed GraphQL response intact.

### Persisted operation allowlist

For a closed set of operations, install `PersistedQueries.Allowlist` **instead of**
`PersistedQueries.Automatic`. Pass exact query strings from a trusted build:

```blood
let documents: Vec<str> = [r"query Post($id:ID!){post(id:$id){title}}"]
provide { Blog.Live, Blog.Runner, graphql.Production, graphql.TypedServer,
          graphql.PersistedQueries.Allowlist(documents), graphql.DocumentCache.Memory(128) } {
    // Run the application's HTTP exchange here.
}
```

Installation checks syntax, the 64 KiB envelope, structural nesting and the
single-operation requirement. Request policy supplies all three validation
limits after lookup. Validate the manifest against your deployment schema
and intended policies in CI. Clients must supply the same
version-1 extension as APQ. An absent or unknown ID returns 403, a malformed
extension or mismatched document returns 400. A matching document may accompany
the ID. Clients cannot add registrations. Authorization and variable validation
still run per request. This protects configured HTTP handlers; direct execution
and separate realtime transports require their own admission policy.

## Diagnostics

`graphql.Metrics.Prometheus` exposes `graphql.Metrics.render()` for a host-protected scrape endpoint. It counts decoded operations, responses with status ≥400 and total elapsed seconds. `graphql_console.Logging.Console` writes status and duration to stderr. `graphql_otel.Tracing.OpenTelemetry(move tracer, queue)` ends a server span and submits sampled spans to the caller's bounded `otel.SharedBatchProcessor`. Drain and export it in the host. The example flushes on graceful shutdown; a long-running service should export regularly.

The counters and span error flag use response status. HTTP 200 with partial data or an APQ miss does not count as a rejected request. No plugin records query text, variables, headers or field values.

## Execution diagnostics

`Production` and `Development` include `Diagnostics.Disabled`. Direct `Blog.execute`, `Execution.run`, the lower-level `Handler.Live` and subscription streams do not collect diagnostics. Install exporters in the same `provide` as the configured handler:

```blood
let spans = otel.SharedBatchProcessor.new(otel.Resource.with_service_name("blog"))
defer spans.release()
let reports = graphql_studio.Queue.new(256)
defer reports.close()
let tracer = otel.Tracer.new(otel.TracerConfig {})?
provide { Blog.Live, Blog.Runner, graphql.Production, graphql.TypedServer,
          graphql_otel.Diagnostics.OpenTelemetry(move tracer, spans, 100),
          graphql_studio.Diagnostics.Studio(reports, 10),
          graphql_console.Diagnostics.Console(1000) } {
    provide { graphql.AppExchange } {
        let (server,handle) = http.BoundServer.bind(http.ServerConfig {port:4000})?
        defer handle.release()
        server.run()?
    }
}
```

The final argument is an interval: `1` collects every operation, `100` collects the first and then every hundredth, `0` skips that exporter. The handler assigns tickets starting at zero. Keep it installed across requests; recreating it per request resets sampling. If any exporter samples, the handler records one `OperationTrace` and shares it. The console formats synchronously. The other layers enqueue work. **Run a drainer** for each queue; the snippet above shows wiring only.

### Background delivery

The [complete example](../examples/diagnostics/main.blood) shows all three workers. `blood run diagnostics.main > reports.bin` writes the console tree to stderr and length-prefixed, gzipped Studio reports to stdout. Its HTTP stub captures all requests locally. CI reads the bytes with `@apollo/usage-reporting-protobuf` 4.1.2.

1. Provide `std.tasks.PoolTasks` and a dedicated `http.Client`. Use a trusted single-hop client. `graphql_studio.with_worker(reports, config, body)` and `graphql_otel.with_worker(spans, otlp, body)` run the HTTP exporters around `body`. Supply the graph ref, executable schema ID and API key through trusted `graphql_studio.Config`. Obtain the key from the host's secret store. Set `client_name` and `client_version` only for a known client. Use the SDK's `otel.OtlpHttpConfig` for collector endpoint, timeouts and retries. Blood's native TLS is pre-alpha and unaudited.
2. For high sampling rates, move span construction and formatting off the request thread too. Create `let buffer = graphql.TraceQueue.new(256)` and `defer buffer.close()`. Provide `graphql.Diagnostics.Disabled` and the exporters **outside** `graphql.with_diagnostics(buffer, body)`. Inside `body`, install the server with `graphql.Production` and `graphql.Diagnostics.Buffered(buffer, 1)`. The buffer interval gates all its downstream exporters. They apply their intervals to the original tickets, so choose multiples of the buffer interval. A worker can wait 1 ms to combine a burst. When `fork` executes inline the queue drains on scope exit.
3. Exit the buffer scope before closing either HTTP worker. Each scope joins its worker even on failure. Full queues drop new work. Monitor `buffer.dropped()`, `spans.stats()` and `reports.stats()` (`sent`, `failed`, `dropped` count traces). The SDK can drop individual spans. Studio sends batches of up to 32, waits up to 100 ms to fill a batch and uses a five-second request timeout. Shutdown stops starting new Studio requests after five seconds; an in-flight request can still finish. Failed reports are counted and discarded. Export failures never rerun a resolver or change the GraphQL reply.

Studio sends traces only. If GraphOS replies with `tracesIgnored: true`, those traces count as failed. There is no fallback to aggregated statistics. The OpenTelemetry exporter starts a new server trace per sampled operation; it does not extract incoming `traceparent` headers.

### Reading a trace

- `parse`, `validation`, `execution` and `serialization` are optional intervals in nanoseconds relative to the start. Fixed plan hits skip parse and validation; variable hits include binding time in validation. `cache_hit` tracks document reuse and `response_cache_hit` tracks response reuse independently. Response hits retain the selected coordinates and omit resolver timings. The manual executor completes JSON inside execution and times the final response envelope separately. Total duration also includes document lookup, policy and response formatting.
- `trace.cost()` totals observed parent positions, keyed decisions, unique misses and dispatches. OpenTelemetry exports these on the request span as well as the individual field spans. These are sampled execution counts. The host sets admission limits independently.
- Uniform abstract selections aggregate timings and counts at the declared interface or union. Selections that require concrete dispatch retain separate groups.
- Fields use schema names and parent indices. The typed runner times a selection across parents as one group. Gathering and completing the same loader selection contribute to one duration. `keys` counts keyed decisions, `unique_keys` counts new misses, and `batches` counts actual DataLoader source calls on the dispatching selection. Siblings can share that call. Local values and failed decisions contribute no keys. Scalar projections fused into an object are included in its timing. Planned selections with zero parents have no separate span. Manual fields aggregate inclusive time over recursive visits. Avoid adding child durations to parent durations.
- Outcomes distinguish rejected requests, parse and validation failures, field errors (including HTTP 200), limits and disconnects. Requests rejected outside the configured handler never reach these hooks. Custom `Execution` wrappers keep their authorization path; only built-in execution and document caching supply internal measurements.
- No operation names, aliases, variables, arguments, keys, result data, credentials or error text are collected. Schema names **are** exported. Studio uses anonymous signatures from sorted, selected schema fields, concrete field references and a trace node per timed group. Arguments are omitted and directives affect the selected shape. This can group operations differently from Apollo Server. Counts cover sampled operations only. Policy rejections before parsing are excluded. Local protobuf verification does not establish acceptance by a hosted graph.

For a custom exporter, implement a wrapper of the shareable `graphql.Diagnostics` service. `sample(ticket)` should combine a pure local decision with `graphql.Diagnostics.sample(ticket)`. In `record(trace)`, apply the same local decision to `trace.ticket`, then forward `graphql.Diagnostics.record(trace)` once. Keep the callback infallible. The [console implementation](../plugins/console/logging.blood) is a small example.

## Install optional packages

For an external project using all four adapters, the following manifest builds the [configured example](../examples/configured/main.blood). Remove unused adapters and their grants. Core users can keep the [smaller manifest](guide.md#request-scoped-http). Run `blood pkg lock` and commit the lockfile.

```blood
Package {
    name: "configured"
    entry: "configured.main"
    deps: [
        Dep { name: "dataloader", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main", path: "dataloader" } }
        Dep { name: "graphql", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main", path: "graphql" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "graphql_console", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main", path: "plugins/console" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio] }
        Dep { name: "graphql_redis", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main", path: "plugins/redis" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "graphql_otel", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main", path: "plugins/otel" }, caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "graphql_studio", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main", path: "plugins/studio" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "otel", source: .Blood, caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }
    ]
    grants: [
        Grant { via: ["http", "schedule"], caps: [.Clock] }
        Grant { via: ["http", "tls"], caps: [.Fs] }
        Grant { via: ["http", "tls.io"], caps: [.Fs, .Net] }
        Grant { via: ["graphql_redis", "redis"], caps: [.Clock, .Fs, .Net, .Random] }
    ]
}
```

From this repository, exercise the listener over real sockets. The second run starts a disposable local `redis-server` and verifies a hash lookup after restarting the GraphQL process.

```sh
blood build configured.main --release -o .blood/configured
python3 -B scripts/configured.py .blood/configured
python3 -B scripts/configured.py .blood/configured --redis
```
