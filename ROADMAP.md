# graphql-blood roadmap

Baseline: [v0.2.0](https://github.com/bl42/graphql-blood/releases/tag/v0.2.0)
on Blood 0.0.25. The goal for v0.3.0 is to make a substantial application
easier to build and operate. The library remains experimental.

## v0.3.0

### 1. Production hardening — in progress

- [ ] Exercise repeated saturation, disconnects and recovery on a running
  server. A cancelled client must free capacity. Healthy clients must keep
  receiving ordered results, and overload must be explicit.
- [ ] Exercise shutdown with work in flight across multiple listeners.
  Bound shutdown time and verify that active operations, listeners and
  backend sessions are released.
- [ ] Repeat PostgreSQL and Redis failures under load. Check timeouts,
  cancellation, session isolation, recovery and replay without duplicating
  writes or crossing authorization boundaries.
- [ ] Keep a short, deterministic CI check and a longer soak procedure.
  Record warmup, duration, active operations, descriptors and RSS. Repeat
  under AddressSanitizer and lock checking before release.

### 2. Code-first schemas

- [ ] Express interface inheritance and custom schema directives in typed
  declarations. Preserve existing public annotations.
- [ ] Validate inherited fields and directive locations. Compare generated
  SDL, introspection and execution with the equivalent manual schema and
  the [pinned references](docs/conformance.md).

### 3. Opt-in HTTP batching

- [ ] Accept bounded arrays of operations when explicitly enabled. Keep
  the default single-operation contract. Document limits, status codes,
  headers and unsupported streaming combinations against Apollo Server.
- [ ] Keep authorization, variables, errors, loader caches and execution
  budgets separate per operation. Respect mutation ordering, cancellation
  and response positions. Test mixed success and failure in one request.
- [ ] Check that ordinary requests retain their allocation profile and
  throughput when batching is disabled.

## After v0.3.0

4. **Apollo Studio:** improve operation signatures and usage reporting,
   verify client attribution and keep sensitive inputs out of traces.
5. **Developer tooling:** export schemas, check compatibility and validate
   application operations during builds.
6. **Reference application:** extend the [inbox](examples/inbox/README.md)
   to bring authentication, PostgreSQL, Redis, pagination, subscriptions
   and observability together in one application.

## Dependencies and scope

- Track [HTTP/1.1 keep-alive for completed pull responses](https://github.com/anomalyco/blood/issues/10755)
  upstream. Repeat the [connection reuse comparison](PERFORMANCE.md#sse-with-and-without-connection-reuse)
  when Blood supports it.
- Keep secure WebSocket termination at a trusted proxy pending native
  upgrade support and independent review of Blood's TLS and cryptography.
- Keep HTTP ownership with the application, batching explicit and custom
  loaders replaceable. Keep compiler experiments isolated.
- Field-level middleware, a federation router, experimental language
  extensions and further micro-optimizations are outside this milestone.
  Leave the small streaming tail-latency differences alone.
