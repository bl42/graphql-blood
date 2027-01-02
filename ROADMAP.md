# graphql-blood roadmap

Version 0.8.0 targets Blood 0.0.25. See the [upgrade guide](docs/guide.md#use-as-a-package)
and [verification results](COMPATIBILITY.md#sanitizer-results). The library
remains experimental.

## v0.8.0

- [x] Customize [variable, literal and result coercion](docs/guide.md#scalar-coercion)
  independently on manual SDL schemas. Preserve defaults, standard metadata
  and existing custom scalar codecs.
- [x] Reuse one declaration for direct execution and synchronous HTTP,
  including [operation middleware](docs/plugins.md#operation-middleware).
  [Compare ordinary execution and opt-in costs](design/scalar-coercion/performance.md).

## v0.7.0

- [x] Wrap prepared queries and mutations with [Blood layers](docs/plugins.md#operation-middleware).
  Check declared permissions before response cache lookup, route included
  writes with coerced arguments and report the outcome before returning data.
- [x] Reuse [parsed subgraphs](docs/federation.md) with request-local codecs,
  resolvers and entity providers. Test overlapping callers and rejected writes.
- [x] Use the same plugin API for root permissions, caching and metrics.
  [Measure ordinary execution and opt-in layers](design/operation-middleware/performance.md).

## v0.6.1

- [x] Reuse field and type indexes across operations, including variable
  validation with custom scalars. [Compare setup and uncached validation](benchmarks/validation.md)
  on schemas with 10, 100 and 500 unrelated types.

## v0.6.0

- [x] Expose [response names](docs/guide.md#manual-schemas-and-effects) on
  `graphql.Call` for resolvers, continuations, cursors and subscription sources.
  Keep `call.name` available for schema dispatch.

## v0.5.0

- [x] Configure [document selections, expanded fields and field depth](docs/plugins.md#validation-limits)
  independently. Apply the caller's policy to cached, persisted and live operations.
- [x] Count fields in declared scopes, compare completed response groups and
  share uniform interface selections. Bound planning before resolver dispatch.

## v0.4.0

- [x] Support [public JSON metadata on field errors](docs/guide.md#field-error-extensions)
  across direct execution, DataLoader, HTTP batches, incremental results and
  subscriptions. Preserve reserved keys and production masking.

## v0.3.0

Breaking changes to the Blood API are welcome when they simplify application
code or catch mistakes earlier. Migrate the examples and document the change.
Avoid keeping a second API solely for compatibility.

### 1. Production hardening

- [x] Exercise repeated [saturation, disconnects and recovery](docs/realtime.md#verification)
  on a running server. Cancelled clients free capacity, healthy clients
  receive ordered results and overload is explicit.
- [x] Bound shutdown with idle subscriptions and unfinished lists across
  multiple listeners. Verify active operations and listeners are released.
- [x] Verify [backend shutdown](docs/backend.md#typed-dataloader-providers)
  with four active PostgreSQL reads, two queued reads and a stalled HTTP
  request. Only the fixture's operator can initiate shutdown.
- [x] Repeat [PostgreSQL](docs/backend.md#recovery-under-load) and
  [Redis](docs/realtime.md#redis-recovery-under-load) failures under load.
  Check cancellation, session isolation, scope separation, redelivery
  after reconnect and lost write acknowledgements without duplicate appends.
- [x] Keep a short CI check and a longer [soak procedure](docs/realtime.md#verification).
  Record warmup, duration, active operations, descriptors and RSS.
- [x] Repeat the [soak under AddressSanitizer and lock checking](COMPATIBILITY.md#sanitizer-results) on the
  release candidate.

### 2. Code-first schemas

- [x] Express [interface inheritance](docs/guide.md#typed-unions-and-interfaces)
  with field traits and nested enums. Validate inherited fields, including
  narrower results and multiple inheritance. Compare SDL, introspection and
  execution with a manual schema and [GraphQL.js](docs/conformance.md).
- [x] Document [resolver policy with Blood services and effects](docs/services-and-effects.md).
  Test authorization with different viewers, including the state of a draft
  after a denied mutation.

### 3. Opt-in HTTP batching

- [x] Accept [bounded arrays of operations](docs/guide.md#http-operation-batching) when explicitly enabled. Keep
  the default single-operation contract. Document limits, status codes,
  headers and unsupported streaming combinations against Apollo Server.
- [x] Keep authorization, variables, errors, loader caches and execution
  budgets separate per operation. Respect mutation ordering, cancellation
  and response positions. Test mixed success and failure in one request.
- [x] Check that ordinary requests retain their [allocation profile and
  throughput](docs/apollo-server.md#http-operation-batches) when batching is disabled.

## After v0.8.0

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
- Defer generic code-first custom directives until a concrete schema consumer
  needs them. Keep custom SDL directives, standard metadata and Federation
  support. Put business rules in resolvers or shared application services.
- Field-level middleware, a federation router, experimental language
  extensions and further micro-optimizations are outside this milestone.
  Leave the small streaming tail-latency differences alone.
