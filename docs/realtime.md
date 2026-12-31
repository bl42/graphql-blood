# Realtime transport

Install `graphql.Realtime.Exchange(pool,"/graphql")` over an `http.App` that already serves GraphQL. It handles `graphql-transport-ws` upgrades and streaming responses on the selected path and delegates ordinary HTTP to the app. The application runs `pool.run()` in a scoped task and installs `WatchSockets`, `RealtimeLoop` and the exchange around `server.run()`, in that order. Close the pool and join its task before releasing it. For secure WebSockets terminate TLS at a trusted proxy: Blood 0.0.25 cannot detach an encrypted connection. Ordinary HTTP mounts allocate no streaming workers. The [example](../examples/realtime/main.blood) uses a fixed test token and a stop mutation for the integration test. Replace both before serving users.

Provide `std.tasks.PoolTasks`, the configured HTTP layers and a shareable `graphql.Realtime` layer. `authenticate` checks the `connection_init` payload and returns application-owned session data or `.None` (4403). Keep this check fast: it runs on the reactor. Explicitly list allowed browser origins in `RealtimeConfig.origins`. Requests without Origin still require authentication. Blood's WebSocket handshake primitives are pre-alpha.

`run` binds request-specific services, `Delivery.Output(output)` and `Delivery.Watch(output,[.Query,.Subscription])` inside a worker. Select the operation with `request.operation_kind()?`. Keep `.Subscription` enabled for idle streams unless the producer guarantees closure. Add `.Mutation` to opt into cancelling later mutation fields. Provide `Blog.Runner` and call `graphql.run_direct(schema,request)` to respect that policy; the standalone `Blog.execute` always disables disconnect checks. Apply authorization and trusted settings in this layer. HTTP middleware does not automatically run on protocol messages.

`operation_kind()` and `is_subscription()` identify the route before policy selection. They check syntax, source bytes and structural nesting. Set `request.settings.validation` before execution or supply `Settings` on the first `resume_live` or `LivePlans.resume` call. [Validation limits](plugins.md#validation-limits) apply even when routing has already parsed the document.

`complete`, lost connections and shutdown cancel delivery and release sources, including idle ones. A blocking resolver must return before its worker can exit. Use client timeouts for backend work. A WebSocket output queue overflow ends the connection with 1013. The listener drains one operation's mailbox at a time, rotating active IDs after each write. Messages stay in order within each operation. Closing a subscription drops its mailbox, so reusing an ID cannot pick up later results from its old worker.

Defaults: 16 workers (one slot per worker operation, capped at `http.WorkerPool.max_workers()`), 256 connections, eight operations per WebSocket, 1 MiB per inbound message and per output queue, 3 seconds for initialization and a 60 second idle timeout. Control pings are sent halfway through the idle interval. Load beyond the worker limit gets `OVERLOADED`; zero workers disables worker admission.

## Resumable delivery

For a `graphql.ReactorApi` service with a query, field or subscription
returning `graphql.Stream<T>`, allocate `graphql.parked<Blog.Suspended>()`
once per listener. Pass it to the application's `Realtime` layer as `turns`,
along with `plans` from the same scope:

```blood
let plans = graphql.LivePlans.new(128)
defer plans.release()
let pool = graphql.LivePool.new(config,.Some(move turns.readiness()))
defer pool.release()
```

`LivePlans` lazily builds separate query and subscription schemas so only
queries see `@defer` and `@stream`. Use one instance per immutable schema
and scalar policy. A capacity of zero reuses schemas without retaining
documents. A positive capacity retains up to that many operations, including
query text and literals. `plans.stats()` reports hits, plan hits and misses.
The transport parses each resumable request once for routing. A hit can
reuse a fixed plan, rebind variables, or reevaluate a validated document
with dynamic directives. Validation limits and the operation name separate
entries. Each session still needs authentication and authorization.

These methods opt queries and subscriptions into demand-driven delivery:

```blood
fn resumable(kind: graphql.OperationKind) -> bool {
    kind == .Query || kind == .Subscription
}
fn resume(session: std.json.Value, mut turn: graphql.LiveTurn) {
    provide { Blog.Live(session), graphql.Cancellation.Disabled, Blog.Turns(turns) } {
        plans.resume(mut turn,graphql.Settings {mask_internal_errors:true,
            budget:graphql.Budget {max_list_items:10000,max_loader_keys:10000,
                max_response_bytes:1048576,timeout_ms:30000}})
    }
}
```

Reinstall the authenticated session and call `plans.resume` once on every
entry, including cancellation. The exchange handles disconnects. It
validates and opens the operation once, retains typed parents and pending
reads, and requests another patch or event only as the socket drains. Each
subscription event has fresh loaders and budgets. Its timeout includes
waiting for that event. Use a suitable idle deadline for sparse sources.
Queries keep one shared budget and loader cache through the final patch.
Keep every resolver nonblocking, including source construction and cleanup.
Use [polled loaders](reactor.md#typed-dataloader-on-the-reactor) for I/O.

These operations use the connection and per-socket limits without taking a
worker permit. Mutations and operation kinds left on workers use `run`.
Keep `turns` alive until the exchange has closed all clients, then call
`graphql.close_parked(move turns)`. The [example](../examples/realtime/main.blood)
defaults to resumable delivery. Pass `workers` after the port to put
subscriptions on workers while queries stay resumable. Pass `all-workers`
to run both kinds on workers.

### Scheduling and multiple listeners

With the listener's `turns.readiness()`, WebSockets use readable and writable
socket events. Worker output and `Stream.pair` publishers wake the listener.
Deadlines, initialization, pings and SSE heartbeats bound its wait. The
HTTP runtime still visits active pulls on reactor turns. Raw sinks and
providers without notifications use a 2 ms retry, as do explicit application
cancellation watches. The example sets a 50 ms
tick for its external shutdown flag. The original `LivePool.new(config)`
keeps tick-based progress; set `tick_ms:.Some(2)` there. The original
`graphql.resume_live` keeps schema data within one operation.

On Linux, run `BLOOD_THREADS=32 /tmp/realtime 4317 reactor 8` for eight
listeners on the same port using `SO_REUSEPORT`. The last argument defaults
to one and accepts 1, 2, 4 or 8. The example divides eight workers evenly
across listeners. Connection limits, worker admission, parked state and
plan caches are local to each listener. The pending publishers and stop
flag are shared. A connection stays with its accepting listener, so a few
busy clients can distribute unevenly. Size the runtime for at least
`8 + 2 × listeners` carriers in this example when sharding.

The example allows 64 live lists to wait for the next `publish` mutation.
When full, it reclaims a disconnected reader's slot before accepting a new
reader. If all 64 receivers are still open, `live` returns `OVERLOADED`
before emitting the first item. The example buffers two items per reader
so a concurrent publish can arrive before the prefix has been consumed.
The example's `readers` query counts live receivers awaiting publication.

On shutdown, `Realtime.Exchange` sends `complete` to resumable SSE
subscriptions and cancels their sources. Queries and mutations retain the
host's drain window. The example sets `drain_ms:500` and ends unfinished
live lists with a `SHUTTING_DOWN` error. A blocked socket can still exceed
the drain window and be closed by the host. Worker-backed operations need
cooperative cancellation and bounded backend waits.

## Server-Sent Events

Blood HTTP 0.0.25 still sets `Connection: close` on streamed `Outcome.Pull`
responses, including SSE and multipart. Each new operation needs another
TCP connection. See the [connection comparison](../benchmarks/realtime.md#connection-reuse-and-reactor-scaling).

The same listener accepts GraphQL over SSE in **distinct connection mode**. Send a JSON POST to `/graphql` with `Accept: text/event-stream` and `Content-Type: application/json`. Implement `Realtime.authenticate_http(req)` to return the session; the default denies access. For cross-origin requests, configure preflight with `Cors.Allow` and list the same origins in `RealtimeConfig.origins`. The listener emits `next` and `complete` events and a heartbeat every 15 seconds. Closing the HTTP stream cancels its operation. The optional single-connection token protocol is outside this implementation.

## Incremental query delivery

For worker delivery, provide `Blog.Incremental` with `Blog`, `graphql.Cancellation` and `graphql.Subscriber`, then call `graphql.incremental(request)`. All three API derives generate this layer. For [resumable delivery](#resumable-delivery), `resume_live` selects incremental execution for queries. Install a trusted settings policy first. The synchronous JSON endpoint retains its single-result contract.

```graphql
query Feed($count: Int!) {
  stories @stream(initialCount: $count, label: "feed") {
    title
    ... @defer(label: "details") { rating }
  }
}
```

Initial data announces pending IDs and paths. Subsequent results contain `incremental`, `completed` and `hasNext`, following the GraphQL.js 17 experimental format. Inactive directives can yield one ordinary result. For a `Vec<T>` result the scheduler delays tail child resolution until after initial delivery and batches that tail into one `items` patch. Deferred fragments resolve per parent. All phases reuse one execution frame, loader cache and operation budget. Returning `false` from `Subscriber.send` cancels remaining phases. The scheduler limits groups to 4,096 and accounts for duplicated selections with a 16 MiB estimate.

Queries also support [multipart HTTP](multipart.md). Merged fields share one resolution; overlapping fragment selections may be delivered early. Labels must be unique literals. The client test checks the same `nums` and `online` payloads as GraphQL.js 17.1.0.

### Lazy lists

With `graphql.Api`, `graphql.ConcurrentApi` or `graphql.ReactorApi`, return
`graphql.Stream<T>` from a query or single-parent field. For example:

```blood
@derive(graphql.Api)
pub service Blog {
    @graphql.query
    fn posts() -> graphql.Stream<Post>
    @graphql.field
    fn comments(parent: Post) -> graphql.Stream<Comment>
    @graphql.field
    fn author(parent: Post) -> dataloader.Load<str>
    fn authors(keys: Vec<str>) -> Vec<dataloader.Row<str,graphql.FieldError>>
}
```

`posts` exposes `[Post!]!`. Use `Stream<Option<Post>>` for nullable items.
The same type on a subscription still represents separate events. The
[realtime example](../examples/realtime/main.blood) uses a private owner key
on each streamed post and resolves `author` through the generated loader.
The [client check](../scripts/realtime.mjs) verifies nested patches over
WebSocket, Apollo multipart HTTP and SSE.

For a live source, use `let (stream,writer) = graphql.Stream.pair<Post>(64)`.
Return `stream` after handing the `graphql.Publisher<Post>` to an
application-owned producer. `writer.try_send(move Result.Ok(post))` signals
the waiting operation. Handle `Full` by retaining the returned row until
capacity is available or stopping the producer. Only a background producer
may block in `send`. Stop on `Closed`, release each writer (including any
`share()` handles) and close backend resources on every exit. The last
release finishes the list after buffered rows. A `Result.Err` terminates
the source. Authorize before opening it.

`writer.receiver_closed()` is true after the paired `Stream` is released.
Use it to reclaim a slot without sending a probe event. A full queue can
still have a live receiver. Always handle `Closed` on send because the
reader can leave after the check.

`Stream.new` plus `stream.sink()` remains available for existing raw channel
providers. These use timed readiness checks. `Stream.from_values` queues
the whole input and is useful for small fixtures.

The executor reads up to `initialCount` items for the first response. After
each accepted send it can read another window: one item, plus any already
available rows up to 64 total. Child resolvers batch within the window and
share cached keys across windows. After the initial response, an empty
list lets ready siblings and deferred selections in the same group proceed.
When several open producers have rows, the one with the fewest delivered
windows goes first. Each list keeps its own row order and pending ID.
The executor completes the initial prefixes before sending the first
response and finishes each window's nested work before reclaiming its
parents. A slow child can therefore delay the next parent window. The
producer may buffer ahead up to its channel capacity. Returning `false`
from `send` or cancelling the query releases the receivers. A field error
that nulls a parent also closes its unannounced streams, even if other
lists remain open.

Set trusted limits for list items, loader keys, response bytes and time.
The executor counts encoded scalar bytes as the prefix arrives, including
escapes and separators. For objects it checks the selected fields at
serialization. The query shares one byte limit across all payloads.
The initial prefix, active channels and request cache also consume memory.
Ordinary execution and inactive `@stream` directives collect the entire
list, so these sources must finish. On the [configured HTTP reactor](reactor.md#stream-readiness)
an empty channel parks that operation even while collecting a JSON response.

### Pull callbacks for manual schemas

`graphql.stream_lists` accepts several cursor-backed fields at any depth.
Use schema coordinates so aliases, fragments and repeated parents can
each receive the right source. For example:

```graphql
{
  online
  viewer {
    posts @stream(initialCount: 10) {
      title
      comments @stream(initialCount: 3) { message }
    }
  }
}
```

```blood
graphql.stream_lists(schema, request, ["Viewer.posts", "Post.comments"], next_row)
```

`next_row(call: graphql.Call, id: u64, index: u64)` returns
`Result<Option<std.json.Value>,graphql.FieldError>`. `call.source` holds
the projected parent and `call.args` holds validated arguments. For
`recent: posts`, `call.name` is `"posts"` and `call.response_name` is
`"recent"`. Key backend cursors by the request-local `id` because the same
response name can occur under several parents. `index` starts at zero for each cursor. Return
`.Ok(.Some(graphql.Output.project(row)))` for one typed row, `.Ok(.None)`
at EOF and `.Err(error)` on failure. Authorize the read inside the source.

Provide `graphql.Resolver` for all remaining fields. Pull callbacks use
projected parents. Use the generated `Blog.Incremental` layer above for
private parent data and typed DataLoader dispatch.

Use `graphql.stream_list<Row>(schema,request,"rows",next)` in the authenticated
operation scope to pull rows from a cursor. Supply `Subscriber`, `Cancellation`
and a `Resolver` for child fields. `graphql.Resolver.Properties` with
`graphql.Context.Empty` reads projected `graphql.Output` properties. `next`
receives the validated `graphql.Call` with arguments and returns
`Result<Option<Row>,graphql.FieldError>`: `.Ok(.Some(row))`, `.Ok(.None)`
at EOF or `.Err(error)` on failure.

The [PostgreSQL example](../examples/backend/cursor.blood) reads one row
at a time. The initial response buffers up to `initialCount` rows. Each
subsequent row is sent before the next pull. A rejected send or disconnect
stops further pulls. Keep cursor cleanup in the caller and make blocking
reads interruptible. The [live check](../scripts/backend.py) stops after
two rows and verifies that the next unread database row is the third.

`stream_list<T>` expects one root list. Use `stream_lists` for multiple
sources. Each inactive or absent `@stream` buffers its list. The cursor
limits each buffered prefix to an estimated 16 MiB. It also checks the
encoded size of scalar items against the remaining response budget before
pulling again. Operation budgets apply across parts. Late rows finish
their nested work before the next pull. Sources run serially, so a long
stream can delay a pending sibling.

## Transport limits

`RealtimeConfig.max_connections` applies across detached WebSockets, SSE
and multipart HTTP together. New streaming requests receive 503 at
capacity. Ordinary HTTP remains available for health checks. Each worker
permit covers the whole operation. Size `max_queue_bytes` for both mailbox
bursts and transport framing.

Implement `Realtime.record(report: graphql.DeliveryReport)` to observe teardown
once per operation. `payloads` and `bytes` count GraphQL results handed to
framing, before socket writes. `duration_ns` includes waits; `resumable` identifies
the execution mode. Outcomes distinguish completion, protocol failure, cancellation
and mailbox overflow. Field errors can travel inside a completed result. Keep the
callback nonblocking. These counts do not acknowledge receipt by a remote client.

## Redis PubSub

Use `graphql_redis.topic(url, scope, channel)?` with a trusted namespace and an authorized channel. Open a reusable `.publisher()?` on the writer and a separate `.subscribe()?` on each receiving process. `publish(event)?` sends JSON once; `next<T>()?` returns a decoded value for local fan-out, or `forward<T>(sink)?` feeds one bounded `graphql.Stream<T>`. See the [native example](../examples/pubsub/main.blood). Defer `close()` on both connections and release each sink. Stop forwarding on any error including a full queue. Values must implement `std.Json`; design a wire type that excludes secrets.

Subscriptions are acknowledged before returning. Redis PubSub is at-most-once: reconnect explicitly after failure; there is no replay or transparent retry. Payloads are capped at 1 MiB. The dedicated reader blocks until an event or a socket failure (default read timeout 60 seconds, adjustable via `read_timeout_ms`). Set that timeout to bound idle shutdown and resubscribe after a timeout. A transport cancellation releases the local receiver independently of that read. Use a trusted private connection; the runtime TLS implementation is pre-alpha.

`blood build pubsub.main --release -o /tmp/pubsub` then `python3 scripts/pubsub.py /tmp/pubsub` (requires `redis-server`) checks every event through two independent GraphQL subscribers. The driver kills one PubSub connection and waits for resubscription before publishing. A local Redis 8.12.2 loopback run delivered 4,000 ordered responses at 126,635 deliveries/s, including publisher startup and subscriber exit, excluding JSON verification.

### Retained events and replay

For ordered replay use `writer.append(event, retain)?` and a separate
`let log = topic.replay()` with `defer log.close()`. This uses a Redis
Stream with exact `MAXLEN` trimming, separate from `publish` and `subscribe`.
Run the synchronous calls outside the listener thread.

```blood
let log = topic.replay()
defer log.close()
if log.after<i32>(checkpoint)? is .Some(event) {
    // Deliver event.value. Persist event.id only after acknowledgement.
}
```

`"0-0"` starts at the earliest retained entry. Each call reads at most one
successor or returns `.None` at the current end. The read retries a lost
reused connection once. Checkpoint verification and lookup run atomically
in Redis via `EVAL` and `XRANGE`. `.HistoryLost` means the checkpoint is
absent; resynchronize from an authoritative snapshot. Keep checkpoints per
authorized topic and consumer. At-least-once processing requires durable
acknowledgements, retention through recovery and idempotent consumers.
Redis persistence and replication remain deployment choices. An ambiguous
append is never automatically retried. For ephemeral PubSub,
`reader.reconnect()?` resubscribes with a possible gap.

### Redis recovery under load

The [Redis driver](../scripts/pubsub.py) runs three recovery rounds in CI.
Each round appends one event through a loopback relay. Once Redis answers,
the relay either closes the connection or holds the reply past the writer's
250 ms deadline. The writer reports `Unavailable`. The driver verifies the
retained event count and checks that the reader can replay the same event
ID and value after losing its connection before acknowledgement.

The affected process also loses its PubSub subscription. A second process
must receive all 16 messages published during the gap. After explicit
resubscription both must receive the next message, and a publication in
another scope must reach neither. Checkpoints here are in memory. The
test covers connection loss while Redis stays up; persistence across
server restarts depends on the deployment.

```sh
blood build pubsub.main --release --asan -o /tmp/pubsub-asan
BLOOD_RT_LOCKDEP=1 RECOVERY_ROUNDS=100 EVENTS=10000 \
  python3 -B scripts/pubsub.py /tmp/pubsub-asan
```

## Verification

The Linux [shard check](../scripts/realtime-shards.mjs) verifies publication
to 24 SSE queries. With four or eight listeners it then fills all 64 live
list slots, checks overload, disconnects half the readers and replaces them
before publishing. Each round checks ordered completion and the return to
the idle descriptor count. Shutdown must finish within three seconds with
16 idle subscriptions, eight unfinished lists and a 300 ms query. The
finite query must finish successfully. The process checks its active
count before exiting and the driver verifies that all listeners close.

```sh
blood build realtime.main --release -o /tmp/realtime
BLOOD_THREADS=32 BLOOD_RT_LOCKDEP=1 node scripts/realtime-shards.mjs /tmp/realtime
blood build realtime.main --release --asan -o /tmp/realtime-asan
SHARDS=8 WARMUP_MS=30000 SOAK_MS=60000 BLOOD_THREADS=32 BLOOD_RT_LOCKDEP=1 \
  node scripts/realtime-shards.mjs /tmp/realtime-asan
```

The CI run measures one round after one warmup round. Set `WARMUP_MS` and
`SOAK_MS` to extend each phase. Compare the reported elapsed time, active
operations, waiting readers, descriptor counts and RSS
between runs with the same allocator. AddressSanitizer retains freed memory
in quarantine, so its RSS can grow during warmup.

The [client driver](../scripts/realtime.mjs) exercises ID reuse, incremental
delivery alongside idle subscriptions, abrupt disconnects, recovery and
shutdown. The default run cycles 16 idle connections at a time.
`WORKER_SUBSCRIPTIONS=1` fills eight workers and verifies that a resumable
query still runs. `WORKER_QUERIES=1` runs both kinds on workers and checks
that a ninth operation gets `OVERLOADED`. Use `CHURN=250 TRIALS=2000 BLOOD_THREADS=16`
for a longer Linux run. The driver samples server RSS and open descriptor
counts from `/proc`. `SOAK_MS=180000` adds three minutes of paused WebSocket
readers, disconnects and checked nested queries from an independent client.
`CHURN_WARMUP` adds untimed disconnect cycles before measuring RSS growth.
The default is zero. See [sanitizer results](../COMPATIBILITY.md#sanitizer-results)
for the effects of warmup on instrumented builds.

### Worker and reactor comparison

Three runs per mode used the same release binary on a shared Linux host.
The [client driver](../scripts/realtime.mjs) ran with `BLOOD_THREADS=16`,
`TRIALS=1000`, `NESTED_TRIALS=1000` and `CHURN=25`. Both processes shared
CPUs 12–19. The order was worker, reactor, reactor, worker, worker, reactor.
Each workload ran four operations at a time. The first four rows count
events or payloads (2,000 per run). The last three count complete nested
queries (1,000 per run, seven payloads each).

| Loopback workload | Workers, median/s | Reactor, median/s |
|---|---:|---:|
| WebSocket subscription events | 989 | 1,297 |
| Apollo multipart query payloads | 3,555 | 5,089 |
| SSE incremental query payloads | 3,767 | 6,555 |
| SSE subscription events | 3,680 | 8,170 |
| WebSocket nested queries | 492 | 486 |
| Apollo multipart nested queries | 1,834 | 3,149 |
| SSE nested queries | 1,889 | 4,337 |

These rates include client setup per operation, parsing and validation.
The simple queries use `nums`, a small materialized list. Nested queries
stream posts and comments, resolve authors through DataLoader and check
the full sequence against a verified response. WebSocket timings include
the socket scan interval. During the subsequent disconnect checks, median
maximum sampled RSS was 5,956 KiB for eight worker subscriptions and
5,092 KiB for sixteen reactor subscriptions.
Each run finished with seven descriptors, down from eight before the cycles.
The [samples](../benchmarks/stream-nested.csv) also include one mixed-mode
check, excluded from the medians. The [earlier runs](../benchmarks/stream-transports.csv)
predate the WebSocket mailbox fix and did not time nested queries.

Longer runs cycled idle subscriptions 250 times and verified query
delivery after each group disconnected. Across 4,000 reactor disconnects,
sampled RSS grew from 4,812 to 5,104 KiB. Across 2,000 worker disconnects,
it grew from 5,476 to 5,536 KiB. Open descriptors fell from eight to seven
in both runs. These checks do not establish sustained fan-out capacity.
