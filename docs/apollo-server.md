# Apollo Server 6.0.1 comparison

**23 December 2026.** This review covers the `graphql-blood` library on `main`, including the HTTP changes here, and [Apollo Server 6.0.1](https://github.com/apollographql/apollo-server/tree/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src) with GraphQL.js 17.1.0. The library runs natively. Node is needed only for the comparison.

For an application using typed resolvers, queries, mutations and one JSON response, the basics work today. **The largest operational gap is control over work after validation.** A short valid query can return a large list, trigger backend reads and keep running after the client disconnects. The next client-facing gaps are browser preflight and persisted queries.

## What we observed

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
| **Unknown persisted query, hash only** | 400 `BAD_REQUEST` | 200 `PERSISTED_QUERY_NOT_FOUND` |
| **Browser OPTIONS preflight** | 405 | 204 |

Blood checks `Accept` **before** handing a request to application code. The [native tests](../graphql/http_tests.blood) verify that a rejected mutation cannot write. Apollo [negotiates a single response after execution](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/runHttpQuery.ts#L250-L275). Matching query statuses therefore does not imply the same effect ordering. The comparison also excludes error prose, stack traces, arbitrary response headers and differences in schema construction.

## Recommended order of work

| Priority | Missing capability | First acceptance check |
| --- | --- | --- |
| 1 | **Execution limits and cancellation.** [Validation](../COMPATIBILITY.md) bounds text, selections, depth and expanded inputs. The [executor](../graphql/execute.blood) has no operation-wide budget for result fan-out, resolver calls, unique reads, response bytes or time. Apollo [propagates disconnects](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/standalone/index.ts#L124-L140) and supports additional validation rules. The proposed budgets go beyond Apollo's defaults. | Exercise a large result from a small query and a cancelled client. Stop starting work, preserve located errors and release resources once. Never imply a committed write was rolled back. |
| 1 | **Browser and deployment policy.** [HttpHandler](../graphql/http.blood) protects GET and accepts JSON POST. A custom header can trigger a browser preflight; the endpoint still needs a host to answer it. Apollo [standalone uses CORS middleware](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/standalone/index.ts#L63-L69). Blood also lacks an introspection toggle, configurable validation rules and a GraphQL drain/stop API. | Demonstrate an allowlisted origin and a denied one, including OPTIONS, credentials and `Vary: Origin`. Disable schema introspection without breaking `__typename`. Drain an in-flight request before shutting down. |
| 2 | **Persisted queries and bounded document reuse.** Blood checks the shape of `extensions` then discards it. Apollo [handles APQ and caches validated documents](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/requestPipeline.ts#L124-L303). | Exercise hash miss → full query registration → hash hit, invalid hash, eviction and schema change. Scope validated documents by schema and validation policy. Bind variables and authorize every request. Treat an operation allowlist as a separate policy. |
| 2 | **Lifecycle and diagnostics.** Blood has request services and explicit public domain errors. It lacks [Apollo's operation, execution, field and response hooks](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/externalTypes/plugins.ts#L45-L185), centralized error formatting and arbitrary response metadata. | Record parse, validation, execution, cancellation and completion once. Verify errors are redacted and observers cannot leak variables or credentials. Prefer typed Blood services. |
| 2 | **Typed schema coverage.** Interfaces work through SDL and manual resolvers. Derived unions support projected payloads, with restrictions on computed descendants. | Run the same abstract-type query through manual and derived schemas, comparing fragments, aliases, nulls, private fields and paths. |
| 3 | **Concurrent and incremental results.** Query execution is synchronous. [Subscriptions](../graphql/subscription.blood) support pull, close and cancellation in process. Apollo supports [experimental multipart delivery](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/runHttpQuery.ts#L301-L416) and an optional [subscription callback plugin](https://github.com/apollographql/apollo-server/tree/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/plugin/subscriptionCallback). WebSocket and SSE integrations are separate choices. | Preserve mutation ordering under concurrent queries. Test partial payloads, backpressure, cancellation and cleanup with the chosen transport. |
| 3 | **Optional integrations.** Apollo offers [field cache policy](https://github.com/apollographql/apollo-server/tree/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/plugin/cacheControl), [opt-in HTTP arrays](https://github.com/apollographql/apollo-server/blob/e0f069fb47dfdcfd440bee63bbc97011b788f6d4/packages/server/src/httpBatching.ts), a landing page, gateway integration, inline traces and GraphOS reporting. Response caching and federation also involve companion packages. | Prioritize by client demand. Prove tenant isolation before shared response caching. For federation, verify entity resolution and composition with an actual router. |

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
