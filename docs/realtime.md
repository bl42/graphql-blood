# Realtime transport

`graphql.listen_realtime(port, config)` adds `graphql-transport-ws` to the configured HTTP `/graphql` route on loopback. The default `listen` and `Blog.serve` allocate no streaming workers. The [example](../examples/realtime/main.blood) uses a fixed test token and a stop mutation for the integration test. Replace both before serving users.

Provide `std.tasks.PoolTasks`, the configured HTTP layers and a shareable `graphql.Realtime` layer. `authenticate` checks the `connection_init` payload and returns application-owned session data or `.None` (4403). Keep this check fast: it runs on the reactor. Explicitly list allowed browser origins in `RealtimeConfig.origins`. Requests without Origin still require authentication. Terminate TLS at a trusted proxy; Blood 0.0.19's WebSocket handshake primitives are pre-alpha.

`run` binds request-specific services, `Delivery.Output(output)` and `Delivery.Watch(output)` inside a worker. Select the operation with `request.is_subscription()?`; dispatch to the generated `subscribe` or execute a single query or mutation and send its response. Apply authorization and trusted settings in this layer. HTTP middleware does not automatically run on protocol messages.

The listener checks idle sources at 2 ms intervals. `complete`, lost connections and shutdown cancel delivery and release sources, including idle ones. A blocking resolver must return before its worker can exit. Use client timeouts for backend work. A slow peer or a full output queue ends the connection with 1013. Outbound messages are FIFO per operation. Closing a subscription drops its mailbox, so reusing an ID cannot pick up later results from its old worker.

Defaults: 16 workers (one slot per operation, capped at 256), 256 WebSocket connections, eight operations per socket, 1 MiB per inbound message and per output queue, 3 seconds for initialization and a 60 second idle timeout. Control pings are sent halfway through the idle interval. Load beyond the worker limit gets `OVERLOADED`. The nonblocking reactor scans active sockets every 2 ms; measure CPU at the intended connection count.

## Verification

Run the client step in [CI](../.github/workflows/test.yml) with `TRIALS=2000`. [The driver](../scripts/realtime.mjs) checks authentication, timeouts, duplicate initialization and operation IDs, ping/pong, multiplexing, cancellation, overload, recovery and exact responses. On one local loopback run, four concurrent two-event subscriptions delivered 4,000 checked events at **883 events/s** with a process high-water mark of **4,844 KiB**. This includes client startup per operation and the reactor interval. It measures short-lived subscriptions rather than sustained fan-out.
