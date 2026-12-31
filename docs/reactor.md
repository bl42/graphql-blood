# Concurrency in native Blood

The library targets Blood 0.0.25. All server code uses
Blood services, layers, tasks and networking. Tokio only runs the two
Rust competitors in [the benchmarks](../benchmarks/concurrency.md).
Keep these experiments on loopback. Applications call `Blog.execute(request)` directly or mount GraphQL on an
[application-owned Blood server](../README.md#one-http-server).

For latency-sensitive applications, compare `--release` and
`--release --lto full` on your workload. [Paired tests](../benchmarks/concurrency.md#ordinary-execution)
found timing changes even in builds that omit the reactor.

## Choose the execution path

| Need | Entry point | What happens during a wait |
|---|---|---|
| A blocking library | `http.WorkerPool` and `graphql.Worker.Dispatch` | A worker stays occupied. Set worker count and admission separately from `http.ServerConfig.max_conns`. |
| Overlapping typed HTTP requests | `@derive(graphql.ReactorApi)` and `graphql.ReactorHandler.Typed` | A pending field yields to other requests. The listener retains private typed state for each operation. |
| Authenticated typed requests and asynchronous DataLoader | `graphql.Reactor` with `Blog.Turns` | Reinstall the request's layers on each turn. Independent loader sources share the pending limit. |
| Overlapping typed reads in one operation | `@derive(graphql.Api)` with `Async<T,u64>` | The provider selects a ticket; `finish_<field>` can still block the caller. |
| Release the listener to work on other requests | `graphql.Polled` with `PollResolver` | A manual-schema operation parks at one resolver boundary. Other requests can progress on the same thread. |
| Group ordinary service reads across parents | [Isolated reader frontend](../design/loader-lowering/README.md) | Generated typed code groups the selected keys. Each dispatch remains a synchronous service call. |

Arbitrary typed functions cannot suspend their
native stacks. A blocking loader, CPU-intensive callback or synchronous
name lookup can still stall a reactor. Keep this work off its thread.

## Stream readiness

`Blog.Turns` can park during the initial prefix, a later window or a
subscription event. `ReactorHandler.Typed` attaches the listener wake
handle and drains producer notifications automatically. `Stream.pair`
signals only its waiting operation. Raw `Stream.sink()` producers use a
5 ms fallback on the configured HTTP listener. If the handler installs
`Blog.Turns(pool)` inside an authenticated request, add
`graphql.ReactorHandler.Streams(move pool.readiness())` after your handler.
It connects the pool to the listener and forwards other waits and backend
notifications. The [scoped fixture](../scripts/scoped-driver.txt) opens
a viewer-specific stream and a second request releases its publisher.

The ordinary HTTP reactor sends one JSON response. For multipart, SSE
and WebSocket delivery use [resumable delivery](realtime.md#resumable-delivery).
The realtime exchange checks readiness on its transport ticks and pulls.
An empty stream holds no worker. A low-level consumer of `Turns.drive`
must accept each `Progress.Patch {frame,response}` before resuming the frame,
and call `Turns.abandon(id)` on cancellation. Complete or abandon all IDs
before closing their pool.

## Typed DataLoader on the reactor

Keep the field synchronous. Give its source a nonblocking provider and a
cancellation operation. Only the annotated fields appear in the schema.

```blood
@derive(graphql.ReactorApi)
priv service Blog {
    @graphql.query
    fn posts() -> Vec<Post>
    @graphql.field
    fn title(parent: Post) -> dataloader.Load<str>
    fn titles(keys: Vec<str>) -> Vec<dataloader.Row<str,graphql.FieldError>>
    fn poll_titles(job: graphql.BatchRequest, keys: Vec<str>) -> Option<Vec<dataloader.Row<str,graphql.FieldError>>>
    fn cancel_titles(id: u64)
}
```

`title` can return `.Key(parent.id.clone())` or `.Ready(value)`. Direct
`Blog.execute(request)` calls `titles` for misses. `Blog.Turns` uses `poll_titles` when present. Sources without the pair
keep their synchronous dispatch. The generated adapter collects unique
missing keys once per batch and lends the same vector to each poll.
Start I/O only when `job.first` is true. Return
`.None` while waiting, then `.Some(rows)` in any order. The adapter resolves
the request cache and maps each result or error to its response positions.
`cancel_titles` releases the outstanding backend handle on abandonment.

For providers that manage the cache directly, the original
`poll_titles(job: graphql.BatchRequest, mut cache: dataloader.Cache<str,graphql.FieldError>) -> bool`
form remains available. For an explicit `@dataloader.using`
source with `dataloader.Batch<K,T,E,L>`, the second parameter of `poll_`
is the same mutable batch as in its synchronous source. The application
still controls key identity, result mapping and cache policy.

For a dependent lookup, declare both sources on the field. For example,
these methods from the [reactor tests](../graphql/reactor_loader_tests.blood)
belong inside a service derived with `graphql.ReactorApi`:

```blood
@graphql.field
@dataloader.using(source:"writers",next:"teams")
fn team(parent: LaneItem) -> str
fn next_team(row: LaneItem) -> str
```

`team` returns the writer key. `next_team` receives a successful writer
row and returns the team key. The executor gathers keys across parents at
each stage and associates failures with their response paths. A separate
task per parent would leave batch boundaries up to task scheduling.
For independent reads in a blocking worker, see the
[standalone DataLoader example](../dataloader/README.md#independent-reads-with-blood-tasks).

* Submit once when `job.first` is true. Use `job.id` to own the exchange
  until completion. Return `false` while pending. The next call has the
  same ID; do not resubmit. Never block the listener.
* On success or failure, settle the batch, release the exchange and
  return `true`. An immediate result can do this on the first call.
  If GraphQL abandons pending work it calls `cancel_titles(id)` once.
  Implement cancellation even if the provider usually finishes immediately.
* `Settings.max_pending` limits simultaneous batches and pending handles
  per operation. Zero and one serialize dispatch. An active source owns
  its submitted key set. New keys for that source wait until it settles.
  A ready gathered sibling can start its dependent batch while a different
  source is pending. The response retains selection order. Each mutation
  root starts with fresh caches after the previous root's work is closed.
* Key resolvers are evaluated during collection. Enforce authorization
  before returning a key. Use stable request-local policy decisions;
  do not rely on the timing of another source's I/O to grant access.

## Configured listener

The [inbox application](../examples/inbox/README.md) authenticates a bearer
token and scopes both PostgreSQL reads to its mailbox. The [test fixture](../scripts/scoped-driver.txt)
also exercises CORS, diagnostics and custom loaders.
Allocate one `graphql.parked<Blog.Suspended>()` per listener,
defer `graphql.close_parked(move pool)`, and implement
`graphql.ReactorHandler`:

```blood
priv layer Scoped(pool: graphql.Parked<Blog.Suspended>): graphql.ReactorHandler
    needs { Identity, graphql.Documents, graphql.Errors, graphql.Cancellation } {
    fn authenticate(req: http.Request) -> std.json.Value fails { graphql.ValidationError } {
        Identity.verify(req)?
    }
    fn run(identity: std.json.Value, schema: graphql.Schema, mut turn: graphql.ReactorTurn) -> graphql.Progress {
        provide { graphql.Context.Fixed(identity), graphql.Settings.Production, Blog.Live, Blog.Turns(pool) } {
            graphql.proceed(schema,mut turn)
        }
    }
}
```

Install your identity verifier, `graphql.ReactorDefaults` and `Scoped(pool)`
around `server.run()` as shown below, substituting `Scoped(pool)` for `Public(pool)`. Replace the
example's test header with real authentication. `authenticate` runs once
after HTTP decoding. A rejection carries a public `ValidationError.response`.
`run` must call `proceed` once per entry, including cleanup. Reinstall
the identity and its dependent layers together. Keep backend resources
outside this block: a new layer instance is constructed on each entry.

With [HTTP batching](guide.md#http-operation-batching), `authenticate`
still runs once per HTTP request. Each operation starts a fresh turn with
its own policy check and provider ID. Suspending a read parks the remaining
entries with it; a disconnect discards those entries and cancels the active
operation under the original identity.

For [code-first scalars](guide.md#code-first-scalars), use
`Blog.schema()?.for_reactor()?` inside the same `ReactorHandler` scope as
the listener. `ReactorHandler.Typed` supplies the generated bindings.
For a custom handler, add this method to `Scoped`:

```blood
fn bind_scalars(mut schema: graphql.Schema) { Blog.bind_scalars(mut schema) }
```

The startup check verifies the scalar names and their order. The listener
retains the validated schema and reattaches the functions once per turn.
Use `for_reactor()` on reactor mounts even without codecs. The [scoped test](../scripts/scoped.py)
checks valid and invalid dates across requests and cached documents.

For a [runnable public endpoint](../examples/configured/main.blood), use
`blood run configured.main -- 4001 0 reactor`. It uses in-memory stores.
The optional layers go around the listener, in this order:

```blood
provide { graphql.ReactorDefaults, graphql.PersistedQueries.Memory(128),
          graphql.PersistedQueries.Automatic, graphql.DocumentCache.Reactor(128),
          graphql.Cors.Reactor(["https://example.org"],true), Public(pool) } {
    let schema = Blog.schema()?.for_reactor()?
    let cfg = http.ServerConfig {port:4001,max_conns:128}
    let (server,handle) = http.BoundServer.bind(cfg.clone())?
    defer handle.release()
    provide { Site.Live, Site.Http.App, http.Exchange.FromApp,
              http.SseHub.None, http.Ticker.None, http.WorkerLane.None, http.PipeLane.None,
              graphql.ReactorLoop,
              graphql.Reactor(move schema,handle,cfg,"/graphql") } {
        server.run()?
    }
}
```

`Site` here is an ordinary `@derive(http.Api)` service for routes such as
`/health` and `/posts/{id}`. `http.Exchange.FromApp` adapts the site to the
native exchange interface. You can also install your own `http.Exchange`.
The reactor registers GET, POST and OPTIONS at the selected path. Blood
reports conflicting registrations at startup. Existing routes keep their
IDs, including sparse IDs from hand-written routers. When GraphQL is the
only route, `graphql.EmptyExchange` supplies the empty app, adapter and
four `None` layers. Pass the same configuration to the server and reactor.

Install `DocumentCache.Reactor` last among document layers. Its bounded
cache separates listeners, operations, HTTP method restrictions, discovery
and all [validation limits](plugins.md#validation-limits). Every request still runs authentication,
document preparation and validation policy. Variable values are coerced
anew on hits. `Cors.Reactor` handles preflight before authentication and
applies the allowlist to successful and rejected GraphQL requests. The
example origin is for testing; use an explicit application allowlist.

The listener runs document preparation, validation policy and planning
once, retains sampling and execution budgets across suspensions, and
registers persisted documents on completion. `Errors`, `Diagnostics`,
`ResponsePolicy` and `Lifecycle` can be installed explicitly. The typed
turns provide execution. Exchange hooks such as `check_head` and `on_send`
cover the whole site. `http.App` middleware and synchronous `Handler` and
`Execution` wrappers only run on the routes they handle. Apply GraphQL
authorization inside `ReactorHandler`. `http.BoundServer.from_listener` takes
ownership of a pre-bound socket. Release every handle share. Use
`handle.shutdown()` for native server shutdown. When `Lifecycle.stopping()`
requests a drain, new GraphQL work is refused, accepted
work gets up to `drain_ms` to complete, then outstanding work is cancelled.
Parked work and the final HTTP socket drain share that deadline. When
the combined deadline expires during socket drain, the host may handle
`std.sys.IoError {kind:.TimedOut,path} if graphql.drain_expired(path)` as
normal shutdown, as in [configured.main](../examples/configured/main.blood).
Propagate other failures. A blocking
callback or application cleanup can still delay process exit.

### Native HTTPS

Behind a trusted reverse proxy use `server.run()` on a private address.
For native HTTPS, configure `tls.TlsServer` in the application and call
`server.run_tls(move secure)` in the same provider scope. The default bind
address is IPv4 loopback. There is no plaintext fallback.
Blood 0.0.25's TLS and cryptography are unaudited; keep native TLS out of
production.

Starting with the [direct HTTP dependencies](guide.md#request-scoped-http),
add `Dep { name: "tls", source: .Blood, caps: [.Fs] }` and remove the
`Grant` via `["http", "tls"]`. Keep the separate `tls.io` grant. Run
`blood pkg lock`. Serving HTTPS additionally needs `std.sys.Random`.
Reading a key from disk needs `std.sys.Fs` only during setup.

```blood
priv fn localhost(cert_path: str, key_path: str) -> tls.TlsServer
    needs { std.sys.Fs } fails { std.sys.IoError, tls.ServerConfigError } {
    let cert = std.sys.Fs.read(cert_path)?
    let key = std.sys.Fs.read(key_path)?
    defer { std.crypto.Wipe.wipe_in_place(mut key) }
    let identity = tls.ServerIdentity.from_pem(cert.view_of(),key.view_of(),["localhost"])?
    tls.TlsServer.from_config(tls.ServerConfig {identities:[identity],fallback:.Some(0),alpn:["http/1.1"]})?
}
```

```blood
// Inside the exchange scope above, in place of server.run():
let secure = localhost("cert.pem","key.pem") catch { e => { server.close(); fail e } }
server.run_tls(move secure)?
```

Use a certificate valid for the name the client verifies. The example
offers one identity, including for clients without SNI. Set `drain_ms`
and `handshake_timeout_ms` on `http.ServerConfig`. Blood owns all handshakes,
transport timeouts, connections and writes. This endpoint supports HTTP/1.1
over TLS 1.3. Blood 0.0.25 rejects detached TLS upgrades with 501.

Both transports use the same `WorkerLane` queue and `PipeLane.step` hook
after disconnect handling. For blocking REST work, install
`http.WorkerLane.FromPool(pool)` in place of `http.WorkerLane.None` before
`graphql.Reactor`. The [mixed-route example](../scripts/scoped-driver.txt)
serves `/report` on a Blood worker while a GraphQL query is suspended.
Keep that pool open until the server returns: closing a native worker lane
closes outstanding offloaded requests. Its response-size limit also applies
to GraphQL. Keep inline handlers short, since blocking the event loop delays
every request on the listener.
A `std.sys.Poll` layer adds
backend interests to the server's wait and consumes their public timer
tokens before HTTP dispatch. This relies on Blood 0.0.25 using ordinary
`Poll.wait` for the listener; recheck token use when upgrading Blood.
An outbound HTTP client can still probe its private poller without blocking.
Certificate processing, SCRAM and synchronous callbacks can occupy the
reactor thread.

### Waking a configured operation

The configured listener sleeps until HTTP traffic, upstream readiness, a provider
signal or the earliest deadline. Use `job.operation` for the listener-local
request ID and `job.id` for one batch. An operation can have several active
batches. The listener combines their notifications into one turn, removes
disconnected requests first and checks execution limits before resuming.
An indexed timer heap tracks deadlines by connection slot. A completed
or cancelled operation releases its timer before the slot can be reused.

For [PostgreSQL and HTTP](../examples/backend/batches.blood), add these
methods to the listener's `ReactorHandler` layer:

```blood
fn waiting(operation: u64, mut wait: graphql.ReactorWait) {
    reads.with(|mut state: Reads| {
        state.db.waiting(operation,mut wait)
        state.http_reads.waiting(operation,mut wait)
    })
}
fn notifications(mut ready: graphql.ReactorReady) {
    reads.with(|mut state: Reads| { state.db.notifications(mut ready) })
}
fn tick() { reads.with(|mut state: Reads| { state.db.tick() }) }
```

* `waiting` runs after each suspension. Describe **all** the operation's
  pending sources. `wait.watch(fd, std.sys.Interest.of(.Writable))` covers
  connect and blocked writes. Use `.Readable` for incoming data. Lend only
  dedicated upstream sockets owned by this operation. Keep each descriptor
  open until the next turn or cancellation. Use `wait.at(0)` for buffered
  work and `wait.at(ns)` for an absolute `std.perf.now_ns()` deadline.
* An empty `waiting` implementation parks until an explicit notification,
  budget expiry or disconnect. `notifications` runs before each wait.
  Call `ready.resume(operation)` for published results or released capacity.
  Stale IDs are ignored. `ready.maintenance` accepts the same interests
  for one wait to advance cleanup in `tick()` after the client leaves.
* An omitted `waiting` method selects the existing 1 ms fallback. Use
  `wait.fallback()` explicitly for an unsignalled source in a mixed
  application. Only these operations are checked on every turn. The
  previous `sockets` visitor and serial `blocked` check remain available
  on this path. A failed upstream watch also gets a bounded retry.
  `graphql.Polled` uses the host’s ticker for manual tickets.

Background providers can implement `ReactorHandler.attach(wake: http.OffloadWake)`.
The listener lends the handle once on startup. Store `wake.share()` per
listener, publish the result and its operation ID before calling `signal()`, and release each
owned share, including queued jobs discarded on shutdown. Signal and
release outside tracked mutexes. Signals can coalesce: the provider must
retain completed results until consumed or cancelled. See the [pooled
database example](../benchmarks/postgres/reactor.blood).

`Lifecycle.Default` places no cap on idle sleep. A custom lifecycle can
register a shutdown descriptor once in `signals(visit)` and return `.None`
from `wait_ms()` (see [inbox](../examples/inbox/main.blood)). For a timed
stop, return the remaining milliseconds. A lifecycle implementing only
`start`, `stopping` and `stop` gets a 50 ms check interval. When wrapping
another lifecycle with `..`, specify `wait_ms` explicitly if the wrapper
can stop independently.

## Typed HTTP reactor

Use the reactor when a field starts work and returns a handle immediately.
The server owns the scheduling loop. For example, `Directory.start` can
enqueue an author read and return an opaque ID. `Directory.ready` checks
the completion queue without waiting, and `Directory.take` consumes the
result. The service and layer look like this:

```blood
@derive(graphql.ReactorApi)
priv service Blog {
    @graphql.query
    fn posts() -> Vec<Post>
    @graphql.field
    fn author(parent: Post) -> graphql.Async<Author,u64>
    fn ready_author(id: u64) -> bool
    fn finish_author(id: u64) -> Author fails { graphql.FieldError }
    fn cancel_author(id: u64)
}

priv layer Blog.Live: Blog needs { Posts, Directory } {
    fn posts() -> Vec<Post> { Posts.list() }
    fn author(parent: Post) -> graphql.Async<Author,u64> {
        .Pending(Directory.start(parent.author_id))
    }
    fn ready_author(id: u64) -> bool { Directory.ready(id) }
    fn finish_author(id: u64) -> Author fails { graphql.FieldError } {
        Directory.take(id)?
    }
    fn cancel_author(id: u64) { Directory.cancel(id) }
}
```

Install `Blog.Live`, `Blog.Turns(pool)`, `graphql.Settings.Fixed(settings)` and
`graphql.ReactorHandler.Typed` with `graphql.ReactorDefaults` for fixed dependencies.
Clients see `Post.author: Author!`. Only annotated operations appear in
the schema. The [complete external consumer](../scripts/reactor-driver.txt)
mixes synchronous fields, typed handles, built-in and custom loaders and mutations.

* Return `.Ready(value)` or `.Failed(error)` for immediate outcomes.
  On `.Pending(handle)`, the listener checks `ready_<field>` and parks
  the operation if necessary. The check may run repeatedly. It must return
  promptly and leave the result available for `finish_<field>`. Use
  distinct handles for concurrent work. `S` can be a private owned struct.
* The runner gathers independent sibling and list reads before completing
  them in response order. A suspended field retains its cursor, typed
  parents, caches and budgets. The runner resumes without repeating
  the start or charging another resolver call. Each root mutation finishes
  its descendants before starting the next write.
* Supply `cancel_<field>` whenever a handle owns external work. The HTTP
  runner invokes it for pending handles left behind by disconnect,
  deadline, budget failure or null propagation. A completed handle belongs
  to `finish_<field>`, including when that method returns an error.
  Cleanup must be nonblocking. A process kill can interrupt cleanup.
* `Blog.execute(request)` and `Blog.Runner` keep the direct path. They can
  call `finish_<field>` immediately, so that method must also be able to
  wait for completion in direct use. Arrange scope cleanup for abandoned
  direct reads. `ready_index` is a separate `Api` feature.
* For multiple native shards, set `reuseport:true` on each task’s
  `http.ServerConfig`. Give each shard independent provider state. See
  the [typed and manual benchmark](../benchmarks/native/main.blood).
* Use `Settings.budget` to limit resolver calls, list items, loader keys,
  response bytes and execution time. Bound provider queues separately.
  The fixed handler uses fallback polling while work is pending. Install
  a [custom handler](#waking-a-configured-operation) for targeted wakeups
  and [per-request identities](#configured-listener).

## Typed readiness

```blood
@derive(graphql.Api)
priv service Dashboard {
    @graphql.query
    fn read(id: i32) -> graphql.Async<Option<i32>,u64>
    fn finish_read(ticket: u64) -> Option<i32> fails { graphql.FieldError }
    fn ready_index(tickets: Vec<u64>) -> u64
}
```

The hidden `ready_index` method opts the service into selection. Use
`u64` handles across its async fields. Start the work before returning
`.Pending(ticket)`. Return the **zero-based index in the current vector**,
which may change after any completion. A provider can wait on timers or
descriptors with `std.sync.wait_any` as in the [tests](../graphql/async_tests.blood).
Bound that wait by the request deadline and handle provider cleanup on
scope exit: abandoned tickets may never receive a finish call. An invalid
index aborts execution. Immediate values and failures bypass selection.

`Settings.max_pending` limits admitted work across fields. At capacity
and during final completion the runner can finish a later ticket first,
save its typed result and apply errors and null propagation in response
order. Serial execution and isolated reads can call `finish` directly.
The selector receives a fresh snapshot each time. A large unbounded
window can take quadratic work to drain. Prefer a bounded window.
Services without the selector keep their existing generated path.

## Manual resumable requests and HTTP

`graphql.suspendable(move schema,request)` yields `Turn.Resolve {call,state}`
or `Turn.Done(response)`. The linear continuation must be consumed exactly
once with `state.resume(move result)` or `state.abandon()`. Only ordinary
manual query and mutation schemas are accepted. The [reference driver](../scripts/validation-driver.txt)
checks completed responses against direct execution. The scheduler can
visit list fields across parents before descendants; avoid side effects
in query fields. Top-level mutations retain their subtree barrier.

For HTTP, convert the schema with `let stored = schema.for_http()?` and
install `graphql.Polled(move stored,cfg.max_conns,"/graphql")` with
`graphql.PollResolver`, your `http.App`, `http.SseHub.None` and
`http.PipeLane.None`. Supply `tick_ms:.Some(1)` in `http.ServerConfig`.
This exchange reserves the worker lane for GraphQL. Other routes run inline.
It accepts JSON POSTs and retains a separate frame
per pending operation. Use `begin(id,req)` to establish request-local
settings and identity; bind tickets to that ID. Never share private rows
across operations. `resolve` returns an immediate result, failure or
ticket. `poll` returns `.None` while waiting. `release` ends the provider
scope after success, validation failure, timeout or disconnect. `tick`
can advance cancellation after the client has left. A process exit can
interrupt cleanup. The integration example limits itself to one HTTP and
one database slot and rejects conflicting reads as busy.

The transport scans pending tickets on a 1 ms ticker. The scan costs
linear time and scheduling can delay the next tick. It does not provide
a per-descriptor wakeup or a hard 1 ms latency guarantee. For multiple
cores the [fixture](../benchmarks/native/main.blood) uses scoped tasks,
`http.ServerConfig {port,reuseport:true}` and one private lane per
listener. Give each shard independent provider state. Configured plugins, subscriptions, incremental
delivery, uploads and GET requests use existing transports.

## Backend adapters

See [the complete integration fixture](../examples/backend/serve.blood).
Both adapters own linear resources. Keep polling until success or failure;
close exactly once, including on cancellation. Repeated terminal polls fail.

* `graphql.Outbound.submit` accepts a prepared request with pre-resolved
  addresses, an `InFlight` budget and a response byte limit. Each exchange
  owns an `http.ClientReactorCore`. `poll` uses a zero-timeout turn and
  returns a bounded UTF-8 body on a 2xx response. `close` releases handles
  and shuts down the core. Restrict destinations in the calling layer.
  The example enables plain HTTP and private IPs solely for local testing.
* `graphql_pg.PollRead.local` accepts explicit `127.0.0.1`, TLS disabled,
  SCRAM authentication and one parameterized extended query returning
  rows. It uses the stock `pg` client authentication and wire codecs.
  Each poll runs up to 64 nonblocking steps, yielding on a blocked socket
  or after a step crosses 250 µs. A single step (such as SCRAM) can take
  longer. The exchange allows 8 MiB of incoming
  wire bytes and 65,536 rows. `PollRead.local` opens a fresh connection;
  [ReadBatches](backend.md#typed-dataloader-providers) optionally reuses
  authenticated sessions and supports [verified TLS](backend.md#verified-postgresql-tls)
  for both reads and cancellation. SCRAM computation runs on the caller. There
  are no retries or transaction management. Restrict the database role to reads and set a server-side
  statement timeout. The API accepts SQL and does not enforce read-only
  statements. For abandonment, call `cancel()`, continue polling for the
  best-effort CancelRequest (25 ms local, 250 ms with TLS), then close. Closing a socket
  by itself can leave a query running.

Run the live test with PostgreSQL tools on `PATH`:

```sh
blood build backend.main --release -o /tmp/backend
python3 -B scripts/backend.py /tmp/backend
```

The harness creates a private database, observes running queries in
`pg_stat_activity`, checks cancellation, holds an HTTP response open
while PostgreSQL completes, and counts releases across successful,
invalid, disconnected and expired requests.

## Correctness checks

| Behavior | Evidence |
|---|---|
| Interleave typed operations with owned handles, retain call budgets across retries and cancel remaining handles after a fatal sibling error | [Typed reactor tests](../graphql/reactor_tests.blood) |
| Unlock a suspended request from another operation on the same thread, preserve loader isolation, cancel on disconnect or deadline and serialize mutation subtrees | [External HTTP consumer](../scripts/reactor.py), run with `bash scripts/consumer.sh` |
| Admit the next alias when a later ticket finishes, retain the original error path, drain an unbounded window, reject an invalid index | [RaceReads tests](../graphql/async_tests.blood) |
| Finish a split response while another peer stalls, reject oversized bodies, stop on disconnect | [Outbound tests](../graphql/outbound_tests.blood) |
| Resume in reverse order, respect mutation barriers, validation, cancellation and budgets, preserve scalar coercion and indexed runtime-type failures | [Continuation tests](../graphql/resumable_tests.blood) |
| Match direct, cached, compiled and resumed responses, including covariant nested fields without `__typename` | [Reference driver](../scripts/validation-driver.txt) and [pinned cases](../scripts/validation.mjs) |
| Parameterized results, SQL NULLs, failed and repeated terminal polls, live cancellation and exact release counts | [Database fixture](../examples/backend/poll.blood) and [loopback harness](../scripts/backend.py) |
| Reject unsupported resolver bodies and mismatched domain errors | [Compiler fixtures](../design/loader-lowering/lower_tests.blood) |
| Deduplicate both stages with aliases, preserve per-key failures, authorize once, stop between stages, reset both caches across writes and operations | [Generated application tests](../design/loader-lowering/app.blood) with both providers |
| Verify per-request backend calls, HTTP results, listener counts and persistent connections | [Saturation collector](../benchmarks/saturation.py) and [client](../benchmarks/client.go) |
