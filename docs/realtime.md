# Realtime transport

Install `graphql.Realtime.Exchange(pool,"/graphql")` over an `http.App` that already serves GraphQL. It handles `graphql-transport-ws` upgrades and streaming responses on the selected path and delegates ordinary HTTP to the app. The application creates `graphql.LivePool.new(config)`, runs it in a scoped task and installs `WatchSockets`, `RealtimeLoop` and the exchange around `server.run()`. Set `tick_ms:.Some(2)` for WebSocket progress and idle stream checks. Close the pool and join its task before releasing it. For secure WebSockets terminate TLS at a trusted proxy: Blood 0.0.23 cannot detach an encrypted connection. Ordinary HTTP mounts allocate no streaming workers. The [example](../examples/realtime/main.blood) uses a fixed test token and a stop mutation for the integration test. Replace both before serving users.

Provide `std.tasks.PoolTasks`, the configured HTTP layers and a shareable `graphql.Realtime` layer. `authenticate` checks the `connection_init` payload and returns application-owned session data or `.None` (4403). Keep this check fast: it runs on the reactor. Explicitly list allowed browser origins in `RealtimeConfig.origins`. Requests without Origin still require authentication. Terminate TLS at a trusted proxy; Blood 0.0.23's WebSocket handshake primitives are pre-alpha.

`run` binds request-specific services, `Delivery.Output(output)` and `Delivery.Watch(output,[.Query,.Subscription])` inside a worker. Select the operation with `request.operation_kind()?`. Keep `.Subscription` enabled for idle streams unless the producer guarantees closure. Add `.Mutation` to opt into cancelling later mutation fields. Provide `Blog.Runner` and call `graphql.run_direct(schema,request)` to respect that policy; the standalone `Blog.execute` always disables disconnect checks. Apply authorization and trusted settings in this layer. HTTP middleware does not automatically run on protocol messages.

The listener checks idle sources at 2 ms intervals. `complete`, lost connections and shutdown cancel delivery and release sources, including idle ones. A blocking resolver must return before its worker can exit. Use client timeouts for backend work. A slow peer or a full output queue ends the connection with 1013. Outbound messages are FIFO per operation. Closing a subscription drops its mailbox, so reusing an ID cannot pick up later results from its old worker.

Defaults: 16 workers (one slot per operation, capped at `http.WorkerPool.max_workers()`), 256 WebSocket connections, eight operations per socket, 1 MiB per inbound message and per output queue, 3 seconds for initialization and a 60 second idle timeout. Control pings are sent halfway through the idle interval. Load beyond the worker limit gets `OVERLOADED`; zero workers disables admission. The nonblocking reactor scans active sockets every 2 ms; measure CPU at the intended connection count.

## Server-Sent Events

The same listener accepts GraphQL over SSE in **distinct connection mode**. Send a JSON POST to `/graphql` with `Accept: text/event-stream` and `Content-Type: application/json`. Implement `Realtime.authenticate_http(req)` to return the session; the default denies access. For cross-origin requests, configure preflight with `Cors.Allow` and list the same origins in `RealtimeConfig.origins`. The listener emits `next` and `complete` events and a heartbeat every 15 seconds. Closing the HTTP stream cancels its operation. The optional single-connection token protocol is outside this implementation.

## Incremental query delivery

Provide `Blog.Incremental` with `Blog`, `graphql.Cancellation` and `graphql.Subscriber`, then call `graphql.incremental(request)`. Both API derives generate this layer. The [listener example](../examples/realtime/main.blood) sends each result over SSE or WebSocket, followed by transport completion. Install a trusted settings policy first. The synchronous JSON endpoint retains its single-result contract.

```graphql
query Feed($count: Int!) {
  stories @stream(initialCount: $count, label: "feed") {
    title
    ... @defer(label: "details") { rating }
  }
}
```

Initial data announces pending IDs and paths. Subsequent results contain `incremental`, `completed` and `hasNext`, following the GraphQL.js 17 experimental format. Inactive directives can yield one ordinary result. Each list resolver returns its entire `Vec` once. The scheduler delays tail child resolution until after initial delivery and batches that tail into one `items` patch. Deferred fragments resolve per parent. All phases reuse one execution frame, loader cache and operation budget. Returning `false` from `Subscriber.send` cancels remaining phases. The scheduler limits groups to 4,096 and accounts for duplicated selections with a 16 MiB estimate.

Queries also support [multipart HTTP](multipart.md). There is no lazy database cursor. Merged fields share one resolution; overlapping fragment selections may be delivered early. Labels must be unique literals. The client test checks the same `nums` and `online` payloads as GraphQL.js 17.1.0. `TRIALS=1000` delivered 2,000 checked incremental SSE payloads at 5,165 payloads/s on loopback.

`RealtimeConfig.max_connections` applies across detached WebSockets, SSE and multipart HTTP together. New streaming requests receive 503 at capacity. Ordinary HTTP remains available for health checks. Each worker permit covers the whole operation. Size `max_queue_bytes` for both mailbox bursts and transport framing. Run the client driver with `CHURN=250 TRIALS=2000 BLOOD_THREADS=16` for a longer Linux stress check. It fills all eight workers, checks overload, drops every connection, verifies recovery, samples `/proc` and finally shuts down with an idle operation. In a local run, 2,000 forced disconnects increased RSS by 52 KiB (5,408 to 5,460 KiB); open descriptors dropped from 17 to 7. Allocator retention and idle keep-alive connections affect both figures.

## Redis PubSub

Use `graphql_redis.topic(url, scope, channel)?` with a trusted namespace and an authorized channel. Open a reusable `.publisher()?` on the writer and a separate `.subscribe()?` on each receiving process. `publish(event)?` sends JSON once; `next<T>()?` returns a decoded value for local fan-out, or `forward<T>(sink)?` feeds one bounded `graphql.Stream<T>`. See the [native example](../examples/pubsub/main.blood). Defer `close()` on both connections and release each sink. Stop forwarding on any error including a full queue. Values must implement `std.Json`; design a wire type that excludes secrets.

Subscriptions are acknowledged before returning. Redis PubSub is at-most-once: reconnect explicitly after failure; there is no replay or transparent retry. Payloads are capped at 1 MiB. The dedicated reader blocks until an event or a socket failure (default read timeout 60 seconds, adjustable via `read_timeout_ms`). Set that timeout to bound idle shutdown and resubscribe after a timeout. A transport cancellation releases the local receiver independently of that read. Use a trusted private connection; the runtime TLS implementation is pre-alpha.

`blood build pubsub.main --release -o /tmp/pubsub` then `python3 scripts/pubsub.py /tmp/pubsub` (requires `redis-server`) checks every event through two independent GraphQL subscribers. A local Redis 8.12.2 loopback run delivered 4,000 ordered responses at 126,238 deliveries/s, including publisher startup and subscriber exit, excluding JSON verification.

## Verification

Run the client step in [CI](../.github/workflows/test.yml) with `TRIALS=2000`. [The driver](../scripts/realtime.mjs) checks authentication, timeouts, duplicate initialization and operation IDs, ping/pong, multiplexing, cancellation, overload, recovery and exact responses. On one local loopback run, four concurrent two-event subscriptions delivered 4,000 checked events at **883 events/s** with a process high-water mark of **4,844 KiB**. This includes client startup per operation and the reactor interval. It measures short-lived subscriptions rather than sustained fan-out.

With `graphql-sse` 2.6.4, a separate run checked 4,000 events at **5,924 events/s** and a cumulative peak of **4,904 KiB** after the WebSocket checks. SSE requests wake the HTTP reactor directly. Detached WebSockets use the scan interval above. The test checks cancellation of an idle stream, denied access and validation errors.
