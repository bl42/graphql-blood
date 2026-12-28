# Apollo Server 6.0.1 comparison

**23 December 2026.** This review covers the `graphql-blood` library on `main`, including the HTTP changes here, and [Apollo Server 6.0.1](https://github.com/apollographql/apollo-server/tree/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src) with GraphQL.js 17.1.0. The library runs natively. Node is needed only for the comparison.

For an application using typed resolvers, queries, mutations and one JSON response, the basics work today. [Optional layers](plugins.md) cover browser preflight, persisted queries, validation policy, execution budgets, operation diagnostics, disconnects and shutdown. A short valid query can still trigger expensive work inside a single resolver.

## What we observed

The [configured reactor](reactor.md#configured-listener) passed the same
29 HTTP and 500 Accept cases, plus an APQ miss, registration, hit and
an OPTIONS preflight (533/533). Run `blood run configured.main -- 4001 0 reactor`
and use `node "$work/apollo-http.mjs" --reactor` with the dependencies
below. The comparison checks status, media type, data and error codes.
The separate [scoped consumer](../scripts/scoped.py) checks the CORS
allowlist and credentials headers, including rejection of other origins.

The [live comparison](../scripts/apollo-http.mjs) sends the same request to both listeners and checks status, response media type, data and ordered error codes. The same 29 cases matched **14/29** at [the baseline](https://github.com/bl42/graphql-blood/tree/3f7022eecf0e6ba0eb1121feed3fcdf51159b11e) and **29/29** after the HTTP fixes. A second set matched **500/500** combinations of two distinct media ranges and preference weights. The suite also prints two known differences separately:

| Request | Blood | Apollo standalone |
| --- | --- | --- |
| GET with `X-Apollo-Operation-Name` or JSON content type | 200 | 200 |
| GET without a preflight signal | 400 | 400 |
| GET with the preflight header and `text/plain` | 415 | 415 |
| GET with `variables=null` or `extensions=null` | 400 | 400 |
| POST with `variables: null` | 200 | 200 |
| Query accepting only `application/graphql-response+json` | 200, requested type | 200, requested type |
| Query accepting only `text/plain` | 406 | 406 |
| Array of operations with default settings | 400 | 400 |
| **Unknown persisted query, hash only** | 200 `PERSISTED_QUERY_NOT_SUPPORTED` | 200 `PERSISTED_QUERY_NOT_FOUND` |
| **Browser OPTIONS preflight** | 405 | 204 |

The table uses the greetings mount at `/api/graphql`. With `PersistedQueries.Automatic` and `Cors.Allow` installed, [the configured listener test](../scripts/configured.py) verifies HTTP 200 `PERSISTED_QUERY_NOT_FOUND` and HTTP 204 for an allowed preflight. Those checks run separately from the 29-case comparison.

Blood checks `Accept` **before** handing a request to application code. The [native tests](../graphql/http_tests.blood) verify that a rejected mutation cannot write. Apollo [negotiates a single response after execution](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/runHttpQuery.ts#L250-L275). Matching query statuses therefore does not imply the same effect ordering. The comparison also excludes error prose, stack traces, arbitrary response headers and differences in schema construction.

[Document caching](plugins.md#document-cache) is independent of persisted query storage. Blood can reuse validated plans for fixed operations and parsed documents for variable operations. [Apollo also caches validated documents](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/requestPipeline.ts#L124-L303). Authorization and variable binding remain per request.

[Derived interfaces and unions](guide.md#typed-unions-and-interfaces) support computed fields and loaders on concrete members. [Native tests](../graphql/abstract_tests.blood) compare mixed results against SDL, including aliases, fragments, null propagation and error paths.

[Execution diagnostics](plugins.md#execution-diagnostics) record request phases, selection groups, loader counts and outcomes. The [offline comparison](../scripts/diagnostics.mjs) decodes Studio reports with Apollo's protobuf library. Blood uses anonymous field shapes and group timing. Apollo's [plugin API](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/externalTypes/plugins.ts#L45-L185) also offers per-resolver callbacks.

[Bounded concurrency](plugins.md#concurrent-query-roots) is opt-in for independent typed query roots. The caller joins workers and emits one response. Nested selections within a root and top-level mutations retain the serial scheduler.

## HTTP operation batches

The v0.3.0 development branch adds [bounded POST arrays](guide.md#http-operation-batching).
Both configured Blood listeners matched Apollo Server 6.0.1 in **544/544**
cases each with batching enabled: 29 HTTP cases, 500 Accept combinations,
four configured checks and 11 additional array cases. The unbatched reactor
still matched **533/533**. The comparison checks status, response media type,
ordered data and error codes, plus `Cache-Control` for array responses.

Both implementations reject empty arrays and malformed envelopes with a
single error. A valid query alongside a GraphQL validation failure returns
both entries with HTTP 400. [Apollo Client 4.3.12](../scripts/batch-client.mjs)
delivered the successful entries on either side of that failure using its
default `BatchHttpLink` headers. Forcing `Accept: application/json` can turn
the same 400 into a transport error for every entry in Apollo Client.

There are intentional differences. [Apollo](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/httpBatching.ts)
starts operations concurrently with a shared response head. Blood requires
an explicit operation limit, checks all envelopes before any writes, and
executes in order. The last non-200 status wins and the host applies headers
to the combined response. The [native tests](../graphql/http_batch_tests.blood)
cover mutation order, authorization and limits; [the scoped listener](../scripts/scoped.py)
exercises suspension, cancellation and clean shutdown.

To repeat the comparison, install the server references under `work` as in
[Reproduce](#reproduce). Run the configured example in another terminal with
`GRAPHQL_BATCH_MAX=10 blood run configured.main -- 4001 0 reactor`.
For synchronous HTTP omit `reactor` and `--reactor` below.

```sh
node "$work/apollo-http.mjs" --batch --reactor
mkdir -p "$work/clients"
cp scripts/batch-client.mjs "$work/clients/"
npm install --prefix "$work/clients" --no-save --ignore-scripts --no-audit graphql@16.15.0 @apollo/client@4.3.12 rxjs@7.8.2
node "$work/clients/batch-client.mjs"
```

With batching disabled, the [in-process HTTP check](../benchmarks/http-single.txt)
measured **70 allocations and 8,768 bytes per request** on both `2207aac`
and `d9654a1`. Median throughput was 389,233 and 388,551 requests/s
respectively (−0.18%). This includes routing and response construction;
it excludes sockets. To reproduce, replace `examples/greetings/main.blood`
in disposable copies of both revisions with the same fixture and run
`blood pkg fetch` and `blood build greetings.main -o single` on Blood 0.0.25.
Run the binaries in alternating ABBA order five times on one CPU. Each
process warms up 1,000 times and checks 50,000 timed responses.

## Follow-up on the Apollo review

The original priorities below led to [interruptible backend reads](backend.md), [multipart HTTP](multipart.md), [WebSockets and SSE](realtime.md), and [Federation 2 subgraphs](federation.md). Cancellation requires cooperative adapters. Apollo Gateway still handles composition and routing. See the [current compatibility table](../COMPATIBILITY.md) for remaining gaps.

| Priority | Original comparison | First acceptance check |
| --- | --- | --- |
| 1 | **In-flight cancellation.** [Execution budgets](plugins.md#execution-budgets) bound resolver calls, list items, unique loader keys, response bytes and elapsed time. Both deadlines and [disconnect handling](plugins.md#client-disconnects) stop further dispatch. A running backend call can still finish. Apollo [propagates disconnects](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/standalone/index.ts#L124-L140). | Propagate cancellation into a cooperative backend client, release resources once and preserve committed writes. |
| 2 | **Incremental results.** [Subscriptions](../graphql/subscription.blood) support pull, close and cancellation in process. Apollo supports [experimental multipart delivery](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/runHttpQuery.ts#L301-L416) and an optional [subscription callback plugin](https://github.com/apollographql/apollo-server/tree/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/plugin/subscriptionCallback). WebSocket and SSE integrations are separate choices. | Test partial payloads, backpressure, cancellation and cleanup with the chosen transport. |
| 3 | **Optional integrations.** Apollo offers [field cache policy](https://github.com/apollographql/apollo-server/tree/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/plugin/cacheControl), [opt-in HTTP arrays](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/httpBatching.ts), a landing page, gateway integration, inline traces and schema reporting. Response caching and federation also involve companion packages. | Prioritize by client demand. Prove tenant isolation before shared response caching. For federation, verify entity resolution and composition with an actual router. |

**Batching has three meanings here.** [DataLoader](../dataloader/README.md) on `main` groups explicit `Load<T>` decisions and caches answers within an operation. [HTTP arrays](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/ApolloServer.ts#L333) carry multiple operations and are disabled by default in Apollo. [Automatic batching](https://github.com/bl42/graphql-blood/tree/design/automatic-batching/design/automatic-batching) explores ordinary service calls with compiler support. That proposal remains separate from the shipped execution path.

## Reproduce

Start `blood run greetings.main` in one terminal. From the repository root in another, use Node 22.18+ on the 22.x line or Node 24:

```sh
work=$(mktemp -d)
cp scripts/apollo-http.mjs scripts/reference.mjs "$work/"
npm install --prefix "$work" --ignore-scripts --no-save --no-audit @apollo/server@6.0.1 graphql@17.1.0
node "$work/apollo-http.mjs"
node "$work/reference.mjs"
```

The second script compares the running example against GraphQL.js. The separate [core verification matrix](conformance.md) covers language, schema, execution and introspection, including five documented reference disagreements. Neither a finite corpus nor Apollo feature parity certifies full GraphQL conformance. The loopback server and unaudited Blood toolchain remain experimental.
