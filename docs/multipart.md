# Multipart incremental queries

Use the [realtime listener](../examples/realtime/main.blood) and send a JSON `POST /graphql` with `Accept: multipart/mixed;incrementalSpec=v0.2, application/json`. An unversioned `multipart/mixed` also selects this format. Other versions, including the older `deferSpec=20220824`, receive 406. The listener supports queries here; use WebSockets or SSE for subscriptions. Configure `Realtime.authenticate_http` and run the generated incremental layer inside `Realtime.run`.

The response is a close-delimited HTTP/1 stream with a `graphql` boundary, JSON parts, no SSE heartbeats and a final `--graphql--` delimiter. Each delivered part includes its following boundary so an Apollo reader can consume it immediately. Validation errors after the stream opens travel in a JSON part. The connection closes on overflow or peer loss; clients should treat a missing final boundary as incomplete. Disable response buffering in proxies. Configure `max_queue_bytes` for the largest pending burst and install `Delivery.Watch` for query cancellation.

`scripts/realtime.mjs` uses Apollo Client 4.3.12 `HttpLink` to read the parts and compares `@stream` and `@defer` against GraphQL.js 17.1.0. With four concurrent clients on loopback, 1,000 streamed queries delivered 2,000 checked parts at 5,170 parts/s.
